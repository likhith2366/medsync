"""Repeatable authenticated mixed-workload load/soak runner. Saves every request."""

import argparse, csv, json, os, platform, random, statistics, threading, time, uuid, subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import requests, psutil, math


def main():
    if os.name == "nt":
        import ctypes, atexit

        # A reversible process-scoped request, not a persistent power-plan change.
        # Keep the display active too: this host enters Modern Standby when
        # its screen idles even with ES_SYSTEM_REQUIRED alone.
        if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000003):
            raise RuntimeError("Could not inhibit idle system sleep during benchmark")
        atexit.register(
            lambda: ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        )
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8002")
    parser.add_argument("--seconds", type=int, default=900)
    parser.add_argument("--warmup", type=int, default=180)
    parser.add_argument("--clients", type=int, default=10)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--think", type=float, default=0.25)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", default="evidence/load")
    args = parser.parse_args()
    started_utc = datetime.now(timezone.utc).isoformat()
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    auth = requests.post(
        args.url + "/api/v1/login",
        json={
            "username": "reviewer",
            "password": os.environ.get("DEMO_PASSWORD", "demo-review-2026"),
        },
        timeout=15,
    )
    auth.raise_for_status()
    token = auth.json()["token"]
    headers = {"Authorization": "Token " + token}
    cases = requests.get(
        args.url + "/api/v1/cases", headers=headers, timeout=15
    ).json()["results"]
    scans = [s for c in cases for s in c["scans"]]
    algorithms = requests.get(
        args.url + "/api/v1/algorithms", headers=headers, timeout=15
    ).json()
    all_reports = []
    for repeat in range(args.repeats):
        deadline = time.perf_counter() + args.warmup + args.seconds
        measure_start = deadline - args.seconds
        rows = []
        accepted_runs = []
        lock = threading.Lock()
        resources = []
        scheduling_gaps = []

        def user(index):
            rng = random.Random(args.seed + index + repeat * 1000)
            session = requests.Session()
            session.headers.update(headers)
            iteration = 0

            def request(method, path, kind, **kwargs):
                start = time.perf_counter()
                try:
                    response = session.request(
                        method, args.url + "/api/v1/" + path, timeout=30, **kwargs
                    )
                    status = response.status_code
                    result = (
                        response.json()
                        if "application/json"
                        in response.headers.get("Content-Type", "")
                        else None
                    )
                except requests.RequestException:
                    status = 0
                    result = None
                if start >= measure_start:
                    with lock:
                        rows.append(
                            {
                                "client": index,
                                "operation": kind,
                                "status": status,
                                "latency_ms": round(
                                    (time.perf_counter() - start) * 1000, 3
                                ),
                                "at_seconds": round(start - measure_start, 3),
                            }
                        )
                return result

            while time.perf_counter() < deadline:
                scan = rng.choice(scans)
                action = rng.randrange(10)
                if action < 4:
                    request("GET", "cases?page=1", "case_list")
                elif action < 6:
                    request("GET", "analysis-runs?scan=" + scan["id"], "run_list")
                elif action < 8:
                    request(
                        "GET",
                        f"scans/{scan['id']}/tiles/{min(10, math.ceil(math.log2(max(scan['width'], scan['height']))))}/0/0?ticket={scan['ticket']}",
                        "tile",
                    )
                elif action == 8:
                    a = request(
                        "POST",
                        f"scans/{scan['id']}/annotations",
                        "annotation_save",
                        json={
                            "label": "Load fixture",
                            "geometry": {
                                "type": "point",
                                "points": [[rng.random(), rng.random()]],
                            },
                        },
                    )
                    if a and a.get("id"):
                        request(
                            "DELETE",
                            "annotations/" + a["id"],
                            "annotation_delete",
                            json={"version": a["version"]},
                        )
                elif iteration % 40 == 0:
                    accepted = request(
                        "POST",
                        "analysis-runs",
                        "analysis_enqueue",
                        json={
                            "scan_id": scan["id"],
                            "algorithm_id": algorithms[0]["id"],
                        },
                        headers={"Idempotency-Key": str(uuid.uuid4())},
                    )
                    if accepted and accepted.get("id"):
                        with lock:
                            accepted_runs.append(accepted["id"])
                else:
                    request("GET", "operations", "operations")
                iteration += 1
                time.sleep(args.think)

        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=args.clients) as pool:
            futures = [pool.submit(user, index) for index in range(args.clients)]
            last_report = 0
            last_sample = time.perf_counter()
            while any(not f.done() for f in futures):
                now = time.perf_counter()
                if now - last_sample > 60:
                    scheduling_gaps.append(round(now - last_sample, 3))
                last_sample = now
                resources.append(
                    {
                        "at_seconds": round(time.perf_counter() - start, 2),
                        "host_cpu_percent": psutil.cpu_percent(),
                        "host_memory_percent": psutil.virtual_memory().percent,
                        "load_generator_rss": psutil.Process().memory_info().rss,
                    }
                )
                if time.perf_counter() - last_report > 30:
                    last_report = time.perf_counter()
                    elapsed = time.perf_counter() - start
                    snapshot = {
                        "repeat": repeat + 1,
                        "elapsed_seconds": round(elapsed),
                        "measured_requests": len(rows),
                        "errors": sum(not 200 <= r["status"] < 300 for r in rows),
                    }
                    try:
                        snapshot["containers"] = subprocess.run(
                            [
                                "docker",
                                "stats",
                                "--no-stream",
                                "--format",
                                "{{json .}}",
                            ],
                            capture_output=True,
                            text=True,
                            timeout=10,
                        ).stdout.splitlines()
                        response = requests.get(
                            args.url + "/api/v1/operations", headers=headers, timeout=10
                        )
                        snapshot["operations"] = response.json()
                    except Exception as exc:
                        snapshot["sampling_error"] = type(exc).__name__
                    with (out / "progress.jsonl").open("a") as progress:
                        progress.write(json.dumps(snapshot) + "\n")
                    print(
                        json.dumps(
                            {
                                k: v
                                for k, v in snapshot.items()
                                if k not in ("containers", "operations")
                            }
                        ),
                        flush=True,
                    )
                time.sleep(1)
            for future in futures:
                future.result()

        def summary(items):
            success = sorted(
                row["latency_ms"] for row in items if 200 <= row["status"] < 300
            )
            p = lambda q: (
                success[min(len(success) - 1, int((len(success) - 1) * q))]
                if success
                else None
            )
            return {
                "requests": len(items),
                "successes": len(success),
                "errors": len(items) - len(success),
                "p50_ms": p(0.5),
                "p95_ms": p(0.95),
                "p99_ms": p(0.99),
                "successful_requests_per_second": len(success) / args.seconds,
            }

        report = summary(rows)
        report["continuous_run_valid"] = not scheduling_gaps
        report["scheduling_gaps_over_60_seconds"] = scheduling_gaps
        # Save raw observations before network-dependent reconciliation so an
        # interrupted host cannot erase the evidence needed to diagnose it.
        with (out / f"requests-{repeat + 1}.csv").open("w", newline="") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=[
                    "client",
                    "operation",
                    "status",
                    "latency_ms",
                    "at_seconds",
                ],
            )
            writer.writeheader()
            writer.writerows(rows)
        (out / f"resources-{repeat + 1}.json").write_text(json.dumps(resources))
        # Reconcile every accepted job after traffic stops. This drain is not
        # included in request throughput or the configured measurement window.
        pending = set(accepted_runs)
        terminal = {}
        drain_started = time.perf_counter()
        while pending and time.perf_counter() - drain_started < 300:
            for run_id in list(pending):
                if time.perf_counter() - drain_started >= 300:
                    break
                try:
                    response = requests.get(
                        args.url + "/api/v1/analysis-runs/" + run_id,
                        headers=headers,
                        timeout=10,
                    )
                except requests.RequestException:
                    continue
                if response.ok and response.json().get("state") in ("ready", "failed"):
                    run = response.json()
                    terminal[run_id] = {
                        "state": run["state"],
                        "sha256": run["sha256"],
                        "attempt": run["attempt"],
                        "timings": run["timings"],
                    }
                    pending.remove(run_id)
            if pending:
                time.sleep(2)
        report["job_integrity"] = {
            "accepted": len(accepted_runs),
            "ready": sum(r["state"] == "ready" for r in terminal.values()),
            "failed": sum(r["state"] == "failed" for r in terminal.values()),
            "unresolved": len(pending),
            "drain_seconds": round(time.perf_counter() - drain_started, 3),
        }
        (out / f"accepted-jobs-{repeat + 1}.json").write_text(
            json.dumps({"terminal": terminal, "unresolved": list(pending)}, indent=2)
        )
        report["operations"] = {
            kind: summary([r for r in rows if r["operation"] == kind])
            for kind in sorted({r["operation"] for r in rows})
        }
        report["repeat"] = repeat + 1
        with (out / f"requests-{repeat + 1}.csv").open("w", newline="") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=[
                    "client",
                    "operation",
                    "status",
                    "latency_ms",
                    "at_seconds",
                ],
            )
            writer.writeheader()
            writer.writerows(rows)
        (out / f"resources-{repeat + 1}.json").write_text(json.dumps(resources))
        all_reports.append(report)
        print(json.dumps(report), flush=True)
    result = {
        "started_utc": started_utc,
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "config": vars(args),
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "cpu": platform.processor(),
            "logical_cpus": os.cpu_count(),
            "ram_bytes": psutil.virtual_memory().total,
            "colocated_load_generator": True,
        },
        "runs": all_reports,
        "median_p95_ms": statistics.median(
            r["p95_ms"] for r in all_reports if r["p95_ms"] is not None
        ),
        "scope": "Mixed HTTP workload on generated fixtures using the configured analyzer. Not a browser frame-rate or clinical capacity measurement.",
    }
    (out / "benchmark-results.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
