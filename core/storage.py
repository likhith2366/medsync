"""Private object store with bounded local cache and disk admission control."""

import os, shutil, uuid, threading
from pathlib import Path
from django.conf import settings
from rest_framework.exceptions import APIException
from .models import Transfer, StorageLock
from django.core.cache import cache

_usage_lock = threading.Lock()


def reported_usage():
    """Five-second display cache only; quota admission always calls fresh usage()."""
    key = "storage_usage:" + str(settings.DATA_DIR)
    value = cache.get(key)
    if value is None:
        with _usage_lock:
            value = cache.get(key)
            if value is None:
                value = usage()
                cache.set(key, value, 5)
    return value


class QuotaExceeded(APIException):
    status_code = 507
    default_detail = "Storage quota exceeded; remove unreferenced artifacts or increase STORAGE_QUOTA_BYTES."


def safe_path(key):
    path = (settings.DATA_DIR / key).resolve()
    if settings.DATA_DIR.resolve() not in path.parents:
        raise ValueError("Invalid object key")
    return path


def usage():
    return sum(p.stat().st_size for p in settings.DATA_DIR.rglob("*") if p.is_file())


def admit(size):
    # Called inside the transfer-creation transaction. Singleton row serializes reservations.
    StorageLock.objects.get_or_create(key="global")
    StorageLock.objects.select_for_update().get(key="global")
    reserved = sum(
        t.expected_bytes - t.offset for t in Transfer.objects.filter(state="uploading")
    )
    if (
        usage() + reserved + size > settings.STORAGE_QUOTA_BYTES
        or shutil.disk_usage(settings.DATA_DIR).free < size + settings.MIN_FREE_BYTES
    ):
        raise QuotaExceeded()


def client(public=False):
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=(
            settings.S3_PUBLIC_ENDPOINT
            if public and settings.S3_PUBLIC_ENDPOINT
            else settings.S3_ENDPOINT
        )
        or None,
        region_name=settings.S3_REGION,
        aws_access_key_id=settings.S3_ACCESS_KEY or None,
        aws_secret_access_key=settings.S3_SECRET_KEY or None,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=30,
            retries={"max_attempts": 3},
        ),
    )


def publish(path, key):
    path = Path(path)
    target = safe_path(key)
    target.parent.mkdir(parents=True, exist_ok=True)
    if path.resolve() != target.resolve():
        os.replace(path, target)
    if settings.STORAGE_BACKEND == "s3":
        from boto3.s3.transfer import TransferConfig

        client().upload_file(
            str(target),
            settings.S3_BUCKET,
            key.replace("\\", "/"),
            Config=TransferConfig(
                multipart_threshold=8 * 1024 * 1024,
                multipart_chunksize=8 * 1024 * 1024,
                max_concurrency=2,
            ),
        )
    return target


def materialize(key):
    path = safe_path(key)
    if not path.exists() and settings.STORAGE_BACKEND == "s3":
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
        try:
            client().download_file(
                settings.S3_BUCKET, key.replace("\\", "/"), str(temp)
            )
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    return path


def signed_url(key, expires=300):
    if settings.STORAGE_BACKEND != "s3":
        return None
    return client(public=True).generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.S3_BUCKET, "Key": key.replace("\\", "/")},
        ExpiresIn=expires,
    )
