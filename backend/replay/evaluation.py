"""Read-only evaluation, with complete bounded raw inputs for recomputation."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
from django.core.serializers.json import DjangoJSONEncoder
from industrial.models import Observation
from forecasting.models import ForecastTask, ForecastRun, ForecastEpisode
from alerts.models import AlertEpisode
from .faults import TYPES
from .storage import directory, read_json, session

TOLERANCE = 12


def average(values):
    return statistics.fmean(values) if values else None


def matches(event, fault):
    return event['point_key'] == fault['point_key'] and fault['start_index'] <= event['sample_index'] <= fault['end_index'] + TOLERANCE


def detection_summary(faults, events, cadence=5):
    details = []
    for fault in faults:
        hits = sorted((event for event in events if matches(event, fault)), key=lambda event: event['sample_index'])
        delay = hits[0]['sample_index'] - fault['start_index'] if hits else None
        details.append({'id': fault['id'], 'type': fault['type'], 'point_key': fault['point_key'],
            'detected': bool(hits), 'delay_samples': delay, 'delay_data_seconds': delay * cadence if delay is not None else None,
            'detectors': sorted(set(hit['detector'] for hit in hits)), 'events': hits})
    groups = []
    for kind in TYPES:
        rows = [row for row in details if row['type'] == kind]
        delays = [row['delay_samples'] for row in rows if row['detected']]
        groups.append({'type': kind, 'count': len(rows), 'detected': len(delays),
            'detection_rate': len(delays) / len(rows) if rows else None,
            'median_delay_samples': statistics.median(delays) if delays else None,
            'max_delay_samples': max(delays) if delays else None,
            'median_delay_data_seconds': statistics.median(delays) * cadence if delays else None,
            'max_delay_data_seconds': max(delays) * cadence if delays else None,
            'detected_by_forecast': sum('forecast_residual' in row['detectors'] for row in rows),
            'detected_by_rule': sum('missing_rule' in row['detectors'] for row in rows)})
    return {'faults': details, 'by_type': groups, 'count': len(details), 'detected': sum(row['detected'] for row in details),
            'detection_rate': sum(row['detected'] for row in details) / len(details) if details else None}


def false_alarm_summary(events, windows, start, end, point_count, cadence=5):
    eligible = [event for event in events if start <= event['sample_index'] < end]
    false = [event for event in eligible if not any(matches(event, fault) for fault in windows)]
    hours = (end - start) * cadence / 3600
    return {'event_count': len(eligible), 'false_events': false, 'false_count': len(false),
            'monitored_points': point_count, 'data_hours': hours, 'point_hours': hours * point_count,
            'false_per_point_hour': len(false) / (point_count * hours),
            'by_detector': dict(Counter(event['detector'] for event in false))}


def forecast_metrics(runs, observations, start, end, horizon=12):
    actual = {row['sample_index']: row['value'] for row in observations if row['quality'] == 'good' and row['value'] is not None}
    scored = [row for row in runs if row['status'] in ('normal', 'anomaly') and start <= row['sample_index'] < end]
    if len({row['sample_index'] for row in scored}) != len(scored):
        raise ValueError('duplicate_scored_coordinate')
    one, baseline = [], []
    errors, baselines, coverage = ([[] for _ in range(horizon)] for _ in range(3))
    for row in scored:
        index = row['sample_index']
        if index in actual and index - 1 in actual:
            one.append(abs(actual[index] - row['predicted']))
            baseline.append(abs(actual[index] - actual[index - 1]))
        for future in row['forecast']:
            step, target = future['step'] - 1, future.get('sample_index')
            if 0 <= step < horizon and target in actual and start <= target < end:
                errors[step].append(abs(actual[target] - future['predicted']))
                baselines[step].append(abs(actual[target] - actual[index]))
                coverage[step].append(float(future['lower'] <= actual[target] <= future['upper']))
    flattened = lambda arrays: [value for values in arrays for value in values]
    return {'one_step': {'samples': len(one), 'mae': average(one), 'persistence_mae': average(baseline)},
        'horizon': horizon, 'multistep': {'samples': len(flattened(errors)), 'mae': average(flattened(errors)),
                                        'persistence_mae': average(flattened(baselines)),
                                        'per_horizon_samples': [len(values) for values in errors],
                                        'per_horizon_mae': [average(values) for values in errors],
                                        'per_horizon_persistence_mae': [average(values) for values in baselines]},
        'interval_coverage': {'nominal': .99, 'empirical': average(flattened(coverage)),
                              'mean_across_horizons': average([average(values) for values in coverage if values]),
                              'per_horizon': [average(values) for values in coverage]},
        'status_counts': dict(Counter(row['status'] for row in runs if start <= row['sample_index'] < end))}


def offline_episodes(runs, point_key, consecutive):
    count, active, previous, result = 0, False, None, []
    for row in runs:
        index = row['sample_index']
        if row['status'] not in ('normal', 'anomaly'):
            if row['status'] == 'data_gap':
                count = 0
            continue
        if previous is not None and index != previous + 1:
            count = 0
        previous = index
        if row['anomalous']:
            count += 1
            if not active and count >= consecutive:
                result.append({'detector': 'forecast_residual', 'point_key': point_key, 'sample_index': index})
                active = True
        else:
            count, active = 0, False
    return result


def snapshot(source):
    metadata = source.metadata
    point_count = source.points.count()
    points = {}
    for task in ForecastTask.objects.filter(point__source=source).select_related('point', 'current_model').order_by('point__key'):
        model = task.current_model
        rows = list(ForecastRun.objects.filter(task_id=task.pk, model_id=model.pk).order_by('id').values(
            'id', 'data_position', 'status', 'actual', 'predicted', 'residual', 'threshold', 'anomalous', 'forecast'))
        runs = []
        for row in rows:
            coordinate = row.pop('data_position')
            if type(coordinate.get('sample_index')) is int and metadata['train_end'] <= coordinate['sample_index'] < metadata['play_end']:
                runs.append({**row, 'sample_index': coordinate['sample_index'], 'raw_time': coordinate.get('raw_time')})
        observations = list(Observation.objects.filter(point=task.point, sample_index__gte=metadata['play_start'] - 1,
                             sample_index__lt=metadata['play_end']).order_by('sample_index').values('sample_index', 'raw_time', 'value', 'quality'))
        points[task.point.key] = {'unit': task.point.unit, 'model_id': model.pk, 'algorithm': model.algorithm,
                                'parameters': model.parameters, 'configuration': model.configuration,
                                'threshold': model.threshold, 'interval_widths': model.interval_widths,
                                'runs': runs, 'observations': observations}
    events = []
    for episode in AlertEpisode.objects.filter(source=source).select_related('point'):
        index = episode.trigger_position.get('sample_index')
        if type(index) is int:
            events.append({'id': episode.pk, 'detector': 'missing_rule', 'point_key': episode.point.key,
                           'sample_index': index, 'detected_at': episode.detected_at.isoformat()})
    for episode in ForecastEpisode.objects.filter(source=source).select_related('point', 'trigger_run'):
        index = episode.trigger_run.data_position.get('sample_index')
        if type(index) is int:
            events.append({'id': episode.pk, 'detector': 'forecast_residual', 'point_key': episode.point.key,
                           'sample_index': index, 'detected_at': episode.detected_at.isoformat()})
    return {'session': source.key, 'metadata': {key: metadata[key] for key in (
                'variant', 'train_end', 'seed_start', 'play_start', 'play_end', 'sampling_interval_s', 'plan_sha256')},
            'point_count': point_count, 'points': points, 'events': events,
            'ground_truth': read_json(directory(source.key) / 'ground_truth.json')}


def recompute(raw):
    clean, faults = raw['clean'], raw['faults']
    start, end = clean['metadata']['play_start'], clean['metadata']['play_end']
    cadence = clean['metadata']['sampling_interval_s']
    labels = faults['ground_truth']['faults'] + faults['ground_truth'].get('injections', [])
    result = {'detection': detection_summary(labels, faults['events'], cadence),
              'clean_false_alarms': false_alarm_summary(clean['events'], clean['ground_truth']['source_missing'], start, end, clean['point_count'], cadence),
              'faults_outside_window': false_alarm_summary(faults['events'], labels + faults['ground_truth']['source_missing'], start, end, faults['point_count'], cadence),
              'forecast_accuracy': {key: {'unit': point['unit'], 'algorithm': point['algorithm'],
                    **forecast_metrics(point['runs'], point['observations'], start, end)} for key, point in clean['points'].items()},
              'sensitivity': []}
    for consecutive in (1, 2, 3):
        streams = {}
        for name, source in (('clean', clean), ('faults', faults)):
            streams[name] = [event for event in source['events'] if event['detector'] == 'missing_rule']
            for key, point in source['points'].items():
                streams[name].extend(offline_episodes(point['runs'], key, consecutive))
        result['sensitivity'].append({'min_consecutive': consecutive,
            'detection': detection_summary(labels, streams['faults'], cadence),
            'clean_false_alarms': false_alarm_summary(streams['clean'], clean['ground_truth']['source_missing'], start, end, clean['point_count'], cadence)})
    return result


def evaluate(faults_key, clean_key, output):
    clean_source, faults_source = session(clean_key), session(faults_key)
    if clean_source.metadata['variant'] != 'clean' or faults_source.metadata['variant'] != 'faults':
        raise ValueError('evaluation_requires_clean_and_faults_variants')
    for source in (clean_source, faults_source):
        if not (directory(source.key) / 'DONE.txt').exists():
            raise ValueError('evaluation_requires_completed_drained_replay')
        if Observation.objects.filter(point__source=source, observed_at__isnull=False).exists():
            raise ValueError('replay_timestamp_semantics_violated')
    clean, faults = snapshot(clean_source), snapshot(faults_source)
    for field in ('train_end', 'seed_start', 'play_start', 'play_end', 'sampling_interval_s'):
        if clean['metadata'][field] != faults['metadata'][field]:
            raise ValueError('evaluation_ranges_differ')
    for key, point in clean['points'].items():
        other = faults['points'].get(key)
        if other is None or any(point[field] != other[field] for field in ('parameters', 'configuration', 'threshold', 'interval_widths')):
            raise ValueError('clean_faults_model_parameters_differ')
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    raw = {'schema': 'replay-evaluation-v1', 'created_at': datetime.now(timezone.utc).isoformat(),
        'definitions': {'event_trigger_match': 'same point, trigger index in [start, inclusive_end+12]',
                        'delay': 'source samples; multiply by 5 for data seconds, not wall seconds',
                        'false_alarm': 'event episodes outside all labelled same-point windows including tolerance',
                        'exposure': 'all 10 points monitored by missing rules, 3 also have forecast detectors',
                        'forecast': 'clean play interval, normal/anomaly only, same valid samples for persistence',
                        'sensitivity': 'offline episode reconstruction; no server configuration changes'},
        'models_identical': True, 'clean': clean, 'faults': faults}
    result = recompute(raw)
    if len(result['forecast_accuracy']) != 3 or any(
            not point['one_step']['samples'] or not point['multistep']['samples']
            for point in result['forecast_accuracy'].values()):
        raise ValueError('evaluation_requires_three_points_with_valid_predictions')
    raw['summary'] = result
    with (output / 'metrics.json').open('x', encoding='utf-8') as stream:
        json.dump(raw, stream, cls=DjangoJSONEncoder, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    for name, data in (('clean', clean), ('faults', faults)):
        (output / (name + '-ground_truth.json')).write_text(json.dumps(data['ground_truth'], ensure_ascii=False, indent=2), encoding='utf-8')
    from .figures import render_figures, write_report
    render_figures(raw, output)
    write_report(raw, output)
    with (output / 'metrics.json').open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    (output / 'metrics.sha256').write_text(digest + '\n', encoding='utf-8')
    return {'output': str(output), 'models_identical': True, 'detection': result['detection']['detection_rate']}
