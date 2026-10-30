import time
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from core.events import relay_once


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        if not settings.KAFKA_BOOTSTRAP:
            raise CommandError("KAFKA_BOOTSTRAP required")
        while True:
            relay_once()
            if options["once"]:
                break
            time.sleep(1)
