"""Read-only health/error projections. Never return logs, PIDs, names or config."""
from datetime import timedelta
from django.db.models import Count, F
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from alerts.runtime import monitor_snapshot
from forecasting.runtime import trainer_snapshot
from forecasting.models import ForecastTask, TrainingJob, ForecastRun
from industrial.models import DataSource, MeasurementPoint, Observation
from jobs.models import Job, WorkerState
from .adapters import source_info, point_info
from .policy import AgentError
from .error_labels import describe


PRIVATE_TOOLS = {'get_system_status', 'get_error_summary'}
TRAIN_ERRORS = {'insufficient_data', 'insufficient_contiguous_data', 'configuration_changed',
                'nonfinite_prediction', 'training_failed', 'trainer_restarted'}
JOB_ERRORS = {'calculation_failed', 'worker_error', 'worker_restarted', 'worker_stopped', 'hard_timeout'}
FORECAST_ISSUES = {'inference_error', 'data_gap', 'data_stale', 'clock_skew', 'no_data', 'awaiting_model'}


def require_operator(context):
    if context.public_only or context.role() not in ('operator', 'admin'):
        raise AgentError('permission_denied', 403)


def points(args, context):
    query = MeasurementPoint.objects.select_related('source')
    if 'source_id' in args:
        source = DataSource.objects.filter(pk=args['source_id']).first()
        if source is None:
            raise AgentError('source_not_found', 404)
        context.source(source)
        query = query.filter(source_id=source.pk)
    if 'point_id' in args:
        query = query.filter(pk=args['point_id'])
        if not query.exists():
            raise AgentError('point_not_found', 404)
    return query.order_by('id')


def jobs(context):
    query = Job.objects.all()
    return query if context.role() == 'admin' else query.filter(owner=context.user)


def counts(query):
    values = {item['status']: item['n'] for item in query.values('status').annotate(n=Count('pk'))}
    return {key: values.get(key, 0) for key in ('queued', 'running', 'failed')}


def iso(value):
    return value.isoformat() if value else None


def service_projection(snapshot, now, allowed_errors, max_age):
    """A fresh heartbeat is a report, not a process probe or equipment diagnosis."""
    value = snapshot if isinstance(snapshot, dict) else {}
    try:
        at = parse_datetime(value.get('heartbeat_at') or '')
        if at is None or timezone.is_naive(at):
            raise ValueError()
        age = (now - at).total_seconds()
        valid = 0 <= age < max_age
    except (ValueError, TypeError):
        at, age, valid = None, None, False
    reported = value.get('status')
    status = reported if valid and reported in ('ready', 'degraded') else 'unavailable'
    raw_code = value.get('error_code')
    code = raw_code if isinstance(raw_code, str) and raw_code in allowed_errors else 'unspecified_error' if raw_code and valid else None
    return {'status': status, 'heartbeat_at': iso(at), 'heartbeat_age_seconds': age,
            'error_code': code if valid else None, 'basis': 'reported_heartbeat_not_process_probe'}


def services(now):
    monitor_report, trainer_report = monitor_snapshot(), trainer_snapshot()
    worker = WorkerState.objects.filter(pk=1).first()
    # Compare to a clock sampled after the producers' reports were read.
    now = max(now, timezone.now())
    monitor = service_projection(monitor_report, now, {'evaluation_failed'}, 15)
    trainer = service_projection(trainer_report, now, {'training_cycle_failed'}, 15)
    calculation = service_projection({'status': 'ready' if worker and worker.status == 'running' else 'unavailable',
        'heartbeat_at': iso(worker.heartbeat_at) if worker else None}, now, set(), 10)
    calculation['reported_state'] = worker.status if worker and worker.status in ('running', 'stopped') else 'unknown'
    return {'monitor': monitor, 'trainer': trainer, 'calculation': calculation}


def observation(point, now):
    query = Observation.objects.filter(point=point)
    latest = query.order_by('-observed_at', '-id').first() if point.source.nature == 'live' else query.order_by('-sample_index', '-id').first()
    source = point.source
    age = (now - latest.observed_at).total_seconds() if latest and latest.observed_at else None
    received_age = (now - latest.received_at).total_seconds() if latest else None
    freshness = 'no_data'
    if not source.enabled:
        freshness = 'paused'
    elif latest:
        if source.nature == 'public_measured':
            freshness = 'historical'
        elif source.nature == 'simulated':
            freshness = 'simulated'
        elif source.nature == 'replay':
            end = source.metadata.get('play_end')
            finished = type(end) is int and latest.sample_index is not None and latest.sample_index >= end - 1
            freshness = 'replay_finished' if finished else 'replaying' if received_age is not None and 0 <= received_age <= 10 else 'replay_paused'
        else:
            freshness = 'unknown_time' if age is None else 'clock_skew' if age < -5 else 'fresh' if age <= 60 else 'stale'
    return {'freshness': freshness, 'observed_at': iso(latest.observed_at) if latest else None,
            'received_at': iso(latest.received_at) if latest else None,
            'sample_index': latest.sample_index if latest else None,
            'quality': latest.quality if latest and latest.quality in ('good', 'missing', 'uncertain', 'bad') else 'unknown',
            'age_seconds': age if source.nature == 'live' else None,
            'freshness_window_seconds': 60 if source.nature == 'live' else 10 if source.nature == 'replay' else None,
            'window_scope': 'query_display_only_not_detector_or_safety_setting'}


