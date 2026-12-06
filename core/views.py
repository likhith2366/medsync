import csv
import json
import re
import jsonschema
import hashlib
import io
import math
import uuid
from pathlib import Path
from PIL import Image
import h5py
import numpy as np
from django.conf import settings
from django.contrib.auth import authenticate
from django.core import signing
from django.db import transaction
from django.db.models import Count
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import (
    api_view,
    permission_classes,
    authentication_classes,
    throttle_classes,
)
from rest_framework.throttling import AnonRateThrottle
from rest_framework.exceptions import ValidationError
from .access import case_scope, require_write, organizations
from . import storage
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.authtoken.models import Token
from .models import (
    Case,
    Scan,
    Algorithm,
    Run,
    Outbox,
    Annotation,
    Decision,
    Audit,
    Membership,
    WorkerHeartbeat,
)
from django.db.models import Q
from datetime import timedelta


def audit(user, action, target, details=None):
    org = None
    try:
        run = Run.objects.filter(id=target).first()
        scan = Scan.objects.filter(id=target).first() if not run else None
        org = (
            run.scan.case.organization
            if run
            else scan.case.organization
            if scan
            else None
        )
    except Exception:
        pass
    Audit.objects.create(
        owner=user,
        organization=org,
        action=action,
        target=str(target),
        details=details or {},
    )


def ticket(scan):
    return signing.dumps(
        {"scan": str(scan.id), "owner": scan.case.owner_id}, salt="image"
    )


def scan_json(scan):
    return {
        "id": str(scan.id),
        "name": scan.name,
        "width": scan.width,
        "height": scan.height,
        "bytes": scan.bytes,
        "sha256": scan.sha256,
        "ticket": ticket(scan),
    }


def run_json(run):
    return {
        "id": str(run.id),
        "scan_id": str(run.scan_id),
        "case": run.scan.case.alias,
        "algorithm_id": run.algorithm_id,
        "algorithm_name": run.algorithm.name,
        "version": run.algorithm_snapshot.get("version", run.algorithm.version),
        "state": run.state,
        "attempt": run.attempt,
        "metrics": run.metrics,
        "error": run.error,
        "created_at": run.created_at,
        "completed_at": run.completed_at,
        "revision": run.revision,
        "parameters": run.parameters,
        "snapshot": run.algorithm_snapshot,
        "stage": run.stage,
        "timings": run.timings,
        "remote_run_id": run.remote_run_id,
        "next_attempt_at": run.next_attempt_at,
        "sha256": run.result_sha256,
        "decisions": [
            {
                "decision": d.decision,
                "reason": d.reason,
                "revision": d.revision,
                "created_at": d.created_at,
            }
            for d in run.decisions.all()
        ],
    }


class LoginThrottle(AnonRateThrottle):
    scope = "login"


@api_view(["POST"])
@throttle_classes([LoginThrottle])
@permission_classes([AllowAny])
@authentication_classes([])
def login(request):
    user = authenticate(
        username=request.data.get("username"), password=request.data.get("password")
    )
    if not user:
        return Response({"detail": "Invalid credentials"}, status=401)
    Token.objects.filter(
        user=user,
        created__lt=timezone.now() - timedelta(seconds=settings.TOKEN_TTL_SECONDS),
    ).delete()
    token, _ = Token.objects.get_or_create(user=user)
    return Response(
        {
            "token": token.key,
            "username": user.username,
            "role": "admin"
            if user.is_staff
            else (
                Membership.objects.filter(user=user)
                .values_list("role", flat=True)
                .first()
                or "reviewer"
            ),
        }
    )


@api_view(["POST"])
def logout(request):
    Token.objects.filter(user=request.user).delete()
    return Response({"ok": True})


