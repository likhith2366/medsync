"""Authenticated SlideFlow→MedSync bridge; immutable remote provenance."""

import json, time
import h5py, requests
from django.conf import settings
from .models import Run
from .isolated import validate_isolated


def analyze_remote(run, source, target, manifest):
    if not settings.MEDSYNC_TOKEN:
        raise ValueError("MEDSYNC_TOKEN is required")
    session = requests.Session()
    session.headers["Authorization"] = "Token " + settings.MEDSYNC_TOKEN
    base = settings.MEDSYNC_URL.rstrip("/") + "/api/v1"

    def call(method, path, **kwargs):
        response = session.request(method, base + path, timeout=(5, 30), **kwargs)
        response.raise_for_status()
        return response.json()

    transfer = call(
        "POST",
        "/resumable-transfers",
        json={
            "name": run.scan.name,
            "case_alias": "SF-" + str(run.scan.case_id),
            "bytes": source.stat().st_size,
            "sha256": run.scan.sha256,
        },
        headers={"Idempotency-Key": "source:" + str(run.scan_id)},
    )
    if transfer["state"] != "complete":
        with source.open("rb") as stream:
            stream.seek(transfer["offset"])
            offset = transfer["offset"]
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                transfer = call(
                    "PUT",
                    f"/resumable-transfers/{transfer['id']}/chunks",
                    data=chunk,
                    headers={
                        "Content-Type": "application/octet-stream",
                        "Upload-Offset": str(offset),
                    },
                )
                offset = transfer["offset"]
        transfer = call("POST", f"/resumable-transfers/{transfer['id']}")
    remote = call(
        "POST",
        "/analysis-runs",
        json={
            "scan_id": transfer["scan_id"],
            "algorithm_id": run.algorithm_id,
            "parameters": run.parameters,
        },
        headers={"Idempotency-Key": "slideflow:" + str(run.id)},
    )
    Run.objects.filter(id=run.id).update(remote_run_id=remote["id"])
    deadline = time.monotonic() + settings.MEDSYNC_TIMEOUT_SECONDS
    while remote["state"] not in ("ready", "failed"):
        if time.monotonic() > deadline:
            raise TimeoutError("MedSync still pending; retry resumes polling")
        time.sleep(0.5)
        remote = call("GET", "/analysis-runs/" + remote["id"])
    if remote["state"] == "failed":
        raise ValueError("MedSync dead letter: " + remote["error"])
    from .pipeline import stream_response

    with session.get(
        base + f"/analysis-runs/{remote['id']}/export/h5", stream=True, timeout=(5, 30)
    ) as response:
        stream_response(response, target)
    validate_isolated(
        target, {**manifest, "run_id": remote["id"], "image_id": transfer["scan_id"]}
    )
    with h5py.File(target, "r+") as artifact:
        artifact.attrs["manifest"] = json.dumps(
            {
                **manifest,
                "upstream_run_id": remote["id"],
                "upstream_sha256": remote["sha256"],
            }
        )
