from django.db import models


class Experiment(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    configuration = models.JSONField()
    kpis = models.JSONField()
    metadata = models.JSONField()
    result = models.JSONField()

    class Meta:
        ordering = ["-created_at"]