@api_view(["GET"])
def cases(request):
    qs = (
        Case.objects.filter(case_scope(request.user))
        .prefetch_related("scans")
        .order_by("alias")
    )
    search = request.query_params.get("search", "")[:120]
    if search:
        qs = qs.filter(alias__icontains=search)
    priority = request.query_params.get("priority", "")
    if priority in ("routine", "urgent", "secondary"):
        qs = qs.filter(priority=priority)
    state = request.query_params.get("state", "")
    if state in ("queued", "running", "ready", "failed"):
        qs = qs.filter(scans__runs__state=state).distinct()
    order = request.query_params.get("order", "alias")
    if order in ("alias", "-alias", "created_at", "-created_at"):
        qs = qs.order_by(order)
    try:
        page = max(1, int(request.query_params.get("page", 1)))
    except ValueError:
        return Response({"detail": "Invalid page"}, status=400)
    return Response(
        {
            "count": qs.count(),
            "results": [
                {
                    "id": str(c.id),
                    "alias": c.alias,
                    "site": c.site,
                    "priority": c.priority,
                    "notes": c.notes,
                    "scans": [scan_json(s) for s in c.scans.all()],
                }
                for c in qs[(page - 1) * 50 : page * 50]
            ],
        }
    )


@api_view(["GET"])
def algorithms(request):
    return Response(list(Algorithm.objects.filter(active=True).values()))


@api_view(["GET", "POST"])
def runs(request):
    if request.method == "GET":
        qs = (
            Run.objects.filter(case_scope(request.user, "scan__case__"))
            .select_related("scan__case", "algorithm")
            .prefetch_related("decisions")
            .order_by("-created_at")
        )
        if request.query_params.get("scan"):
            qs = qs.filter(scan_id=request.query_params["scan"])
        return Response([run_json(r) for r in qs[:100]])
    key = request.headers.get("Idempotency-Key", "")
    if not key or len(key) > 120:
        return Response(
            {"detail": "Idempotency-Key header required (max 120 characters)"},
            status=400,
        )
    scan = get_object_or_404(
        Scan.objects.filter(case_scope(request.user, "case__")),
        id=request.data.get("scan_id"),
    )
    require_write(request.user, scan.case)
    algorithm = get_object_or_404(
        Algorithm, id=request.data.get("algorithm_id"), active=True
    )
    parameters = request.data.get("parameters", {})
    if not isinstance(parameters, dict) or len(json.dumps(parameters)) > 8192:
        raise ValidationError("Invalid parameter object")
    try:
        jsonschema.validate(
            parameters,
            algorithm.parameter_schema
            or {"type": "object", "additionalProperties": False},
        )
    except jsonschema.ValidationError as exc:
        raise ValidationError(exc.message)
    snapshot = {
        "id": algorithm.id,
        "name": algorithm.name,
        "version": algorithm.version,
        "parameter_schema": algorithm.parameter_schema,
    }
    with transaction.atomic():
        run, created = Run.objects.get_or_create(
            owner=request.user,
            idempotency_key=key,
            defaults={
                "scan": scan,
                "algorithm": algorithm,
                "parameters": parameters,
                "algorithm_snapshot": snapshot,
            },
        )
        if (
            run.scan_id != scan.id
            or run.algorithm_id != algorithm.id
            or run.parameters != parameters
        ):
            return Response(
                {"detail": "Idempotency key reused with different input"}, status=409
            )
        if created:
            Outbox.objects.create(
                run=run,
                kind="run.created",
                payload={
                    "run_id": str(run.id),
                    "scan_id": str(scan.id),
                    "source_checksum": scan.sha256,
                },
            )
            audit(request.user, "analysis.requested", run.id)
    return Response(run_json(run), status=201 if created else 200)


@api_view(["GET"])
def run_detail(request, id):
    return Response(
        run_json(
            get_object_or_404(
                Run.objects.filter(case_scope(request.user, "scan__case__")), id=id
            )
        )
    )


