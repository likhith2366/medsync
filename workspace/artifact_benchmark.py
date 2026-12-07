"""Actual 2/8/20/50/80 MB source transfers and pixel analysis, five independent repeats."""

import argparse, hashlib, json, time, uuid, statistics, io
import h5py
from pathlib import Path
import requests

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=8002)
parser.add_argument("--repeats", type=int, default=5)
args = parser.parse_args()
root = Path(__file__).parent
out = root / f"evidence/artifacts-{args.port}"
out.mkdir(exist_ok=True)
s = requests.Session()
base = f"http://127.0.0.1:{args.port}/api/v1"
r = s.post(
    base + "/login",
    json={"username": "reviewer", "password": "demo-review-2026"},
    timeout=15,
)
r.raise_for_status()
s.headers["Authorization"] = "Token " + r.json()["token"]
algorithm = s.get(base + "/algorithms", timeout=15).json()[0]
rows = []
for repeat in range(args.repeats):
    for size in (2, 8, 20, 50, 80):
        source = root / f"../data/fixtures/synthetic-{size}MB.tiff"
        with source.open("rb") as file:
            checksum = hashlib.file_digest(file, "sha256").hexdigest()
        key = str(uuid.uuid4())
        started = time.perf_counter()
        r = s.post(
            base + "/resumable-transfers",
            json={
                "case_alias": f"BENCH-{size}-{key[:8]}",
                "name": source.name,
                "bytes": source.stat().st_size,
                "sha256": checksum,
            },
            headers={"Idempotency-Key": key},
            timeout=30,
        )
        r.raise_for_status()
        transfer = r.json()
        offset = 0
        reconnected = False
        with source.open("rb") as file:
            while chunk := file.read(1024**2):
                r = s.put(
                    base + f"/resumable-transfers/{transfer['id']}/chunks",
                    data=chunk,
                    headers={
                        "Content-Type": "application/octet-stream",
                        "Upload-Offset": str(offset),
                    },
                    timeout=30,
                )
                r.raise_for_status()
                offset = r.json()["offset"]
                if not reconnected and offset >= source.stat().st_size * 0.3:
                    # Close/reopen TCP connections, then recover the durable server checkpoint.
                    headers = dict(s.headers)
                    s.close()
                    s = requests.Session()
                    s.headers.update(headers)
                    checkpoint = s.get(
                        base + f"/resumable-transfers/{transfer['id']}", timeout=30
                    ).json()
                    assert checkpoint["offset"] == offset
                    reconnected = True
        r = s.post(base + f"/resumable-transfers/{transfer['id']}", timeout=60)
        r.raise_for_status()
        completed = r.json()
        transfer_seconds = time.perf_counter() - started
        assert completed["state"] == "complete" and completed["sha256"] == checksum
        started = time.perf_counter()
        r = s.post(
            base + "/analysis-runs",
            json={"scan_id": completed["scan_id"], "algorithm_id": algorithm["id"]},
            headers={"Idempotency-Key": key},
            timeout=30,
        )
        r.raise_for_status()
        run = r.json()
        while time.perf_counter() - started < 120:
            run = s.get(base + "/analysis-runs/" + run["id"], timeout=15).json()
            if run["state"] in ("ready", "failed"):
                break
            time.sleep(0.1)
        assert run["state"] == "ready", run
        assert not run["remote_run_id"], "Projects must be independent"
        ready_seconds = time.perf_counter() - started
        artifact = s.get(base + f"/analysis-runs/{run['id']}/export/h5", timeout=30)
        artifact.raise_for_status()
        assert hashlib.sha256(artifact.content).hexdigest() == run["sha256"]
        with h5py.File(io.BytesIO(artifact.content)) as h5:
            manifest = json.loads(h5.attrs["manifest"])
            assert manifest["analysis_kind"] == "pixel_features"
            assert manifest["source_checksum"] == checksum
        row = {
            "repeat": repeat + 1,
            "nominal_source_mb": size,
            "source_bytes": source.stat().st_size,
            "transfer_seconds": round(transfer_seconds, 4),
            "transfer_mb_per_second": round(
                source.stat().st_size / 1e6 / transfer_seconds, 3
            ),
            "analysis_to_ready_seconds": round(ready_seconds, 4),
            "source_sha256": checksum,
            "result_sha256": run["sha256"],
            "run_id": run["id"],
            "checkpoint_resume": reconnected,
            "timings": run["timings"],
        }
        rows.append(row)
        (out / "raw.json").write_text(json.dumps(rows, indent=2))
        print(json.dumps(row), flush=True)
report = {
    "project_port": args.port,
    "repeats": args.repeats,
    "method": "Real pixel processing; source bytes streamed through independent analyzer; API upload includes durable chunks, S3 publication and checksum",
    "sizes": {
        str(size): {
            "median_mb_per_second": statistics.median(
                r["transfer_mb_per_second"]
                for r in rows
                if r["nominal_source_mb"] == size
            ),
            "median_ready_seconds": statistics.median(
                r["analysis_to_ready_seconds"]
                for r in rows
                if r["nominal_source_mb"] == size
            ),
        }
        for size in (2, 8, 20, 50, 80)
    },
}
(out / "benchmark-results.json").write_text(json.dumps(report, indent=2))
