"""10,000 idempotent submissions and 100 racing review writes on a dedicated run."""

import argparse, json, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=8002)
parser.add_argument("--requests", type=int, default=10000)
args = parser.parse_args()
base = f"http://127.0.0.1:{args.port}/api/v1"
r = requests.post(
    base + "/login",
    json={"username": "reviewer", "password": "demo-review-2026"},
    timeout=15,
)
r.raise_for_status()
headers = {
    "Authorization": "Token " + r.json()["token"],
    "Idempotency-Key": str(uuid.uuid4()),
}
scan = requests.get(
    base + "/cases?search=SYN-0001", headers=headers, timeout=15
).json()["results"][0]["scans"][0]
algorithm = requests.get(base + "/algorithms", headers=headers, timeout=15).json()[0]
payload = {"scan_id": scan["id"], "algorithm_id": algorithm["id"]}
created = requests.post(
    base + "/analysis-runs", headers=headers, json=payload, timeout=15
)
created.raise_for_status()
run = created.json()


def request(index):
    started = time.perf_counter()
    response = requests.post(
        base + "/analysis-runs", headers=headers, json=payload, timeout=30
    )
    return {
        "index": index,
        "status": response.status_code,
        "run_id": response.json().get("id"),
        "ms": round((time.perf_counter() - started) * 1000, 3),
    }


started = time.perf_counter()
with ThreadPoolExecutor(max_workers=25) as pool:
    rows = list(pool.map(request, range(args.requests)))
assert all(r["status"] == 200 and r["run_id"] == run["id"] for r in rows)
replay_seconds = time.perf_counter() - started
deadline = time.monotonic() + 120
while time.monotonic() < deadline:
    run = requests.get(
        base + "/analysis-runs/" + run["id"], headers=headers, timeout=15
    ).json()
    if run["state"] == "ready":
        break
    time.sleep(0.2)
assert run["state"] == "ready"


def review(index):
    return requests.post(
        base + f"/analysis-runs/{run['id']}/review",
        headers=headers,
        json={
            "decision": "accepted",
            "reason": "Concurrent integrity benchmark",
            "revision": run["revision"],
        },
        timeout=30,
    ).status_code


with ThreadPoolExecutor(max_workers=25) as pool:
    statuses = list(pool.map(review, range(100)))
assert statuses.count(200) == 1 and statuses.count(409) == 99, statuses
result = {
    "port": args.port,
    "replayed_requests": len(rows),
    "unique_run_ids": len(set(r["run_id"] for r in rows)),
    "replay_seconds": round(replay_seconds, 3),
    "review_writes": 100,
    "accepted_decisions": statuses.count(200),
    "conflicts": statuses.count(409),
    "run_id": run["id"],
}
out = Path(f"evidence/replay-{args.port}")
out.mkdir(exist_ok=True)
(out / "requests.json").write_text(json.dumps(rows))
(out / "benchmark-results.json").write_text(json.dumps(result, indent=2))
print(json.dumps(result), flush=True)

