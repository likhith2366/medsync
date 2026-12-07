"""Rebuild and verify the local delivery after the measured campaign finishes."""
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "evidence/final-acceptance"
OUT.mkdir(exist_ok=True)
COMPOSE = ["docker", "compose", "-f", "compose.integration.yaml", "-f",
           "compose.observability.yaml", "-f", "compose.scale.yaml"]
results = []


def run(name, command, cwd=ROOT):
    started = time.perf_counter()
    with (OUT / f"{name}.log").open("w", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
    results.append({"check": name, "exit_code": result.returncode,
                    "seconds": round(time.perf_counter() - started, 2)})
    (OUT / "results.json").write_text(json.dumps({
        "updated_utc": datetime.now(timezone.utc).isoformat(), "checks": results
    }, indent=2), encoding="utf-8")
    print(f"{name}: {'passed' if result.returncode == 0 else 'FAILED'}", flush=True)
    if result.returncode:
        raise RuntimeError(f"{name} failed; inspect {OUT / (name + '.log')}")


if __name__ == "__main__":
    if sys.platform == "win32":
        import atexit
        import ctypes
        if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000003):
            raise RuntimeError("Could not inhibit idle sleep during final validation")
        atexit.register(lambda: ctypes.windll.kernel32.SetThreadExecutionState(0x80000000))
    for project in ("medsync", "slideflow"):
        for phase in ("steady", "soak", "burst", "stress"):
            path = ROOT / f"evidence/scale-campaign/{project}-{phase}/benchmark-results.json"
            data = json.loads(path.read_text())
            if not data["runs"] or not all(r.get("continuous_run_valid", True) for r in data["runs"]):
                raise RuntimeError(f"Incomplete or interrupted campaign: {path}")
    run("images", COMPOSE + ["build", "medsync", "slideflow"])
    run("services", COMPOSE + ["up", "-d", "--wait", "--wait-timeout", "180"])
    for project in ("medsync", "slideflow"):
        run(project + "-tests", COMPOSE + ["exec", "-T", project, "python", "-m", "pytest", "-q"])
        run(project + "-migrations", COMPOSE + ["exec", "-T", project, "python", "manage.py",
                                              "makemigrations", "--check", "--dry-run"])
    run("browser", ["npm.cmd", "run", "test:e2e"], (ROOT.parent.parent / ("digital-pathology-viewer" if (ROOT.parent.parent / "digital-pathology-viewer").is_dir() else "SlideFlow") / "frontend"))
    for name, script in (("integration", "integration_check.py"), ("smoke", "final_smoke.py"),
                         ("integrity", "integrity_audit.py"), ("scale-report", "report_scale.py"),
                         ("charts", "plot_scale.py")):
        run(name, [sys.executable, str(ROOT / script)])
    print("Final local acceptance checks completed.", flush=True)
