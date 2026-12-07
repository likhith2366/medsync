"""Bounded local HTTP image analyzer. Streams source bytes to a temporary file."""

import asyncio, json, os, secrets, tempfile
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from core.image_analysis import analyze_image
from mock_analyzer import Manifest

app = FastAPI(title="Local pixel-based image analyzer")
decode_slots = asyncio.Semaphore(1)


@app.get("/healthz")
def health():
    return {"status": "ok", "method": "pixel_features", "clinical_inference": False}


@app.post("/analyze-image")
async def analyze(request: Request):
    if not secrets.compare_digest(
        request.headers.get("Authorization", ""),
        "Bearer " + os.environ.get("ANALYZER_TOKEN", "local-analyzer-demo"),
    ):
        raise HTTPException(403)
    header = request.headers.get("X-Analysis-Manifest", "")
    if len(header) > 8192:
        raise HTTPException(400, "Manifest too large")
    try:
        manifest = Manifest.model_validate(json.loads(header)).model_dump()
    except Exception:
        raise HTTPException(400, "Invalid manifest")
    directory = tempfile.TemporaryDirectory()
    source = Path(directory.name) / "source"
    result = Path(directory.name) / "result.h5"
    try:
        size = 0
        # A killed uploader can disappear without a promptly delivered TCP FIN
        # across container networking. Bound body receipt as well as image decode.
        async with asyncio.timeout(10):
            with source.open("wb") as output:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > 80 * 1024**2:
                        raise HTTPException(413, "Source exceeds 80 MiB")
                    output.write(chunk)
        async with decode_slots:
            await run_in_threadpool(analyze_image, source, result, manifest)
        return FileResponse(
            result,
            media_type="application/x-hdf5",
            background=BackgroundTask(directory.cleanup),
        )
    except HTTPException:
        directory.cleanup()
        raise
    except TimeoutError:
        directory.cleanup()
        raise HTTPException(408, "Source upload deadline exceeded")
    except Exception as error:
        directory.cleanup()
        raise HTTPException(422, str(error)[:200])
