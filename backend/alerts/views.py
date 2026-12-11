"""Bounded, source-aware warning APIs. Operator acknowledgement is not recovery."""
import json
import math
from datetime import timedelta

from django.core.exceptions import RequestDataTooBig, ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Count, Max, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from industrial.models import Asset, DataSource, MeasurementPoint
from operations.audit import record_event
from operations.permissions import require_roles, role_for
from .models import AlertAction, AlertEpisode, WarningRule


SHELVE_MAX_HOURS = 72


class InputError(ValueError):
    def __init__(self, code, status=400):
        self.code, self.status = code, status
        super().__init__(code)


def _error(exc):
    if isinstance(exc, InputError):
        return JsonResponse({"error": exc.code}, status=exc.status)
    if isinstance(exc, ValidationError):
        return JsonResponse({"error": "invalid_rule", "field_errors": exc.message_dict if hasattr(exc, "message_dict") else {"__all__": exc.messages}}, status=400)
    if isinstance(exc, RequestDataTooBig):
        return JsonResponse({"error": "payload_too_large"}, status=413)
    if isinstance(exc, OperationalError):
        # Database failures never expose SQL, credentials or raw driver errors.
        return JsonResponse({"error": "database_busy"}, status=503)
    return JsonResponse({"error": "write_conflict"}, status=409)


def _body(request):
    raw = request.body
    if len(raw) > 32768:
        raise RequestDataTooBig()
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise InputError("invalid_json") from None
    if not isinstance(data, dict):
        raise InputError("object_required")
    return data


def _visible_sources(request):
    query = DataSource.objects.all()
    return query if role_for(request.user) else query.exclude(nature=DataSource.Nature.LIVE)


def _visible_rules(request):
    return WarningRule.objects.filter(point__source__in=_visible_sources(request)).select_related("point__source", "point__asset")


def _visible_episodes(request):
    # Both source and point visibility are checked in case imported relations
    # were inconsistent. The API does not disclose a private row even by ID.
    visible = _visible_sources(request)
    return AlertEpisode.objects.filter(source__in=visible, point__source__in=visible).select_related("source", "asset", "point", "rule")


def _pagination(request):
    try:
        limit, offset = int(request.GET.get("limit", "50")), int(request.GET.get("offset", "0"))
    except (ValueError, TypeError):
        raise InputError("invalid_pagination") from None
    if not 1 <= limit <= 200 or not 0 <= offset <= 1000000:
        raise InputError("invalid_pagination")
    return limit, offset


def _boolean(value, key):
    if value not in ("true", "false"):
        raise InputError("invalid_" + key)
    return value == "true"


def _filter(request, query, rules=False):
    prefix = "point__" if rules else ""
    for key in ("source", "asset", "point"):
        value = request.GET.get(key)
        if value:
            field = "point__key" if key == "point" else prefix + key + "__key"
            query = query.filter(**{field: value})
    scope = request.GET.get("scope")
    if scope:
        if scope not in ("history", "live", "replay", "all"):
            raise InputError("invalid_scope")
        if scope in ("live", "replay"):
            query = query.filter(**{prefix + "source__nature": scope})
        elif scope == "history":
            query = query.exclude(**{prefix + "source__nature__in": ("live", "replay")})
    severity = request.GET.get("severity")
    if severity:
        if severity not in WarningRule.Severity.values:
            raise InputError("invalid_severity")
        query = query.filter(**{("severity" if rules else "rule_snapshot__severity"): severity})
    if rules:
        if request.GET.get("enabled") is not None:
            query = query.filter(enabled=_boolean(request.GET["enabled"], "enabled"))
    else:
        for field in ("condition_active", "acknowledged"):
            if request.GET.get(field) is not None:
                query = query.filter(**{field: _boolean(request.GET[field], field)})
        status = request.GET.get("status")
        states = {"active_unacknowledged": (True, False), "active_acknowledged": (True, True),
                  "cleared_unacknowledged": (False, False), "cleared_acknowledged": (False, True)}
        if status:
            if status not in states:
                raise InputError("invalid_status")
            query = query.filter(condition_active=states[status][0], acknowledged=states[status][1])
    return query


