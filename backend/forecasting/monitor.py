"""Fast persistent prediction checks; never fits or imports a training estimator."""
from datetime import datetime, timedelta
import math
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from industrial.models import MeasurementPoint, Observation, scope_for
from .models import ForecastTask, ForecastRun, ForecastEpisode
from .series import aligned_values, cadence, contiguous, coordinate, load_series, load_after, position, usable
from .training import configuration, exogenous_row, predict, request_training


def scope(task):
    return scope_for(task.point.source.nature)


def exogenous_columns(task, model, rows):
    """Aligned values of the model's exogenous points for these rows, or None for a single-point model.

    A point that no longer exists gives all-missing values, so predictions fall back to persistence."""
    meta = (model.parameters or {}).get('exogenous')
    if not meta or not rows:
        return None
    found = {point.key: point for point in MeasurementPoint.objects.filter(
        source_id=task.point.source_id, asset_id=task.point.asset_id, key__in=meta['points'])}
    if any(key not in found for key in meta['points']):
        return [[None]*len(rows) for _ in meta['points']]
    return aligned_values([found[key] for key in meta['points']], rows)


def exogenous_input(model, columns, anchor):
    if columns is None:
        return None
    row = exogenous_row(columns, anchor, model.parameters['exogenous']['steps'])
    return None if row is None else [row]


def future_rows(model, row, values):
    widths = model.interval_widths
    result = []
    for offset, value in enumerate(values, 1):
        stamp = row['observed_at']+timedelta(seconds=model.cadence_seconds*offset) if row['observed_at'] and model.cadence_seconds else None
        result.append({'step': offset, 'predicted': float(value), 'lower': float(value-widths[offset-1]),
                       'upper': float(value+widths[offset-1]), 'observed_at': stamp.isoformat() if stamp else None,
                       'sample_index': row['sample_index']+offset if row['sample_index'] is not None else None,
                       'raw_time': None, 'offset_seconds': model.cadence_seconds*offset if model.cadence_seconds else None})
    return result


def after_training(row, model):
    train = model.training_position
    if row.get('order_field') != 'sample_index' and row['observed_at'] and train.get('observed_at'):
        return row['observed_at'] > datetime.fromisoformat(train['observed_at'])
    return row['sample_index'] is not None and train.get('sample_index') is not None and row['sample_index'] > train['sample_index']


def in_test_holdout(row, model):
    start = model.report.get('splits', {}).get('test', {}).get('start')
    if not start:
        return True
    if row.get('order_field') == 'sample_index':
        return row['sample_index'] >= start['sample_index']
    return row['observed_at'] is not None and start.get('observed_at') and row['observed_at'] >= datetime.fromisoformat(start['observed_at'])


def create_run(task, **kwargs):
    evidence = {'confirmed_equipment_fault': False, 'unit': task.point.unit,
                'source_key': task.point.source.key, 'asset_key': task.point.asset.key,
                'point_key': task.point.key, 'task_revision': task.revision,
                'method': 'forecast_residual', 'mode': 'tail_window_review' if scope(task) == 'historical' else scope(task)}
    evidence.update(kwargs.pop('evidence', {}))
    return ForecastRun.objects.create(task=task, model=task.current_model, scope=scope(task), evidence=evidence, **kwargs)


def record_unchanged(task, status, data_position, forecast, evidence):
    """A check that found no new source position.

    An identical repeat of the newest run (same status, model, source row and forecast origin)
    updates that run's check time and repeat count instead of adding one row per check interval.
    Every check stays counted in evidence.repeat_count; any change still starts a new run.
    """
    latest = task.runs.order_by('-id').first()
    if (latest is not None and latest.status == status and latest.model_id == task.current_model_id
            and latest.data_position.get('observation_id') == data_position.get('observation_id')
            and (latest.evidence.get('forecast_origin_run_id') or latest.pk) == evidence.get('forecast_origin_run_id')):
        now = timezone.now()
        merged = dict(latest.evidence, age_seconds=evidence.get('age_seconds'),
                      repeat_count=latest.evidence.get('repeat_count', 1)+1,
                      first_checked_at=latest.evidence.get('first_checked_at') or latest.checked_at.isoformat(),
                      last_repeat_at=now.isoformat())
        ForecastRun.objects.filter(pk=latest.pk).update(checked_at=now, evidence=merged)
        return latest
    return create_run(task, status=status, data_position=data_position, forecast=forecast,
                      evidence=dict(evidence, repeat_count=1))


