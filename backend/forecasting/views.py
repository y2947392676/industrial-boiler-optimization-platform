"""Bounded source-aware forecasting APIs and the read-only industrial screen.

Training is queued; neither an HTTP request nor a screen refresh trains a model.
Historical source positions are always separate from platform processing time.
"""
import json
import math
from datetime import timedelta

from django.core.exceptions import RequestDataTooBig, ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Count, Q, Subquery, OuterRef, Prefetch, F
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from alerts.models import AlertEpisode
from alerts.views import serialize_episode as serialize_rule_episode
from industrial.models import Asset, DataSource, MeasurementPoint, Observation
from operations.audit import record_event
from operations.permissions import require_roles, role_for


class InputError(ValueError):
    def __init__(self, code, status=400):
        self.code, self.status = code, status
        super().__init__(code)


def _error(exc):
    if isinstance(exc, InputError):
        return JsonResponse({"error": exc.code}, status=exc.status)
    if isinstance(exc, ValidationError):
        return JsonResponse({"error": "invalid_forecast_task", "field_errors": exc.message_dict if hasattr(exc, "message_dict") else {"__all__": exc.messages}}, status=400)
    if isinstance(exc, RequestDataTooBig):
        return JsonResponse({"error": "payload_too_large"}, status=413)
    if isinstance(exc, OperationalError):
        return JsonResponse({"error": "database_busy"}, status=503)
    return JsonResponse({"error": "write_conflict"}, status=409)


def _body(request):
    if len(request.body) > 32768:
        raise RequestDataTooBig()
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        raise InputError("invalid_json") from None
    if not isinstance(data, dict):
        raise InputError("object_required")
    return data


def _visible_sources(request):
    query = DataSource.objects.all()
    return query if role_for(request.user) else query.exclude(nature=DataSource.Nature.LIVE)


def _visible_points(request):
    sources = _visible_sources(request)
    return MeasurementPoint.objects.filter(source__in=sources, asset__source__in=sources).select_related("source", "asset")


def _pagination(request, default=50):
    try:
        limit, offset = int(request.GET.get("limit", str(default))), int(request.GET.get("offset", "0"))
    except (ValueError, TypeError):
        raise InputError("invalid_pagination") from None
    if not 1 <= limit <= 200 or not 0 <= offset <= 1000000:
        raise InputError("invalid_pagination")
    return limit, offset


def _revision(data):
    revision = data.get("expected_revision")
    if type(revision) is not int or not 1 <= revision <= 2147483647:
        raise InputError("expected_revision_required")
    return revision


def _plant_binding(metadata):
    """Point-key to 3D-part map from the source manifest; only a small map of short strings is passed through."""
    binding = metadata.get("plant_binding") if isinstance(metadata, dict) else None
    if not isinstance(binding, dict) or len(binding) > 200:
        return None
    return {key: value for key, value in binding.items() if isinstance(key, str) and isinstance(value, str)
            and 0 < len(key) <= 80 and 0 < len(value) <= 60} or None


def _source(source):
    interval = source.metadata.get("sampling_interval_s") if isinstance(source.metadata, dict) else None
    interval = interval if type(interval) in (int, float) and math.isfinite(interval) and interval > 0 else None
    metadata = ({key: source.metadata.get(key) for key in ('replay_of', 'variant', 'notify', 'synthetic_faults')}
                if source.nature == 'replay' else {})
    if binding := _plant_binding(source.metadata):
        metadata["plant_binding"] = binding
    return {"key": source.key, "name": source.name, "nature": source.nature, "enabled": source.enabled,
            "metadata": metadata,
            "sample_interval_seconds": interval, "time_semantics": source.metadata.get("time_semantics") if isinstance(source.metadata, dict) else None}


def _location(point):
    return {"source_key": point.source.key, "source_name": point.source.name, "source_nature": point.source.nature,
            "source_enabled": point.source.enabled,
            "replay_of": point.source.metadata.get('replay_of') if point.source.nature == 'replay' else None,
            "asset_key": point.asset.key, "asset_name": point.asset.name,
            "point_key": point.key, "point_name": point.name, "unit": point.unit}


