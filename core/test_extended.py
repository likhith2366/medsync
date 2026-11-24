import hashlib, hmac, json, time, uuid
from datetime import timedelta
import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.authtoken.models import Token
from PIL import Image
from core.models import (
    Case,
    Scan,
    Algorithm,
    Run,
    Transfer,
    Outbox,
    Membership,
    Organization,
    CallbackReceipt,
)
from core.pipeline import process_one, expected_manifest
from core.events import relay_once, consume_event
from core.hdf import generate, digest
from core.storage import safe_path

pytestmark = pytest.mark.django_db


@pytest.fixture
def env(settings, tmp_path):
    settings.DATA_DIR = tmp_path
    settings.ANALYZER_URL = ""
    settings.MEDSYNC_URL = ""
    settings.STORAGE_BACKEND = "local"
    settings.RETRY_BASE_SECONDS = 0
    settings.MIN_FREE_BYTES = 0
    user = get_user_model().objects.create_user("writer", password="password")
    case = Case.objects.create(owner=user, alias="T-1")
    path = tmp_path / "source.png"
    Image.new("RGB", (100, 100), "pink").save(path)
    scan = Scan.objects.create(
        case=case,
        name="source",
        path="source.png",
        sha256=digest(path),
        bytes=path.stat().st_size,
        width=100,
        height=100,
    )
    alg = Algorithm.objects.create(
        id="a",
        name="Synthetic",
        version="1",
        parameter_schema={
            "type": "object",
            "properties": {
                "threshold": {"type": "number", "minimum": 0.1, "maximum": 0.99}
            },
            "additionalProperties": False,
        },
    )
    client = APIClient()
    client.force_authenticate(user)
    return client, user, case, scan, alg


