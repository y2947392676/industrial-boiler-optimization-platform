"""Measured-data warning evidence; acknowledgement never implies recovery."""
import math

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


DETECTOR_KINDS = ("frozen", "volatility", "jump", "pair")


def _finite(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


class WarningRule(models.Model):
    class Kind(models.TextChoices):
        MISSING = "missing", "Missing measurement"
        ABOVE = "above", "Above configured threshold"
        BELOW = "below", "Below configured threshold"
        STALE = "stale", "No fresh live observations"
        # Calibrated signal-pattern detectors (alerts/detectors.py); configured by calibrate_detectors.
        FROZEN = "frozen", "Value unchanged for longer than in clean history"
        VOLATILITY = "volatility", "Short-term variation above clean history"
        JUMP = "jump", "Single-step change above clean history"
        PAIR = "pair", "Relationship with a correlated point outside clean history"

    class Severity(models.TextChoices):
        WARNING = "warning", "Warning"
        CRITICAL = "critical", "Critical"

    name = models.CharField(max_length=200)
    point = models.ForeignKey("industrial.MeasurementPoint", on_delete=models.PROTECT, related_name="warning_rules")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    severity = models.CharField(max_length=12, choices=Severity.choices, default=Severity.WARNING)
    threshold = models.FloatField(null=True, blank=True)
    clear_threshold = models.FloatField(null=True, blank=True)
    min_consecutive = models.PositiveIntegerField(default=1)
    enabled = models.BooleanField(default=True)
    revision = models.PositiveIntegerField(default=1)
    description = models.TextField(blank=True)
    partner = models.ForeignKey("industrial.MeasurementPoint", null=True, blank=True, on_delete=models.PROTECT, related_name="partner_rules")
    config = models.JSONField(default=dict, blank=True)
    detector_state = models.JSONField(default=dict, blank=True, editable=False)
    last_processed_id = models.PositiveBigIntegerField(default=0, editable=False)
    candidate_count = models.PositiveIntegerField(default=0, editable=False)
    candidate_start = models.JSONField(default=dict, blank=True, editable=False)
    candidate_peak = models.FloatField(null=True, blank=True, editable=False)
    last_observed_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_sample_index = models.PositiveBigIntegerField(null=True, blank=True, editable=False)
    late_skipped_count = models.PositiveBigIntegerField(default=0, editable=False)
    last_evaluated_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        errors = {}
        if isinstance(self.min_consecutive, bool) or not isinstance(self.min_consecutive, int) or not 1 <= self.min_consecutive <= 10000:
            errors["min_consecutive"] = "Must be between 1 and 10000."
        for field in ("threshold", "clear_threshold"):
            value = getattr(self, field)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                errors[field] = "Must be a finite number."
        if self.kind in (self.Kind.ABOVE, self.Kind.BELOW, self.Kind.STALE) and self.threshold is None:
            errors["threshold"] = "A threshold is required."
        if self.kind == self.Kind.STALE:
            if isinstance(self.threshold, (int, float)) and self.threshold <= 0:
                errors["threshold"] = "Freshness timeout must be positive seconds."
            if self.point_id and self.point.source.nature != "live":
                errors["kind"] = "Freshness warnings require a live data source."
            if self.min_consecutive != 1:
                errors["min_consecutive"] = "A freshness timeout is evaluated in seconds, not samples."
        if self.kind in (self.Kind.MISSING, self.Kind.STALE) and self.clear_threshold is not None:
            errors["clear_threshold"] = "This rule does not use a recovery threshold."
        if self.kind == self.Kind.MISSING and self.threshold is not None:
            errors["threshold"] = "Missing data rules do not use a numerical threshold."
        if isinstance(self.threshold, (int, float)) and isinstance(self.clear_threshold, (int, float)):
            if self.kind == self.Kind.ABOVE and self.clear_threshold > self.threshold:
                errors["clear_threshold"] = "Recovery must be at or below the upper threshold."
            if self.kind == self.Kind.BELOW and self.clear_threshold < self.threshold:
                errors["clear_threshold"] = "Recovery must be at or above the lower threshold."
        if self.kind in DETECTOR_KINDS:
            from .detectors import REQUIRED_CONFIG
            if self.threshold is not None or self.clear_threshold is not None:
                errors["threshold"] = "Detector rules keep calibrated thresholds in their configuration."
            config = self.config if isinstance(self.config, dict) else {}
            if any(not _finite(config.get(key)) for key in REQUIRED_CONFIG[self.kind]):
                errors["config"] = "Detector rules need a calibrated configuration (manage.py calibrate_detectors)."
            if self.kind == self.Kind.PAIR:
                if not self.partner_id or self.partner_id == self.point_id:
                    errors["partner"] = "A relationship rule needs a different partner point."
                elif self.point_id and (self.partner.source_id != self.point.source_id or self.partner.asset_id != self.point.asset_id):
                    errors["partner"] = "Partner must belong to the same source and asset."
        elif self.partner_id:
            errors["partner"] = "Only relationship rules have a partner point."
        if self.point_id and self.point.asset.source_id != self.point.source_id:
            errors["point"] = "Asset and point data sources must match."
        if errors:
            raise ValidationError(errors)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(min_consecutive__gte=1, min_consecutive__lte=10000), name="alerts_rule_consecutive_range")]


class AlertEpisode(models.Model):
    class Scope(models.TextChoices):
        HISTORICAL = "historical", "Historical measured-data review"
        LIVE = "live", "Live monitoring"
        SIMULATED = "simulated", "Simulation"
        REPLAY = "replay", "Historical replay"

    rule = models.ForeignKey(WarningRule, on_delete=models.PROTECT, related_name="episodes")
    source = models.ForeignKey("industrial.DataSource", on_delete=models.PROTECT, related_name="alert_episodes")
    asset = models.ForeignKey("industrial.Asset", on_delete=models.PROTECT, related_name="alert_episodes")
    point = models.ForeignKey("industrial.MeasurementPoint", on_delete=models.PROTECT, related_name="alert_episodes")
    location_snapshot = models.JSONField(default=dict)
    rule_snapshot = models.JSONField(default=dict)
    scope = models.CharField(max_length=16, choices=Scope.choices)
    trigger_key = models.CharField(max_length=100)
    condition_active = models.BooleanField(default=True)
    acknowledged = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=1)
    trigger_position = models.JSONField(default=dict)
    last_position = models.JSONField(default=dict)
    recovered_position = models.JSONField(default=dict, blank=True)
    detected_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    recovered_at = models.DateTimeField(null=True, blank=True)
    trigger_value = models.FloatField(null=True, blank=True)
    peak_value = models.FloatField(null=True, blank=True)
    evidence = models.JSONField(default=dict)
    # Shelving hides an alarm from the active lists until the time passes; it never clears the condition.
    shelved_until = models.DateTimeField(null=True, blank=True)
    shelved_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["rule", "trigger_key"], name="alerts_rule_trigger_unique")]
        indexes = [models.Index(fields=["source", "condition_active", "detected_at"], name="alerts_source_active_time"), models.Index(fields=["rule", "condition_active"], name="alerts_rule_active")]


class AlertAction(models.Model):
    class Action(models.TextChoices):
        ACK = "ack", "Acknowledged by operator"
        NOTE = "note", "Operator note"
        RECOVERED = "recovered", "Recovery supported by new data"
        SHELVE = "shelve", "Shelved by operator for a limited time"
        UNSHELVE = "unshelve", "Shelving removed by operator"

    episode = models.ForeignKey(AlertEpisode, on_delete=models.PROTECT, related_name="actions")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=16, choices=Action.choices)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
