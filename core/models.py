import uuid
from django.db import models
from django.conf import settings


class Case(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    alias = models.CharField(max_length=80)
    site = models.CharField(max_length=80, default="Synthetic research lab")
    created_at = models.DateTimeField(auto_now_add=True)
    organization = models.ForeignKey(
        "Organization", null=True, blank=True, on_delete=models.PROTECT
    )
    notes = models.TextField(blank=True)
    priority = models.CharField(max_length=20, default="routine")

    class Meta:
        indexes = [
            models.Index(fields=["organization", "alias"], name="case_org_alias_idx")
        ]
        constraints = [
            models.UniqueConstraint(fields=["owner", "alias"], name="case_owner_alias")
        ]


class Scan(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(Case, on_delete=models.CASCADE, related_name="scans")
    name = models.CharField(max_length=120)
    path = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    bytes = models.PositiveIntegerField(default=0)
    width = models.PositiveIntegerField(default=2048)
    height = models.PositiveIntegerField(default=1536)


class Algorithm(models.Model):
    id = models.CharField(primary_key=True, max_length=80)
    name = models.CharField(max_length=80)
    version = models.CharField(max_length=20)
    active = models.BooleanField(default=True)
    parameter_schema = models.JSONField(default=dict)
    accepted_formats = models.JSONField(default=list)
    description = models.TextField(blank=True)


class Run(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    scan = models.ForeignKey(Scan, on_delete=models.CASCADE, related_name="runs")
    algorithm = models.ForeignKey(Algorithm, on_delete=models.PROTECT)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    idempotency_key = models.CharField(max_length=120)
    state = models.CharField(max_length=20, default="queued", db_index=True)
    attempt = models.PositiveIntegerField(default=0)
    lease_until = models.DateTimeField(null=True)
    result_path = models.CharField(max_length=255, blank=True)
    result_sha256 = models.CharField(max_length=64, blank=True)
    metrics = models.JSONField(default=dict)
    error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)
    revision = models.PositiveIntegerField(default=0)
    parameters = models.JSONField(default=dict)
    algorithm_snapshot = models.JSONField(default=dict)
    next_attempt_at = models.DateTimeField(null=True, blank=True, db_index=True)
    stage = models.CharField(max_length=40, default="queued")
    timings = models.JSONField(default=dict)
    remote_run_id = models.CharField(max_length=80, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["scan", "-created_at"], name="run_scan_created_idx"),
            models.Index(fields=["state", "lease_until"], name="run_state_lease_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "idempotency_key"], name="run_owner_key"
            )
        ]


class Outbox(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(Run, on_delete=models.CASCADE)
    kind = models.CharField(max_length=80)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["created_at"],
                condition=models.Q(delivered_at__isnull=True),
                name="outbox_pending_created_idx",
            )
        ]


class Annotation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    scan = models.ForeignKey(Scan, on_delete=models.CASCADE, related_name="annotations")
    geometry = models.JSONField()
    label = models.CharField(max_length=120)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL
    )
    color = models.CharField(max_length=9, default="#008d79")
    notes = models.TextField(blank=True)


class Decision(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="decisions")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    decision = models.CharField(max_length=20)
    reason = models.TextField(blank=True)
    revision = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class Audit(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    action = models.CharField(max_length=80)
    target = models.CharField(max_length=80)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    organization = models.ForeignKey(
        "Organization", null=True, on_delete=models.PROTECT
    )

    class Meta:
        indexes = [
            models.Index(
                fields=["owner", "-created_at"], name="audit_owner_created_idx"
            ),
            models.Index(
                fields=["organization", "-created_at"], name="audit_org_created_idx"
            ),
        ]


class Organization(models.Model):
    name = models.CharField(max_length=120, unique=True)


class Membership(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(
        max_length=20,
        choices=[
            ("admin", "Admin"),
            ("reviewer", "Reviewer"),
            ("observer", "Observer"),
        ],
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"], name="org_user_unique"
            )
        ]


class Transfer(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    case = models.ForeignKey(Case, on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    expected_bytes = models.PositiveBigIntegerField()
    expected_sha256 = models.CharField(max_length=64)
    offset = models.PositiveBigIntegerField(default=0)
    state = models.CharField(max_length=20, default="uploading")
    scan = models.ForeignKey(Scan, null=True, on_delete=models.SET_NULL)
    source_url = models.URLField(blank=True, max_length=1000)
    source_etag = models.CharField(max_length=200, blank=True)
    error = models.TextField(blank=True)
    idempotency_key = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "idempotency_key"], name="transfer_owner_key"
            )
        ]


class Attempt(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="attempts")
    number = models.PositiveIntegerField()
    worker = models.CharField(max_length=120)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True)
    duration_ms = models.FloatField(null=True)
    error = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "number"], name="run_attempt_unique")
        ]


class InboxEvent(models.Model):
    id = models.UUIDField(primary_key=True)
    kind = models.CharField(max_length=80)
    received_at = models.DateTimeField(auto_now_add=True)


class CallbackReceipt(models.Model):
    id = models.UUIDField(primary_key=True)
    run = models.ForeignKey(Run, on_delete=models.CASCADE)
    checksum = models.CharField(max_length=64)
    received_at = models.DateTimeField(auto_now_add=True)


class StorageLock(models.Model):
    key = models.CharField(primary_key=True, max_length=20, default="global")


class WorkerHeartbeat(models.Model):
    name = models.CharField(primary_key=True, max_length=120)
    seen_at = models.DateTimeField()
    role = models.CharField(max_length=20, default="worker")
