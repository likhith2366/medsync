import time
from django.conf import settings
from django.core.management.base import BaseCommand
from core.models import Scan, Run, Transfer
from core.tiles import trim_cache


class Command(BaseCommand):
    help = "Dry-run by default. Removes only old unreferenced local files; preserves all referenced source/results."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--hours", type=float, default=24)

    def handle(self, *args, **options):
        referenced = {
            str((settings.DATA_DIR / p).resolve())
            for p in list(Scan.objects.values_list("path", flat=True))
            + list(
                Run.objects.exclude(result_path="").values_list(
                    "result_path", flat=True
                )
            )
        }
        referenced.update(
            str((settings.DATA_DIR / f"transfers/{id}.part").resolve())
            for id in Transfer.objects.filter(state="uploading").values_list(
                "id", flat=True
            )
        )
        cutoff = time.time() - options["hours"] * 3600
        count = 0
        for folder in ("results", "uploads", "transfers", "callbacks"):
            for path in (settings.DATA_DIR / folder).rglob("*"):
                if (
                    path.is_file()
                    and str(path.resolve()) not in referenced
                    and path.stat().st_mtime < cutoff
                ):
                    self.stdout.write(str(path.relative_to(settings.DATA_DIR)))
                    count += 1
                    if options["apply"]:
                        path.unlink()
        if options["apply"]:
            trim_cache()
        self.stdout.write(
            f"{count} unreferenced files "
            + ("removed" if options["apply"] else "eligible; use --apply")
        )
