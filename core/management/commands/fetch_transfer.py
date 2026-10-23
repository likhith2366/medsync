from django.core.management.base import BaseCommand
from core.transfers import fetch_remote


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("id")

    def handle(self, *args, **options):
        fetch_remote(options["id"])
