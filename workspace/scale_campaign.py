"""Measured local scale campaign; checkpoints and raw data survive interruption."""

import json, subprocess, sys
from pathlib import Path
from datetime import datetime, timezone

root = Path(__file__).resolve().parent
out = root / "evidence/scale-campaign"
out.mkdir(parents=True, exist_ok=True)
phases = [
    ("steady", 900, 180, 3, 25),
    ("soak", 1800, 180, 1, 50),
    ("burst", 300, 60, 3, 100),
    ("stress", 60, 60, 3, 150),
]
status = []
if "--resume" in sys.argv and (out / "status.json").exists():
    status = [
        item
        for item in json.loads((out / "status.json").read_text())
        if item["exit_code"] == 0
    ]
# The recovery campaign runs before this script. Only now roll out the final
# query indexes/report labels; never change services in a measured load phase.
compose = [
    "docker",
    "compose",
    "-f",
    "compose.integration.yaml",
    "-f",
    "compose.observability.yaml",
    "-f",
    "compose.scale.yaml",
]
if "--load-only" not in sys.argv:
    with (out / "deployment.log").open("w") as log:
        subprocess.run(
            compose + ["build", "medsync", "slideflow"],
            cwd=root,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
        subprocess.run(
            compose + ["up", "-d", "--wait"],
            cwd=root,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
        for project in ("medsync", "slideflow"):
            subprocess.run(
                compose + ["exec", "-T", project, "python", "-m", "pytest", "-q"],
                cwd=root,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
    for script in ("artifact_benchmark.py", "replay_benchmark.py"):
        jobs = []
        for port in (8001, 8002):
            log = (out / f"{Path(script).stem}-{port}.log").open("w")
            jobs.append(
                (
                    port,
                    subprocess.Popen(
                        [sys.executable, str(root / script), "--port", str(port)],
                        cwd=root,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    ),
                    log,
                )
            )
        for port, process, log in jobs:
            code = process.wait()
            log.close()
            if code:
                raise RuntimeError(
                    f"{script} port {port} failed; see evidence/scale-campaign logs"
                )
        print(f"{script}: both independent projects passed", flush=True)
    with (out / "tile-warming.log").open("w") as log:
        for project in ("medsync", "slideflow"):
            subprocess.run(
                compose + ["exec", "-T", project, "python", "manage.py", "build_tiles"],
                cwd=root,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
    for browser_script in ("browser-benchmark.mjs", "record-demo.mjs"):
        with (out / f"{browser_script}.log").open("w") as log:
            subprocess.run(
                ["node", browser_script],
                cwd=(root.parent.parent / ("digital-pathology-viewer" if (root.parent.parent / "digital-pathology-viewer").is_dir() else "SlideFlow") / "frontend"),
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
        print(f"{browser_script}: completed", flush=True)
for name, seconds, warmup, repeats, clients in phases:
    jobs = []
    for project, port in [("medsync", 8001), ("slideflow", 8002)]:
        folder = out / f"{project}-{name}"
        if "--resume" in sys.argv and (folder / "benchmark-results.json").exists():
            completed = json.loads((folder / "benchmark-results.json").read_text())
            if all(run.get("continuous_run_valid", True) for run in completed["runs"]):
                print(f"{project} {name}: retaining completed evidence", flush=True)
                continue
        folder.mkdir(exist_ok=True)
        log = (folder / "console.log").open("w")
        command = [
            sys.executable,
            str(root / "load_suite.py"),
            "--url",
            f"http://127.0.0.1:{port}",
            "--seconds",
            str(seconds),
            "--warmup",
            str(warmup),
            "--repeats",
            str(repeats),
            "--clients",
            str(clients),
            "--output",
            str(folder),
        ]
        jobs.append(
            (
                project,
                subprocess.Popen(
                    command, cwd=root, stdout=log, stderr=subprocess.STDOUT
                ),
                log,
            )
        )
    print(f"{name}: started both applications with {clients} clients each", flush=True)
    for project, process, log in jobs:
        code = process.wait()
        log.close()
        status.append(
            {
                "project": project,
                "phase": name,
                "exit_code": code,
                "finished_utc": datetime.now(timezone.utc).isoformat(),
            }
        )
        (out / "status.json").write_text(json.dumps(status, indent=2))
        if code:
            raise RuntimeError(f"{project} {name} failed; inspect console.log")
    print(f"{name}: completed; raw measurements saved", flush=True)
print(
    "Campaign completed. Inspect success rate, latency and resource trends before accepting targets.",
    flush=True,
)
subprocess.run([sys.executable, str(root / "integrity_audit.py")], cwd=root, check=True)
subprocess.run([sys.executable, str(root / "report_scale.py")], cwd=root, check=True)
