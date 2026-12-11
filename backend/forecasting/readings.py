"""Overview readings: short recent trend, a recent statistical band and configured rule limits per point.

The band is the 5th to 95th percentile of the newest good values (at most BAND_WINDOW). It describes recent
behaviour of the data, not a design or safety range, and the response says so (band.basis).
"""
from django.db import OperationalError
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from alerts.models import WarningRule
from .views import InputError, _error, _newest_observations, _visible_points, _visible_sources

MAX_POINTS = 8
TREND = 60
BAND_WINDOW = 2000


def _percentile(ordered, fraction):
    position = (len(ordered) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _reading(point, ordering):
    # Index-bounded fetch (see _newest_observations); quality is filtered in Python.
    window = _newest_observations(point.pk, ordering, BAND_WINDOW)
    recent = window[:TREND]
    values = sorted(item.value for item in window if item.quality == 'good' and item.value is not None)
    band = None
    if len(values) >= 20:
        band = {'low': _percentile(values, .05), 'high': _percentile(values, .95), 'samples': len(values),
                'basis': 'recent_p05_p95'}
    limits = [{'kind': rule.kind, 'threshold': rule.threshold, 'severity': rule.severity}
              for rule in WarningRule.objects.filter(point=point, enabled=True, kind__in=('above', 'below'),
                                                     threshold__isnull=False).order_by('id')[:4]]
    return {'key': point.key, 'trend': [item.value for item in reversed(recent)], 'band': band, 'limits': limits}


@require_http_methods(['GET'])
def readings(request):
    try:
        source_key, keys = request.GET.get('source'), request.GET.get('points', '')
        if not source_key or len(source_key) > 80 or len(keys) > 800:
            raise InputError('invalid_readings_selection')
        source = _visible_sources(request).filter(key=source_key).first()
        if source is None:
            raise InputError('source_not_found', 404)
        wanted = [key for key in keys.split(',') if key][:MAX_POINTS]
        points = {point.key: point for point in _visible_points(request).filter(source=source, key__in=wanted)}
        ordering = ('-observed_at', '-sample_index', '-id') if source.nature == 'live' else ('-sample_index', '-observed_at', '-id')
        return JsonResponse({'source': source.key, 'readings': [_reading(points[key], ordering) for key in wanted if key in points]})
    except (InputError, OperationalError) as exc:
        return _error(exc)
