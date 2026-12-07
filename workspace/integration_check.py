import hashlib, io, json, subprocess, time, uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import requests
from PIL import Image

ROOT = Path(__file__).parent
OUT = ROOT / "evidence"
OUT.mkdir(exist_ok=True)
results = []


def record(name, details):
    results.append({"check": name, "passed": True, "details": details})
    print(name + ": PASS", flush=True)


def session(port):
    s = requests.Session()
    r = s.post(
        f"http://127.0.0.1:{port}/api/v1/login",
        json={"username": "reviewer", "password": "demo-review-2026"},
        timeout=15,
    )
    r.raise_for_status()
    s.headers["Authorization"] = "Token " + r.json()["token"]
    return s, f"http://127.0.0.1:{port}/api/v1"


def call(s, base, method, path, **kwargs):
    r = s.request(method, base + path, timeout=30, **kwargs)
    r.raise_for_status()
    return r.json()


def wait(s, base, id):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        run = call(s, base, "GET", "/analysis-runs/" + id)
        if run["state"] == "failed":
            raise AssertionError(run["error"])
        if run["state"] == "ready":
            return run
        time.sleep(0.5)
    raise AssertionError("Run completion timeout")


def docker(*args):
    return subprocess.run(
        ["docker", "compose", "-f", str(ROOT / "compose.integration.yaml"), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


med, mb = session(8001)
slide, sb = session(8002)
# Interrupted transfer, reconnect, duplicate chunk and checksum finalization.
output = io.BytesIO()
Image.new("RGB", (512, 512), "#aa5599").save(output, format="PNG")
raw = output.getvalue()
sha = hashlib.sha256(raw).hexdigest()
t = call(
    med,
    mb,
    "POST",
    "/resumable-transfers",
    json={
        "case_alias": "INTEGRITY-" + uuid.uuid4().hex[:8],
        "name": "fixture.png",
        "bytes": len(raw),
        "sha256": sha,
    },
    headers={"Idempotency-Key": str(uuid.uuid4())},
)
prefix = raw[: len(raw) // 2]
url = "/resumable-transfers/" + t["id"]
headers = {"Content-Type": "application/octet-stream", "Upload-Offset": "0"}
call(med, mb, "PUT", url + "/chunks", data=prefix, headers=headers)
call(med, mb, "PUT", url + "/chunks", data=prefix, headers=headers)
reconnected, base = session(8001)
status = call(reconnected, base, "GET", url)
assert status["offset"] == len(prefix)
call(
    reconnected,
    base,
    "PUT",
    url + "/chunks",
    data=raw[len(prefix) :],
    headers={
        "Content-Type": "application/octet-stream",
        "Upload-Offset": str(len(prefix)),
    },
)
done = call(reconnected, base, "POST", url)
assert done["state"] == "complete"
record("Resumable transfer and chunk replay", {"transfer_id": t["id"], "sha256": sha})
scan = call(slide, sb, "GET", "/cases")["results"][0]["scans"][0]
alg = call(slide, sb, "GET", "/algorithms")[0]
key = str(uuid.uuid4())
body = {
    "scan_id": scan["id"],
    "algorithm_id": alg["id"],
    "parameters": {"threshold": 0.65},
}


def duplicate(_):
    r = slide.post(
        sb + "/analysis-runs", json=body, headers={"Idempotency-Key": key}, timeout=30
    )
    r.raise_for_status()
    return r.json()["id"]


with ThreadPoolExecutor(max_workers=5) as pool:
    ids = list(pool.map(duplicate, range(10)))
assert len(set(ids)) == 1
record(
    "Concurrent idempotent submission",
    {"requests": 10, "unique_runs": 1, "run_id": ids[0]},
)
run = wait(slide, sb, ids[0])
assert not run["remote_run_id"]
record(
    "Independent SlideFlow pixel analysis to HDF5",
    {
        "local_run": run["id"],
        "independent_analyzer": True,
        "timings": run["timings"],
    },
)
download = slide.get(sb + f"/analysis-runs/{run['id']}/export/h5", timeout=30)
download.raise_for_status()
assert hashlib.sha256(download.content).hexdigest() == run["sha256"]
record("Immutable HDF5 download checksum", run["sha256"])
for fmt in ["pdf", "png", "csv", "json"]:
    response = slide.get(sb + f"/analysis-runs/{run['id']}/export/{fmt}", timeout=30)
    response.raise_for_status()
    (OUT / f"independent-report.{fmt}").write_bytes(response.content)
record("PDF PNG CSV JSON exports", {"formats": ["pdf", "png", "csv", "json"]})


# Simultaneous review CAS must accept exactly one write.
def review(_):
    return slide.post(
        sb + f"/analysis-runs/{run['id']}/review",
        json={"decision": "accepted", "revision": run["revision"]},
        timeout=30,
    ).status_code


with ThreadPoolExecutor(max_workers=5) as pool:
    statuses = list(pool.map(review, range(5)))
assert statuses.count(200) == 1 and statuses.count(409) == 4
record("Concurrent review conflict protection", statuses)
# Only this task's worker containers are interrupted. Accepted database work must survive.
docker("stop", "slideworker")
try:
    pending = call(
        slide,
        sb,
        "POST",
        "/analysis-runs",
        json=body,
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert pending["state"] == "queued"
finally:
    docker("start", "slideworker")
recovered = wait(slide, sb, pending["id"])
record(
    "Queued job survives worker stop/start",
    {"run_id": recovered["id"], "state": recovered["state"]},
)
# Verify actual S3 objects and broker acknowledgements without exposing credentials.
inspect = "from core.models import Run,Outbox,InboxEvent; from core.storage import client; from django.conf import settings; import json; print(json.dumps({'objects':len(client().list_objects_v2(Bucket=settings.S3_BUCKET).get('Contents',[])),'published_events':Outbox.objects.filter(delivered_at__isnull=False).count(),'consumer_receipts':InboxEvent.objects.count()}))"
time.sleep(2)
text = docker("exec", "-T", "medsync", "python", "manage.py", "shell", "-c", inspect)
data = json.loads(text.strip().splitlines()[-1])
assert (
    data["objects"] > 0
    and data["published_events"] > 0
    and data["consumer_receipts"] > 0
)
record("Real MinIO and Kafka delivery", data)
(OUT / "independent-integration-results.json").write_text(json.dumps(results, indent=2))
print("All independent local checks passed.")