def _location(point):
    return {"source_key": point.source.key, "source_name": point.source.name, "source_nature": point.source.nature,
            "asset_key": point.asset.key, "asset_name": point.asset.name,
            "point_key": point.key, "point_name": point.name, "unit": point.unit}


def serialize_rule(rule):
    return {"id": rule.pk, "revision": rule.revision, "name": rule.name, "description": rule.description,
            **_location(rule.point), "kind": rule.kind, "severity": rule.severity,
            "threshold": rule.threshold, "clear_threshold": rule.clear_threshold,
            "min_consecutive": rule.min_consecutive, "enabled": rule.enabled,
            "partner_key": rule.partner.key if rule.partner_id else None, "config": rule.config,
            "last_processed_id": rule.last_processed_id, "last_evaluated_at": rule.last_evaluated_at,
            "definition_locked": rule.last_evaluated_at is not None or rule.last_processed_id > 0 or rule.episodes.exists(),
            "created_at": rule.created_at, "updated_at": rule.updated_at}


GUIDANCE = {
    "missing": {"possible_causes": ["Missing record in the source dataset", "Interrupted acquisition or sensor communication"],
                "checks": ["Inspect the original observation and its quality flag", "Check the acquisition path and sensor connection; a missing value alone does not prove equipment damage"]},
    "above": {"possible_causes": ["Measured value exceeds the configured review threshold", "Changed operating conditions or a measurement issue"],
              "checks": ["Confirm units, configured threshold and the adjacent observations", "Compare with independent instrumentation and the approved operating procedure"]},
    "below": {"possible_causes": ["Measured value is below the configured review threshold", "Changed operating conditions or a measurement issue"],
              "checks": ["Confirm units, configured threshold and the adjacent observations", "Compare with independent instrumentation and the approved operating procedure"]},
    "stale": {"possible_causes": ["No recent timestamped observations from the configured source", "Acquisition stopped, communication interrupted, or source clock differs"],
              "checks": ["Check the last observation time, source clock and acquisition connection", "Confirm whether the equipment or collection gateway is intentionally stopped"]},
    "frozen": {"possible_causes": ["The reading has not changed for longer than any flat run in clean history", "A stuck transmitter or an acquisition path repeating its last value"],
               "checks": ["Compare with a redundant or related instrument", "Check the transmitter, its signal path and the gateway before treating the process as steady"]},
    "volatility": {"possible_causes": ["Short-term variation above anything in clean history", "Sensor noise, wiring interference or an oscillating control loop"],
                   "checks": ["Look at the trend for oscillation or noise", "Check the sensor wiring and the related control loop tuning"]},
    "jump": {"possible_causes": ["A single-step change larger than any in clean history", "A sudden sensor offset, recalibration or an abrupt operating change"],
             "checks": ["Check whether operators changed the operating point at that time", "Compare with related points; an offset only on this point suggests the instrument"]},
    "pair": {"possible_causes": ["Two normally coupled points have moved apart beyond clean history", "One of the two instruments drifted, or the operating relationship changed"],
             "checks": ["Compare both instruments with a portable or redundant measurement", "The detector cannot tell which of the two is wrong"]},
}


