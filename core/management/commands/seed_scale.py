from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from core.models import Case, Scan, Run, Algorithm
from django.utils import timezone
from core.hdf import generate, digest, validate
from core.pipeline import expected_manifest
from core import storage


class Command(BaseCommand):
    help = "Seed lightweight cases that reuse immutable synthetic sources."

    def add_arguments(self, parser):
        parser.add_argument("--cases", type=int, default=1000)
        parser.add_argument("--runs", type=int, default=0)

    def handle(self, *args, **options):
        user = get_user_model().objects.get(username="reviewer")
        source = Scan.objects.filter(case__owner=user).first()
        if not source:
            raise ValueError("Run seed_workspace first")
        for i in range(1, options["cases"] + 1):
            case, _ = Case.objects.get_or_create(
                owner=user,
                alias=f"SCALE-{i:05d}",
                defaults={"organization": source.case.organization},
            )
            if not case.scans.exists():
                Scan.objects.bulk_create(
                    [
                        Scan(
                            case=case,
                            name=f"Slide {letter} · scale fixture",
                            path=source.path,
                            sha256=source.sha256,
                            bytes=source.bytes,
                            width=source.width,
                            height=source.height,
                        )
                        for letter in ("A", "B")
                    ]
                )
        self.stdout.write(f"{options['cases']} deduplicated scale cases ready.")
        algorithm = Algorithm.objects.filter(active=True).first()
        scans = list(
            Scan.objects.filter(
                case__owner=user, case__alias__startswith="SCALE-"
            ).select_related("case")
        )
        for number in range(options["runs"]):
            scan = scans[number % len(scans)]
            run, created = Run.objects.get_or_create(
                owner=user,
                idempotency_key=f"scale-history-{number}",
                defaults={
                    "scan": scan,
                    "algorithm": algorithm,
                    "state": "seeding",
                    "algorithm_snapshot": {
                        "version": algorithm.version,
                        "name": algorithm.name,
                    },
                    "parameters": {},
                },
            )
            if run.state == "ready":
                continue
            # Trusted deterministic history fixtures, not live queue-throughput evidence.
            manifest = expected_manifest(run)
            key = f"results/scale-{run.id}.h5"
            path = storage.safe_path(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            generate(path, manifest)
            result = validate(path, manifest)
            checksum = digest(path)
            storage.publish(path, key)
            Run.objects.filter(id=run.id).update(
                state="ready",
                stage="seeded_fixture",
                result_path=key,
                result_sha256=checksum,
                metrics=result["metrics"],
                completed_at=timezone.now(),
            )
            if (number + 1) % 250 == 0:
                self.stdout.write(f"{number + 1} history fixtures ready", ending="\n")
        if options["runs"]:
            self.stdout.write(
                f"{options['runs']} checksum-verified history fixtures ready; canonical small HDF5 outputs."
            )
