import os, re
from urllib.parse import urlparse
import requests
from PIL import Image
from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import BaseParser
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from .models import Transfer, Case, Scan, Audit
from .access import case_scope, require_write
from . import storage
from .hdf import digest


def state(t):
    return {
        "id": str(t.id),
        "state": t.state,
        "offset": t.offset,
        "bytes": t.expected_bytes,
        "sha256": t.expected_sha256,
        "scan_id": str(t.scan_id) if t.scan_id else None,
        "error": t.error,
    }


@api_view(["POST", "GET"])
def transfers(request):
    if request.method == "GET":
        return Response(
            [
                state(t)
                for t in Transfer.objects.filter(owner=request.user).order_by(
                    "-created_at"
                )[:100]
            ]
        )
    data = request.data
    size = data.get("bytes")
    checksum = data.get("sha256", "")
    key = request.headers.get("Idempotency-Key", "")
    if (
        type(size) is not int
        or not 0 < size <= settings.MAX_UPLOAD_BYTES
        or not re.fullmatch("[a-f0-9]{64}", checksum)
        or not 1 <= len(key) <= 120
    ):
        raise ValidationError(
            "bytes (1–80 MB), lowercase sha256 and Idempotency-Key required"
        )
    name = data.get("name", "slide.png")
    alias = data.get("case_alias", "")
    if not isinstance(name, str) or not 1 <= len(name) <= 120:
        raise ValidationError("Invalid name")
    with transaction.atomic():
        if data.get("case_id"):
            case = get_object_or_404(
                Case.objects.filter(case_scope(request.user)), id=data["case_id"]
            )
            require_write(request.user, case)
        else:
            if not isinstance(alias, str) or not 1 <= len(alias) <= 80:
                raise ValidationError("case_alias required")
            case, _ = Case.objects.get_or_create(owner=request.user, alias=alias)
        old = Transfer.objects.filter(owner=request.user, idempotency_key=key).first()
        if old:
            if (
                old.expected_bytes != size
                or old.expected_sha256 != checksum
                or old.case_id != case.id
            ):
                return Response(
                    {"detail": "Idempotency key input mismatch"}, status=409
                )
            return Response(state(old))
        storage.admit(size)
        source = data.get("source_url", "")
        if source:
            validate_source(source)
        obj = Transfer.objects.create(
            owner=request.user,
            case=case,
            name=name,
            expected_bytes=size,
            expected_sha256=checksum,
            idempotency_key=key,
            source_url=source,
        )
    return Response(state(obj), status=201)


class ChunkParser(BaseParser):
    media_type = "application/octet-stream"

    def parse(self, stream, media_type=None, parser_context=None):
        chunk = stream.read(1024 * 1024 + 1)
        if len(chunk) > 1024 * 1024:
            raise ValidationError("Chunks may not exceed 1 MB")
        return chunk


def temp_path(t):
    path = storage.safe_path("transfers/" + str(t.id) + ".part")
    path.parent.mkdir(exist_ok=True)
    return path


def append(t, offset, chunk):
    if t.state != "uploading":
        raise ValidationError("Transfer no longer accepts chunks")
    path = temp_path(t)
    if offset < t.offset and offset + len(chunk) <= t.offset:
        with path.open("rb") as f:
            f.seek(offset)
            existing = f.read(len(chunk))
        if existing == chunk:
            return
    if offset != t.offset:
        raise ValidationError({"detail": "Offset conflict", "offset": t.offset})
    if not chunk or t.offset + len(chunk) > t.expected_bytes:
        raise ValidationError("Invalid chunk length")
    with path.open("r+b" if path.exists() else "wb") as output:
        output.truncate(t.offset)
        output.seek(t.offset)
        output.write(chunk)
        output.flush()
        os.fsync(output.fileno())
    t.offset += len(chunk)
    t.error = ""
    t.save(update_fields=["offset", "error", "updated_at"])


