import time
import logging
from django.db import OperationalError, close_old_connections
from django.core.management.base import BaseCommand
from core.pipeline import process_one


class Command(BaseCommand):
    help = "Durable local queue worker with expiring leases and bounded retries"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            try:
                worked = process_one()
            except OperationalError:
                close_old_connections()
                logging.exception(
                    "Database temporarily unavailable; accepted jobs remain durable"
                )
                if options["once"]:
                    raise
                time.sleep(2)
                continue
            if options["once"]:
                break
            if not worked:
                time.sleep(1)
