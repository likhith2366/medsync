import json
from django.conf import settings
from django.core.management.base import BaseCommand
from confluent_kafka import Consumer, KafkaError
from core.events import consume_event


class Command(BaseCommand):
    def handle(self, *args, **options):
        consumer = Consumer(
            {
                "bootstrap.servers": settings.KAFKA_BOOTSTRAP,
                "group.id": settings.PROJECT_NAME + "-workers",
                "enable.auto.commit": False,
                "auto.offset.reset": "earliest",
            }
        )
        consumer.subscribe([settings.KAFKA_TOPIC])
        try:
            while True:
                message = consumer.poll(1)
                if message is None:
                    continue
                if message.error():
                    if message.error().code() in (
                        KafkaError.UNKNOWN_TOPIC_OR_PART,
                        KafkaError._PARTITION_EOF,
                    ):
                        continue
                    raise RuntimeError(str(message.error()))
                consume_event(json.loads(message.value()))
                consumer.commit(message=message, asynchronous=False)
        finally:
            consumer.close()