@api_view(["PUT"])
@parser_classes([ChunkParser])
def chunk(request, id):
    try:
        offset = int(request.headers.get("Upload-Offset", "-1"))
    except ValueError:
        raise ValidationError("Integer Upload-Offset required")
    with transaction.atomic():
        t = get_object_or_404(
            Transfer.objects.select_for_update(), id=id, owner=request.user
        )
        require_write(request.user, t.case)
        if offset != t.offset and offset >= t.offset:
            return Response(
                {"detail": "Offset conflict", "offset": t.offset}, status=409
            )
        append(t, offset, request.data)
    return Response(state(t))


def finalize(t):
    if t.state == "complete":
        return t
    if t.state != "uploading" or t.offset != t.expected_bytes:
        raise ValidationError("Incomplete transfer")
    path = temp_path(t)
    final_key = "uploads/" + str(t.id) + ".img"
    if not path.exists() and storage.safe_path(final_key).exists():
        path = storage.safe_path(final_key)
    if digest(path) != t.expected_sha256:
        raise ValidationError("Checksum mismatch")
    try:
        with Image.open(path) as image:
            width, height = image.size
            if width * height > 20_000_000:
                raise ValueError("20 megapixel fixture limit")
            image.verify()
    except Exception as exc:
        raise ValidationError("Invalid image: " + str(exc))
    scan = Scan.objects.filter(case=t.case, sha256=t.expected_sha256).first()
    if not scan:
        storage.publish(path, final_key)
        scan = Scan.objects.create(
            case=t.case,
            name=t.name,
            path=final_key,
            sha256=t.expected_sha256,
            bytes=t.expected_bytes,
            width=width,
            height=height,
        )
    else:
        path.unlink(missing_ok=True)
    t.scan = scan
    t.state = "complete"
    t.save()
    Audit.objects.create(
        owner=t.owner,
        organization=t.case.organization,
        action="transfer.completed",
        target=str(t.id),
        details={"scan_id": str(scan.id), "sha256": scan.sha256},
    )
    return t


@api_view(["GET", "POST", "DELETE"])
def detail(request, id):
    with transaction.atomic():
        t = get_object_or_404(
            Transfer.objects.select_for_update(), id=id, owner=request.user
        )
        if request.method != "GET":
            require_write(request.user, t.case)
        if request.method == "POST":
            finalize(t)
        elif request.method == "DELETE":
            if t.state == "complete":
                raise ValidationError("Completed artifacts cannot be cancelled")
            t.state = "cancelled"
            t.save()
            temp_path(t).unlink(missing_ok=True)
    return Response(state(t))


def validate_source(url):
    parsed = urlparse(url)
    # Exact configured origins only; no redirects, credentials, fragments or arbitrary URL fetches.
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if (
        parsed.username
        or parsed.password
        or parsed.fragment
        or origin not in settings.SOURCE_ORIGINS
        or parsed.scheme not in ("http", "https")
    ):
        raise ValidationError("Remote source origin is not allowlisted")


def fetch_remote(id):
    # Each chunk commits an offset. An interrupted command can resume via HTTP Range + ETag.
    t = Transfer.objects.get(id=id)
    validate_source(t.source_url)
    headers = {"Range": f"bytes={t.offset}-", "Accept-Encoding": "identity"}
    if t.source_etag:
        headers["If-Range"] = t.source_etag
    with requests.get(
        t.source_url,
        headers=headers,
        stream=True,
        timeout=(5, 20),
        allow_redirects=False,
    ) as response:
        if response.status_code not in (200, 206):
            raise ValueError("Remote source refused transfer")
        if t.offset and response.status_code != 206:
            raise ValueError("Remote source does not support safe resume")
        if response.status_code == 206 and not response.headers.get(
            "Content-Range", ""
        ).startswith(f"bytes {t.offset}-"):
            raise ValueError("Wrong range response")
        etag = response.headers.get("ETag", "")
        if t.source_etag and etag != t.source_etag:
            raise ValueError("Remote source changed")
        Transfer.objects.filter(id=id).update(source_etag=etag)
        for part in response.iter_content(1024 * 1024):
            with transaction.atomic():
                t = Transfer.objects.select_for_update().get(id=id)
                append(t, t.offset, part)
    with transaction.atomic():
        finalize(Transfer.objects.select_for_update().get(id=id))
