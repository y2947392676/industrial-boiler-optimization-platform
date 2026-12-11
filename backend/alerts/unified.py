"""One alarm list for the operator UI: rule warnings and forecast deviations together.

Order follows the agreed handling priority: active and unacknowledged first, then active,
then the rest; within a tier higher priority first, then newest detection record.
Priority has three levels (ISA-18.2 style, simplified): critical rules are high, other rules
medium, forecast deviations low (statistical, not a diagnosis). Visibility is the event center's.
"""
from django.db import OperationalError
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from forecasting import views as forecast_views
from forecasting.models import ForecastEpisode
from . import views as alert_views

STATES = ('all', 'active_unacknowledged', 'active', 'cleared', 'shelved')
TYPES = ('all', 'rule', 'forecast')
RANK = {'high': 0, 'medium': 1, 'low': 2}


class InputError(ValueError):
    pass


def _int(request, key, default, low, high):
    try:
        value = int(request.GET.get(key, default))
    except (TypeError, ValueError):
        raise InputError('invalid_' + key) from None
    if not low <= value <= high:
        raise InputError('invalid_' + key)
    return value


def rule_query(request, state, source):
    critical = Q(rule_snapshot__severity='critical') | Q(rule_snapshot__severity__isnull=True, rule__severity='critical')
    query = alert_views._visible_episodes(request)
    if source:
        query = query.filter(source__key=source)
    # A shelved alarm stays active but leaves the unacknowledged tier until its shelving time passes.
    shelved = Q(shelved_until__gt=timezone.now())
    if state == 'active_unacknowledged':
        query = query.filter(condition_active=True, acknowledged=False).exclude(shelved)
    elif state == 'active':
        query = query.filter(condition_active=True)
    elif state == 'cleared':
        query = query.filter(condition_active=False)
    elif state == 'shelved':
        query = query.filter(shelved, condition_active=True)
    return query.annotate(
        tier=Case(When(Q(condition_active=True, acknowledged=False) & ~shelved, then=Value(0)),
                  When(condition_active=True, then=Value(1)), default=Value(2), output_field=IntegerField()),
        rank=Case(When(critical, then=Value(RANK['high'])), default=Value(RANK['medium']), output_field=IntegerField()))


def forecast_query(request, state, source):
    # Forecast deviations carry no acknowledgement, so they never reach the unacknowledged tier.
    query = ForecastEpisode.objects.filter(
        task__in=forecast_views._visible_tasks(request), source__in=forecast_views._visible_sources(request),
        point__in=forecast_views._visible_points(request)).select_related('source', 'asset', 'point', 'trigger_run')
    if source:
        query = query.filter(source__key=source)
    query = query.annotate(tier=Case(When(condition_active=True, then=Value(1)), default=Value(2), output_field=IntegerField()),
                           rank=Value(RANK['low'], output_field=IntegerField()))
    if state in ('active_unacknowledged', 'shelved'):
        return query.none()
    if state == 'active':
        query = query.filter(condition_active=True)
    elif state == 'cleared':
        query = query.filter(condition_active=False)
    return query


def _location(row):
    return {'source': {'key': row.source.key, 'name': row.source.name, 'nature': row.source.nature,
                       'synthetic_faults': row.source.metadata.get('synthetic_faults') is True},
            'asset': {'key': row.asset.key, 'name': row.asset.name},
            'point': {'key': row.point.key, 'name': row.point.name, 'unit': row.point.unit}}


def serialize(kind, row):
    rule = kind == 'rule'
    priority = {v: k for k, v in RANK.items()}[row.rank]
    trigger = row.trigger_position if rule else (row.trigger_run.data_position if row.trigger_run_id else {})
    return {'key': f'{kind}:{row.pk}', 'id': row.pk, 'type': kind,
            'kind': row.rule_snapshot.get('kind', row.rule.kind) if rule else 'forecast_deviation',
            'name': row.rule_snapshot.get('name', row.rule.name) if rule else None,
            'priority': priority, 'tier': row.tier,
            'active': row.condition_active, 'acknowledged': row.acknowledged if rule else None,
            'revision': row.revision if rule else None,
            'detected_at': row.detected_at.isoformat() if row.detected_at else None,
            'recovered_at': row.recovered_at.isoformat() if row.recovered_at else None,
            'trigger': {'sample_index': (trigger or {}).get('sample_index'), 'value': row.trigger_value if rule else None},
            'shelved_until': row.shelved_until.isoformat() if rule and row.shelved_until and row.shelved_until > timezone.now() else None,
            'partner': ({'key': row.rule.partner.key, 'name': row.rule.partner.name} if rule and row.rule.partner_id else None),
            **_location(row)}


def _order(rows):
    # Two stable sorts: newest first, then by tier and priority.
    rows.sort(key=lambda row: (row['detected_at'] or '', row['id']), reverse=True)
    rows.sort(key=lambda row: (row['tier'], RANK[row['priority']]))


@require_http_methods(['GET'])
def unified(request):
    try:
        limit = _int(request, 'limit', 50, 1, 100)
        offset = _int(request, 'offset', 0, 0, 1000)
        state = request.GET.get('state', 'all')
        kind = request.GET.get('type', 'all')
        source = request.GET.get('source') or None
        if state not in STATES:
            raise InputError('invalid_state')
        if kind not in TYPES:
            raise InputError('invalid_type')
        if source is not None and (len(source) > 80):
            raise InputError('invalid_source')
        queries = []
        if kind in ('all', 'rule'):
            queries.append(('rule', rule_query(request, state, source).select_related('source', 'asset', 'point', 'rule', 'rule__partner')))
        if kind in ('all', 'forecast'):
            queries.append(('forecast', forecast_query(request, state, source)))
        rows, total = [], 0
        for name, query in queries:
            total += query.count()
            rows += [serialize(name, item) for item in query.order_by('tier', 'rank', '-detected_at', '-id')[:offset + limit]]
        _order(rows)
        counts = {'active_unacknowledged': rule_query(request, 'active_unacknowledged', source).count(),
                  'active': rule_query(request, 'active', source).count() + forecast_query(request, 'active', source).count(),
                  'shelved': rule_query(request, 'shelved', source).count()}
        return JsonResponse({'alarms': rows[offset:offset + limit], 'total': total, 'limit': limit, 'offset': offset,
                             'has_more': offset + limit < total, 'counts': counts,
                             'order': 'unacknowledged_active_then_active_then_priority_then_newest'})
    except InputError as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    except OperationalError:
        return JsonResponse({'error': 'database_busy'}, status=503)
