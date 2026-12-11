"""Event picker for the assistant page, ordered by handling priority.

Unrecovered unacknowledged rule events come first, then other unrecovered
events, then the rest; critical before warning; newest detection record last.
Visibility reuses the event center filters, so nothing hidden there appears here.
"""
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from django.db import OperationalError
from alerts import views as alert_views
from forecasting import views as forecast_views
from forecasting.models import ForecastEpisode

LIMIT = 10


def rule_query(request):
    critical = Q(rule_snapshot__severity='critical') | Q(rule_snapshot__severity__isnull=True, rule__severity='critical')
    return alert_views._visible_episodes(request).annotate(
        tier=Case(When(condition_active=True, acknowledged=False, then=Value(0)),
                  When(condition_active=True, then=Value(1)), default=Value(2), output_field=IntegerField()),
        rank=Case(When(critical, then=Value(0)), default=Value(1), output_field=IntegerField()))


def forecast_query(request):
    # Forecast deviations have no acknowledgement or severity; they rank as
    # unrecovered/warning at most, never above a pending rule event.
    return ForecastEpisode.objects.filter(
        task__in=forecast_views._visible_tasks(request), source__in=forecast_views._visible_sources(request),
        point__in=forecast_views._visible_points(request)).select_related('source', 'point').annotate(
        tier=Case(When(condition_active=True, then=Value(1)), default=Value(2), output_field=IntegerField()),
        rank=Value(1, output_field=IntegerField()))


def choice(kind, row):
    rule = kind == 'rule'
    return {'key': f'{kind}:{row.pk}', 'kind': (row.rule_snapshot.get('kind', row.rule.kind) if rule else 'forecast'),
            'severity': (row.rule_snapshot.get('severity', row.rule.severity) if rule else None),
            'point': row.point.name or row.point.key, 'source': row.source.name or row.source.key,
            'detected_at': row.detected_at.isoformat() if row.detected_at else None,
            'condition_active': row.condition_active, 'acknowledged': row.acknowledged if rule else None,
            'priority': row.tier, '_order': (row.tier, row.rank, -(row.detected_at.timestamp() if row.detected_at else 0), -row.pk, kind)}


def prioritized(request, limit=LIMIT):
    rows, total = [], 0
    for kind, query in (('rule', rule_query(request)), ('forecast', forecast_query(request))):
        total += query.count()
        rows += [choice(kind, row) for row in query.order_by('tier', 'rank', '-detected_at', '-id')[:limit]]
    rows.sort(key=lambda row: row['_order'])
    for row in rows:
        row.pop('_order')
    return {'events': rows[:limit], 'limit': limit, 'total': total, 'has_more': total > limit,
            'order': 'unrecovered_unacknowledged_then_unrecovered_then_severity_then_recorded_at_descending'}


@require_http_methods(['GET'])
def event_choices(request):
    try:
        return JsonResponse(prioritized(request))
    except OperationalError:
        return JsonResponse({'error': 'database_busy'}, status=503)
