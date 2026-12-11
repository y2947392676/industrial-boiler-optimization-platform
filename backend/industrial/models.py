from django.db import models


def scope_for(nature):
    scopes = {'public_measured': 'historical', 'simulated': 'simulated', 'live': 'live', 'replay': 'replay'}
    try:
        return scopes[nature]
    except KeyError:
        raise ValueError('unknown_source_nature') from None


class DataSource(models.Model):
    class Nature(models.TextChoices):
        PUBLIC_MEASURED = "public_measured", "Public industrial measurements"
        SIMULATED = "simulated", "Simulation"
        LIVE = "live", "Configured live connection"
        REPLAY = "replay", "Historical replay (simulated live feed)"

    key = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=200)
    nature = models.CharField(max_length=24, choices=Nature.choices)
    origin_url = models.URLField(max_length=1000, blank=True)
    license = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    enabled = models.BooleanField(default=True)
    token_hash = models.CharField(max_length=64, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)


class Asset(models.Model):
    source = models.ForeignKey(DataSource, on_delete=models.PROTECT, related_name="assets")
    key = models.SlugField(max_length=80)
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=80, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "key"], name="industrial_asset_source_key")]


class MeasurementPoint(models.Model):
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name="points")
    source = models.ForeignKey(DataSource, on_delete=models.PROTECT, related_name="points")
    key = models.SlugField(max_length=80)
    name = models.CharField(max_length=200)
    unit = models.CharField(max_length=80)
    description = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "key"], name="industrial_point_source_key")]


class ImportBatch(models.Model):
    source = models.ForeignKey(DataSource, on_delete=models.PROTECT, related_name="batches")
    idempotency_key = models.CharField(max_length=128)
    payload_sha256 = models.CharField(max_length=64)
    file_sha256 = models.CharField(max_length=64, blank=True)
    manifest = models.JSONField(default=dict)
    method = models.CharField(max_length=24)
    rows_received = models.PositiveBigIntegerField(default=0)
    rows_created = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "idempotency_key"], name="industrial_batch_source_key")]


class Observation(models.Model):
    class Quality(models.TextChoices):
        GOOD = "good", "Source value present; not a process safety judgment"
        MISSING = "missing", "Missing source value"
        UNCERTAIN = "uncertain", "Uncertain measurement"
        BAD = "bad", "Invalid source quality"

    point = models.ForeignKey(MeasurementPoint, on_delete=models.PROTECT, related_name="observations")
    batch = models.ForeignKey(ImportBatch, on_delete=models.PROTECT, related_name="observations")
    identity = models.CharField(max_length=80)
    observed_at = models.DateTimeField(null=True, blank=True)
    sample_index = models.PositiveBigIntegerField(null=True, blank=True)
    raw_time = models.CharField(max_length=100, blank=True)
    value = models.FloatField(null=True, blank=True)
    quality = models.CharField(max_length=12, choices=Quality.choices)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["point", "identity"], name="industrial_point_observation"),
            models.CheckConstraint(condition=models.Q(observed_at__isnull=False) | models.Q(sample_index__isnull=False), name="industrial_observation_position"),
            models.CheckConstraint(condition=(models.Q(quality="missing", value__isnull=True) | (~models.Q(quality="missing") & models.Q(value__isnull=False))), name="industrial_observation_value"),
        ]
        indexes = [
            models.Index(fields=["point", "observed_at"], name="industrial_point_time"),
            models.Index(fields=["point", "sample_index"], name="industrial_point_sample"),
        ]
