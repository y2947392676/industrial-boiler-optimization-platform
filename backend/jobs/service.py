"""Validated queue admission and atomic finalization; no process calculation here."""
import hashlib
import json
import math
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from api import engine
from api.models import Experiment
from .models import Job, WorkerState

TERMINAL = {"succeeded", "failed", "cancelled", "interrupted", "timed_out"}
RETRYABLE = TERMINAL - {"succeeded"}
_ROLE_UNSET = object()


class JobError(Exception):
    def __init__(self, message, status=400, code="invalid_request"):
        self.message, self.status, self.code = message, status, code
        super().__init__(message)


def audit(user, action, job, details=None):
    from operations.audit import record_event
    record_event(user, action, str(job.id), details or {})


def role(user):
    from operations.permissions import role_for
    return role_for(user)


def may_submit(user, user_role=_ROLE_UNSET):
    actor_role = role(user) if user_role is _ROLE_UNSET else user_role
    return bool(user and user.is_authenticated and user.is_active and actor_role in ("operator", "admin"))


def may_manage(user, job, user_role=_ROLE_UNSET):
    actor_role = role(user) if user_role is _ROLE_UNSET else user_role
    return may_submit(user, actor_role) and (user.pk == job.owner_id or actor_role == "admin")


def validate(kind, config):
    if not isinstance(config, dict):
        raise JobError("configuration must be an object")
    try:
        json.dumps(config, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise JobError("configuration must contain finite JSON data")
    if kind == "optimization":
        if set(config) - {"demand", "strategy"}:
            raise JobError("unknown optimization configuration fields")
        raw = config.get("demand", 46)
        if isinstance(raw, bool):
            raise JobError("demand must be a number")
        demand = float(raw)
        strategy = config.get("strategy", "balanced")
        if not math.isfinite(demand) or not 1 <= demand <= 110 or strategy not in engine.STRATEGIES:
            raise JobError("demand must be 1..110 and strategy must be balanced, economy or tracking")
        return {"demand": demand, "strategy": strategy}
    if kind != "simulation":
        raise JobError("kind must be simulation or optimization")
    allowed = {"scenario", "strategy", "demand_scale", "seed", "horizon", "predictor", "selected_loads", "selection_context", "controller_mode", "sensor_profile", "plan"}
    if set(config) - allowed:
        raise JobError("unknown simulation configuration fields")
    for field in ("seed", "horizon"):
        if field in config and (isinstance(config[field], bool) or not isinstance(config[field], int)):
            raise JobError(f"{field} must be an integer")
    if isinstance(config.get("demand_scale"), bool):
        raise JobError("demand_scale must be a number")
    mode = config.get("controller_mode", "standard")
    sensor = config.get("sensor_profile", "nominal")
    if mode not in ("standard", "estimated_sequence") or sensor not in ("nominal", "degraded"):
        raise JobError("invalid controller_mode or sensor_profile")
    normalized = engine.validate_configuration(config)
    if mode == "standard" and sensor != "nominal":
        raise JobError("degraded measurements require estimated_sequence mode")
    if mode == "estimated_sequence" and (normalized["predictor"] not in ("auto", "physics") or normalized["horizon"] > 120):
        raise JobError("estimated_sequence requires auto/physics predictor and duration at most 120 minutes")
    if normalized["scenario"] == "plan" and mode != "standard":
        raise JobError("scenario plan is available in standard mode only")
    return {**normalized, "controller_mode": mode, "sensor_profile": sensor}


def queue_lock():
    # Write FIRST: this serializes SQLite admission too, unlike SELECT FOR UPDATE.
    if not WorkerState.objects.filter(pk=1).update(revision=F("revision") + 1):
        WorkerState.objects.create(pk=1)


def submit(user, kind, configuration, key, retry_of=None):
    if not may_submit(user):
        raise JobError("operator or admin role required", 403 if getattr(user, "is_authenticated", False) else 401, "permission_denied")
    if not isinstance(key, str) or not 1 <= len(key.strip()) <= 128:
        raise JobError("idempotency_key must be a nonempty string of at most 128 characters")
    key = key.strip()
    try:
        configuration = validate(kind, configuration)
    except (ValueError, TypeError, OverflowError) as exc:
        raise JobError(str(exc))
    canonical = json.dumps({"kind": kind, "configuration": configuration, "retry_of": str(retry_of.id) if retry_of else None}, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    with transaction.atomic():
        queue_lock()
        existing = Job.objects.filter(owner=user, idempotency_key=key).first()
        if existing:
            if existing.payload_sha256 != digest:
                raise JobError("idempotency key already belongs to a different payload", 409, "idempotency_conflict")
            return existing, False
        if Job.objects.filter(status__in=["queued", "running"]).count() >= getattr(settings, "JOB_QUEUE_LIMIT", 8):
            raise JobError("job queue is full; try again after a task completes", 429, "queue_full")
        job = Job.objects.create(owner=user, kind=kind, configuration=configuration, idempotency_key=key, payload_sha256=digest, retry_of=retry_of, timeout_seconds=getattr(settings, "JOB_TIMEOUT_SECONDS", 180))
        audit(user, "job.retry" if retry_of else "job.submit", job, {"kind": kind, "retry_of": str(retry_of.id) if retry_of else None})
        return job, True


def cancel(user, job_id):
    with transaction.atomic():
        queue_lock()
        job = Job.objects.get(pk=job_id)
        if not may_manage(user, job):
            raise JobError("only the owner or an admin may cancel this job", 403, "permission_denied")
        if job.status in TERMINAL:
            return job
        job.cancel_requested = True
        if job.status == "queued":
            job.status, job.finished_at = "cancelled", timezone.now()
        job.save(update_fields=["cancel_requested", "status", "finished_at"])
        audit(user, "job.cancel_requested", job)
        return job


def retry(user, original, key):
    if not may_manage(user, original):
        raise JobError("only the owner or an admin may retry this job", 403, "permission_denied")
    if original.status not in RETRYABLE:
        raise JobError("only a failed, cancelled, interrupted or timed-out job can be retried", 409, "not_retryable")
    return submit(user, original.kind, original.configuration, key, retry_of=original)


def finish(job_id, token, status, result=None, error=None):
    """Exactly one experiment and terminal transition, guarded by the worker lease."""
    with transaction.atomic():
        queue_lock()
        job = Job.objects.get(pk=job_id)
        if job.status != "running" or job.worker_token != token:
            return False
        if job.cancel_requested:
            status, result, error = "cancelled", None, None
        if status == "succeeded":
            if not isinstance(result, dict):
                raise ValueError("worker result is not an object")
            json.dumps(result, allow_nan=False)
            if job.kind == "simulation":
                for field in ("configuration", "kpis", "metadata", "timesteps"):
                    if field not in result:
                        raise ValueError("worker result is missing " + field)
                entry = Experiment.objects.create(configuration=result["configuration"], kpis=result["kpis"], metadata=result["metadata"], result=result)
                result["experiment_id"] = entry.pk
                entry.result = result
                entry.save(update_fields=["result"])
                job.experiment = entry
            job.result = result
        job.status, job.error, job.finished_at, job.child_pid = status, error, timezone.now(), None
        job.save(update_fields=["status", "error", "finished_at", "child_pid", "result", "experiment"])
        audit(job.owner, "job." + status, job, {"experiment_id": job.experiment_id, "error": error})
        return True


def serialize(job, user, detail=False, user_role=_ROLE_UNSET):
    can_manage = may_manage(user, job, user_role)
    value = {"id": str(job.id), "kind": job.kind, "status": job.status,
             "created_at": job.created_at.isoformat(), "started_at": job.started_at.isoformat() if job.started_at else None,
             "finished_at": job.finished_at.isoformat() if job.finished_at else None,
             "experiment_id": job.experiment_id, "error": job.error,
             "can_cancel": can_manage and job.status in ("queued", "running") and not job.cancel_requested,
             "can_retry": can_manage and job.status in RETRYABLE,
             "cancel_requested": job.cancel_requested, "configuration": job.configuration,
             "retry_of": str(job.retry_of_id) if job.retry_of_id else None, "timeout_seconds": job.timeout_seconds}
    if detail and job.status == "succeeded":
        value["result"] = job.result
    return value
