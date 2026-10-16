import math
from django.core.management.base import BaseCommand
from core.models import Scan
from core.tiles import tile_bytes, trim_cache


class Command(BaseCommand):
    def handle(self, *args, **options):
        seen = set()
        count = 0
        for scan in Scan.objects.all():
            if scan.sha256 in seen:
                continue
            seen.add(scan.sha256)
            maximum = math.ceil(math.log2(max(scan.width, scan.height)))
            for z in range(maximum + 1):
                scale = 2 ** (maximum - z)
                for x in range(math.ceil(scan.width / scale / 256)):
                    for y in range(math.ceil(scan.height / scale / 256)):
                        tile_bytes(scan, z, x, y)
                        count += 1
        trim_cache()
        self.stdout.write(f"{count} tiles precomputed; cache capped at 200 MB.")
