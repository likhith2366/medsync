import hashlib, json, os, struct, tempfile, zipfile
from pathlib import Path
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.conf import settings
from django.contrib.auth import get_user_model
from core.models import Case


class Command(BaseCommand):
    help = "Verify by default; --apply restores only into an empty migrated database and empty DATA_DIR."

    def add_arguments(self, parser):
        parser.add_argument("archive")
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        if not os.environ.get("BACKUP_KEY"):
            raise CommandError("BACKUP_KEY required")
        cipher = Fernet(os.environ["BACKUP_KEY"].encode())
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "backup.zip"
            with open(options["archive"], "rb") as source, archive.open("wb") as target:
                if source.read(7) != b"MSYNC1\n":
                    raise CommandError("Invalid backup header")
                while True:
                    header = source.read(4)
                    if len(header) != 4:
                        raise CommandError("Truncated archive")
                    length = struct.unpack(">I", header)[0]
                    if length == 0:
                        break
                    if length > 2 * 1024 * 1024:
                        raise CommandError("Invalid chunk length")
                    target.write(cipher.decrypt(source.read(length)))
                if source.read(1):
                    raise CommandError("Unexpected trailing data")
            with zipfile.ZipFile(archive) as bundle:
                checksums = json.loads(bundle.read("checksums.json"))
                if (
                    sum(info.file_size for info in bundle.infolist())
                    > settings.STORAGE_QUOTA_BYTES
                ):
                    raise CommandError("Backup exceeds storage quota")
                for name, checksum in checksums.items():
                    if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
                        raise CommandError("Unsafe archive member")
                    with bundle.open(name) as f:
                        h = hashlib.sha256()
                        for chunk in iter(lambda: f.read(1024 * 1024), b""):
                            h.update(chunk)
                    if h.hexdigest() != checksum:
                        raise CommandError("Backup checksum mismatch")
                if options["apply"]:
                    if (
                        Case.objects.exists()
                        or get_user_model().objects.exists()
                        or any(settings.DATA_DIR.iterdir())
                    ):
                        raise CommandError(
                            "Restore requires an empty database and DATA_DIR"
                        )
                    metadata = Path(directory) / "metadata.json"
                    metadata.write_bytes(bundle.read("metadata.json"))
                    for name in checksums:
                        if name.startswith("data/"):
                            target = (settings.DATA_DIR / name[5:]).resolve()
                            if settings.DATA_DIR.resolve() not in target.parents:
                                raise CommandError("Unsafe target")
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with (
                                bundle.open(name) as source,
                                target.open("xb") as output,
                            ):
                                for chunk in iter(
                                    lambda: source.read(1024 * 1024), b""
                                ):
                                    output.write(chunk)
                    call_command("loaddata", str(metadata))
        self.stdout.write(
            "Backup checksums verified" + (" and restored" if options["apply"] else "")
        )
