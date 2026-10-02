import json
from django.conf import settings
from django.utils import timezone
from .models import Outbox, InboxEvent, Run


def relay_once(producer=None):
    if producer is None:
        from confluent_kafka import Producer

        producer = Producer(
            {
                "bootstrap.servers": settings.KAFKA_BOOTSTRAP,
                "enable.idempotence": True,
                "message.timeout.ms": 10000,
            }
        )
    events = list(
        Outbox.objects.filter(delivered_at__isnull=True).order_by("created_at")[:500]
    )
    acknowledgements = {}
    for event in events:
        payload = json.dumps(
            {
                "event_id": str(event.id),
                "type": event.kind,
                "run_id": str(event.run_id),
                "payload": event.payload,
            }
        ).encode()

        def delivered(error, message, event_id=event.id):
            acknowledgements[event_id] = str(error) if error else ""

        try:
            producer.produce(
                settings.KAFKA_TOPIC,
                key=str(event.run_id),
                value=payload,
                on_delivery=delivered,
            )
        except Exception as exc:
            acknowledgements[event.id] = str(exc)[:500]
    # One flush for the batch. An absent callback is never treated as delivery.
    try:
        producer.flush(12)
    except Exception:
        pass
    count = 0
    now = timezone.now()
    for event in events:
        event.attempts += 1
        event.error = acknowledgements.get(
            event.id, "Delivery acknowledgement missing"
        )[:500]
        if event.id in acknowledgements and not event.error:
            event.delivered_at = now
            count += 1
    if events:
        Outbox.objects.bulk_update(events, ["delivered_at", "attempts", "error"])
    return count


def consume_event(event):
    if InboxEvent.objects.filter(id=event["event_id"]).exists():
        return False
    if event["type"] == "run.created":
        from .pipeline import process_one

        if Run.objects.filter(id=event["run_id"]).exists():
            process_one(event["run_id"])
    InboxEvent.objects.get_or_create(
        id=event["event_id"], defaults={"kind": event["type"]}
    )
    return True
