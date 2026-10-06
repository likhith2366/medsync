"""Bounded, versioned synthetic result format. No clinical inference."""

import hashlib, json
from pathlib import Path
import h5py
import numpy as np


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def generate(path, manifest):
    seed = int(
        hashlib.sha256(
            (manifest["source_checksum"] + manifest["algorithm_id"]).encode()
        ).hexdigest()[:8],
        16,
    )
    rng = np.random.default_rng(seed)
    heat = rng.random((48, 64), dtype=np.float32)
    threshold = manifest.get("parameters", {}).get("threshold", 0.72)
    if type(threshold) not in (int, float) or not 0.1 <= threshold <= 0.99:
        raise ValueError("Invalid threshold")
    with h5py.File(path, "w") as f:
        f.attrs["manifest"] = json.dumps(manifest)
        f.create_dataset("heatmap", data=heat, compression="gzip")
        f.create_dataset(
            "mask", data=(heat > threshold).astype("uint8"), compression="gzip"
        )
        metrics = f.create_group("metrics")
        metrics["coverage"] = float((heat > threshold).mean() * 100)
        metrics["quality"] = float(80 + rng.random() * 18)
        metrics["regions"] = int((heat > 0.9).sum())


def validate(path, expected):
    if Path(path).stat().st_size > 25 * 1024 * 1024:
        raise ValueError("HDF5 exceeds 25 MB")
    with h5py.File(path, "r") as f:
        if len(f.attrs.get("manifest", "")) > 8192:
            raise ValueError("Manifest too large")
        manifest = json.loads(f.attrs["manifest"])
        for key, value in expected.items():
            if manifest.get(key) != value:
                raise ValueError("Manifest mismatch: " + key)
        if manifest.get("schema_version") != 1:
            raise ValueError("Unsupported schema")

        def dataset(name, shape=None):
            parts = name.split("/")
            group = f
            for part in parts:
                if not isinstance(group.get(part, getlink=True), h5py.HardLink):
                    raise ValueError("Links are forbidden")
                group = group[part]
            d = group
            if not isinstance(d, h5py.Dataset) or d.is_virtual or d.external:
                raise ValueError("Invalid dataset storage")
            if d.dtype.kind not in "fiu" or d.size > 65536:
                raise ValueError("Invalid dataset type or size")
            if shape is not None and d.shape != shape:
                raise ValueError("Invalid shape")
            values = d[()]
            if not np.isfinite(values).all():
                raise ValueError("Nonfinite values")
            return values

        heat = dataset("heatmap", (48, 64))
        mask = dataset("mask", (48, 64))
        if (heat < 0).any() or (heat > 1).any() or not np.isin(mask, [0, 1]).all():
            raise ValueError("Invalid layer values")
        metrics = {
            k: float(dataset("metrics/" + k, ()))
            for k in ("coverage", "quality", "regions")
        }
        return {"manifest": manifest, "metrics": metrics}
