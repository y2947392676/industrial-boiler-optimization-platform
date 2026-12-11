from django.conf import settings
from django.db import models


class AccountGuard(models.Model):
    """Single row serializes bootstrap and last-administrator changes."""
    revision = models.PositiveIntegerField(default=0)


class AuditEvent(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    username = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=100, db_index=True)
    target = models.CharField(max_length=200, blank=True)
    details = models.JSONField(default=dict)

    class Meta:
        ordering = ["-id"]


class LoginAttempt(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    address = models.CharField(max_length=64)
    username = models.CharField(max_length=150)
    success = models.BooleanField(default=False)


class RegistrationAttempt(models.Model):
    """A separate budget: failed logins cannot consume registration attempts."""
    created_at = models.DateTimeField(auto_now_add=True)
    address = models.CharField(max_length=64)
    success = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["address", "created_at"], name="registration_address_time")]


class PlatformSettings(models.Model):
    """One local workspace profile; never equipment or control configuration."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    site_name = models.CharField(max_length=64, blank=True, default="")
    site_description = models.CharField(max_length=160, blank=True, default="")
    refresh_interval_seconds = models.PositiveSmallIntegerField(default=5)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name="platform_settings_singleton"),
            models.CheckConstraint(condition=models.Q(refresh_interval_seconds__in=[5, 10, 15, 30, 60]), name="platform_settings_refresh_choice"),
        ]
