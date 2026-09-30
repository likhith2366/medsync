import hashlib, hmac, json, time, uuid
from django.conf import settings
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from .models import Run, CallbackReceipt
from .storage import materialize
from .hdf import digest
from .pipeline import expected_manifest, publish_result


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def callback(request):
    if not settings.CALLBACK_SECRET:
        return Response({"detail": "Callbacks disabled"}, status=503)
    body = request.body
    stamp = request.headers.get("X-Timestamp", "")
    signature = request.headers.get("X-Signature", "")
    try:
        if abs(time.time() - int(stamp)) > 300:
            raise ValueError()
        expected = hmac.new(
            settings.CALLBACK_SECRET.encode(),
            stamp.encode() + b"." + body,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError()
    except ValueError:
        return Response(
            {"detail": "Invalid callback signature or timestamp"}, status=403
        )
    try:
        payload = json.loads(body)
        event_id = uuid.UUID(payload["event_id"])
        run_id = uuid.UUID(payload["run_id"])
        attempt = payload["attempt"]
        checksum = payload["sha256"]
        if type(attempt) is not int or len(checksum) != 64:
            raise ValueError()
        key = payload["object_key"]
        if not key.startswith(f"callbacks/{run_id}/{attempt}/"):
            raise ValueError()
        run = Run.objects.get(id=run_id)
    except (KeyError, ValueError, TypeError, Run.DoesNotExist):
        return Response({"detail": "Invalid callback contract"}, status=400)
    old = CallbackReceipt.objects.filter(id=event_id).first()
    if old:
        return Response(
            {"duplicate": True},
            status=200 if old.run_id == run_id and old.checksum == checksum else 409,
        )
    if run.state != "running" or run.attempt != attempt:
        return Response({"detail": "Stale attempt"}, status=409)
    try:
        path = materialize(key)
        if digest(path) != checksum:
            raise ValueError("Checksum mismatch")
        if not publish_result(run_id, attempt, path, expected_manifest(run)):
            return Response({"detail": "Stale attempt"}, status=409)
    except (ValueError, OSError) as exc:
        return Response({"detail": str(exc)}, status=400)
    CallbackReceipt.objects.get_or_create(
        id=event_id, defaults={"run": run, "checksum": checksum}
    )
    return Response({"published": True})
