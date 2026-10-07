"""Deterministic image measurements, not trained inference or diagnostic scoring."""

import json
from pathlib import Path
import h5py
import numpy as np
from PIL import Image
from .hdf import digest


def analyze_image(source, output, manifest):
    if digest(source) != manifest["source_checksum"]:
        raise ValueError("Source checksum mismatch")
    if Path(source).stat().st_size > 80 * 1024**2:
        raise ValueError("Source exceeds 80 MiB")
    with Image.open(source) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("Source exceeds 20 million pixels")
        if image.format not in ("PNG", "JPEG", "TIFF"):
            raise ValueError("Unsupported image format")
        image = image.convert("RGB")
        # Area resampling retains slide coordinates in the fixed viewer grid.
        rgb = (
            np.asarray(image.resize((64, 48), Image.Resampling.BOX), dtype=np.float32)
            / 255
        )
    maximum = rgb.max(axis=2)
    minimum = rgb.min(axis=2)
    saturation = (maximum - minimum) / np.maximum(maximum, 1e-6)
    darkness = 1 - rgb.mean(axis=2)
    heat = np.clip(1.6 * saturation + 1.2 * darkness, 0, 1)
    if manifest["model_version"].startswith("2"):
        heat = np.sqrt(heat)
    threshold = manifest.get("parameters", {}).get("threshold", 0.72)
    if type(threshold) not in (int, float) or not 0.1 <= threshold <= 0.99:
        raise ValueError("Invalid threshold")
    mask = (heat > threshold).astype("uint8")
    # Count 4-connected mask components without an additional native dependency.
    seen = np.zeros_like(mask, dtype=bool)
    regions = 0
    for y, x in zip(*np.nonzero(mask)):
        if seen[y, x]:
            continue
        regions += 1
        pending = [(int(y), int(x))]
        seen[y, x] = True
        while pending:
            row, col = pending.pop()
            for yy, xx in (
                (row - 1, col),
                (row + 1, col),
                (row, col - 1),
                (row, col + 1),
            ):
                if 0 <= yy < 48 and 0 <= xx < 64 and mask[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    pending.append((yy, xx))
    provenance = {
        **manifest,
        "analysis_kind": "pixel_features",
        "method": "saturation-darkness-grid",
        "quality_definition": "RGB luminance standard deviation scaled to percent; not clinical quality",
    }
    with h5py.File(output, "w") as file:
        file.attrs["manifest"] = json.dumps(provenance)
        file.create_dataset("heatmap", data=heat.astype("float32"), compression="gzip")
        file.create_dataset("mask", data=mask, compression="gzip")
        metrics = file.create_group("metrics")
        metrics["coverage"] = float(mask.mean() * 100)
        metrics["quality"] = float(np.clip(rgb.mean(axis=2).std() * 200, 0, 100))
        metrics["regions"] = regions
