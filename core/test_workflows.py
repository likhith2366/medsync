import hashlib
import io
from datetime import timedelta
import h5py
import numpy as np
import pytest
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient
from core.models import Case, Scan, Algorithm, Run, Outbox, Decision
from core.pipeline import process_one
from core.hdf import generate, validate

pytestmark = pytest.mark.django_db


@pytest.fixture
def setup(settings, tmp_path):
    settings.DATA_DIR = tmp_path
    settings.ANALYZER_URL = ""
    settings.MEDSYNC_URL = ""
    settings.RETRY_BASE_SECONDS = 0
    user = get_user_model().objects.create_user("alice", password="test-password")
    case = Case.objects.create(owner=user, alias="TEST-001")
    path = tmp_path / "source.png"
    Image.new("RGB", (128, 96), "pink").save(path)
    scan = Scan.objects.create(
        case=case,
        name="Synthetic",
        path="source.png",
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        width=128,
        height=96,
    )
    algorithm = Algorithm.objects.create(id="demo-v1", name="Demo", version="1.0")
    client = APIClient()
    client.force_authenticate(user)
    return client, user, scan, algorithm


def enqueue(setup, key="unique-key"):
    client, _, scan, algorithm = setup
    return client.post(
        "/api/v1/analysis-runs",
        {"scan_id": str(scan.id), "algorithm_id": algorithm.id},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )


def test_lifecycle_and_export(setup):
    client, _, scan, _ = setup
    response = enqueue(setup)
    assert response.status_code == 201
    assert Outbox.objects.count() == 1
    assert process_one()
    run = Run.objects.get()
    assert run.state == "ready"
    assert run.result_sha256
    assert not process_one()
    assert Outbox.objects.filter(kind="run.published").count() == 1
    for format in ["csv", "json", "h5"]:
        assert (
            client.get(f"/api/v1/analysis-runs/{run.id}/export/{format}").status_code
            == 200
        )
    assert client.get("/api/v1/analysis-runs").data[0]["metrics"]["coverage"] > 0


def test_duplicate_request_is_idempotent(setup):
    a = enqueue(setup)
    b = enqueue(setup)
    assert a.data["id"] == b.data["id"]
    assert b.status_code == 200
    assert Run.objects.count() == Outbox.objects.count() == 1


def test_reused_key_different_input_conflicts(setup):
    enqueue(setup)
    client, _, scan, _ = setup
    other = Algorithm.objects.create(id="other", name="Other", version="2")
    r = client.post(
        "/api/v1/analysis-runs",
        {"scan_id": str(scan.id), "algorithm_id": other.id},
        format="json",
        HTTP_IDEMPOTENCY_KEY="unique-key",
    )
    assert r.status_code == 409


def test_new_version_preserves_prior_result(setup):
    enqueue(setup)
    process_one()
    first = Run.objects.get()
    checksum = first.result_sha256
    enqueue(setup, "second-run")
    process_one()
    first.refresh_from_db()
    assert first.result_sha256 == checksum
    assert Run.objects.filter(state="ready").count() == 2


def test_owner_isolation(setup):
    client, _, scan, _ = setup
    enqueue(setup)
    other = get_user_model().objects.create_user("bob")
    client.force_authenticate(other)
    assert client.get("/api/v1/cases").data["count"] == 0
    assert client.get("/api/v1/analysis-runs").data == []
    assert client.get(f"/api/v1/scans/{scan.id}/annotations").status_code == 404
    assert (
        client.get(f"/api/v1/analysis-runs/{Run.objects.get().id}").status_code == 404
    )
    assert enqueue(setup, "bob").status_code == 404


def test_auth_required(setup):
    client = APIClient()
    assert client.get("/api/v1/cases").status_code == 401


def test_review_conflict_and_history(setup):
    client, *_ = setup
    enqueue(setup)
    process_one()
    run = Run.objects.get()
    url = f"/api/v1/analysis-runs/{run.id}/review"
    assert (
        client.post(
            url, {"decision": "rejected", "revision": 0}, format="json"
        ).status_code
        == 400
    )
    assert (
        client.post(
            url, {"decision": "accepted", "revision": 0}, format="json"
        ).status_code
        == 200
    )
    assert (
        client.post(
            url, {"decision": "accepted", "revision": 0}, format="json"
        ).status_code
        == 409
    )
    assert (
        client.post(
            url,
            {"decision": "rejected", "reason": "Recheck region", "revision": 1},
            format="json",
        ).status_code
        == 200
    )
    assert Decision.objects.count() == 2


def test_review_requires_ready(setup):
    client, *_ = setup
    r = enqueue(setup)
    assert (
        client.post(
            f"/api/v1/analysis-runs/{r.data['id']}/review",
            {"decision": "accepted", "revision": 0},
            format="json",
        ).status_code
        == 409
    )


