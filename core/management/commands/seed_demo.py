import os, random
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.conf import settings
from PIL import Image, ImageDraw
from core.models import Case, Scan, Algorithm
from core.hdf import digest


class Command(BaseCommand):
    help = "Create deterministic synthetic slides and a local demo reviewer"

    def handle(self, *args, **options):
        user, created = get_user_model().objects.get_or_create(username="reviewer")
        if created:
            user.set_password(os.environ.get("DEMO_PASSWORD", "demo-review-2026"))
            user.save()
        for version in ("1.0", "2.0"):
            Algorithm.objects.get_or_create(
                id="tissue-demo-" + version,
                defaults={"name": "Tissue Atlas (synthetic)", "version": version},
            )
        directory = settings.DATA_DIR / "slides"
        directory.mkdir(exist_ok=True)
        for index in range(1, 13):
            case, _ = Case.objects.get_or_create(owner=user, alias=f"SYN-{index:04d}")
            if case.scans.exists():
                continue
            rng = random.Random(index)
            im = Image.new("RGB", (2048, 1536), "#f7e8ef")
            draw = ImageDraw.Draw(im)
            for i in range(5000):
                x = rng.randrange(2048)
                y = rng.randrange(1536)
                r = rng.randrange(4, 35)
                color = rng.choice(
                    ["#c978a9", "#e4a5c3", "#dab0d2", "#8b588b", "#edd0dd"]
                )
                draw.ellipse((x, y, x + r * 2, y + r), fill=color)
            path = directory / f"{index}.jpg"
            im.save(path, quality=88)
            Scan.objects.create(
                case=case,
                name="Slide A · synthetic tissue",
                path=str(path.relative_to(settings.DATA_DIR)),
                sha256=digest(path),
                bytes=path.stat().st_size,
            )
        self.stdout.write(
            "12 synthetic cases ready. Username: reviewer. Password: DEMO_PASSWORD or demo-review-2026"
        )
