import time
from django.conf import settings
from django.core.management.base import BaseCommand
from core.storage import client


class Command(BaseCommand):
    def handle(self, *args, **options):
        if settings.STORAGE_BACKEND != "s3":
            return
        for attempt in range(20):
            try:
                s3 = client()
                try:
                    s3.head_bucket(Bucket=settings.S3_BUCKET)
                except Exception:
                    kwargs = {"Bucket": settings.S3_BUCKET}
                    if settings.S3_REGION != "us-east-1":
                        kwargs["CreateBucketConfiguration"] = {
                            "LocationConstraint": settings.S3_REGION
                        }
                    s3.create_bucket(**kwargs)
                s3.put_bucket_versioning(
                    Bucket=settings.S3_BUCKET,
                    VersioningConfiguration={"Status": "Enabled"},
                )
                if not settings.S3_ENDPOINT:
                    s3.put_bucket_lifecycle_configuration(
                        Bucket=settings.S3_BUCKET,
                        LifecycleConfiguration={
                            "Rules": [
                                {
                                    "ID": "abort-incomplete-multipart",
                                    "Status": "Enabled",
                                    "Filter": {"Prefix": ""},
                                    "AbortIncompleteMultipartUpload": {
                                        "DaysAfterInitiation": 1
                                    },
                                }
                            ]
                        },
                    )
                return
            except Exception:
                if attempt == 19:
                    raise
                time.sleep(1)
