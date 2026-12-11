"""Shared display settings, independent of simulations and equipment limits."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from .audit import record_event
from .models import PlatformSettings
from .permissions import require_roles
from .views import error, form_error, payload


DEFAULT_SETTINGS = {
    "site_name": "",
    "site_description": "",
    "refresh_interval_seconds": 5,
    "revision": 0,
}
REFRESH_INTERVALS = (5, 10, 15, 30, 60)


def snapshot(value):
    if value is None:
        return dict(DEFAULT_SETTINGS)
    return {field: getattr(value, field) for field in DEFAULT_SETTINGS}


def conflict(value=None):
    return JsonResponse({"error": "settings_conflict", "current": snapshot(value)}, status=409)


def validated(data):
    if set(data) - DEFAULT_SETTINGS.keys():
        raise ValidationError("Unknown settings fields.", code="unknown_settings_fields")
    fields = {}
    for field in DEFAULT_SETTINGS:
        if field not in data:
            fields[field] = ValidationError("This field is required.", code="required")
    for field, maximum in (("site_name", 64), ("site_description", 160)):
        if field not in data:
            continue
        if not isinstance(data[field], str):
            fields[field] = ValidationError("Must be text.", code="invalid_type")
        elif len(data[field]) > maximum:
            fields[field] = ValidationError("Text is too long.", code="max_length")
    if "refresh_interval_seconds" in data:
        interval = data["refresh_interval_seconds"]
        if type(interval) is not int:
            fields["refresh_interval_seconds"] = ValidationError("Must be an integer.", code="invalid_type")
        elif interval not in REFRESH_INTERVALS:
            fields["refresh_interval_seconds"] = ValidationError("Unsupported interval.", code="invalid_choice")
    if "revision" in data:
        revision = data["revision"]
        if type(revision) is not int or not 0 <= revision < 2_147_483_647:
            fields["revision"] = ValidationError("Invalid expected revision.", code="invalid_revision")
    if fields:
        raise ValidationError(fields)
    return {field: data[field] for field in DEFAULT_SETTINGS}


@require_roles("admin")
def save_settings(request):
    try:
        values = validated(payload(request))
    except ValidationError as exc:
        return form_error(exc)
    expected = values.pop("revision")
    try:
        with transaction.atomic():
            current = PlatformSettings.objects.select_for_update().filter(pk=1).first()
            before = snapshot(current)
            if expected != before["revision"]:
                return conflict(current)
            revision = expected + 1
            if current is None:
                current = PlatformSettings.objects.create(pk=1, revision=revision, **values)
            else:
                # Compare-and-swap also protects databases without row locks.
                changed = PlatformSettings.objects.filter(pk=1, revision=expected).update(revision=revision, **values)
                if not changed:
                    return conflict(PlatformSettings.objects.filter(pk=1).first())
                current.refresh_from_db()
            after = snapshot(current)
            record_event(request.user, "settings.update", "platform", {"before": before, "after": after})
        return JsonResponse(after)
    except IntegrityError:
        # Two first-time writers may both have observed the virtual defaults.
        current = PlatformSettings.objects.filter(pk=1).first()
        if current is not None and current.revision != expected:
            return conflict(current)
        raise
    except OperationalError as exc:
        if "locked" not in str(exc).lower():
            raise
        return error("database_busy", 503)


@require_http_methods(["GET", "POST"])
def platform_settings(request):
    if request.method == "GET":
        # Reading defaults must not create a row or an audit event.
        return JsonResponse(snapshot(PlatformSettings.objects.filter(pk=1).first()))
    return save_settings(request)