def serialize_episode(item, detail=False, private=True):
    """private=False (anonymous readers, including the temporary public link): operator names and free-text
    notes and shelving reasons are left out; the actions themselves and their times stay visible (2026-11-24)."""
    snapshot = item.rule_snapshot
    shelved = bool(item.shelved_until and item.shelved_until > timezone.now())
    result = {"id": item.pk, "revision": item.revision, "rule_id": item.rule_id,
              "rule_name": snapshot.get("name", item.rule.name), "kind": snapshot.get("kind", item.rule.kind),
              "severity": snapshot.get("severity", item.rule.severity), "scope": item.scope,
              "source_key": item.source.key, "source_name": item.source.name, "source_nature": item.source.nature,
              "asset_key": item.asset.key, "asset_name": item.asset.name,
              "point_key": item.point.key, "point_name": item.point.name, "unit": item.point.unit,
              "condition_active": item.condition_active, "acknowledged": item.acknowledged,
              "status": ("active" if item.condition_active else "cleared") + ("_acknowledged" if item.acknowledged else "_unacknowledged"),
              "trigger_position": item.trigger_position, "last_position": item.last_position,
              "recovered_position": item.recovered_position, "trigger_value": item.trigger_value,
              "peak_value": item.peak_value, "evidence": item.evidence,
              "location_snapshot": item.location_snapshot, "rule_snapshot": item.rule_snapshot,
              "detected_at": item.detected_at, "updated_at": item.updated_at, "recovered_at": item.recovered_at,
              "shelved_until": item.shelved_until if shelved else None,
              "shelved_reason": item.shelved_reason if shelved and private else ""}
    if detail:
        actions = item.actions.select_related("actor")
        result["actions_total"] = actions.count()
        result["actions"] = [{"id": entry.pk, "action": entry.action,
                              "actor": entry.actor.get_username() if entry.actor_id and private else None,
                              "note": entry.note if private else "", "created_at": entry.created_at}
                             for entry in reversed(list(actions.order_by("-id")[:200]))]
        result["operator_details_hidden"] = not private
        result["guidance"] = {**GUIDANCE.get(result["kind"], {"possible_causes": [], "checks": []}), "diagnosis_confirmed": False}
    return result


def _counts(query):
    return query.aggregate(total=Count("id"), active=Count("id", filter=Q(condition_active=True)),
                           unacknowledged=Count("id", filter=Q(acknowledged=False)))


@require_http_methods(["GET"])
def summary(request):
    try:
        from .runtime import monitor_snapshot
        episodes = _filter(request, _visible_episodes(request))
        rules = _filter(request, _visible_rules(request), rules=True)
        sources = _visible_sources(request)
        role = role_for(request.user)
        data = {"counts": _counts(episodes),
                "scopes": {"history": _counts(episodes.exclude(source__nature__in=("live", "replay"))),
                           "replay": _counts(episodes.filter(source__nature="replay")),
                           "live": _counts(episodes.filter(source__nature="live")) if role else None},
                "rules": rules.aggregate(total=Count("id"), enabled=Count("id", filter=Q(enabled=True))),
                "last_evaluated_at": rules.aggregate(value=Max("last_evaluated_at"))["value"],
                "sources": [{"key": source.key, "name": source.name, "nature": source.nature,
                             **({'metadata': {key: source.metadata.get(key) for key in ('replay_of', 'variant', 'notify')}}
                                if source.nature == 'replay' else {})}
                            for source in sources.order_by('key')],
                "assets": [{"source_key": asset.source.key, "key": asset.key, "name": asset.name, "kind": asset.kind}
                           for asset in Asset.objects.filter(source__in=sources).select_related("source").order_by("id")[:2000]],
                "points": [{"source_key": point.source.key, "asset_key": point.asset.key, "key": point.key, "name": point.name, "unit": point.unit}
                           for point in MeasurementPoint.objects.filter(source__in=sources, asset__source__in=sources).select_related("source", "asset").order_by("id")[:5000]],
                "monitor": monitor_snapshot(),
                "permissions": {"can_manage_rules": role == "admin", "can_acknowledge": role in ("operator", "admin"), "can_view_live": bool(role)}}
        return JsonResponse(data)
    except InputError as exc:
        return _error(exc)


@require_http_methods(["GET"])
def episodes(request):
    try:
        limit, offset = _pagination(request)
        query = _filter(request, _visible_episodes(request)).order_by("-detected_at", "-id")
        private = role_for(request.user) is not None
        return JsonResponse({"episodes": [serialize_episode(item, private=private) for item in query[offset:offset + limit]],
                             "total": query.count(), "limit": limit, "offset": offset})
    except InputError as exc:
        return _error(exc)


