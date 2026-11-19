import os, socket, threading, time, uuid, logging, json
from datetime import timedelta
from django.conf import settings
from django.db import transaction, close_old_connections, connection, OperationalError
from django.db.models import Q
from django.utils import timezone
import requests
from .models import Run, Outbox, Audit, Attempt, WorkerHeartbeat
from .hdf import generate, digest
from .isolated import validate_isolated
from . import storage

WORKER = f"{socket.gethostname()}:{os.getpid()}"


def heartbeat(run_id, attempt, stop):
    while not stop.wait(settings.HEARTBEAT_SECONDS):
        close_old_connections()
        try:
            updated = Run.objects.filter(
                id=run_id, state="running", attempt=attempt
            ).update(
                lease_until=timezone.now() + timedelta(seconds=settings.LEASE_SECONDS)
            )
            if not updated:
                return
            WorkerHeartbeat.objects.update_or_create(
                name=WORKER, defaults={"seen_at": timezone.now()}
            )
        except OperationalError:
            logging.exception("Lease heartbeat could not reach database; will retry")
        finally:
            close_old_connections()


def expected_manifest(run):
    snapshot = run.algorithm_snapshot
    return {
        "schema_version": 1,
        "run_id": str(run.id),
        "algorithm_id": run.algorithm_id,
        "model_version": snapshot.get("version", run.algorithm.version),
        "image_id": str(run.scan_id),
        "source_checksum": run.scan.sha256,
        "parameters": run.parameters,
    }


def publish_result(run_id, attempt, path, manifest, metrics=None):
    result = (
        validate_isolated(path, manifest) if metrics is None else {"metrics": metrics}
    )
    checksum = digest(path)
    key = f"results/{run_id}-{attempt}-{checksum[:16]}.h5"
    storage.publish(path, key)
    with transaction.atomic():
        run = Run.objects.select_for_update().get(id=run_id)
        if run.state == "ready":
            return run.result_sha256 == checksum
        if run.state != "running" or run.attempt != attempt:
            return False
        run.state = "ready"
        run.stage = "published"
        run.result_path = key
        run.result_sha256 = checksum
        run.metrics = result["metrics"]
        run.completed_at = timezone.now()
        run.error = ""
        run.save()
        Outbox.objects.create(
            run=run,
            kind="run.published",
            payload={
                "run_id": str(run.id),
                "sha256": checksum,
                "object_key": key,
                "source_checksum": run.scan.sha256,
            },
        )
        Audit.objects.create(
            owner=run.owner,
            organization=run.scan.case.organization,
            action="analysis.published",
            target=str(run.id),
        )
    return True


def stage(run, attempt, name):
    Run.objects.filter(id=run.id, state="running", attempt=attempt).update(stage=name)


def stream_response(response, path):
    response.raise_for_status()
    size = 0
    with path.open("wb") as output:
        for chunk in response.iter_content(1024 * 1024):
            size += len(chunk)
            if size > 25 * 1024 * 1024:
                raise ValueError("Result exceeds 25 MB")
            output.write(chunk)