def _point(point):
    return {"id": point.pk, "key": point.key, "name": point.name, **_location(point)}


def _observation(item):
    return {"id": item.pk, "value": item.value, "quality": item.quality,
            "observed_at": item.observed_at, "sample_index": item.sample_index,
            "raw_time": item.raw_time, "received_at": item.received_at}


def _freshness(source, latest, *, timeout=60, now=None):
    now = now or timezone.now()
    age = None
    if latest and latest.observed_at:
        age = (now - latest.observed_at).total_seconds()
    status = "paused" if not source.enabled else "no_data"
    if source.enabled and latest:
        status = "historical" if source.nature == DataSource.Nature.PUBLIC_MEASURED else "simulated" if source.nature == DataSource.Nature.SIMULATED else "clock_skew" if age is not None and age < -5 else "fresh" if age is not None and age <= timeout else "stale"
    if source.nature == DataSource.Nature.REPLAY:
        end = source.metadata.get('play_end')
        finished = (latest is not None and type(end) is int and latest.sample_index is not None
                    and latest.sample_index >= end - 1)
        received_age = (now - latest.received_at).total_seconds() if latest else None
        status = ('replay_finished' if finished else 'replaying'
                  if source.enabled and received_age is not None and 0 <= received_age <= 10 else 'replay_paused')
    return {"status": status, "latest_observed_at": latest.observed_at if latest else None,
            "latest_received_at": latest.received_at if latest else None,
            "latest_raw_time": latest.raw_time if latest else None,
            "latest_sample_index": latest.sample_index if latest else None,
            "age_seconds": age if source.nature == DataSource.Nature.LIVE else None,
            "timeout_seconds": timeout if source.nature == DataSource.Nature.LIVE else None}


def _runtime():
    from alerts.runtime import monitor_snapshot
    try:
        from .runtime import trainer_snapshot
        trainer = trainer_snapshot()
    except ImportError:
        trainer = {"status": "unavailable", "heartbeat_at": None, "error_code": "trainer_unavailable"}
    return {"monitor": monitor_snapshot(), "trainer": trainer}


def _counts(query, forecast=False):
    fields = {"total": Count("id"), "active": Count("id", filter=Q(condition_active=True))}
    if not forecast:
        fields["unacknowledged"] = Count("id", filter=Q(acknowledged=False))
    return query.aggregate(**fields)


def _visible_tasks(request):
    from .models import ForecastTask, ForecastRun, TrainingJob
    points = _visible_points(request)
    # Latest runs are not prefetched here: a sliced Prefetch becomes a window
    # function over the whole ForecastRun table (thousands of rows with JSON
    # columns), which took 3–8 s per request on MySQL. serialize_task() reads the
    # newest run per task with an indexed task_id + id lookup instead.
    return ForecastTask.objects.filter(point__in=points).select_related("point__source", "point__asset", "current_model").prefetch_related(
        Prefetch("training_jobs", queryset=TrainingJob.objects.order_by("-id")[:1], to_attr="_latest_training_jobs"))


def serialize_model(item):
    if item is None:
        return None
    # Parameters contain the fitted arrays and are not needed in operator APIs.
    return {"id": item.pk, "revision": item.revision, "algorithm": item.algorithm,
            "report": item.report, "threshold": item.threshold, "interval_widths": item.interval_widths,
            "cadence_seconds": item.cadence_seconds, "training_position": item.training_position,
            "data_position": item.data_position, "created_at": item.created_at}