def queue(env, parameters=None, key="key"):
    return env[0].post(
        "/api/v1/analysis-runs",
        {
            "scan_id": str(env[3].id),
            "algorithm_id": env[4].id,
            "parameters": parameters or {},
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )


def transfer(env, raw, key="upload"):
    return env[0].post(
        "/api/v1/resumable-transfers",
        {
            "case_id": str(env[2].id),
            "name": "source.png",
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )


def test_resumable_duplicate_chunks_and_finalize(env, settings):
    client = env[0]
    raw = (settings.DATA_DIR / "source.png").read_bytes()
    response = transfer(env, raw)
    assert response.status_code == 201
    id = response.data["id"]
    url = f"/api/v1/resumable-transfers/{id}"
    assert (
        client.put(
            url + "/chunks",
            raw[:40],
            content_type="application/octet-stream",
            HTTP_UPLOAD_OFFSET="0",
        ).data["offset"]
        == 40
    )
    assert (
        client.put(
            url + "/chunks",
            raw[:40],
            content_type="application/octet-stream",
            HTTP_UPLOAD_OFFSET="0",
        ).data["offset"]
        == 40
    )
    assert (
        client.put(
            url + "/chunks",
            raw[40:],
            content_type="application/octet-stream",
            HTTP_UPLOAD_OFFSET="41",
        ).status_code
        == 409
    )
    assert client.post(url).status_code == 400
    assert (
        client.put(
            url + "/chunks",
            raw[40:],
            content_type="application/octet-stream",
            HTTP_UPLOAD_OFFSET="40",
        ).status_code
        == 200
    )
    result = client.post(url)
    assert result.status_code == 200
    assert result.data["state"] == "complete"
    assert client.post(url).data["scan_id"] == result.data["scan_id"]
    assert transfer(env, raw).status_code == 200


def test_chunk_recovers_uncommitted_file_tail(env, settings):
    raw = (settings.DATA_DIR / "source.png").read_bytes()
    id = transfer(env, raw).data["id"]
    path = settings.DATA_DIR / "transfers" / f"{id}.part"
    path.parent.mkdir()
    path.write_bytes(b"uncommitted bytes")
    assert (
        env[0]
        .put(
            f"/api/v1/resumable-transfers/{id}/chunks",
            raw,
            content_type="application/octet-stream",
            HTTP_UPLOAD_OFFSET="0",
        )
        .status_code
        == 200
    )
    assert path.read_bytes() == raw


def test_quota_reserves_incomplete_transfers(env, settings):
    settings.STORAGE_QUOTA_BYTES = 2000
    a = env[0].post(
        "/api/v1/resumable-transfers",
        {"case_id": str(env[2].id), "name": "x.png", "bytes": 1200, "sha256": "0" * 64},
        format="json",
        HTTP_IDEMPOTENCY_KEY="one",
    )
    b = env[0].post(
        "/api/v1/resumable-transfers",
        {"case_id": str(env[2].id), "name": "y.png", "bytes": 1200, "sha256": "1" * 64},
        format="json",
        HTTP_IDEMPOTENCY_KEY="two",
    )
    assert a.status_code == 201
    assert b.status_code == 507
    env[0].delete("/api/v1/resumable-transfers/" + a.data["id"])
    assert Transfer.objects.get(id=a.data["id"]).state == "cancelled"


def test_display_usage_cache_cannot_bypass_quota(env, settings):
    from core import storage
    settings.STORAGE_QUOTA_BYTES = 2000
    before = storage.reported_usage()
    (settings.DATA_DIR / "new-bytes").write_bytes(b"x" * 3000)
    assert storage.reported_usage() == before
    with pytest.raises(storage.QuotaExceeded):
        storage.admit(1)


def test_observer_reads_but_cannot_mutate_shared_case(env):
    client, owner, case, scan, alg = env
    org = Organization.objects.create(name="Team")
    case.organization = org
    case.save()
    Membership.objects.create(user=owner, organization=org, role="reviewer")
    observer = get_user_model().objects.create_user("observer")
    Membership.objects.create(user=observer, organization=org, role="observer")
    client.force_authenticate(observer)
    assert client.get("/api/v1/cases").data["count"] == 1
    assert queue(env).status_code == 403
    assert (
        client.patch(
            "/api/v1/cases/" + str(case.id), {"notes": "bad"}, format="json"
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/scans/{scan.id}/annotations",
            {"label": "x", "geometry": {"type": "point", "points": [[0.5, 0.5]]}},
            format="json",
        ).status_code
        == 403
    )


def test_team_reviewer_can_review_other_owner_run(env):
    client, owner, case, scan, alg = env
    org = Organization.objects.create(name="Team")
    case.organization = org
    case.save()
    Membership.objects.create(user=owner, organization=org, role="reviewer")
    queue(env)
    process_one()
    colleague = get_user_model().objects.create_user("peer")
    Membership.objects.create(user=colleague, organization=org, role="reviewer")
    client.force_authenticate(colleague)
    run = Run.objects.get()
    assert (
        client.post(
            f"/api/v1/analysis-runs/{run.id}/review",
            {"decision": "accepted", "revision": 0},
            format="json",
        ).status_code
        == 200
    )


def test_parameter_schema_and_snapshot(env):
    assert queue(env, {"threshold": 2}).status_code == 400
    assert queue(env, {"unknown": 1}).status_code == 400
    assert queue(env, {"threshold": 0.6}).status_code == 201
    env[4].version = "2"
    env[4].save()
    process_one()
    run = Run.objects.get()
    assert run.state == "ready"
    assert run.algorithm_snapshot["version"] == "1"
    assert queue(env, {"threshold": 0.8}).status_code == 409


def test_expired_token(env, settings):
    token = Token.objects.create(user=env[1])
    Token.objects.filter(key=token.key).update(
        created=timezone.now() - timedelta(days=3)
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Token " + token.key)
    assert client.get("/api/v1/cases").status_code == 401


def test_integration_credential_rotation(env, settings):
    user = get_user_model().objects.create_user(username="slideflow-service")
    user.set_unusable_password()
    user.save()
    token = Token.objects.create(user=user)
    Token.objects.filter(key=token.key).update(
        created=timezone.now() - timedelta(days=3)
    )
    settings.INTEGRATION_TOKEN = token.key
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Token " + token.key)
    assert client.get("/api/v1/cases").status_code == 200
    settings.INTEGRATION_TOKEN = "rotated-service-credential"
    assert client.get("/api/v1/cases").status_code == 401


def test_pdf_and_png_exports(env):
    queue(env)
    process_one()
    run = Run.objects.get()
    pdf = env[0].get(f"/api/v1/analysis-runs/{run.id}/export/pdf")
    png = env[0].get(f"/api/v1/analysis-runs/{run.id}/export/png")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")


def test_relay_does_not_ack_failed_delivery(env):
    queue(env)

    class Producer:
        def produce(self, *args, **kwargs):
            kwargs["on_delivery"]("network failure", None)

        def flush(self, *args):
            return 0

    assert relay_once(Producer()) == 0
    assert Outbox.objects.get().delivered_at is None

    class Success:
        def produce(self, *args, **kwargs):
            kwargs["on_delivery"](None, None)

        def flush(self, *args):
            return 0

    assert relay_once(Success()) == 1
    assert Outbox.objects.get().delivered_at


def test_event_replay_cannot_duplicate_result(env):
    queue(env)
    out = Outbox.objects.get()
    event = {"event_id": str(out.id), "type": "run.created", "run_id": str(out.run_id)}
    assert consume_event(event)
    for _ in range(10):
        assert not consume_event(event)
    assert Run.objects.get().state == "ready"
    assert Outbox.objects.filter(kind="run.published").count() == 1


def test_relay_batches_and_requires_each_ack(env):
    queue(env)
    run = Run.objects.get()
    for _ in range(2):
        Outbox.objects.create(run=run, kind="test.event", payload={})

    class PartialProducer:
        callbacks = []
        flushes = 0

        def produce(self, *args, **kwargs):
            self.callbacks.append(kwargs["on_delivery"])

        def flush(self, timeout):
            self.flushes += 1
            self.callbacks[0](None, None)
            self.callbacks[1]("rejected", None)
            return 1

    producer = PartialProducer()
    assert relay_once(producer) == 1
    assert producer.flushes == 1
    assert Outbox.objects.filter(delivered_at__isnull=True).count() == 2


def test_run_list_queries_do_not_grow_per_decision(env, django_assert_max_num_queries):
    from core.models import Decision

    for number in range(20):
        queue(env, key=f"query-test-{number}")
    for run in Run.objects.all():
        Decision.objects.create(run=run, actor=env[1], decision="accept", revision=1)
    with django_assert_max_num_queries(3):
        response = env[0].get("/api/v1/analysis-runs")
    assert response.status_code == 200
    assert len(response.json()) == 20
    assert all(len(run["decisions"]) == 1 for run in response.json())


def test_retry_backoff_does_not_hot_loop(env, settings, monkeypatch):
    settings.RETRY_BASE_SECONDS = 30
    monkeypatch.setattr(
        "core.pipeline.generate",
        lambda *args: (_ for _ in ()).throw(ValueError("error")),
    )
    queue(env)
    assert process_one()
    assert not process_one()
    run = Run.objects.get()
    assert run.stage == "retry_wait"
    assert run.attempts.count() == 1


def test_signed_callback_publish_replay_and_stale(env, settings):
    settings.CALLBACK_SECRET = "secret"
    queue(env)
    run = Run.objects.get()
    run.state = "running"
    run.attempt = 1
    run.save()
    key = f"callbacks/{run.id}/1/result.h5"
    path = settings.DATA_DIR / key
    path.parent.mkdir(parents=True)
    generate(path, expected_manifest(run))
    data = {
        "event_id": str(uuid.uuid4()),
        "run_id": str(run.id),
        "attempt": 1,
        "sha256": digest(path),
        "object_key": key,
    }
    raw = json.dumps(data).encode()
    stamp = str(int(time.time()))
    sig = hmac.new(b"secret", stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    client = APIClient()
    assert (
        client.post(
            "/api/v1/result-callbacks",
            raw,
            content_type="application/json",
            HTTP_X_TIMESTAMP=stamp,
            HTTP_X_SIGNATURE="bad",
        ).status_code
        == 403
    )
    for _ in range(2):
        assert (
            client.post(
                "/api/v1/result-callbacks",
                raw,
                content_type="application/json",
                HTTP_X_TIMESTAMP=stamp,
                HTTP_X_SIGNATURE=sig,
            ).status_code
            == 200
        )
    assert CallbackReceipt.objects.count() == 1
    run.refresh_from_db()
    assert run.state == "ready"


def test_storage_traversal_denied(env):
    with pytest.raises(ValueError):
        safe_path("../outside")


def test_remote_allowlist(env, settings):
    from core.transfers import validate_source
    from rest_framework.exceptions import ValidationError

    settings.SOURCE_ORIGINS = ["https://source.example"]
    validate_source("https://source.example/image.png")
    for value in [
        "http://169.254.169.254/latest",
        "https://source.example@evil.com/x",
        "https://evil.com/x",
    ]:
        with pytest.raises(ValidationError):
            validate_source(value)


def test_backup_verification_and_tamper(env, tmp_path, monkeypatch):
    from cryptography.fernet import Fernet, InvalidToken
    from django.core.management import call_command

    monkeypatch.setenv("BACKUP_KEY", Fernet.generate_key().decode())
    backup = tmp_path / "backup.enc"
    call_command("backup", str(backup))
    call_command("restore_backup", str(backup))
    data = bytearray(backup.read_bytes())
    data[100] ^= 1
    backup.write_bytes(data)
    with pytest.raises(InvalidToken):
        call_command("restore_backup", str(backup))
