import hashlib, json
from pathlib import Path
import numpy as np
from PIL import Image
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Generate bounded deterministic 2/8/20/50/80 MB RGBA TIFF fixtures."

    def add_arguments(self, parser):
        parser.add_argument("--output", default="data/fixtures")
        parser.add_argument("--seed", type=int, default=42)

    def handle(self, *args, **options):
        folder = Path(options["output"])
        folder.mkdir(parents=True, exist_ok=True)
        manifest = []
        for size in (2, 8, 20, 50, 80):
            rng = np.random.default_rng(options["seed"])
            height = size * 1_000_000 // 4000
            data = rng.integers(0, 256, size=(height, 1000, 4), dtype=np.uint8)
            path = folder / f"synthetic-{size}MB.tiff"
            Image.fromarray(data).save(path, compression="raw")
            h = hashlib.sha256()
            with path.open("rb") as file:
                for chunk in iter(lambda: file.read(1024 * 1024), b""):
                    h.update(chunk)
            manifest.append(
                {
                    "path": path.name,
                    "bytes": path.stat().st_size,
                    "sha256": h.hexdigest(),
                    "seed": options["seed"],
                }
            )
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
        self.stdout.write("Deterministic fixture manifest written.")
