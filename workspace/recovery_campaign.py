"""Repeated idle-system SIGKILL recovery with per-trial durable evidence."""

import argparse, json, subprocess, time, uuid, statistics
from pathlib import Path
import requests

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("--trials", type=int, default=30)
args = parser.parse_args()
out = root / "evidence/recovery-campaign"
out.mkdir(parents=True, exist_ok=True)


def docker(*args):
    return subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            str(root / "compose.integration.yaml"),
            "-f",
            str(root / "compose.scale.yaml"),
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


s = requests.Session()
base = "http://127.0.0.1:8001/api/v1"
r = s.post(
    base + "/login",
    json={"username": "reviewer", "password": "demo-review-2026"},
    timeout=15,
)
r.raise_for_status()
s.headers["Authorization"] = "Token " + r.json()["token"]
scan = s.get(base + "/cases?search=SYN-0001", timeout=15).json()["results"][0]["scans"][
    0
]
algorithm = s.get(base + "/algorithms", timeout=15).json()[0]
results = []
docker("stop", "consumer")
try:
    for trial in range(args.trials):
        paused = False
        try:
            docker("pause", "analyzer")
            paused = True
            response = s.post(
                base + "/analysis-runs",
                json={"scan_id": scan["id"], "algorithm_id": algorithm["id"]},
                headers={"Idempotency-Key": str(uuid.uuid4())},
                timeout=15,
            )
            response.raise_for_status()
            run = response.json()
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                state = s.get(base + "/analysis-runs/" + run["id"], timeout=15).json()
                if state["state"] == "running":
                    break
                time.sleep(0.1)
            assert state["state"] == "running", state
            docker("kill", "-s", "SIGKILL", "medworker")
            started = time.monotonic()
            docker("unpause", "analyzer")
            paused = False
            docker("start", "medworker")
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                state = s.get(base + "/analysis-runs/" + run["id"], timeout=15).json()
                if state["state"] in ("ready", "failed"):
                    break
                time.sleep(0.2)
            elapsed = time.monotonic() - started
            query = (
                "from core.models import Run,Outbox;import json;r=Run.objects.get(id='"
                + run["id"]
                + "');print(json.dumps({'state':r.state,'attempts':r.attempt,'published':Outbox.objects.filter(run=r,kind='run.published').count()}))"
            )
            record = json.loads(
                docker(
                    "exec", "-T", "medsync", "python", "manage.py", "shell", "-c", query
                )
                .strip()
                .splitlines()[-1]
            )
            record.update(
                trial=trial + 1, run_id=run["id"], recovery_seconds=round(elapsed, 3)
            )
            record["integrity_pass"] = (
                record["state"] == "ready"
                and record["attempts"] >= 2
                and record["published"] == 1
            )
            record["within_30_seconds"] = elapsed <= 30
            results.append(record)
            (out / "trials.json").write_text(json.dumps(results, indent=2))
            print(json.dumps(record), flush=True)
            assert record["integrity_pass"], record
        finally:
            if paused:
                docker("unpause", "analyzer")
            docker("start", "medworker")
finally:
    docker("start", "consumer")
times = sorted(r["recovery_seconds"] for r in results)
report = {
    "trials": len(results),
    "integrity_pass": all(r["integrity_pass"] for r in results),
    "median_seconds": statistics.median(times),
    "p95_seconds": times[int((len(times) - 1) * 0.95)],
    "min_seconds": min(times),
    "max_seconds": max(times),
    "all_within_30_seconds": all(r["within_30_seconds"] for r in results),
}
(out / "benchmark-results.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report), flush=True)
