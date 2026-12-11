from django.conf import settings
from django.db import models


class EventReview(models.Model):
    """Human review of recorded simulation evidence, never plant alarm state."""

    experiment = models.ForeignKey("api.Experiment", on_delete=models.PROTECT)
    event_key = models.CharField(max_length=180)
    event_code = models.CharField(max_length=120)
    event_minute = models.FloatField()
    status = models.CharField(max_length=20, default="acknowledged")
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["experiment", "event_key"], name="unique_experiment_event_review")]


class ReviewEntry(models.Model):
    review = models.ForeignKey(EventReview, on_delete=models.PROTECT, related_name="entries")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    actor_name = models.CharField(max_length=150)
    action = models.CharField(max_length=20)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