def get_system_status(args, context):
    require_operator(context)
    now = timezone.now()
    query = points(args, context)
    limit = args.get('limit', 3)
    selected = list(query[:limit + 1])
    rows = []
    for point in selected[:limit]:
        context.source(point.source)
        tasks = ForecastTask.objects.filter(point=point).select_related('current_model').order_by('id')
        task_rows = []
        for task in tasks[:2]:
            model = task.current_model
            task_rows.append({'task_id': task.pk, 'enabled': task.enabled, 'revision': task.revision,
                'last_checked_at': iso(task.last_checked_at), 'next_check_at': iso(task.next_check_at),
                'model_id': model.pk if model else None,
                'model_revision_matches': model.revision == task.revision if model else False})
        task_count = tasks.count()
        rows.append({'source': {**source_info(point.source), 'enabled': point.source.enabled},
                     'point': point_info(point), 'latest': observation(point, now),
                     'forecast_tasks': task_rows, 'forecast_task_count': task_count, 'has_more_tasks': task_count > 2})
    own_jobs = jobs(context)
    training = TrainingJob.objects.filter(task__point__in=query, revision=F('task__revision'))
    return {'checked_at': iso(now), 'scope': 'application_records_not_equipment_health',
            'services': services(now), 'points': rows, 'has_more_points': len(selected) > limit,
            'calculation_queue': {'scope': 'all_users' if context.role() == 'admin' else 'own_jobs',
                                  'counts': counts(own_jobs),
                                  'recent_failed_job_ids': [str(pk) for pk in own_jobs.filter(
                                      status__in=('failed', 'interrupted', 'timed_out')).order_by('-created_at').values_list('pk', flat=True)[:3]]},
            'training_queue': {'scope': 'selected_source_or_point_current_revision', 'counts': counts(training)}}


def get_error_summary(args, context):
    require_operator(context)
    now = timezone.now()
    since = now - timedelta(hours=args.get('hours', 24))
    limit = args.get('limit', 10)
    service = args.get('service', 'all')
    query = points(args, context)
    records = []
    runtime = services(now) if service in ('all', 'monitor', 'trainer') else {}
    for name in ('monitor', 'trainer'):
        value = runtime.get(name)
        if value and service in ('all', name) and value['status'] == 'degraded' and value['heartbeat_at'] and since <= parse_datetime(value['heartbeat_at']) <= now:
            records.append({'service': name, 'kind': 'current_heartbeat', 'code': value['error_code'] or 'unspecified_error',
                            'recorded_at': value['heartbeat_at'], 'scope': 'application', 'status': 'degraded'})
    if service in ('all', 'trainer'):
        failed = TrainingJob.objects.filter(task__point__in=query, status='failed',
            finished_at__gte=since, finished_at__lte=now).select_related('task__point__source').order_by('-finished_at', '-id')
        for row in failed[:limit + 1]:
            point = row.task.point
            context.source(point.source)
            records.append({'service': 'trainer', 'kind': 'training_job', 'id': row.pk, 'task_id': row.task_id,
                'code': row.error_code if row.error_code in TRAIN_ERRORS else 'unspecified_error',
                'recorded_at': iso(row.finished_at), 'status': 'failed', 'revision': row.revision,
                'current_revision': row.revision == row.task.revision, 'source': source_info(point.source), 'point': point_info(point)})
    if service in ('all', 'forecast'):
        issues = ForecastRun.objects.filter(task__point__in=query, status__in=FORECAST_ISSUES,
            checked_at__gte=since, checked_at__lte=now).select_related('task__point__source').order_by('-checked_at', '-id')
        for row in issues[:limit + 1]:
            point = row.task.point
            context.source(point.source)
            records.append({'service': 'forecast', 'kind': 'forecast_condition', 'id': row.pk, 'task_id': row.task_id,
                'code': row.status, 'recorded_at': iso(row.checked_at), 'status': 'needs_review',
                'source': source_info(point.source), 'point': point_info(point)})
    # Calculation jobs have no point/source relation. Do not attribute them to a selected point.
    if service in ('all', 'calculation') and not any(key in args for key in ('source_id', 'point_id')):
        failed = jobs(context).filter(status__in=('failed', 'interrupted', 'timed_out'),
            finished_at__gte=since, finished_at__lte=now).order_by('-finished_at', '-created_at')
        for row in failed[:limit + 1]:
            raw = row.error.get('code') if isinstance(row.error, dict) else None
            records.append({'service': 'calculation', 'kind': 'calculation_job', 'job_id': str(row.pk),
                'status': row.status, 'code': raw if isinstance(raw, str) and raw in JOB_ERRORS else 'unspecified_error',
                'recorded_at': iso(row.finished_at), 'nature': 'simulated'})
    records.sort(key=lambda value: value['recorded_at'], reverse=True)
    language = getattr(context.run, 'language', 'en')
    for record in records:
        record['description'] = describe(record['code'], language)
    return {'checked_at': iso(now), 'since': iso(since), 'hours': args.get('hours', 24),
            'service': service, 'records': records[:limit], 'has_more': len(records) > limit,
            'scope': 'saved_failures_forecast_conditions_and_current_heartbeats_not_raw_logs',
            'calculation_scope': 'excluded_when_point_or_source_selected' if any(key in args for key in ('point_id', 'source_id')) else 'all_users' if context.role() == 'admin' else 'own_jobs',
            'empty_means': 'no_matching_saved_records_not_proof_of_healthy_services'}