@api_view(["POST"])
def review(request, id):
    choice = request.data.get("decision")
    reason = request.data.get("reason", "")
    if (
        choice not in ("accepted", "rejected")
        or not isinstance(reason, str)
        or len(reason) > 4000
        or (choice == "rejected" and not reason.strip())
    ):
        return Response(
            {
                "detail": "Choose accepted/rejected; rejection requires a reason (max 4000 characters)"
            },
            status=400,
        )
    if type(request.data.get("revision")) is not int:
        return Response({"detail": "Integer revision required"}, status=400)
    with transaction.atomic():
        run = get_object_or_404(
            Run.objects.select_for_update().filter(
                case_scope(request.user, "scan__case__")
            ),
            id=id,
        )
        require_write(request.user, run.scan.case)
        if run.state != "ready":
            return Response({"detail": "Run is not ready"}, status=409)
        if request.data["revision"] != run.revision:
            return Response(
                {
                    "detail": "Review changed; reload before saving",
                    "current_revision": run.revision,
                },
                status=409,
            )
        run.revision += 1
        run.save(update_fields=["revision"])
        Decision.objects.create(
            run=run,
            actor=request.user,
            decision=choice,
            reason=reason,
            revision=run.revision,
        )
        audit(
            request.user,
            "review." + choice,
            run.id,
            {"revision": run.revision, "reason": reason},
        )
    return Response(run_json(run))


def valid_geometry(value):
    if not isinstance(value, dict) or value.get("type") not in (
        "point",
        "polygon",
        "freehand",
        "rectangle",
    ):
        return False
    width = value.get("stroke_width", 3)
    if type(width) not in (int, float) or not 1 <= width <= 20:
        return False
    points = value.get("points")
    if not isinstance(points, list) or not 1 <= len(points) <= 2000:
        return False
    if value["type"] in ("polygon", "rectangle") and len(points) < 3:
        return False
    if value["type"] == "point" and len(points) != 1:
        return False
    if value["type"] == "freehand" and len(points) < 2:
        return False
    return all(
        isinstance(p, list)
        and len(p) == 2
        and all(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1 for v in p)
        for p in points
    )


@api_view(["GET", "POST"])
def annotations(request, id):
    scan = get_object_or_404(
        Scan.objects.filter(case_scope(request.user, "case__")), id=id
    )
    if request.method == "GET":
        return Response(
            list(
                scan.annotations.values(
                    "id", "geometry", "label", "version", "color", "notes", "author_id"
                )
            )
        )
    require_write(request.user, scan.case)
    geometry = request.data.get("geometry")
    label = request.data.get("label", "Region")
    color = request.data.get("color", "#008d79")
    notes = request.data.get("notes", "")
    if (
        not isinstance(color, str)
        or not re.fullmatch("#[0-9a-fA-F]{6}", color)
        or not isinstance(notes, str)
        or len(notes) > 4000
    ):
        raise ValidationError("Invalid color or note")
    if (
        not valid_geometry(geometry)
        or not isinstance(label, str)
        or not 1 <= len(label) <= 120
    ):
        return Response(
            {"detail": "Valid normalized geometry and label required"}, status=400
        )
    with transaction.atomic():
        annotation_id = request.data.get("id")
        if annotation_id:
            obj = get_object_or_404(
                Annotation.objects.select_for_update(), id=annotation_id, scan=scan
            )
            if request.data.get("version") != obj.version:
                return Response(
                    {
                        "detail": "Annotation changed; reload",
                        "current": {"geometry": obj.geometry, "version": obj.version},
                    },
                    status=409,
                )
            obj.geometry = geometry
            obj.label = label
            obj.color = color
            obj.notes = notes
            obj.version += 1
            obj.save()
        else:
            obj = Annotation.objects.create(
                scan=scan,
                geometry=geometry,
                label=label,
                color=color,
                notes=notes,
                author=request.user,
            )
        audit(request.user, "annotation.saved", obj.id, {"version": obj.version})
    return Response(
        {
            "id": str(obj.id),
            "geometry": obj.geometry,
            "label": obj.label,
            "version": obj.version,
            "color": obj.color,
            "notes": obj.notes,
        },
        status=201,
    )


