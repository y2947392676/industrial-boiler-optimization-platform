import math
import re

from django.db import IntegrityError, OperationalError, transaction
from django.views.decorators.http import require_http_methods
from api.models import Experiment
from api.views import body, response
from operations.audit import record_event
from operations.permissions import role_for
from .models import EventReview, ReviewEntry


def serialize(review):
    return {
        "id": review.id, "experiment_id": review.experiment_id,
        "event_key": review.event_key, "event_code": review.event_code,
        "event_minute": review.event_minute, "status": review.status,
        "revision": review.revision, "updated_at": review.updated_at.isoformat(),
        "notes": [{"action": item.action, "note": item.note, "actor": item.actor_name,
                   "created_at": item.created_at.isoformat()} for item in review.entries.all()],
    }


def validate_event(experiment, payload):
    code, key = payload.get("event_code"), payload.get("event_key")
    minute = payload.get("event_minute")
    if not isinstance(code, str) or not re.fullmatch(r"[a-zA-Z0-9_\-]{1,120}", code):
        raise ValueError("invalid event_code")
    if not isinstance(key, str) or not re.fullmatch(re.escape(code) + r":(?:0|[1-9]\d*)", key):
        raise ValueError("event_key must identify the first frame of this event segment")
    index = int(key.rsplit(":", 1)[1])
    rows = experiment.result.get("timesteps", [])
    if index >= len(rows) or not isinstance(rows[index], dict):
        raise ValueError("event frame does not exist")
    row = rows[index]
    if not isinstance(row.get("events"), list) or code not in row["events"]:
        raise ValueError("event is absent from this recorded frame")
    if index and isinstance(rows[index-1], dict) and isinstance(rows[index-1].get("events"), list) and code in rows[index-1]["events"]:
        raise ValueError("event frame is not a segment start")
    recorded_minute = row.get("minute")
    numeric = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if not numeric(minute) or not numeric(recorded_minute) or minute != recorded_minute:
        raise ValueError("event_minute must match the recorded simulation time")
    if sum(1 for item in rows if isinstance(item, dict) and item.get("minute") == minute) != 1:
        raise ValueError("ambiguous recorded event time")
    return key, code, minute


@require_http_methods(["GET", "POST"])
def reviews(request):
    if request.method == "GET":
        try:
            experiment_id = int(request.GET.get("experiment_id", ""))
        except (TypeError, ValueError):
            return response({"error": "experiment_id is required"}, 400)
        if not Experiment.objects.filter(id=experiment_id).exists():
            return response({"error": "Experiment not found"}, 404)
        records = EventReview.objects.filter(experiment_id=experiment_id).prefetch_related("entries").order_by("event_minute", "id")
        return response({"reviews": [serialize(item) for item in records], "scope": "recorded_simulation_review"})

    user = request.user
    if not user.is_authenticated:
        return response({"error": "Authentication required"}, 401)
    if role_for(user) not in {"operator", "admin"}:
        return response({"error": "Operator role required"}, 403)
    try:
        payload = body(request)
        experiment_id = payload.get("experiment_id")
        if not isinstance(experiment_id, int) or isinstance(experiment_id, bool):
            raise ValueError("experiment_id must be an integer")
        experiment = Experiment.objects.get(id=experiment_id)
        key, code, minute = validate_event(experiment, payload)
        action, note = payload.get("action"), payload.get("note", "")
        if action not in {"acknowledge", "note", "resolve", "reopen"}:
            raise ValueError("unsupported review action")
        if not isinstance(note, str) or len(note) > 2000:
            raise ValueError("note must be text with at most 2000 characters")
        note = note.strip()
        if action in {"note", "resolve", "reopen"} and not note:
            raise ValueError("a written reason is required")
        revision = payload.get("expected_revision")
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            raise ValueError("expected_revision must be a non-negative integer")
        with transaction.atomic():
            review = EventReview.objects.filter(experiment=experiment, event_key=key).first()
            if review is None:
                if revision != 0 or action in {"resolve", "reopen"}:
                    return response({"error": "Acknowledge the event before completing review", "code": "review_conflict"}, 409)
                review = EventReview.objects.create(experiment=experiment, event_key=key, event_code=code, event_minute=minute)
            else:
                if revision != review.revision:
                    return response({"error": "Review changed; reload before saving", "code": "review_conflict"}, 409)
                if (action == "resolve" and review.status == "resolved") or (action == "reopen" and review.status != "resolved"):
                    return response({"error": "Action does not match current review state", "code": "review_conflict"}, 409)
                status = "resolved" if action == "resolve" else "acknowledged" if action == "reopen" else review.status
                # Compare-and-swap protects against stale writes even on SQLite,
                # where SELECT FOR UPDATE does not provide row locks.
                from django.utils import timezone
                changed = EventReview.objects.filter(pk=review.pk, revision=revision).update(revision=revision+1, status=status, updated_at=timezone.now())
                if not changed:
                    return response({"error": "Review changed; reload before saving", "code": "review_conflict"}, 409)
                review.refresh_from_db()
            ReviewEntry.objects.create(review=review, actor=user, actor_name=user.get_username(), action=action, note=note)
            record_event(user, "review." + action, str(review.id), {"experiment_id": experiment.id, "event_key": key, "revision": review.revision, "note": note, "scope": "simulation_only"})
        return response(serialize(review))
    except Experiment.DoesNotExist:
        return response({"error": "Experiment not found"}, 404)
    except (ValueError, TypeError, OverflowError) as exc:
        return response({"error": str(exc)}, 400)
    except IntegrityError:
        return response({"error": "Review changed; reload before saving", "code": "review_conflict"}, 409)
    except OperationalError as exc:
        if "locked" not in str(exc).lower():
            raise
        return response({"error": "Database busy; reload and retry", "code": "database_busy"}, 503)
