import io, math, os, uuid
from PIL import Image
from django.conf import settings
from .storage import materialize, safe_path
from .image_budget import bounded_image_decode


@bounded_image_decode
def tile_bytes(scan, z, x, y):
    maximum = math.ceil(math.log2(max(scan.width, scan.height)))
    if not 0 <= z <= maximum:
        raise ValueError("Invalid zoom")
    scale = 2 ** (maximum - z)
    w = math.ceil(scan.width / scale)
    h = math.ceil(scan.height / scale)
    if x < 0 or y < 0 or x * 256 >= w or y * 256 >= h:
        raise ValueError("Invalid tile")
    path = safe_path(f"cache/tiles/{scan.sha256}/{z}/{x}_{y}.jpg")
    if path.exists():
        return path.read_bytes()
    with Image.open(materialize(scan.path)) as image:
        image = image.crop(
            (
                x * 256 * scale,
                y * 256 * scale,
                min((x + 1) * 256 * scale, scan.width),
                min((y + 1) * 256 * scale, scan.height),
            )
        )
        image.thumbnail((256, 256))
        output = io.BytesIO()
        image.convert("RGB").save(output, format="JPEG")
        data = output.getvalue()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
    temp.write_bytes(data)
    os.replace(temp, path)
    return data


def trim_cache(limit=200 * 1024 * 1024):
    folder = settings.DATA_DIR / "cache"
    if not folder.exists():
        return 0
    files = sorted(
        (p for p in folder.rglob("*.jpg") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
    )
    total = sum(p.stat().st_size for p in files)
    removed = 0
    for path in files:
        if total <= limit:
            break
        size = path.stat().st_size
        path.unlink(missing_ok=True)
        total -= size
        removed += 1
    return removed