@api_view(["DELETE"])
def annotation_delete(request, id):
    with transaction.atomic():
        obj = get_object_or_404(
            Annotation.objects.select_for_update().filter(
                case_scope(request.user, "scan__case__")
            ),
            id=id,
        )
        require_write(request.user, obj.scan.case)
        if request.data.get("version") != obj.version:
            return Response({"detail": "Version conflict"}, status=409)
        audit(request.user, "annotation.deleted", obj.id)
        obj.delete()
    return Response(status=204)


def image_authorized(request, id):
    try:
        data = signing.loads(request.GET.get("ticket", ""), salt="image", max_age=3600)
        return (
            data["scan"] == str(id)
            and Scan.objects.filter(id=id, case__owner_id=data["owner"]).exists()
        )
    except (signing.BadSignature, KeyError):
        return False


def tile(request, id, z, x, y):
    if not image_authorized(request, id):
        return HttpResponse(status=403)
    scan = get_object_or_404(Scan, id=id)
    from .tiles import tile_bytes

    try:
        data = tile_bytes(scan, z, x, y)
    except ValueError:
        return HttpResponse(status=404)
    response = HttpResponse(data, content_type="image/jpeg")
    response["Cache-Control"] = "private, max-age=300"
    return response


def layer(request, id, kind):
    run = get_object_or_404(Run, id=id, state="ready")
    if not image_authorized(request, run.scan_id):
        return HttpResponse(status=403)
    if kind not in ("heatmap", "mask"):
        return HttpResponse(status=404)
    with h5py.File(storage.materialize(run.result_path), "r") as f:
        values = f[kind][()]
    rgba = np.zeros((*values.shape, 4), dtype="uint8")
    rgba[:, :, 0] = 255 if kind == "heatmap" else 60
    rgba[:, :, 1] = (values * 180).astype("uint8") if kind == "heatmap" else 220
    rgba[:, :, 2] = 80
    rgba[:, :, 3] = (
        (values * 180).astype("uint8") if kind == "heatmap" else values * 180
    )
    out = io.BytesIO()
    Image.fromarray(rgba).save(out, format="PNG")
    return HttpResponse(out.getvalue(), content_type="image/png")


