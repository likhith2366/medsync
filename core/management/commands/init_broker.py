from django.core.management.base import BaseCommand
from django.conf import settings
from confluent_kafka.admin import AdminClient, NewTopic


class Command(BaseCommand):
    def handle(self, *args, **options):
        if not settings.KAFKA_BOOTSTRAP:
            return
        client = AdminClient({"bootstrap.servers": settings.KAFKA_BOOTSTRAP})
        if settings.KAFKA_TOPIC not in client.list_topics(timeout=10).topics:
            futures = client.create_topics(
                [
                    NewTopic(
                        settings.KAFKA_TOPIC,
                        num_partitions=3,
                        replication_factor=1,
                        config={
                            "retention.bytes": "134217728",
                            "retention.ms": "3600000",
                        },
                    )
                ]
            )
            for future in futures.values():
                future.result()
