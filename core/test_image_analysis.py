import numpy as np
import h5py
import pytest
from PIL import Image
from core.image_analysis import analyze_image
from core.hdf import digest, validate


def test_pixel_measurements_follow_source_not_random_seed(tmp_path):
    results = []
    for color in ("white", "purple"):
        source = tmp_path / f"{color}.png"
        Image.new("RGB", (100, 100), color).save(source)
        manifest = {
            "schema_version": 1,
            "run_id": "test",
            "image_id": "test",
            "algorithm_id": "image-tissue-1.0",
            "model_version": "1.0",
            "source_checksum": digest(source),
            "parameters": {},
        }
        output = tmp_path / f"{color}.h5"
        analyze_image(source, output, manifest)
        metrics = validate(output, manifest)["metrics"]
        results.append(metrics)
        with h5py.File(output) as f:
            assert np.isfinite(f["heatmap"][()]).all()
            assert f["heatmap"].shape == (48, 64)
        repeated = tmp_path / f"{color}-repeat.h5"
        analyze_image(source, repeated, manifest)
        assert validate(repeated, manifest)["metrics"] == metrics
    assert results[0]["coverage"] == 0
    assert results[1]["coverage"] == 100
    assert results[1]["regions"] == 1


def test_image_analyzer_checks_original_bytes(tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (10, 10), "pink").save(source)
    with pytest.raises(ValueError, match="checksum"):
        analyze_image(source, tmp_path / "out.h5", {"source_checksum": "0" * 64})


def test_incomplete_http_body_has_deadline(monkeypatch):
    import asyncio, json
    import image_analyzer
    from fastapi import HTTPException

    monkeypatch.setenv("ANALYZER_TOKEN", "deadline-test")
    original_timeout = asyncio.timeout
    monkeypatch.setattr(
        image_analyzer.asyncio, "timeout", lambda seconds: original_timeout(0.01)
    )

    class IncompleteRequest:
        headers = {
            "Authorization": "Bearer deadline-test",
            "X-Analysis-Manifest": json.dumps(
                {
                    "schema_version": 1,
                    "run_id": "test",
                    "image_id": "test",
                    "algorithm_id": "image-tissue-1.0",
                    "model_version": "1.0",
                    "source_checksum": "0" * 64,
                }
            ),
        }

        async def stream(self):
            yield b"incomplete"
            await asyncio.Event().wait()

    with pytest.raises(HTTPException) as error:
        asyncio.run(image_analyzer.analyze(IncompleteRequest()))
    assert error.value.status_code == 408