def serialize_run(item, task=None, detail=True):
    if item is None:
        return None
    task = task or item.task
    result = {"id": item.pk, "task_id": item.task_id, "task_name": task.name, **_location(task.point),
              "model_id": item.model_id, "model_revision": item.model.revision if item.model_id else None,
              "model_algorithm": item.model.algorithm if item.model_id else None,
              "is_current_model": bool(item.model_id and item.model_id == task.current_model_id and item.model.revision == task.revision),
              "checked_at": item.checked_at, "status": item.status, "scope": item.scope,
              "data_position": item.data_position, "actual": item.actual, "predicted": item.predicted,
              "residual": item.residual, "threshold": item.threshold, "anomalous": item.anomalous, "evidence": item.evidence}
    if detail:
        result["forecast"] = item.forecast
    return result


def serialize_task(item, detail=False):
    jobs = item._latest_training_jobs if hasattr(item, "_latest_training_jobs") else list(item.training_jobs.order_by("-id")[:1])
    checks = item._latest_runs if hasattr(item, "_latest_runs") else list(item.runs.select_related("model").order_by("-id")[:1])
    job = jobs[0] if jobs else None
    current_job = job if job and job.revision == item.revision else None
    result = {"id": item.pk, "revision": item.revision, "name": item.name, **_location(item.point),
              "enabled": item.enabled, "horizon_samples": item.horizon_samples, "window_samples": item.window_samples,
              "lag_samples": item.lag_samples, "check_interval_seconds": item.check_interval_seconds,
              "retrain_interval_seconds": item.retrain_interval_seconds, "min_consecutive": item.min_consecutive,
              "anomaly_quantile": item.anomaly_quantile, "current_model_id": item.current_model_id,
              "latest_model": serialize_model(item.current_model),
              "train_status": current_job.status if current_job else "not_trained",
              "latest_training": {"id": job.pk, "revision": job.revision, "status": job.status,
                                  "error_code": job.error_code or None, "requested_at": job.requested_at,
                                  "started_at": job.started_at, "finished_at": job.finished_at} if job else None,
              "latest_run": serialize_run(checks[0], task=item, detail=detail) if checks else None,
              "last_checked_at": item.last_checked_at, "next_check_at": item.next_check_at,
              "last_observation_id": item.last_observation_id,
              "sample_interval_seconds": _source(item.point.source)["sample_interval_seconds"],
              "created_at": item.created_at, "updated_at": item.updated_at}
    if detail:
        saved = item._latest_forecast_runs if hasattr(item, "_latest_forecast_runs") else list(item.runs.filter(
            model_id=item.current_model_id, model__revision=item.revision).exclude(forecast=[]).select_related("model").order_by("-id")[:1])
        result["latest_forecast_run"] = serialize_run(saved[0], task=item, detail=True) if saved else None
    return result


def serialize_forecast_episode(item):
    def evidence_run(run):
        if run is None:
            return None
        return {"id": run.pk, "model_id": run.model_id,
                "model_revision": run.model.revision if run.model_id else None,
                "actual": run.actual, "predicted": run.predicted, "residual": run.residual,
                "threshold": run.threshold, "status": run.status, "scope": run.scope,
                "checked_at": run.checked_at, "data_position": run.data_position}
    return {"id": item.pk, "task_id": item.task_id, "task_name": item.task.name,
            **_location(item.point), "condition_active": item.condition_active,
            "scope": item.trigger_run.scope, "kind": "prediction_deviation",
            "trigger_run_id": item.trigger_run_id, "last_run_id": item.last_run_id,
            "recovered_run_id": item.recovered_run_id,
            "trigger_position": item.trigger_run.data_position, "last_position": item.last_run.data_position,
            "recovered_position": item.recovered_run.data_position if item.recovered_run_id else None,
            "trigger_run": evidence_run(item.trigger_run), "last_run": evidence_run(item.last_run),
            "recovered_run": evidence_run(item.recovered_run) if item.recovered_run_id else None,
            "recovery_semantics": "prediction_residual_within_model_threshold",
            "detected_at": item.detected_at, "recovered_at": item.recovered_at, "evidence": item.evidence,
            "diagnosis_confirmed": False}


