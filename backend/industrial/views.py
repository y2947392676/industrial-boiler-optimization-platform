import hashlib
import hmac
import json
from django.core.exceptions import RequestDataTooBig
from django.db import connection
from django.db.models import Count, Max, Min, Q
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from operations.permissions import role_for
from .models import DataSource, MeasurementPoint, Observation
from . import display_names


@require_http_methods(["GET"])
def sources(request):
    rows = []
    accessible = DataSource.objects.all()
    if role_for(request.user) is None:
        accessible = accessible.exclude(nature=DataSource.Nature.LIVE)
    counts = dict(Observation.objects.filter(point__source__in=accessible).values("point__source_id").annotate(n=Count("id")).values_list("point__source_id", "n"))
    for source in accessible.order_by("key"):
        rows.append({"key": source.key, "name": source.name, "nature": source.nature,
                     "origin_url": source.origin_url, "license": source.license,
                     "description": source.description, "metadata": source.metadata,
                     "enabled": source.enabled, "asset_count": source.assets.count(),
                     "point_count": source.points.count(), "observation_count": counts.get(source.pk, 0),
                     # English and Russian names of the public sources' imported names (display_names.json).
                     "display_names": display_names.for_source(source)})
    return JsonResponse({"sources": rows, "database": {"vendor": connection.vendor, "status": "ready"}})


@require_http_methods(["GET"])
def points(request):
    source_key = request.GET.get("source")
    if not source_key:
        return JsonResponse({"error": "source_required"}, status=400)
    if role_for(request.user) is None and DataSource.objects.filter(key=source_key, nature=DataSource.Nature.LIVE).exists():
        return JsonResponse({"error": "authentication_required"}, status=401)
    rows = MeasurementPoint.objects.filter(source__key=source_key).select_related("asset", "source").order_by("id")
    return JsonResponse({"points": [{"key": point.key, "name": point.name, "unit": point.unit,
                                     "description": point.description, "asset_key": point.asset.key,
                                     "source_key": point.source.key} for point in rows]})


@require_http_methods(["GET"])
def observations(request):
    source_key, point_key = request.GET.get("source"), request.GET.get("point")
    if not source_key or not point_key:
        return JsonResponse({"error": "source_and_point_required"}, status=400)
    if role_for(request.user) is None and DataSource.objects.filter(key=source_key, nature=DataSource.Nature.LIVE).exists():
        return JsonResponse({"error": "authentication_required"}, status=401)
    try:
        limit, offset = int(request.GET.get("limit", "200")), int(request.GET.get("offset", "0"))
        if limit < 1 or limit > 1000 or not 0 <= offset <= 1000000:
            raise ValueError()
    except ValueError:
        return JsonResponse({"error": "invalid_pagination"}, status=400)
    point = MeasurementPoint.objects.filter(source__key=source_key, key=point_key).first()
    if point is None:
        return JsonResponse({"error": "point_not_found"}, status=404)
    query = Observation.objects.filter(point=point)
    summary = query.aggregate(count=Count("id"), missing=Count("id", filter=Q(quality="missing")), min=Min("value"), max=Max("value"))
    rows = list(query.order_by("id").values("id", "value", "quality", "observed_at", "sample_index", "raw_time")[offset:offset+limit])
    for row in rows:
        row["point_key"] = point.key
    return JsonResponse({"observations": rows, "total": summary["count"], "limit": limit, "offset": offset,
                         "summary": summary, "source_key": source_key, "point_key": point_key, "unit": point.unit})


@csrf_exempt
@require_http_methods(["POST"])
def ingest(request, source_key):
    # This narrowly routed machine endpoint never accepts a browser session as
    # authentication. AccessPolicyMiddleware exempts only this resolved view.
    source = DataSource.objects.filter(key=source_key, enabled=True,
                                       nature__in=(DataSource.Nature.LIVE, DataSource.Nature.REPLAY)).first()
    authorization = request.headers.get("Authorization", "")
    token = authorization[7:] if authorization.startswith("Bearer ") else ""
    digest = hashlib.sha256(token.encode()).hexdigest()
    if not source or not source.token_hash or len(token) < 32 or not hmac.compare_digest(digest, source.token_hash):
        return JsonResponse({"error": "invalid_source_credentials"}, status=401)
    try:
        body = request.body
        if len(body) > 262144:
            raise RequestDataTooBig()
        payload = json.loads(body)
    except RequestDataTooBig:
        return JsonResponse({"error": "payload_too_large"}, status=413)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "invalid_json"}, status=400)
    from .service import IngestionError, ingest_payload
    try:
        result = ingest_payload(source, request.headers.get("Idempotency-Key", ""), payload)
    except IngestionError as exc:
        return JsonResponse({"error": exc.code}, status=exc.status)
    return JsonResponse(result, status=200 if result["replayed"] else 201)
