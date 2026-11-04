import os
from django.core.management.base import BaseCommand
from django.core.management import call_command
from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from core.models import Organization, Membership, Case, Scan, Algorithm


class Command(BaseCommand):
    help = "Seed a team, two scans per case, and versioned algorithm schemas."

    def handle(self, *args, **options):
        call_command("seed_demo")
        org, _ = Organization.objects.get_or_create(name="Synthetic Research Lab")
        for username, role in [
            ("reviewer", "reviewer"),
            ("observer", "observer"),
            ("admin", "admin"),
        ]:
            user, created = get_user_model().objects.get_or_create(username=username)
            if created:
                user.set_password(os.environ.get("DEMO_PASSWORD", "demo-review-2026"))
            if username == "admin":
                user.is_staff = True
            user.save()
            Membership.objects.get_or_create(
                user=user, organization=org, defaults={"role": role}
            )
        reviewer = get_user_model().objects.get(username="reviewer")
        Case.objects.filter(owner=reviewer).update(organization=org)
        for case in Case.objects.filter(owner=reviewer):
            first = case.scans.first()
            if first and case.scans.count() == 1:
                Scan.objects.create(
                    case=case,
                    name="Slide B · paired synthetic specimen",
                    path=first.path,
                    sha256=first.sha256,
                    bytes=first.bytes,
                    width=first.width,
                    height=first.height,
                )
        schema = {
            "type": "object",
            "properties": {
                "threshold": {"type": "number", "minimum": 0.1, "maximum": 0.99}
            },
            "additionalProperties": False,
        }
        Algorithm.objects.update(
            parameter_schema=schema,
            accepted_formats=["PNG", "JPEG", "TIFF"],
            description="Deterministic synthetic tissue simulation. No clinical inference.",
        )
        from django.conf import settings

        if settings.ANALYZER_MODE == "image":
            Algorithm.objects.filter(id__startswith="tissue-demo-").update(active=False)
            for version in ("1.0", "2.0"):
                Algorithm.objects.update_or_create(
                    id="image-tissue-" + version,
                    defaults={
                        "name": "Tissue Atlas (image features)",
                        "version": version,
                        "active": True,
                        "parameter_schema": schema,
                        "accepted_formats": ["PNG", "JPEG", "TIFF"],
                        "description": "Pixel-derived saturation/darkness masks and contrast measurements. No diagnostic prediction.",
                    },
                )
        integration = os.environ.get("INTEGRATION_TOKEN", "")
        if integration:
            service, created = get_user_model().objects.get_or_create(
                username="slideflow-service"
            )
            if created:
                service.set_unusable_password()
                service.save()
            Token.objects.filter(user=service).exclude(key=integration).delete()
            Token.objects.get_or_create(user=service, key=integration)
        from django.conf import settings

        if settings.STORAGE_BACKEND == "s3":
            from core.storage import publish

            for key in Scan.objects.values_list("path", flat=True).distinct():
                publish(settings.DATA_DIR / key, key)
        self.stdout.write("Team roles, algorithm schemas and paired slides ready.")