def episode_update(task, run):
    episode = task.episodes.filter(condition_active=True).order_by('-id').first()
    if run.anomalous:
        task.candidate_count += 1
        if episode:
            episode.last_run = run
            episode.evidence = dict(episode.evidence, peak_residual=max(episode.evidence.get('peak_residual', 0), run.residual))
            episode.save(update_fields=['last_run', 'evidence'])
        elif task.candidate_count >= task.min_consecutive:
            ForecastEpisode.objects.create(task=task, source=task.point.source, asset=task.point.asset,
                point=task.point, trigger_run=run, last_run=run,
                evidence={'confirmed_equipment_fault': False, 'mode': run.evidence['mode'],
                          'reason': 'consecutive_forecast_residual_exceedance', 'threshold': run.threshold,
                          'min_consecutive': task.min_consecutive, 'model_id': run.model_id,
                          'peak_residual': run.residual, 'trigger_position': run.data_position,
                          'possible_causes': ['changed_operating_condition', 'measurement_issue', 'model_distribution_shift'],
                          'confirmed_cause': None})
    else:
        task.candidate_count = 0
        if episode:
            episode.condition_active, episode.last_run, episode.recovered_run = False, run, run
            episode.recovered_at = timezone.now()
            episode.save(update_fields=['condition_active', 'last_run', 'recovered_run', 'recovered_at'])


