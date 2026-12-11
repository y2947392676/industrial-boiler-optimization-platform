"""Alarm-system performance in the style of ISA-18.2: alarm rate, floods, standing, chattering, bad actors.

Counts use the platform detection time of rule warnings and forecast deviations together. For
imported history this is when the platform processed the data, not when the source recorded it,
so a bulk import can look like a flood. Targets are the commonly cited ISA-18.2 values.
"""
from collections import Counter, defaultdict
from datetime import timedelta

from django.db import OperationalError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from forecasting.models import ForecastEpisode
from forecasting import views as forecast_views
from . import views as alert_views

BUCKET = timedelta(minutes=10)
TARGETS = {'acceptable_per_10_minutes': 1, 'maximum_manageable_per_10_minutes': 2, 'flood_per_10_minutes': 10,
           'flood_time_percent': 1, 'standing_alarms': 10, 'standing_after_hours': 24}


def _events(request, source, since):
    rules = alert_views._visible_episodes(request).filter(detected_at__gte=since).select_related('point', 'rule')
    forecasts = ForecastEpisode.objects.filter(task__in=forecast_views._visible_tasks(request), detected_at__gte=since,
                                               source__in=forecast_views._visible_sources(request)).select_related('point', 'task')
    if source:
        rules, forecasts = rules.filter(source__key=source), forecasts.filter(source__key=source)
    events = [(row.detected_at, 'rule:%d' % row.rule_id, row.rule_snapshot.get('name', row.rule.name), row.point.name, row.rule_snapshot.get('kind', row.rule.kind))
              for row in rules.iterator()]
    events += [(row.detected_at, 'forecast:%d' % row.task_id, row.task.name, row.point.name, 'forecast_deviation') for row in forecasts.iterator()]
    return sorted(events)


def summarize(events, since, now):
    buckets = Counter(int((at - since) / BUCKET) for at, *_ in events)
    slots = max(1, int((now - since) / BUCKET))
    flood = sum(1 for count in buckets.values() if count > TARGETS['flood_per_10_minutes'])
    by_source = defaultdict(list)
    for at, key, *_ in events:
        by_source[key].append(at)
    # A chattering alarm comes back three or more times within ten minutes.
    chattering = sorted(key for key, times in by_source.items()
                        if any(times[i + 2] - times[i] <= BUCKET for i in range(len(times) - 2)))
    names = {key: (name, point, kind) for _, key, name, point, kind in events}
    bad = Counter(key for _, key, *_ in events).most_common(10)
    return {'alarms': len(events), 'average_per_10_minutes': len(events) / slots,
            'peak_per_10_minutes': max(buckets.values(), default=0),
            'flood_periods': flood, 'flood_time_percent': 100 * flood / slots, 'chattering': len(chattering),
            'bad_actors': [{'key': key, 'name': names[key][0], 'point': names[key][1], 'kind': names[key][2], 'alarms': count}
                           for key, count in bad]}


@require_http_methods(['GET'])
def kpi(request):
    try:
        hours = int(request.GET.get('hours', 24))
    except (TypeError, ValueError):
        hours = -1
    source = request.GET.get('source') or None
    if not 1 <= hours <= 720 or (source and len(source) > 80):
        return JsonResponse({'error': 'invalid_kpi_request'}, status=400)
    try:
        now = timezone.now()
        since = now - timedelta(hours=hours)
        result = summarize(_events(request, source, since), since, now)
        standing_before = now - timedelta(hours=TARGETS['standing_after_hours'])
        rules = alert_views._visible_episodes(request).filter(condition_active=True)
        forecasts = ForecastEpisode.objects.filter(task__in=forecast_views._visible_tasks(request), condition_active=True,
                                                   source__in=forecast_views._visible_sources(request))
        if source:
            rules, forecasts = rules.filter(source__key=source), forecasts.filter(source__key=source)
        result.update(hours=hours, source=source, time_basis='platform_detection_time', targets=TARGETS,
                      standing=rules.filter(detected_at__lt=standing_before).count() + forecasts.filter(detected_at__lt=standing_before).count(),
                      shelved=rules.filter(shelved_until__gt=now).count(), generated_at=now.isoformat())
        return JsonResponse(result)
    except OperationalError:
        return JsonResponse({'error': 'database_busy'}, status=503)
