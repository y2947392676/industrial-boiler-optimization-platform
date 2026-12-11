import uuid
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def seed_worker(apps, schema_editor):
    apps.get_model("jobs", "WorkerState").objects.get_or_create(pk=1)


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL), ("api", "0001_initial")]
    operations = [
        migrations.CreateModel(name="WorkerState", fields=[
            ("id", models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False)),
            ("revision", models.PositiveBigIntegerField(default=0)),
            ("token", models.CharField(blank=True, max_length=36)),
            ("pid", models.PositiveIntegerField(null=True)),
            ("heartbeat_at", models.DateTimeField(null=True)),
            ("status", models.CharField(default="stopped", max_length=16)),
        ]),
        migrations.CreateModel(name="Job", fields=[
            ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ("kind", models.CharField(choices=[("simulation", "Simulation"), ("optimization", "Optimization")], max_length=20)),
            ("status", models.CharField(choices=[("queued", "Queued"), ("running", "Running"), ("succeeded", "Succeeded"), ("failed", "Failed"), ("cancelled", "Cancelled"), ("interrupted", "Interrupted"), ("timed_out", "Timed Out")], db_index=True, default="queued", max_length=16)),
            ("configuration", models.JSONField()),
            ("idempotency_key", models.CharField(max_length=128)),
            ("payload_sha256", models.CharField(max_length=64)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("started_at", models.DateTimeField(null=True)),
            ("finished_at", models.DateTimeField(null=True)),
            ("cancel_requested", models.BooleanField(default=False)),
            ("worker_token", models.CharField(blank=True, max_length=36)),
            ("child_pid", models.PositiveIntegerField(null=True)),
            ("timeout_seconds", models.PositiveIntegerField(default=180)),
            ("result", models.JSONField(null=True)), ("error", models.JSONField(null=True)),
            ("experiment", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="api.experiment")),
            ("owner", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ("retry_of", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="jobs.job")),
        ], options={"ordering": ["created_at", "id"]}),
        migrations.AddConstraint(model_name="job", constraint=models.UniqueConstraint(fields=("owner", "idempotency_key"), name="jobs_owner_idempotency_unique")),
        migrations.RunPython(seed_worker, migrations.RunPython.noop),
    ]