def _task_counts(query):
    from .models import TrainingJob
    aggregate = query.aggregate(tasks=Count("id"), enabled_tasks=Count("id", filter=Q(enabled=True)),
                                model_ready=Count("id", filter=Q(current_model__isnull=False, current_model__revision=F("revision"))))
    aggregate["training"] = TrainingJob.objects.filter(task__in=query, revision=F("task__revision"), status__in=("queued", "running")).values("task_id").distinct().count()
    return aggregate


def _filter(request, query, prefix="point__"):
    for key in ("source", "asset", "point"):
        value = request.GET.get(key)
        if value:
            if not isinstance(value, str) or len(value) > 80:
                raise InputError("invalid_" + key)
            field = prefix + "key" if key == "point" else prefix + key + "__key"
            query = query.filter(**{field: value})
    return query


TASK_FIELDS = {"name", "source_key", "point_key", "enabled", "horizon_samples", "window_samples", "lag_samples",
               "check_interval_seconds", "retrain_interval_seconds", "min_consecutive", "anomaly_quantile", "expected_revision"}
INTEGER_FIELDS = {"horizon_samples": (1, 60), "window_samples": (240, 12000), "lag_samples": (3, 60),
                  "check_interval_seconds": (5, 86400), "retrain_interval_seconds": (60, 2592000), "min_consecutive": (1, 100)}


def _enqueue(task_id):
    from .training import request_training as enqueue_training
    try:
        return enqueue_training(task_id)
    except ValueError as exc:
        if str(exc) == "task_disabled":
            raise InputError("task_or_source_paused", 409) from None
        raise


def _task_input(item, data, creating=False):
    if set(data) - TASK_FIELDS:
        raise InputError("unknown_task_fields")
    if creating:
        if not {"name", "source_key", "point_key"}.issubset(data):
            raise InputError("required_task_fields")
        if "expected_revision" in data:
            raise InputError("unexpected_revision")
    if "source_key" in data or "point_key" in data:
        if not all(isinstance(data.get(key), str) and 0 < len(data[key]) <= 80 for key in ("source_key", "point_key")):
            raise InputError("source_and_point_required")
        point = MeasurementPoint.objects.select_related("source", "asset").filter(source__key=data["source_key"], key=data["point_key"]).first()
        if point is None or point.source_id != point.asset.source_id:
            raise InputError("invalid_source_point")
        if not creating and item.point_id != point.pk:
            raise InputError("task_point_locked", 409)
        item.point = point
    if "name" in data:
        if not isinstance(data["name"], str) or not data["name"].strip() or len(data["name"].strip()) > 200:
            raise InputError("invalid_name")
        item.name = data["name"].strip()
    if "enabled" in data:
        if type(data["enabled"]) is not bool:
            raise InputError("invalid_enabled")
        item.enabled = data["enabled"]
    for field, bounds in INTEGER_FIELDS.items():
        if field in data:
            value = data[field]
            if type(value) is not int or not bounds[0] <= value <= bounds[1]:
                raise InputError("invalid_" + field)
            setattr(item, field, value)
    if "anomaly_quantile" in data:
        value = data["anomaly_quantile"]
        try:
            valid = type(value) in (float, int) and math.isfinite(value) and .9 <= value <= .999
        except OverflowError:
            valid = False
        if not valid:
            raise InputError("invalid_anomaly_quantile")
        item.anomaly_quantile = value
    item.full_clean()


@require_http_methods(["GET"])
def summary(request):
    try:
        query = _filter(request, _visible_tasks(request))
        role = role_for(request.user)
        return JsonResponse({"counts": _task_counts(query), "sources": [_source(item) for item in _visible_sources(request).order_by("key")[:200]],
                             "points": [_point(item) for item in _visible_points(request).order_by("id")[:5000]],
                             "tasks": [serialize_task(item) for item in query.order_by("id")[:200]],
                             "tasks_truncated": query.count() > 200,
                             "permissions": {"can_manage_tasks": role == "admin", "can_train": role == "admin", "can_view_live": bool(role)},
                             **_runtime()})
    except (InputError, OperationalError) as exc:
        return _error(exc)


