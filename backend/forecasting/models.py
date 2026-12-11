import math
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models


class ForecastTask(models.Model):
    name = models.CharField(max_length=200)
    point = models.ForeignKey('industrial.MeasurementPoint', on_delete=models.PROTECT, related_name='forecast_tasks')
    enabled = models.BooleanField(default=True)
    revision = models.PositiveIntegerField(default=1)
    horizon_samples = models.PositiveIntegerField(default=12, validators=[MinValueValidator(1), MaxValueValidator(60)])
    window_samples = models.PositiveIntegerField(default=2400, validators=[MinValueValidator(240), MaxValueValidator(12000)])
    lag_samples = models.PositiveIntegerField(default=12, validators=[MinValueValidator(3), MaxValueValidator(60)])
    check_interval_seconds = models.PositiveIntegerField(default=30, validators=[MinValueValidator(5), MaxValueValidator(86400)])
    retrain_interval_seconds = models.PositiveIntegerField(default=86400, validators=[MinValueValidator(60), MaxValueValidator(2592000)])
    min_consecutive = models.PositiveIntegerField(default=2, validators=[MinValueValidator(1), MaxValueValidator(100)])
    anomaly_quantile = models.FloatField(default=.99)
    current_model = models.ForeignKey('ModelVersion', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    last_checked_at = models.DateTimeField(null=True, blank=True)
    next_check_at = models.DateTimeField(null=True, blank=True)
    last_observation_id = models.PositiveBigIntegerField(default=0)
    candidate_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if not math.isfinite(self.anomaly_quantile) or not .9 <= self.anomaly_quantile <= .999:
            raise ValidationError({'anomaly_quantile': 'Use a finite quantile between 0.9 and 0.999.'})
        if self.window_samples < 6 * (self.lag_samples + self.horizon_samples + 10):
            raise ValidationError({'window_samples': 'Window is too short for chronological train/validation/calibration/test blocks.'})


class TrainingJob(models.Model):
    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        SUCCEEDED = 'succeeded', 'Succeeded'
        FAILED = 'failed', 'Failed'
        SUPERSEDED = 'superseded', 'Configuration changed'
    task = models.ForeignKey(ForecastTask, on_delete=models.PROTECT, related_name='training_jobs')
    revision = models.PositiveIntegerField()
    configuration = models.JSONField(default=dict)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    worker_token = models.CharField(max_length=64, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)


class ModelVersion(models.Model):
    task = models.ForeignKey(ForecastTask, on_delete=models.PROTECT, related_name='models')
    revision = models.PositiveIntegerField()
    algorithm = models.CharField(max_length=24)
    configuration = models.JSONField(default=dict)
    parameters = models.JSONField(default=dict)
    report = models.JSONField(default=dict)
    threshold = models.FloatField()
    interval_widths = models.JSONField(default=list)
    cadence_seconds = models.FloatField(null=True, blank=True)
    training_position = models.JSONField(default=dict)
    data_position = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class ForecastRun(models.Model):
    task = models.ForeignKey(ForecastTask, on_delete=models.PROTECT, related_name='runs')
    model = models.ForeignKey(ModelVersion, null=True, blank=True, on_delete=models.PROTECT, related_name='runs')
    checked_at = models.DateTimeField(auto_now_add=True)
    data_position = models.JSONField(default=dict)
    status = models.CharField(max_length=32)
    scope = models.CharField(max_length=24)
    forecast = models.JSONField(default=list)
    actual = models.FloatField(null=True, blank=True)
    predicted = models.FloatField(null=True, blank=True)
    residual = models.FloatField(null=True, blank=True)
    threshold = models.FloatField(null=True, blank=True)
    anomalous = models.BooleanField(default=False)
    evidence = models.JSONField(default=dict)


class ForecastEpisode(models.Model):
    task = models.ForeignKey(ForecastTask, on_delete=models.PROTECT, related_name='episodes')
    source = models.ForeignKey('industrial.DataSource', on_delete=models.PROTECT, related_name='forecast_episodes')
    asset = models.ForeignKey('industrial.Asset', on_delete=models.PROTECT, related_name='forecast_episodes')
    point = models.ForeignKey('industrial.MeasurementPoint', on_delete=models.PROTECT, related_name='forecast_episodes')
    condition_active = models.BooleanField(default=True)
    trigger_run = models.ForeignKey(ForecastRun, on_delete=models.PROTECT, related_name='+')
    last_run = models.ForeignKey(ForecastRun, on_delete=models.PROTECT, related_name='+')
    recovered_run = models.ForeignKey(ForecastRun, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    detected_at = models.DateTimeField(auto_now_add=True)
    recovered_at = models.DateTimeField(null=True, blank=True)
    evidence = models.JSONField(default=dict)
