"""Plant configurations (immutable versions) and the operator's decisions on optimization advice."""
from django.conf import settings
from django.db import models


class PlantConfiguration(models.Model):
    """One saved version of a plant description; a change is a new version, never an edit."""
    key = models.CharField(max_length=60)
    version = models.PositiveIntegerField()
    name = models.CharField(max_length=120)
    basis = models.CharField(max_length=40, blank=True)
    payload = models.JSONField()
    fingerprint = models.CharField(max_length=64)
    note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['key', 'version'], name='plant_config_key_version')]
        ordering = ['key', '-version']


class Recommendation(models.Model):
    """Advice shown to an operator and what the operator decided. Accepting writes nothing to any control system."""

    class Kind(models.TextChoices):
        COMMITMENT = 'commitment', 'Unit commitment and load allocation'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Waiting for a decision'
        ACCEPTED = 'accepted', 'Accepted by the operator'
        REJECTED = 'rejected', 'Rejected by the operator'

    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.COMMITMENT)
    config_key = models.CharField(max_length=60)
    config_version = models.PositiveIntegerField(help_text='0 = built-in preset')
    config_fingerprint = models.CharField(max_length=64)
    request = models.JSONField()
    result = models.JSONField()
    fuel_optimized = models.FloatField()
    fuel_reference = models.FloatField(help_text='All available boilers on, proportional loading')
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    valid_until = models.DateTimeField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.CharField(max_length=40, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['status', 'created_at'], name='optim_rec_status_created')]


class Implementation(models.Model):
    """What happened after an operator accepted advice (stage 3.3, 2026-11-20): when it was carried out, how closely,
    and the metering protocol agreed at that moment. The protocol never changes afterwards; a withdrawal is recorded,
    not deleted. Nothing here is read from or written to a control system: times and states are what staff entered."""

    class Status(models.TextChoices):
        IMPLEMENTED = 'implemented', 'Carried out'
        WITHDRAWN = 'withdrawn', 'Withdrawn'

    class Followed(models.TextChoices):
        AS_RECOMMENDED = 'as_recommended', 'As recommended'
        PARTIAL = 'partial', 'Partly as recommended'
        DIFFERENT = 'different', 'Differently from the recommendation'

    recommendation = models.OneToOneField(Recommendation, on_delete=models.PROTECT, related_name='implementation')
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IMPLEMENTED)
    implemented_at = models.DateTimeField(help_text='Time the change was made on the plant, as entered by staff')
    implemented_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    followed = models.CharField(max_length=16, choices=Followed.choices)
    actual_state = models.CharField(max_length=1000, help_text='Actual equipment state after the change (which boilers, loads)')
    change_note = models.CharField(max_length=1000, blank=True, help_text='Why and how it differed, or other changes in the same period')
    protocol = models.JSONField(help_text='Metering protocol fixed when the implementation was recorded')
    method_version = models.CharField(max_length=40)
    recorded_at = models.DateTimeField(auto_now_add=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    withdrawn_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    withdraw_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ['-implemented_at', '-id']


class SavingsAssessment(models.Model):
    """One measured-savings calculation under an implementation's protocol; rows are kept, never edited."""
    implementation = models.ForeignKey(Implementation, on_delete=models.PROTECT, related_name='assessments')
    computed_at = models.DateTimeField(auto_now_add=True)
    computed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    method_version = models.CharField(max_length=40)
    data_source = models.CharField(max_length=200, help_text='What the meter rows are, as stated by the person who supplied them')
    data_sha256 = models.CharField(max_length=64)
    data_rows = models.PositiveIntegerField()
    reporting_end_used = models.DateField(help_text='Reporting window end after cutting at withdrawal or the last metered day')
    interim = models.BooleanField(help_text='True when the agreed reporting window had not ended')
    verdict = models.CharField(max_length=40)
    result = models.JSONField()

    class Meta:
        ordering = ['-computed_at', '-id']
