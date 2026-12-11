import json
import re
from functools import lru_cache
from datetime import datetime, timezone
from math import isfinite
import numpy as np
from django.conf import settings
from django.http import FileResponse
from django.http import JsonResponse
from django.views.static import serve
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from . import data, engine
from .models import Experiment
from .experiment_service import run_experiment
from .engineering_reports import engineering_report


def response(payload, status=200):
    return JsonResponse(payload, status=status, json_dumps_params={"ensure_ascii": False, "allow_nan": False})


@require_http_methods(["GET", "HEAD"])
def frontend_legacy(request):
    # Original interface, kept at /legacy/ after the switch (2026-11-08) for functions not yet moved.
    index = settings.FRONTEND_DIST / "index.html"
    if not index.is_file():
        return response({"error": "Frontend build is not available. Build frontend/dist before classroom mode."}, 503)
    return FileResponse(index.open("rb"), content_type="text/html; charset=utf-8")


@require_http_methods(["GET", "HEAD"])
def frontend_v2(request):
    # Default operator interface ("/" and "/v2/").
    index = settings.FRONTEND_DIST / "v2.html"
    if not index.is_file():
        return response({"error": "The new interface has not been built yet."}, 503)
    return FileResponse(index.open("rb"), content_type="text/html; charset=utf-8")


@require_http_methods(["GET", "HEAD"])
def frontend_asset(request, path):
    # Django's safe_join confines this to dist/assets, without an SPA fallback
    # that could accidentally turn /api errors into index.html responses.
    return serve(request, path, document_root=settings.FRONTEND_DIST / "assets")


@require_http_methods(["GET", "HEAD"])
def frontend_favicon(request):
    return serve(request, "favicon.svg", document_root=settings.FRONTEND_DIST)


def body(request):
    try:
        value = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        raise ValueError("request body must be valid JSON")
    if not isinstance(value, dict):
        raise ValueError("request body must be a JSON object")
    return value


def persist(result):
    entry = Experiment.objects.create(configuration=result["configuration"], kpis=result["kpis"], metadata=result["metadata"], result=result)
    result["experiment_id"] = entry.id
    return result


@require_http_methods(["GET"])
def bootstrap(request):
    predictor = engine.predictor_info()
    simulation = engine.default_simulation()
    return response({"metadata": {"app_name": "Boiler Intelligence Lab", "version": "0.2.0", "build_kind": "course_research_prototype", "ann_available": "ann" in predictor.get("available", []), "ann_in_control": simulation["metadata"].get("predictor", {}).get("actual") == "ann",
                                    "disclaimer": "Public datasets and educational simulation are separate evidence sources; no physical equipment is connected."},
                     "sources": data.sources(), "models": data.model_reports(), "public_baselines": data.public_baseline_report(), "predictors": predictor, "control_model": engine.control_model_report(),
                     "defaults": {"scenario": "surge", "strategy": "balanced", "demand_scale": 1, "seed": 42, "horizon": 120, "predictor": "auto"},
                     "simulation": simulation})


def _history_display_breaks(rows, indices):
    """Keep source gaps visible even when display subsampling skips a null row.

    Break indices refer to sampled rows and cut the incoming line. Source values
    remain unchanged; this metadata never enters model training.
    """
    if not indices:
        return {}, []
    fields = {key for row in rows[indices[0]:indices[-1] + 1]
              for key, value in row.items()
              if key not in ("time_s", "segment_id") and isinstance(value, (int, float)) and not isinstance(value, bool)}
    field_breaks = {key: [] for key in sorted(fields)}
    segment_breaks = []
    finite = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)
    for sample_index in range(1, len(indices)):
        left, right = indices[sample_index - 1], indices[sample_index]
        previous_segment = rows[left].get("segment_id")
        crossed_segment = False
        missing = set()
        for source_index in range(left + 1, right + 1):
            row = rows[source_index]
            segment = row.get("segment_id")
            if segment != previous_segment:
                crossed_segment = True
            previous_segment = segment
            if source_index < right:  # Null endpoints are already gaps in the chart.
                missing.update(key for key in fields if not finite(row.get(key)))
        if crossed_segment:
            segment_breaks.append(sample_index)
        for key in missing:
            field_breaks[key].append(sample_index)
    return field_breaks, segment_breaks


