"""Validate HDF5 outside API/worker memory; enforce time and resident-memory limits."""

import json, subprocess, sys, time
from pathlib import Path
import psutil
from django.conf import settings


def validate_isolated(path, manifest):
    process = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).with_name("validate_hdf.py")),
            str(path),
            json.dumps(manifest),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    started = time.monotonic()
    try:
        while process.poll() is None:
            if time.monotonic() - started > settings.HDF_TIMEOUT_SECONDS:
                raise ValueError("HDF5 validation timeout")
            try:
                if (
                    psutil.Process(process.pid).memory_info().rss
                    > settings.HDF_MEMORY_BYTES
                ):
                    raise ValueError("HDF5 validation memory limit")
            except psutil.NoSuchProcess:
                pass
            time.sleep(0.02)
        stdout, stderr = process.communicate()
        if process.returncode:
            raise ValueError(
                "HDF5 validation rejected: " + stderr.decode(errors="replace")[-500:]
            )
        return json.loads(stdout)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