def process_one(run_id=None):
    now = timezone.now()
    WorkerHeartbeat.objects.update_or_create(name=WORKER, defaults={"seen_at": now})
    eligible = (
        Q(state="queued")
        & (Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now))
    ) | Q(state="running", lease_until__lt=now)
    with transaction.atomic():
        qs = Run.objects.filter(eligible).order_by("created_at")
        if run_id:
            qs = qs.filter(id=run_id)
        qs = (
            qs.select_for_update(skip_locked=True)
            if connection.features.has_select_for_update_skip_locked
            else qs.select_for_update()
        )
        run = qs.first()
        if not run:
            return False
        if run.attempt >= settings.MAX_ATTEMPTS:
            run.state = "failed"
            run.stage = "dead_letter"
            run.error = "RETRY_LIMIT"
            run.save()
            Outbox.objects.create(
                run=run,
                kind="run.failed",
                payload={"run_id": str(run.id), "error": run.error},
            )
            return True
        run.attempt += 1
        run.state = "running"
        run.stage = "verifying_source"
        run.lease_until = now + timedelta(seconds=settings.LEASE_SECONDS)
        run.save()
        attempt = run.attempt
        attempt_record = Attempt.objects.create(run=run, number=attempt, worker=WORKER)
    manifest = expected_manifest(run)
    directory = settings.DATA_DIR / "results"
    directory.mkdir(exist_ok=True)
    temp = directory / f"{run.id}-{attempt}-{uuid.uuid4().hex}.tmp"
    stop = threading.Event()
    thread = threading.Thread(
        target=heartbeat, args=(run.id, attempt, stop), daemon=True
    )
    thread.start()
    started = time.monotonic()
    timings = {}
    failure = ""
    try:
        with transaction.atomic():
            storage.admit(25 * 1024 * 1024)
        source = storage.materialize(run.scan.path)
        if digest(source) != run.scan.sha256:
            raise ValueError("Source checksum changed")
        timings["verify_source_ms"] = (time.monotonic() - started) * 1000
        stage(run, attempt, "analyzing")
        analysis_start = time.monotonic()
        if settings.MEDSYNC_URL:
            from .medsync import analyze_remote

            analyze_remote(run, source, temp, manifest)
        elif settings.ANALYZER_URL and settings.ANALYZER_MODE == "image":
            with source.open("rb") as input_file:
                with requests.post(
                    settings.ANALYZER_URL + "/analyze-image",
                    data=input_file,
                    headers={
                        "Authorization": "Bearer " + settings.ANALYZER_TOKEN,
                        "Content-Type": "application/octet-stream",
                        "X-Analysis-Manifest": json.dumps(manifest),
                    },
                    timeout=(5, 30),
                    stream=True,
                ) as response:
                    stream_response(response, temp)
        elif settings.ANALYZER_URL:
            with requests.post(
                settings.ANALYZER_URL + "/analyze",
                json=manifest,
                headers={"Authorization": "Bearer " + settings.ANALYZER_TOKEN},
                timeout=(5, 30),
                stream=True,
            ) as response:
                stream_response(response, temp)
        else:
            generate(temp, manifest)
        timings["analysis_ms"] = (time.monotonic() - analysis_start) * 1000
        stage(run, attempt, "validating")
        validation_start = time.monotonic()
        result = validate_isolated(temp, manifest)
        timings["validation_ms"] = (time.monotonic() - validation_start) * 1000
        stage(run, attempt, "publishing")
        publish_result(run.id, attempt, temp, manifest, result["metrics"])
        timings["total_ms"] = (time.monotonic() - started) * 1000
        Run.objects.filter(id=run.id, attempt=attempt).update(timings=timings)
    except Exception as exc:
        failure = f"{type(exc).__name__}: {exc}"[:500]
        with transaction.atomic():
            updated = Run.objects.filter(
                id=run.id, state="running", attempt=attempt
            ).update(
                state="queued" if attempt < settings.MAX_ATTEMPTS else "failed",
                stage="retry_wait"
                if attempt < settings.MAX_ATTEMPTS
                else "dead_letter",
                next_attempt_at=timezone.now()
                + timedelta(seconds=settings.RETRY_BASE_SECONDS * 2 ** (attempt - 1)),
                error=failure,
            )
            if updated and attempt >= settings.MAX_ATTEMPTS:
                Outbox.objects.create(
                    run=run,
                    kind="run.failed",
                    payload={"run_id": str(run.id), "error": failure},
                )
    finally:
        stop.set()
        thread.join(timeout=2)
        temp.unlink(missing_ok=True)
        Attempt.objects.filter(id=attempt_record.id).update(
            ended_at=timezone.now(),
            duration_ms=(time.monotonic() - started) * 1000,
            error=failure,
        )
    return True