def _history_time_axis(rows, start, end):
    """Check every requested source row, including rows hidden by subsampling.

    Naive calendar timestamps are plotted as wall-clock coordinates only; UTC
    supplies a deterministic numeric projection, not an inferred source zone.
    """
    reasons = set()
    modes = set()
    previous = None
    pattern = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:[zZ]|[+-]\d{2}:?\d{2})?$")
    for row in rows[start:end + 1]:
        value = None
        if "time_s" in row:
            modes.add("elapsed")
            raw = row["time_s"]
            if isinstance(raw, (int, float)) and not isinstance(raw, bool) and isfinite(raw):
                value = float(raw)
        else:
            raw = row.get("timestamp", row.get("time"))
            if isinstance(raw, str) and pattern.fullmatch(raw.strip()):
                try:
                    parsed = datetime.fromisoformat(raw.strip().replace("z", "+00:00").replace("Z", "+00:00"))
                    modes.add("calendar_zoned" if parsed.tzinfo else "calendar_local")
                    value = parsed.replace(tzinfo=timezone.utc).timestamp() if parsed.tzinfo is None else parsed.timestamp()
                except (ValueError, OverflowError):
                    pass
        if value is None:
            reasons.add("invalid_or_missing_time")
            previous = None
        else:
            if previous is not None and value <= previous:
                reasons.add("non_increasing_time")
            previous = value
    if len(modes) > 1:
        reasons.add("mixed_time_basis")
    count = max(0, end - start + 1)
    mode = "index" if reasons or not count else "elapsed" if modes == {"elapsed"} else "calendar"
    basis = "utc" if modes == {"calendar_zoned"} else "source_local" if modes == {"calendar_local"} else None
    return {"mode": mode, "calendar_basis": basis, "checked_rows": count, "reason_codes": sorted(reasons)}


@require_http_methods(["GET"])
def history(request):
    try:
        source = request.GET.get("source", "boiler")
        ds = data.dataset(source)
        limit = max(2, min(2000, int(request.GET.get("limit", 1200))))
        rows = ds.get("rows", [])
        start = int(request.GET.get("start_index", 0))
        end = int(request.GET.get("end_index", len(rows)-1))
        if rows and not 0 <= start <= end < len(rows):
            raise ValueError("row interval must satisfy 0 <= start_index <= end_index < total_rows")
        if not rows and (start != 0 or end != -1):
            raise ValueError("empty source has no selectable row interval")
        indices = list(range(start, end+1)) if end-start+1 <= limit else np.linspace(start, end, limit).astype(int).tolist()
        sampled = [rows[i] for i in indices]
        breaks_by_field, segment_breaks = _history_display_breaks(rows, indices)
        return response({"source": source, "metadata": ds.get("metadata", {}), "rows": sampled, "row_indices": indices,
                         "window_start": start, "window_end": end, "total_rows": len(rows), "returned_rows": len(sampled),
                         "breaks_by_field": breaks_by_field, "segment_breaks": segment_breaks,
                         "time_axis": _history_time_axis(rows, start, end),
                         "sampling": "uniform index subsampling within inclusive source-row interval; display only, not model input"})
    except (ValueError, TypeError, OverflowError) as exc:
        return response({"error": str(exc)}, 400)


@require_http_methods(["POST"])
def simulation(request):
    from jobs.views import guarded, submit_request
    return guarded(lambda req: submit_request(req, "simulation"))(request)


@require_http_methods(["GET", "POST"])
def optimization(request):
    from jobs.models import Job
    from jobs.views import guarded, submit_request
    if request.method == "POST":
        return guarded(lambda req: submit_request(req, "optimization"))(request)
    # GET is read-only. Starting a calculation requires authenticated POST + CSRF.
    job = Job.objects.filter(kind="optimization", status="succeeded").order_by("-finished_at").first()
    # "Nothing calculated yet" is a normal state, not a missing resource (avoids a console 404 on every page load).
    return response(job.result) if job else response({"available": False, "message": "No completed optimization is available; submit a calculation job first."})


@lru_cache(maxsize=64)
def _reference_optimization(demand_decitph):
    return engine.optimize(demand_decitph / 10)


@require_http_methods(["GET"])
def optimization_reference(request):
    """Read-only reference calculation of the static dispatch and its algorithm comparison.

    Light (≈0.3 s), deterministic and cached per 0.1 t/h; nothing is stored or queued, so
    guests can inspect the method. Saved/auditable calculations still use POST /api/optimize/.
    """
    try:
        demand = float(request.GET.get("demand", "46"))
    except (TypeError, ValueError):
        return response({"error": "invalid_demand"}, 400)
    if not isfinite(demand) or not 1 <= demand <= 110:
        return response({"error": "invalid_demand"}, 400)
    result = dict(_reference_optimization(int(round(demand * 10))))
    result["reference"] = True
    result["reference_note"] = "On-request reference calculation; not saved, not queued, not applied to equipment."
    return response(result)


@require_http_methods(["GET"])
def engineering_validation(request):
    return response(engineering_report())


@require_http_methods(["GET", "POST"])
def experiments(request):
    if request.method == "POST":
        return simulation(request)
    from .pagination import parse_options, filtered, paginate
    try:
        options = parse_options(request.GET)
        rows, page = paginate(filtered(Experiment.objects.defer("result"), options), options)
        entries = [{"id": e.id, "created_at": e.created_at.isoformat(), "configuration": e.configuration, "kpis": e.kpis, "metadata": e.metadata} for e in rows]
        return response({"experiments": entries, **page})
    except ValueError as exc:
        return response({"error": str(exc), "code": "invalid_query"}, 400)


@require_http_methods(["GET"])
def experiment_detail(request, experiment_id):
    try:
        entry = Experiment.objects.get(pk=experiment_id)
    except Experiment.DoesNotExist:
        return response({"error": "Experiment not found"}, 404)
    result = entry.result
    result["experiment_id"] = entry.id
    result["created_at"] = entry.created_at.isoformat()
    return response(result)