@require_http_methods(["GET"])
def episode_detail(request, episode_id):
    item = _visible_episodes(request).filter(pk=episode_id).first()
    if item is None:
        return JsonResponse({"error": "episode_not_found"}, status=404)
    return JsonResponse(serialize_episode(item, detail=True, private=role_for(request.user) is not None))


RULE_FIELDS = {"name", "description", "source_key", "point_key", "kind", "severity", "threshold", "clear_threshold", "min_consecutive", "enabled", "expected_revision", "reason"}
DEFINITION_FIELDS = {"point_id", "kind", "threshold", "clear_threshold", "min_consecutive"}


def _reason(data):
    """Optional free-text reason for a rule change; kept in the audit record only (the v2 rule panel requires it)."""
    reason = data.get("reason", "")
    if not isinstance(reason, str) or len(reason.strip()) > 200:
        raise InputError("invalid_reason")
    return reason.strip()


def _rule_input(rule, data, creating=False):
    if set(data) - RULE_FIELDS:
        raise InputError("unknown_rule_fields")
    if creating and not {"name", "source_key", "point_key", "kind"}.issubset(data):
        raise InputError("required_rule_fields")
    if "source_key" in data or "point_key" in data:
        if not all(isinstance(data.get(field), str) and data[field] for field in ("source_key", "point_key")):
            raise InputError("source_and_point_required")
        point = MeasurementPoint.objects.select_related("source", "asset").filter(source__key=data["source_key"], key=data["point_key"]).first()
        if point is None or point.source_id != point.asset.source_id:
            raise InputError("invalid_source_point")
        rule.point = point
    for field in ("name", "description", "kind", "severity"):
        if field in data:
            if not isinstance(data[field], str):
                raise InputError("invalid_" + field)
            value = data[field].strip()
            if len(value) > (2000 if field == "description" else 200):
                raise InputError("invalid_" + field)
            setattr(rule, field, value)
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            raise InputError("invalid_enabled")
        rule.enabled = data["enabled"]
    if "min_consecutive" in data:
        value = data["min_consecutive"]
        if type(value) is not int or not 1 <= value <= 10000:
            raise InputError("invalid_min_consecutive")
        rule.min_consecutive = value
    for field in ("threshold", "clear_threshold"):
        if field in data:
            value = data[field]
            try:
                valid = value is None or (type(value) in (float, int) and math.isfinite(value))
            except OverflowError:
                valid = False
            if not valid:
                raise InputError("invalid_" + field)
            setattr(rule, field, value)
    rule.full_clean()


def _revision(data):
    revision = data.get("expected_revision")
    if type(revision) is not int or revision < 1:
        raise InputError("expected_revision_required")
    return revision


@require_roles("admin")
def create_rule(request):
    try:
        data = _body(request)
        if "expected_revision" in data:
            raise InputError("unexpected_revision")
        reason = _reason(data)
        with transaction.atomic():
            rule = WarningRule()
            _rule_input(rule, data, creating=True)
            rule.save()
            record_event(request.user, "alert.rule.create", str(rule.pk), {"source": rule.point.source.key, "point": rule.point.key, "kind": rule.kind, "revision": rule.revision, "reason": reason})
        return JsonResponse(serialize_rule(rule), status=201)
    except (InputError, ValidationError, RequestDataTooBig, IntegrityError, OperationalError) as exc:
        return _error(exc)


@require_http_methods(["GET", "POST"])
def rules(request):
    if request.method == "POST":
        return create_rule(request)
    try:
        limit, offset = _pagination(request)
        query = _filter(request, _visible_rules(request), rules=True).order_by("id")
        return JsonResponse({"rules": [serialize_rule(item) for item in query[offset:offset + limit]],
                             "total": query.count(), "limit": limit, "offset": offset})
    except InputError as exc:
        return _error(exc)