@require_roles("admin")
def create_task(request):
    try:
        from .models import ForecastTask
        data = _body(request)
        with transaction.atomic():
            item = ForecastTask()
            _task_input(item, data, creating=True)
            item.save()
            if item.enabled and item.point.source.enabled:
                _enqueue(item.pk)
            record_event(request.user, "forecast.task.create", str(item.pk), {"source": item.point.source.key, "point": item.point.key, "revision": item.revision})
        item = _visible_tasks(request).get(pk=item.pk)
        return JsonResponse(serialize_task(item, detail=True), status=201)
    except (InputError, ValidationError, RequestDataTooBig, IntegrityError, OperationalError) as exc:
        return _error(exc)


@require_http_methods(["GET", "POST"])
def tasks(request):
    if request.method == "POST":
        return create_task(request)
    try:
        limit, offset = _pagination(request)
        query = _filter(request, _visible_tasks(request)).order_by("id")
        return JsonResponse({"tasks": [serialize_task(item) for item in query[offset:offset + limit]], "total": query.count(), "limit": limit, "offset": offset})
    except (InputError, OperationalError) as exc:
        return _error(exc)


@require_roles("admin")
def update_task(request, task_id):
    try:
        from .models import ForecastTask, TrainingJob
        data = _body(request)
        revision = _revision(data)
        with transaction.atomic():
            item = ForecastTask.objects.select_for_update().select_related("point__source", "point__asset").filter(pk=task_id).first()
            if item is None:
                raise InputError("task_not_found", 404)
            if item.revision != revision:
                raise InputError("task_conflict", 409)
            _task_input(item, data)
            fields = ("name", "enabled", *INTEGER_FIELDS, "anomaly_quantile")
            values = {field: getattr(item, field) for field in fields}
            now = timezone.now()
            changed = ForecastTask.objects.filter(pk=item.pk, revision=revision).update(**values, revision=revision + 1,
                current_model=None, next_check_at=None, candidate_count=0, updated_at=now)
            if not changed:
                raise InputError("task_conflict", 409)
            TrainingJob.objects.filter(task=item, status="queued").update(status="superseded", finished_at=now)
            if item.enabled and item.point.source.enabled:
                _enqueue(item.pk)
            record_event(request.user, "forecast.task.update", str(item.pk), {"revision": revision + 1, "changed_fields": sorted(set(data) - {"expected_revision"}), "enabled": item.enabled})
        return JsonResponse(serialize_task(_visible_tasks(request).get(pk=item.pk), detail=True))
    except (InputError, ValidationError, RequestDataTooBig, IntegrityError, OperationalError) as exc:
        return _error(exc)


@require_http_methods(["GET", "POST"])
def task_detail(request, task_id):
    if request.method == "POST":
        return update_task(request, task_id)
    try:
        item = _visible_tasks(request).filter(pk=task_id).first()
        if item is None:
            raise InputError("task_not_found", 404)
        data = serialize_task(item, detail=True)
        data["model_history"] = [serialize_model(model) for model in item.models.order_by("-id")[:20]]
        data["runs_total"] = item.runs.count()
        return JsonResponse(data)
    except (InputError, OperationalError) as exc:
        return _error(exc)


@require_http_methods(["POST"])
@require_roles("admin")
def request_training(request, task_id):
    try:
        from .models import ForecastTask
        data = _body(request)
        if set(data) - {"expected_revision"}:
            raise InputError("unknown_training_fields")
        revision = _revision(data)
        with transaction.atomic():
            item = ForecastTask.objects.select_for_update().select_related("point__source").filter(pk=task_id).first()
            if item is None:
                raise InputError("task_not_found", 404)
            if item.revision != revision:
                raise InputError("task_conflict", 409)
            if not item.enabled:
                raise InputError("task_disabled", 409)
            if not item.point.source.enabled:
                raise InputError("source_paused", 409)
            job, created = _enqueue(item.pk)
            if not created:
                raise InputError("training_already_queued", 409)
            record_event(request.user, "forecast.train.request", str(item.pk), {"revision": revision, "job_id": job.pk})
        return JsonResponse(serialize_task(_visible_tasks(request).get(pk=item.pk), detail=True), status=202)
    except (InputError, RequestDataTooBig, IntegrityError, OperationalError) as exc:
        return _error(exc)