def evaluate_task(task_id, now):
    with transaction.atomic():
        # Serialize the task cursor without locking joined ingestion parents.
        task = ForecastTask.objects.select_for_update(of=('self',)).select_related('point__source', 'point__asset', 'current_model').get(pk=task_id)
        if not task.enabled or not task.point.source.enabled or task.next_check_at and task.next_check_at > now:
            return {'runs': 0, 'queued': 0}
        task.next_check_at, task.last_checked_at = now+timedelta(seconds=task.check_interval_seconds), now
        model = task.current_model
        queued = 0
        if model is None or model.revision != task.revision or model.configuration != configuration(task):
            if model:
                task.current_model = None
            previous_failure = task.training_jobs.filter(revision=task.revision, status='failed').order_by('-id').first()
            # Retry controlled failures after five minutes; pending requests remain idempotent.
            if not previous_failure or (now-previous_failure.finished_at).total_seconds() >= 300:
                _, created = request_training(task.pk)
                queued += int(created)
            latest = load_series(task.point, 1)
            create_run(task, status='awaiting_model', data_position=position(latest[-1]) if latest else {}, evidence={'reason': 'training_required'})
            task.save(update_fields=['current_model', 'next_check_at', 'last_checked_at'])
            return {'runs': 1, 'queued': queued}
        previous = Observation.objects.filter(pk=task.last_observation_id).values('observed_at', 'sample_index').first() if task.last_observation_id else None
        if previous:
            rows, context_size = load_after(task.point, previous, lag=task.lag_samples, limit=100)
            new_indices = list(range(context_size, len(rows)))
        else:
            rows = load_series(task.point, max(160, task.lag_samples+101))
            new_indices = [index for index in range(task.lag_samples, len(rows)) if in_test_holdout(rows[index], model)][-60:]
        if not rows:
            create_run(task, status='no_data', data_position={}, evidence={'reason': 'no_measurements_received'})
            task.save(update_fields=['next_check_at', 'last_checked_at'])
            return {'runs': 1, 'queued': queued}
        created_runs = 0
        columns = exogenous_columns(task, model, rows)
        for index in new_indices:
            current = rows[index]
            context = rows[index-task.lag_samples:index+1]
            if current['observed_at'] and scope(task) == 'live' and current['observed_at'] > now+timedelta(seconds=5):
                run = create_run(task, status='clock_skew', data_position=position(current),
                                evidence={'reason': 'source_timestamp_in_future'})
                # Do not consume a future source coordinate: subsequent corrected samples must remain eligible.
                created_runs += 1
                break
            elif len(context) < task.lag_samples+1 or not contiguous(context, model.cadence_seconds):
                task.candidate_count = 0
                run = create_run(task, status='data_gap', data_position=position(current),
                                evidence={'reason': 'invalid_quality_or_noncontiguous_context'})
            elif not after_training(current, model):
                run = create_run(task, status='training_overlap', data_position=position(current),
                                evidence={'reason': 'actual_used_for_training_no_residual_judgment'})
            else:
                observed_exo = exogenous_input(model, columns, index)
                observed_prediction = float(predict(model.parameters, [row['value'] for row in context[:-1]], observed_exo)[0,0])
                residual = abs(current['value']-observed_prediction)
                future = predict(model.parameters, [row['value'] for row in context[1:]], exogenous_input(model, columns, index+1))[0]
                anomalous = residual > model.threshold
                run = create_run(task, status='anomaly' if anomalous else 'normal', data_position=position(current),
                                 actual=current['value'], predicted=observed_prediction, residual=residual,
                                 threshold=model.threshold, anomalous=anomalous, forecast=future_rows(model, current, future),
                                 evidence={'model_revision': model.revision, 'training_end': model.training_position,
                                           'interval_semantics': 'empirical_calibration_residual_band',
                                           'safety_limit': False, 'actual_excluded_from_training': True,
                                           **({'exogenous_used': observed_exo is not None} if columns is not None else {})})
                episode_update(task, run)
            task.last_observation_id = current['id']
            created_runs += 1
        if previous is not None and len(new_indices) == 100:
            # Bound each cycle, then continue the next batch promptly from this committed cursor.
            task.next_check_at = now
        if created_runs == 0:
            latest = load_series(task.point, 1)[-1]
            live_age = (now-latest['observed_at']).total_seconds() if scope(task) == 'live' and latest['observed_at'] else None
            stale = live_age is not None and live_age > max(task.check_interval_seconds*2, (model.cadence_seconds or 0)*3)
            # Preserve the source-positioned last forecast. A repeated check never advances it to wall time.
            previous_run = task.runs.filter(model=model).exclude(forecast=[]).order_by('-id').first()
            saved_forecast = previous_run.forecast if previous_run else []
            origin_position = (previous_run.evidence.get('forecast_origin_position') or previous_run.data_position) if previous_run else None
            origin_run_id = (previous_run.evidence.get('forecast_origin_run_id') or previous_run.pk) if previous_run else None
            recomputed = False
            if not previous_run and not (live_age is not None and live_age < -5):
                context = load_series(task.point, task.lag_samples)
                if len(context) == task.lag_samples and contiguous(context, model.cadence_seconds):
                    # New model/configuration can project future values from existing data without judging that actual again.
                    saved_forecast = future_rows(model, latest, predict(model.parameters, [row['value'] for row in context],
                                                                        exogenous_input(model, exogenous_columns(task, model, context), len(context)))[0])
                    origin_position = position(latest)
                    recomputed = True
            record_unchanged(task, 'clock_skew' if live_age is not None and live_age < -5 else ('data_stale' if stale else 'data_unchanged'),
                             position(latest), saved_forecast,
                             {'reason': 'no_new_source_position', 'age_seconds': live_age,
                              'forecast_origin_unchanged': True,
                              'forecast_recomputed_without_scoring': recomputed,
                              'forecast_origin_run_id': origin_run_id,
                              'forecast_origin_position': origin_position})
            created_runs = 1
        if scope(task) != 'replay' and model.created_at+timedelta(seconds=task.retrain_interval_seconds) <= now:
            # Only retrain when measurements after this model's captured data are available.
            if rows[-1]['id'] != model.data_position.get('observation_id'):
                _, created = request_training(task.pk)
                queued += int(created)
        task.save(update_fields=['next_check_at', 'last_checked_at', 'last_observation_id', 'candidate_count'])
        return {'runs': created_runs, 'queued': queued}


def evaluate_due(now=None):
    now = now or timezone.now()
    task_ids = list(ForecastTask.objects.filter(enabled=True, point__source__enabled=True).filter(
        Q(next_check_at__isnull=True) | Q(next_check_at__lte=now)).order_by('next_check_at', 'id').values_list('id', flat=True)[:20])
    result = {'tasks': len(task_ids), 'runs': 0, 'queued': 0}
    for task_id in task_ids:
        try:
            report = evaluate_task(task_id, now)
        except Exception:
            # A corrupt or unavailable model cannot stop the other tasks or threshold/missing alerts.
            with transaction.atomic():
                task = ForecastTask.objects.select_for_update(of=('self',)).select_related('point__source', 'point__asset', 'current_model').get(pk=task_id)
                latest = load_series(task.point, 1)
                create_run(task, status='inference_error', data_position=position(latest[-1]) if latest else {},
                           evidence={'reason': 'prediction_check_failed'})
                task.last_checked_at, task.next_check_at = now, now+timedelta(seconds=task.check_interval_seconds)
                task.save(update_fields=['last_checked_at', 'next_check_at'])
            report = {'runs': 1, 'queued': 0}
        result['runs'] += report['runs']
        result['queued'] += report['queued']
    return result