@api_view(["GET"])
def export(request, id, export_format):
    run = get_object_or_404(
        Run.objects.filter(case_scope(request.user, "scan__case__")),
        id=id,
        state="ready",
    )
    audit(request.user, "export." + export_format, id)
    if export_format in ("pdf", "png"):
        from .reports import pdf_report, annotated_image

        data = pdf_report(run) if export_format == "pdf" else annotated_image(run)
        response = HttpResponse(
            data,
            content_type="application/pdf" if export_format == "pdf" else "image/png",
        )
        response["Content-Disposition"] = f'attachment; filename="{id}.{export_format}"'
        return response
    if export_format == "h5":
        return FileResponse(
            open(storage.materialize(run.result_path), "rb"),
            as_attachment=True,
            filename=f"{id}.h5",
        )
    if export_format == "json":
        return Response(
            {
                "run": run_json(run),
                "annotations": list(
                    run.scan.annotations.values("geometry", "label", "version")
                ),
            }
        )
    if export_format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "run_id",
                "algorithm",
                "version",
                "metric",
                "value",
                "source_sha256",
                "result_sha256",
            ]
        )
        for key, value in run.metrics.items():
            writer.writerow(
                [
                    id,
                    run.algorithm_id,
                    run.algorithm.version,
                    key,
                    value,
                    run.scan.sha256,
                    run.result_sha256,
                ]
            )
        response = HttpResponse(output.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="{id}.csv"'
        return response
    return Response({"detail": "Supported exports: csv, json, h5"}, status=400)


@api_view(["GET"])
def activity(request):
    return Response(
        list(
            Audit.objects.filter(
                Q(owner=request.user)
                | Q(organization_id__in=organizations(request.user))
            )
            .order_by("-created_at")
            .values("action", "target", "details", "created_at")[:100]
        )
    )


@api_view(["GET"])
def operations(request):
    runs = Run.objects.filter(case_scope(request.user, "scan__case__"))
    return Response(
        {
            "project": settings.PROJECT_NAME,
            "states": dict(
                runs.values("state").annotate(n=Count("id")).values_list("state", "n")
            ),
            "cases": Case.objects.filter(case_scope(request.user)).count(),
            "outbox_events": Outbox.objects.filter(run__owner=request.user).count(),
            "storage_bytes": storage.reported_usage(),
            "quota_bytes": settings.STORAGE_QUOTA_BYTES,
            "workers": list(WorkerHeartbeat.objects.values("name", "seen_at", "role")),
            "dead_letters": list(runs.filter(state="failed").values("id", "error")),
            "outbox_pending": Outbox.objects.filter(
                run__in=runs, delivered_at__isnull=True
            ).count(),
            "mode": "Kafka + durable queue"
            if settings.KAFKA_BOOTSTRAP
            else "durable database queue",
            "time": timezone.now(),
        }
    )


@api_view(["POST"])
def transfers(request):
    upload = request.FILES.get("file")
    alias = request.data.get("case_alias", "")
    expected = request.data.get("sha256", "")
    if not upload or not alias or len(alias) > 80 or len(expected) != 64:
        return Response({"detail": "file, case_alias and sha256 required"}, status=400)
    if upload.size > settings.MAX_UPLOAD_BYTES:
        return Response({"detail": "80 MB upload limit"}, status=413)
    with transaction.atomic():
        storage.admit(upload.size)
    directory = settings.DATA_DIR / "uploads"
    directory.mkdir(exist_ok=True)
    name = uuid.uuid4().hex
    temp = directory / (name + ".tmp")
    final = directory / (name + ".img")
    try:
        h = hashlib.sha256()
        size = 0
        with temp.open("wb") as output:
            for chunk in upload.chunks():
                size += len(chunk)
                if size > settings.MAX_UPLOAD_BYTES:
                    return Response({"detail": "Upload too large"}, status=413)
                output.write(chunk)
                h.update(chunk)
        if h.hexdigest() != expected:
            return Response({"detail": "Checksum mismatch"}, status=400)
        try:
            with Image.open(temp) as im:
                width, height = im.size
                if width * height > 20_000_000:
                    raise ValueError("Image dimensions too large")
                im.verify()
        except Exception:
            return Response(
                {"detail": "Use a valid PNG/JPEG/TIFF image up to 20 megapixels"},
                status=400,
            )
        with transaction.atomic():
            case, _ = Case.objects.get_or_create(owner=request.user, alias=alias)
            require_write(request.user, case)
            existing = Scan.objects.filter(case=case, sha256=expected).first()
            if existing:
                return Response(scan_json(existing))
            storage.publish(temp, str(final.relative_to(settings.DATA_DIR)))
            scan = Scan.objects.create(
                case=case,
                name=Path(upload.name).name[:120],
                path=str(final.relative_to(settings.DATA_DIR)),
                sha256=expected,
                bytes=size,
                width=width,
                height=height,
            )
            audit(
                request.user,
                "transfer.verified",
                scan.id,
                {"bytes": size, "sha256": expected},
            )
        return Response(scan_json(scan), status=201)
    finally:
        temp.unlink(missing_ok=True)


def index(request):
    path = settings.BASE_DIR / "frontend" / "dist" / "index.html"
    if not path.exists():
        path = settings.BASE_DIR / "dashboard.html"
    if path.exists():
        return HttpResponse(path.read_text(encoding="utf-8"))
    return HttpResponse(
        "SlideFlow API is ready. Start the frontend with npm run dev in frontend/."
    )


def asset(request, name):
    directory = (settings.BASE_DIR / "frontend" / "dist" / "assets").resolve()
    path = (directory / name).resolve()
    if directory not in path.parents or not path.is_file():
        return HttpResponse(status=404)
    return FileResponse(path.open("rb"))

