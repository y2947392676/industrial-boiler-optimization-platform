"""Read projections only. Never reuse screen payloads, metadata, or injection labels."""
import re
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from django.db.models import Q
from alerts.models import AlertEpisode
from forecasting.models import ForecastEpisode, ForecastTask
from industrial.models import MeasurementPoint, Observation
from assistant.evidence import build_pack, position, safe_unit, finite_number, NAMES
from .policy import AgentError


def source_info(source):
    return {'id': source.pk, 'nature': source.nature, 'synthetic_faults': source.metadata.get('synthetic_faults') is True}


def point_info(point):
    return {'id': point.pk, 'quantity': point.key if point.key in NAMES else 'unspecified', 'unit': safe_unit(point.unit)}


def target(text, context):
    match = re.fullmatch(r'(rule|forecast):([1-9]\d*)', text)
    if not match:
        raise AgentError('event_invalid')
    kind, ident = match.group(1), int(match.group(2))
    cls = AlertEpisode if kind == 'rule' else ForecastEpisode
    obj = cls.objects.select_related('source', 'point').filter(pk=ident).first()
    if obj is None:
        raise AgentError('event_not_found', 404)
    context.source(obj.source)
    return kind, obj


def list_events(args, context):
    rows = []
    limit = args.get('limit', 10)
    for kind, cls in [('rule', AlertEpisode), ('forecast', ForecastEpisode)]:
        if args.get('kind', kind) != kind:
            continue
        query = cls.objects.select_related('point', 'source').order_by('-id')
        if context.public_only:
            query = query.filter(Q(source__nature__in=('public_measured','simulated')) |
                Q(source__nature='replay',source__metadata__public_agent_evidence=True))
        if 'source_id' in args:
            query = query.filter(source_id=args['source_id'])
        if 'active' in args:
            query = query.filter(condition_active=args['active'])
        for row in query[:limit+1]:
            context.source(row.source)
            pos = position(row.trigger_position if kind == 'rule' else row.trigger_run.data_position)
            detected = row.detected_at
            rows.append({'event': f'{kind}:{row.pk}', 'active': row.condition_active,
                         'recorded_at': detected.isoformat(),
                         'source': source_info(row.source), 'point': point_info(row.point), 'trigger': pos,
                         'acknowledged': row.acknowledged if kind == 'rule' else None})
    rows.sort(key=lambda row:(row['recorded_at'],row['event']),reverse=True)
    return {'events': rows[:limit], 'limit':limit, 'has_more':len(rows)>limit,
            'order':'recorded_at_descending_not_source_event_time'}


def get_event_evidence(args, context):
    kind, obj = target(args['event'], context)
    pack, _ = build_pack(kind, obj.pk, args.get('language', 'zh'))
    pack['source'] = source_info(obj.source)
    pack['point'] = point_info(obj.point)
    for key in ('concurrent_events', 'other_points_at_trigger'):
        for row in pack[key]:
            for field in ('key', 'point_key'):
                if field in row and row[field] not in NAMES:
                    row[field] = 'unspecified'
    return pack


def get_measurements(args, context):
    point = MeasurementPoint.objects.select_related('source').filter(pk=args['point_id']).first()
    if point is None or 'source_id' in args and point.source_id != args['source_id']:
        raise AgentError('point_not_found', 404)
    context.source(point.source)
    indexed, timed = 'start_index' in args, 'start_time' in args
    if indexed == timed:
        raise AgentError('choose_one_time_axis')
    query = Observation.objects.filter(point=point)
    if indexed:
        query = query.filter(sample_index__gte=args['start_index']).order_by('sample_index', 'id')
    else:
        at = parse_datetime(args['start_time'])
        if at is None or timezone.is_naive(at):
            raise AgentError('timezone_required')
        query = query.filter(observed_at__gte=at).order_by('observed_at', 'id')
    count = args.get('count', 100)
    items = list(query[:count+1])
    return {'source': source_info(point.source), 'point': point_info(point),
            'has_more': len(items) > count, 'observations': [
                {'sample_index': r.sample_index, 'observed_at': r.observed_at.isoformat() if r.observed_at else None,
                 'value': finite_number(r.value), 'quality': r.quality if r.quality in ('good','missing','uncertain','bad') else 'uncertain'}
                for r in items[:count]]}


def get_forecast_status(args, context):
    query = ForecastTask.objects.select_related('point__source', 'current_model').order_by('id')
    if 'task_id' in args:
        query = query.filter(pk=args['task_id'])
    elif 'point_id' in args:
        query = query.filter(point_id=args['point_id'])
    else:
        raise AgentError('task_or_point_required')
    items = []
    for task in query[:10]:
        context.source(task.point.source)
        model = task.current_model
        latest = task.runs.order_by('-id').first()
        items.append({'task_id': task.pk, 'source': source_info(task.point.source), 'point': point_info(task.point),
                      'enabled': task.enabled, 'revision': task.revision,
                      'model': {'id': model.pk, 'revision': model.revision,
                                'threshold': finite_number(model.threshold),
                                'algorithm': model.algorithm if model.algorithm in ('ridge_delta','persistence','ann_delta','ann','ridge') else 'unspecified'} if model else None,
                      'latest': {'actual': finite_number(latest.actual), 'predicted': finite_number(latest.predicted),
                                 'residual': finite_number(latest.residual), 'threshold': finite_number(latest.threshold),
                                 'anomalous': latest.anomalous, 'position': position(latest.data_position)} if latest else None})
    return {'tasks': items}
