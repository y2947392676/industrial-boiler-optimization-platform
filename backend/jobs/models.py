import uuid
from django.conf import settings
from django.db import models


class Job(models.Model):
    """Durable batch work. A retry is a new row, never rewritten evidence."""
    class Status(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        SUCCEEDED = "succeeded"
        FAILED = "failed"
        CANCELLED = "cancelled"
        INTERRUPTED = "interrupted"
        TIMED_OUT = "timed_out"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20, choices=[("simulation", "Simulation"), ("optimization", "Optimization")])
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED, db_index=True)
    configuration = models.JSONField()
    idempotency_key = models.CharField(max_length=128)
    payload_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    cancel_requested = models.BooleanField(default=False)
    worker_token = models.CharField(max_length=36, blank=True)
    child_pid = models.PositiveIntegerField(null=True)
    timeout_seconds = models.PositiveIntegerField(default=180)
    experiment = models.OneToOneField("api.Experiment", null=True, blank=True, on_delete=models.PROTECT)
    result = models.JSONField(null=True)
    error = models.JSONField(null=True)
    retry_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["owner", "idempotency_key"], name="jobs_owner_idempotency_unique")]


class WorkerState(models.Model):
    """Singleton also serializes queue admission, including SQLite writers."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    revision = models.PositiveBigIntegerField(default=0)
    token = models.CharField(max_length=36, blank=True)
    pid = models.PositiveIntegerField(null=True)
    heartbeat_at = models.DateTimeField(null=True)
    status = models.CharField(max_length=16, default="stopped")