def _task_filter(request, query):
    value = request.GET.get("task")
    if value is not None:
        try:
            task_id = int(value)
        except (ValueError, TypeError):
            raise InputError("invalid_task") from None
        if not 1 <= task_id <= 9223372036854775807:
            raise InputError("invalid_task")
        query = query.filter(task_id=task_id)
    return query


@require_http_methods(["GET"])
def runs(request):
    try:
        from .models import ForecastRun
        limit, offset = _pagination(request)
        # Materialize visible task ids first; MySQL evaluates the nested task subquery per run row.
        visible_task_ids = list(_visible_tasks(request).values_list("id", flat=True))
        query = _task_filter(request, _filter(request, ForecastRun.objects.filter(task_id__in=visible_task_ids), prefix="task__point__"))
        # Page by id first (narrow sort), then load the JSON-heavy rows by primary key.
        page_ids = list(query.order_by("-id").values_list("id", flat=True)[offset:offset + limit])
        rows = ForecastRun.objects.select_related("task__point__source", "task__point__asset", "model").in_bulk(page_ids)
        return JsonResponse({"runs": [serialize_run(rows[run_id]) for run_id in page_ids if run_id in rows], "total": query.count(), "limit": limit, "offset": offset})
    except (InputError, OperationalError) as exc:
        return _error(exc)


@require_http_methods(["GET"])
def episodes(request):
    try:
        from .models import ForecastEpisode
        limit, offset = _pagination(request)
        query = ForecastEpisode.objects.filter(task__in=_visible_tasks(request), source__in=_visible_sources(request), point__in=_visible_points(request))
        query = _task_filter(request, _filter(request, query))
        active = request.GET.get("condition_active")
        if active is not None:
            if active not in ("true", "false"):
                raise InputError("invalid_condition_active")
            query = query.filter(condition_active=active == "true")
        query = query.select_related("task", "point__source", "point__asset", "trigger_run__model", "last_run__model", "recovered_run__model").order_by("-id")
        return JsonResponse({"episodes": [serialize_forecast_episode(item) for item in query[offset:offset + limit]], "total": query.count(), "limit": limit, "offset": offset})
    except (InputError, OperationalError) as exc:
        return _error(exc)


@require_http_methods(["GET"])
def episode_detail(request, episode_id):
    """Open one saved event on an ordinary page with the list's visibility rules."""
    from .models import ForecastEpisode
    query = ForecastEpisode.objects.filter(task__in=_visible_tasks(request), source__in=_visible_sources(request), point__in=_visible_points(request))
    item = query.select_related("task", "point__source", "point__asset", "trigger_run__model", "last_run__model", "recovered_run__model").filter(pk=episode_id).first()
    if item is None:
        return JsonResponse({"error": "episode_not_found"}, status=404)
    return JsonResponse(serialize_forecast_episode(item))


def _newest_observations(point_id, ordering, limit):
    """The first `limit` observations of one point in `ordering`, without a full-table sort.

    The (point, sample_index) / (point, observed_at) indexes cover only the leading
    sort key, so ORDER BY over all three keys made MySQL sort every row of the point
    (86 400 per public point). Read the leading key from the index first, then sort
    only the rows at or above the limit-th value; ties at the threshold are kept, so
    the result equals the plain ORDER BY ... LIMIT query.
    """
    lead = ordering[0].lstrip("-")
    rows = Observation.objects.filter(point_id=point_id)
    keys = list(rows.filter(**{f"{lead}__isnull": False}).order_by(f"-{lead}").values_list(lead, flat=True)[:limit])
    if len(keys) < limit:
        return list(rows.order_by(*ordering)[:limit])
    return list(rows.filter(**{f"{lead}__gte": keys[-1]}).order_by(*ordering)[:limit])


