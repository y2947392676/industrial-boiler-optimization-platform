import json
from django.db import OperationalError
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from api.pagination import parse_options, filtered, paginate
from .models import Job
from . import service


def response(value, status=200):
    return JsonResponse(value, status=status, json_dumps_params={"ensure_ascii": False, "allow_nan": False})


def body(request):
    value = json.loads(request.body or b"{}")
    if not isinstance(value, dict):
        raise service.JobError("request body must be an object")
    return value


def guarded(view):
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except service.JobError as exc:
            return response({"error": exc.message, "code": exc.code}, exc.status)
        except Job.DoesNotExist:
            return response({"error": "Job not found", "code": "not_found"}, 404)
        except (ValueError, TypeError, OverflowError, UnicodeDecodeError) as exc:
            return response({"error": str(exc), "code": "invalid_request"}, 400)
        except OperationalError:
            return response({"error": "Storage is temporarily busy; retry with the same idempotency key", "code": "storage_busy"}, 503)
    return wrapped


def visible(user, user_role=service._ROLE_UNSET):
    actor_role = service.role(user) if user_role is service._ROLE_UNSET else user_role
    if getattr(user, "is_authenticated", False):
        return Job.objects.all() if actor_role == "admin" else Job.objects.filter(Q(owner=user) | Q(status="succeeded"))
    return Job.objects.filter(status="succeeded")


def submit_request(request, forced_kind=None):
    value = body(request)
    if forced_kind:
        config = dict(value)
        key = config.pop("idempotency_key", None) or request.headers.get("Idempotency-Key")
        kind = forced_kind
    else:
        kind, config = value.get("kind"), value.get("configuration", {})
        key = value.get("idempotency_key") or request.headers.get("Idempotency-Key")
    job, created = service.submit(request.user, kind, config, key)
    return response(service.serialize(job, request.user, detail=True), 202 if job.status in ("queued", "running") else 200)


@require_http_methods(["GET", "POST"])
@guarded
def index(request):
    if request.method == "POST":
        return submit_request(request)
    options = parse_options(request.GET, jobs=True)
    actor_role = service.role(request.user)
    rows, page = paginate(filtered(visible(request.user, actor_role).defer("result"), options), options)
    return response({"jobs": [service.serialize(job, request.user, user_role=actor_role) for job in rows], **page})


@require_http_methods(["GET"])
@guarded
def detail(request, job_id):
    actor_role = service.role(request.user)
    return response(service.serialize(visible(request.user, actor_role).get(pk=job_id), request.user, detail=True, user_role=actor_role))


@require_http_methods(["POST"])
@guarded
def cancel(request, job_id):
    job = service.cancel(request.user, job_id)
    return response(service.serialize(job, request.user), 202 if job.status == "running" else 200)


@require_http_methods(["POST"])
@guarded
def retry(request, job_id):
    value = body(request)
    original = Job.objects.get(pk=job_id)
    job, _ = service.retry(request.user, original, value.get("idempotency_key") or request.headers.get("Idempotency-Key"))
    return response(service.serialize(job, request.user, detail=True), 202 if job.status in ("queued", "running") else 200)