@require_http_methods(["POST"])
@require_roles("admin")
def update_rule(request, rule_id):
    try:
        data = _body(request)
        revision = _revision(data)
        reason = _reason(data)
        with transaction.atomic():
            rule = WarningRule.objects.select_for_update().select_related("point__source", "point__asset").filter(pk=rule_id).first()
            if rule is None:
                raise InputError("rule_not_found", 404)
            if rule.revision != revision:
                raise InputError("rule_conflict", 409)
            before = {field: getattr(rule, field) for field in DEFINITION_FIELDS}
            _rule_input(rule, data)
            if (rule.last_evaluated_at or rule.last_processed_id or rule.episodes.exists()) and any(getattr(rule, field) != value for field, value in before.items()):
                raise InputError("rule_definition_locked", 409)
            # CAS also protects SQLite, whose select_for_update is a no-op.
            values = {field: getattr(rule, field) for field in ("name", "description", "point_id", "kind", "severity", "threshold", "clear_threshold", "min_consecutive", "enabled")}
            changed = WarningRule.objects.filter(pk=rule.pk, revision=revision).update(**values, revision=revision + 1, updated_at=timezone.now())
            if not changed:
                raise InputError("rule_conflict", 409)
            rule.refresh_from_db()
            record_event(request.user, "alert.rule.update", str(rule.pk), {"revision": rule.revision, "changed_fields": sorted(set(data) - {"expected_revision", "reason"}), "enabled": rule.enabled, "reason": reason})
        return JsonResponse(serialize_rule(rule))
    except (InputError, ValidationError, RequestDataTooBig, IntegrityError, OperationalError) as exc:
        return _error(exc)


@require_http_methods(["POST"])
@require_roles("operator", "admin")
def episode_actions(request, episode_id):
    try:
        data = _body(request)
        if set(data) - {"action", "note", "expected_revision", "hours"}:
            raise InputError("unknown_action_fields")
        revision = _revision(data)
        action, note = data.get("action"), data.get("note", "")
        if action not in ("acknowledge", "note", "shelve", "unshelve"):
            raise InputError("invalid_action")
        # Shelving needs a stated reason and a bounded duration (ISA-18.2 practice); it never clears the condition.
        if not isinstance(note, str) or len(note) > 2000 or (action in ("note", "shelve") and not note.strip()):
            raise InputError("invalid_note")
        hours = data.get("hours")
        if action == "shelve" and (type(hours) is not int or not 1 <= hours <= SHELVE_MAX_HOURS):
            raise InputError("invalid_shelve_hours")
        if action != "shelve" and hours is not None:
            raise InputError("unexpected_hours")
        with transaction.atomic():
            # Do not lock the joined rule: evaluators acquire rule then episode.
            # Locking both here in reverse order would cause MySQL deadlocks.
            item = _visible_episodes(request).select_for_update(of=("self",)).filter(pk=episode_id).first()
            if item is None:
                raise InputError("episode_not_found", 404)
            if item.revision != revision or (action == "acknowledge" and item.acknowledged):
                raise InputError("episode_conflict", 409)
            now = timezone.now()
            if action == "shelve" and not item.condition_active:
                raise InputError("episode_not_active", 409)
            if action == "unshelve" and not (item.shelved_until and item.shelved_until > now):
                raise InputError("episode_not_shelved", 409)
            fields = {"revision": revision + 1, "acknowledged": item.acknowledged or action == "acknowledge", "updated_at": now}
            if action == "shelve":
                fields.update(shelved_until=now + timedelta(hours=hours), shelved_reason=note.strip()[:200])
            elif action == "unshelve":
                fields.update(shelved_until=None, shelved_reason="")
            changed = AlertEpisode.objects.filter(pk=item.pk, revision=revision).update(**fields)
            if not changed:
                raise InputError("episode_conflict", 409)
            AlertAction.objects.create(episode=item, actor=request.user, note=note.strip(),
                                       action={"acknowledge": "ack"}.get(action, action))
            record_event(request.user, "alert." + action, str(item.pk), {"revision": revision + 1, "source": item.source.key, "condition_active": item.condition_active,
                                                                        "note": note.strip(), **({"hours": hours} if action == "shelve" else {})})
            item.refresh_from_db()
        return JsonResponse(serialize_episode(item, detail=True))
    except (InputError, RequestDataTooBig, IntegrityError, OperationalError) as exc:
        return _error(exc)