def _latest_forecast_run(task_rows, scan=50):
    """Newest saved forecast of each task's current model, newest overall.

    Only narrow id columns are ordered in SQL; a single ORDER BY over the JSON-heavy
    ForecastRun rows with an IN list made MySQL file-sort the whole table (~4 s).
    """
    from .models import ForecastRun
    best = None
    for task in task_rows:
        if not task.current_model_id:
            continue
        ids = list(ForecastRun.objects.filter(task_id=task.pk, model_id=task.current_model_id).order_by("-id").values_list("id", flat=True)[:scan])
        for run_id in ids:
            if best is not None and run_id <= best.pk:
                break
            run = ForecastRun.objects.select_related("task__point__source", "task__point__asset", "model").filter(pk=run_id).first()
            if run and run.forecast and run.model and run.model.revision == task.revision:
                best = run
                break
    return best


def _screen_replay(source, latest):
    if source.nature != 'replay':
        return None
    from replay.storage import directory, read_json
    try:
        state = read_json(directory(source.key) / 'status.json')
        if not isinstance(state, dict):
            return None
        truth = read_json(directory(source.key) / 'ground_truth.json', {})
        cursor = latest.sample_index if latest else -1
        active = [{key: fault.get(key) for key in ('id', 'type', 'point_key', 'start_index', 'end_index',
                                                   'start_raw_time', 'end_raw_time')}
                  for fault in truth.get('faults', []) + truth.get('injections', [])
                  if type(fault.get('start_index')) is int and fault['start_index'] <= cursor]
        return {**{key: source.metadata.get(key) for key in ('variant', 'play_start', 'play_end', 'synthetic_faults', 'plan_id', 'notify')},
                **{key: state.get(key) for key in ('state', 'speed', 'updated_at')}, 'injections': active}
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _prediction_history(task_rows, point_id):
    from .models import ForecastRun
    selected = next((task for task in task_rows if task.point_id == point_id and task.enabled and task.current_model_id), None)
    if selected is None:
        return []
    ids = list(ForecastRun.objects.filter(task_id=selected.pk, model_id=selected.current_model_id,
                                         status__in=('normal', 'anomaly')).order_by('-id').values_list('id', flat=True)[:120])
    rows = ForecastRun.objects.filter(pk__in=ids).order_by('id').values(
        'data_position', 'actual', 'predicted', 'residual', 'threshold', 'anomalous')
    return [{**{key: row['data_position'].get(key) for key in ('sample_index', 'raw_time')},
             **{key: row[key] for key in ('actual', 'predicted', 'residual', 'threshold', 'anomalous')}} for row in rows]


def _active_replay_source(visible_sources, now):
    best = None
    for candidate in visible_sources.filter(nature='replay', enabled=True).order_by('-id')[:200]:
        newest = Observation.objects.filter(point__source=candidate).order_by('-id').values('received_at').first()
        if newest and 0 <= (now-newest['received_at']).total_seconds() <= 60:
            if best is None or newest['received_at'] > best[0]:
                best = (newest['received_at'], candidate)
    return best[1] if best else None


