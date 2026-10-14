"""Encrypted streaming backup of Django metadata and referenced immutable artifacts."""

import hashlib, io, json, os, struct, tempfile, zipfile
from pathlib import Path
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from core.models import Scan, Run
from core.storage import materialize


class Command(BaseCommand):
    help = "Create an encrypted archive; stop API/workers before taking a backup."

    def add_arguments(self, parser):
        parser.add_argument("output")

    def handle(self, *args, **options):
        key = os.environ.get("BACKUP_KEY")
        if not key:
            raise CommandError(
                "BACKUP_KEY must be a Fernet key; generate with Fernet.generate_key().decode()"
            )
        cipher = Fernet(key.encode())
        target = Path(options["output"])
        if target.exists():
            raise CommandError("Refusing to overwrite an existing backup")
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "backup.zip"
            manifest = {}
            with transaction.atomic():
                metadata = io.StringIO()
                call_command(
                    "dumpdata",
                    exclude=["contenttypes", "auth.permission", "sessions"],
                    stdout=metadata,
                )
                keys = set(Scan.objects.values_list("path", flat=True)) | set(
                    Run.objects.exclude(result_path="").values_list(
                        "result_path", flat=True
                    )
                )
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr("metadata.json", metadata.getvalue())
                for key in sorted(keys):
                    path = materialize(key)
                    name = "data/" + key.replace("\\", "/")
                    bundle.write(path, name)
                    h = hashlib.sha256()
                    with path.open("rb") as f:
                        for chunk in iter(lambda: f.read(1024 * 1024), b""):
                            h.update(chunk)
                    manifest[name] = h.hexdigest()
                manifest["metadata.json"] = hashlib.sha256(
                    metadata.getvalue().encode()
                ).hexdigest()
                bundle.writestr("checksums.json", json.dumps(manifest))
            with archive.open("rb") as source, target.open("xb") as output:
                output.write(b"MSYNC1\n")
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    encrypted = cipher.encrypt(chunk)
                    output.write(struct.pack(">I", len(encrypted)))
                    output.write(encrypted)
                output.write(struct.pack(">I", 0))
        self.stdout.write(f"Encrypted backup written: {target}")