def test_annotations_validation_and_conflict(setup):
    client, _, scan, _ = setup
    url = f"/api/v1/scans/{scan.id}/annotations"
    payload = {
        "label": "Region",
        "geometry": {"type": "polygon", "points": [[0.1, 0.1], [0.5, 0.2], [0.3, 0.8]]},
    }
    a = client.post(url, payload, format="json")
    assert a.status_code == 201
    payload.update(id=a.data["id"], version=1)
    assert client.post(url, payload, format="json").status_code == 201
    assert client.post(url, payload, format="json").status_code == 409
    assert (
        client.delete(
            "/api/v1/annotations/" + a.data["id"], {"version": 1}, format="json"
        ).status_code
        == 409
    )
    assert (
        client.delete(
            "/api/v1/annotations/" + a.data["id"], {"version": 2}, format="json"
        ).status_code
        == 204
    )
    payload.pop("id")
    payload["geometry"]["points"][0] = [-1, 2]
    assert client.post(url, payload, format="json").status_code == 400


def test_worker_expired_lease_recovers(setup):
    enqueue(setup)
    run = Run.objects.get()
    run.state = "running"
    run.attempt = 1
    run.lease_until = timezone.now() - timedelta(seconds=1)
    run.save()
    assert process_one()
    run.refresh_from_db()
    assert run.state == "ready"
    assert run.attempt == 2


def test_active_lease_not_stolen(setup):
    enqueue(setup)
    Run.objects.update(
        state="running", lease_until=timezone.now() + timedelta(minutes=1)
    )
    assert not process_one()


def test_corrupt_analyzer_retries_bounded(setup, monkeypatch):
    def corrupt(path, manifest):
        path.write_bytes(b"not an hdf5")

    monkeypatch.setattr("core.pipeline.generate", corrupt)
    enqueue(setup)
    for _ in range(3):
        assert process_one()
    run = Run.objects.get()
    assert run.state == "failed"
    assert run.attempt == 3
    assert not run.result_path
    assert not Outbox.objects.filter(kind="run.published").exists()


def test_signed_tiles(setup):
    client, _, scan, _ = setup
    assert client.get(f"/api/v1/scans/{scan.id}/tiles/7/0/0").status_code == 403
    ticket = client.get("/api/v1/cases").data["results"][0]["scans"][0]["ticket"]
    assert (
        client.get(f"/api/v1/scans/{scan.id}/tiles/7/0/0?ticket={ticket}").status_code
        == 200
    )
    assert (
        client.get(f"/api/v1/scans/{scan.id}/tiles/99/0/0?ticket={ticket}").status_code
        == 404
    )


def test_upload_checksum_and_dedup(setup):
    client, *_ = setup
    data = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(data, format="PNG")
    raw = data.getvalue()

    def upload(checksum):
        return client.post(
            "/api/v1/transfers",
            {
                "file": SimpleUploadedFile("slide.png", raw),
                "case_alias": "IMPORTED",
                "sha256": checksum,
            },
            format="multipart",
        )

    assert upload("0" * 64).status_code == 400
    checksum = hashlib.sha256(raw).hexdigest()
    a = upload(checksum)
    b = upload(checksum)
    assert a.status_code == 201
    assert b.status_code == 200
    assert a.data["id"] == b.data["id"]


@pytest.mark.parametrize("corruption", ["missing", "nan", "shape", "link", "manifest"])
def test_hdf_rejects_bad_fixtures(tmp_path, corruption):
    path = tmp_path / "test.h5"
    manifest = {
        "schema_version": 1,
        "run_id": "run",
        "algorithm_id": "demo",
        "source_checksum": "0" * 64,
    }
    generate(path, manifest)
    with h5py.File(path, "a") as f:
        if corruption == "missing":
            del f["mask"]
        elif corruption == "nan":
            f["heatmap"][0, 0] = np.nan
        elif corruption == "shape":
            del f["mask"]
            f["mask"] = np.zeros((1, 1))
        elif corruption == "link":
            del f["mask"]
            f["mask"] = h5py.ExternalLink("bad.h5", "/mask")
        else:
            f.attrs["manifest"] = '{"schema_version":99}'
    with pytest.raises((ValueError, KeyError)):
        validate(path, manifest)


def test_inactive_algorithm_rejected(setup):
    setup[3].active = False
    setup[3].save()
    assert enqueue(setup).status_code == 404


def test_invalid_identifier_returns_400(setup):
    client, *_ = setup
    assert client.get("/api/v1/analysis-runs?scan=not-a-uuid").status_code == 400


def test_changed_source_cannot_publish(setup, settings):
    enqueue(setup)
    (settings.DATA_DIR / "source.png").write_bytes(b"changed")
    for _ in range(3):
        process_one()
    run = Run.objects.get()
    assert run.state == "failed"
    assert "Source checksum changed" in run.error
    assert not Outbox.objects.filter(kind="run.published").exists()