@require_http_methods(["GET"])
def screen(request):
    """A source-scoped snapshot; at most 80 point cards and 200 chart values."""
    try:
        visible_sources = _visible_sources(request)
        source_key, point_key = request.GET.get("source"), request.GET.get("point")
        if any(value is not None and (not isinstance(value, str) or not value or len(value) > 80) for value in (source_key, point_key)):
            raise InputError("invalid_screen_selection")
        if source_key:
            source = visible_sources.filter(key=source_key).first()
            if source is None:
                raise InputError("source_not_found", 404)
        else:
            task = _visible_tasks(request).filter(enabled=True, point__source__enabled=True).order_by("id").first()
            source = _active_replay_source(visible_sources, timezone.now())
            if source is None:
                source = task.point.source if task else visible_sources.filter(enabled=True).order_by("key").first() or visible_sources.order_by("key").first()
        now = timezone.now()
        directory = [_source(entry) for entry in visible_sources.order_by("key")[:200]]
        if source is None:
            return JsonResponse({"generated_at": now, "source": None, "sources": directory,
                                 "assets": [], "points": [], "selected_point": None, "counts": None,
                                 "tasks": [], "series": [], "forecast": None, "episodes": [], "forecast_episodes": [],
                                 "freshness": {"status": "no_data"}, **_runtime()})
        all_points = _visible_points(request).filter(source=source)
        source_tasks = _visible_tasks(request).filter(point__source=source)
        if point_key:
            selected = all_points.filter(key=point_key).first()
            if selected is None:
                raise InputError("point_not_found", 404)
        else:
            task = source_tasks.filter(enabled=True).order_by("id").first()
            ready = source_tasks.filter(enabled=True, current_model__isnull=False).order_by("id").first()
            selected = ready.point if ready else task.point if task else all_points.order_by("id").first()

        # One correlated index lookup per point, then one bounded bulk fetch.
        # Source position takes precedence over receipt time for late backfills.
        ordering = ("-observed_at", "-sample_index", "-id") if source.nature == "live" else ("-sample_index", "-observed_at", "-id")
        point_rows = list(all_points.order_by("id")[:80])
        latest = {}
        for point in point_rows:
            newest = _newest_observations(point.pk, ordering, 1)
            if newest:
                latest[point.pk] = newest[0]
        task_rows = list(source_tasks.order_by("id")[:200])
        interval = _source(source)["sample_interval_seconds"]
        timeout = max(60, 3 * interval) if interval else 60
        cards = []
        for point in point_rows:
            measurement = latest.get(point.pk)
            cards.append({**_point(point), "latest_observation": _observation(measurement) if measurement else None,
                          "freshness": _freshness(source, measurement, timeout=timeout, now=now)})
        selected_latest = None
        series, latest_run = [], None
        if selected:
            observations = _newest_observations(selected.pk, ordering, 200)
            selected_latest = observations[0] if observations else None
            series = [_observation(item) for item in reversed(observations)]
            from .models import ForecastRun
            latest_run = _latest_forecast_run([item for item in task_rows if item.point_id == selected.pk])
        rule_episodes = AlertEpisode.objects.filter(source=source, asset__source=source, point__in=all_points).select_related("source", "asset", "point", "rule")
        from .models import ForecastEpisode
        forecast_episodes = ForecastEpisode.objects.filter(task__in=source_tasks, source=source, point__in=all_points).select_related("task", "point__source", "point__asset", "trigger_run__model", "last_run__model", "recovered_run__model")
        return JsonResponse({"generated_at": now, "source": _source(source), "sources": directory,
                             "assets": [{"key": item.key, "name": item.name, "kind": item.kind} for item in Asset.objects.filter(source=source).order_by("id")[:200]],
                             "points": cards, "points_truncated": all_points.count() > 80,
                             "selected_point": _point(selected) if selected else None,
                             "counts": {"assets": Asset.objects.filter(source=source).count(), "points": all_points.count(),
                                        **_task_counts(source_tasks), "rule_alerts": _counts(rule_episodes), "forecast_alerts": _counts(forecast_episodes, forecast=True)},
                             "tasks": [serialize_task(item) for item in task_rows], "series": series,
                             "forecast": serialize_run(latest_run) if latest_run else None,
                             "prediction_history": _prediction_history(task_rows, selected.pk) if selected else [],
                             "replay": _screen_replay(source, selected_latest),
                             "episodes": [serialize_rule_episode(item, private=role_for(request.user) is not None) for item in rule_episodes.order_by("-id")[:30]],
                             "forecast_episodes": [serialize_forecast_episode(item) for item in forecast_episodes.order_by("-id")[:30]],
                             "freshness": _freshness(source, selected_latest, timeout=timeout, now=now), **_runtime()})
    except (InputError, OperationalError) as exc:
        return _error(exc)

