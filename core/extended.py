import secrets
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction, connection
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import (
    api_view,
    permission_classes,
    authentication_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from .models import (
    Case,
    Run,
    Algorithm,
    Membership,
    Organization,
    Outbox,
    WorkerHeartbeat,
    Audit,
)
from .access import case_scope, require_write, organizations
from . import storage


@api_view(["GET"])
@permission_classes([AllowAny])
@authentication_classes([])
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return Response({"status": "ok", "service": settings.PROJECT_NAME})
    except Exception:
        return Response({"status": "unavailable"}, status=503)


@api_view(["GET"])
@permission_classes([AllowAny])
@authentication_classes([])
def metrics(request):
    supplied = request.headers.get("Authorization", "")
    if not settings.METRICS_TOKEN or not secrets.compare_digest(
        supplied, "Bearer " + settings.METRICS_TOKEN
    ):
        return Response(status=403)
    lines = []
    for state, count in (
        Run.objects.values("state").annotate(n=Count("id")).values_list("state", "n")
    ):
        lines.append(f'app_runs{{state="{state}"}} {count}')
    lines.extend(
        [
            f"app_outbox_pending {Outbox.objects.filter(delivered_at__isnull=True).count()}",
            f"app_storage_bytes {storage.reported_usage()}",
            f"app_workers_alive {WorkerHeartbeat.objects.filter(seen_at__gt=timezone.now() - timedelta(seconds=30)).count()}",
        ]
    )
    return HttpResponse(
        generate_latest() + ("\n".join(lines) + "\n").encode(),
        content_type=CONTENT_TYPE_LATEST,
    )


@api_view(["GET", "PATCH"])
def case_detail(request, id):
    obj = get_object_or_404(Case.objects.filter(case_scope(request.user)), id=id)
    if request.method == "PATCH":
        require_write(request.user, obj)
        notes = request.data.get("notes", obj.notes)
        priority = request.data.get("priority", obj.priority)
        if (
            not isinstance(notes, str)
            or len(notes) > 10000
            or priority not in ("routine", "urgent", "secondary")
        ):
            raise ValidationError("Invalid notes or priority")
        obj.notes = notes
        obj.priority = priority
        obj.save()
        Audit.objects.create(
            owner=request.user,
            organization=obj.organization,
            action="case.updated",
            target=str(obj.id),
        )
    return Response({"id": str(obj.id), "notes": obj.notes, "priority": obj.priority})


@api_view(["GET", "PATCH"])
def registry(request):
    if not request.user.is_staff:
        raise PermissionDenied("Platform administrator required")
    if request.method == "PATCH":
        obj = get_object_or_404(Algorithm, id=request.data.get("id"))
        active = request.data.get("active")
        if type(active) is not bool:
            raise ValidationError("Boolean active required")
        obj.active = active
        obj.save(update_fields=["active"])
        Audit.objects.create(
            owner=request.user,
            action="algorithm.activation",
            target=obj.id,
            details={"active": active},
        )
    return Response(list(Algorithm.objects.values()))


@api_view(["GET", "POST"])
def team(request):
    memberships = Membership.objects.filter(user=request.user)
    if request.method == "POST":
        org = get_object_or_404(Organization, id=request.data.get("organization_id"))
        if not memberships.filter(organization=org, role="admin").exists():
            raise PermissionDenied("Organization administrator required")
        role = request.data.get("role")
        username = request.data.get("username")
        if role not in ("admin", "reviewer", "observer"):
            raise ValidationError("Invalid role")
        user = get_object_or_404(get_user_model(), username=username)
        with transaction.atomic():
            # Serialize role changes on the organization, preserving at least one administrator.
            Organization.objects.select_for_update().get(id=org.id)
            old = Membership.objects.filter(organization=org, user=user).first()
            if (
                old
                and old.role == "admin"
                and role != "admin"
                and Membership.objects.filter(organization=org, role="admin").count()
                == 1
            ):
                raise ValidationError("Cannot remove the last administrator")
            Membership.objects.update_or_create(
                organization=org, user=user, defaults={"role": role}
            )
    return Response(
        list(
            Membership.objects.filter(
                organization_id__in=organizations(request.user)
            ).values("organization_id", "organization__name", "user__username", "role")
        )
    )


@api_view(["POST"])
def retry(request, id):
    with transaction.atomic():
        run = get_object_or_404(
            Run.objects.select_for_update().filter(
                case_scope(request.user, "scan__case__")
            ),
            id=id,
        )
        require_write(request.user, run.scan.case)
        if run.state != "failed":
            return Response(
                {"detail": "Only dead-letter runs can be requeued"}, status=409
            )
        # A fresh immutable run provides an explicit retry lineage; prior attempt history is retained.
        new = Run.objects.create(
            scan=run.scan,
            owner=request.user,
            algorithm=run.algorithm,
            idempotency_key="retry:" + str(run.id) + ":" + secrets.token_hex(8),
            parameters=run.parameters,
            algorithm_snapshot=run.algorithm_snapshot,
        )
        Outbox.objects.create(
            run=new,
            kind="run.created",
            payload={"run_id": str(new.id), "retry_of": str(run.id)},
        )
        Audit.objects.create(
            owner=request.user,
            organization=run.scan.case.organization,
            action="analysis.requeued",
            target=str(new.id),
            details={"retry_of": str(run.id)},
        )
    return Response({"id": str(new.id)}, status=201)


@api_view(["GET"])
def artifact_url(request, id):
    run = get_object_or_404(
        Run.objects.filter(case_scope(request.user, "scan__case__")),
        id=id,
        state="ready",
    )
    url = storage.signed_url(run.result_path)
    Audit.objects.create(
        owner=request.user,
        organization=run.scan.case.organization,
        action="artifact.url",
        target=str(id),
    )
    return Response(
        {
            "url": url or f"/api/v1/analysis-runs/{id}/export/h5",
            "expires_in": 300 if url else None,
            "requires_token": not bool(url),
        }
    )


@api_view(["GET"])
def tickets(request, id):
    from .models import Scan
    from .views import scan_json

    scan = get_object_or_404(
        Scan.objects.filter(case_scope(request.user, "case__")), id=id
    )
    return Response(scan_json(scan))

