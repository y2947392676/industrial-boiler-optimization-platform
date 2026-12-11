"""Seed a new append-only replay source before enabling its training jobs."""
import hashlib
import json
import math
from pathlib import Path
import secrets
from datetime import datetime, timezone
import numpy as np
from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.db.models import Max
from industrial.models import DataSource, Asset, MeasurementPoint, Observation, ImportBatch
from forecasting.models import ForecastTask
from alerts.engine import seed_missing_rules
from alerts.models import WarningRule
from .faults import validate_fault
from .storage import directory, token_file, write_json

POINTS = ('steam_flow', 'steam_pressure', 'steam_temperature_c')
SOURCE = 'zhejiang_boiler_2025'


def signature(rows):
    normalized = [{key: row[key] for key in ('sample_index', 'raw_time', 'value', 'quality')} for row in rows]
    raw = json.dumps(normalized, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return {'count': len(rows), 'value_sum': math.fsum(row['value'] for row in rows if row['value'] is not None),
            'sha256': hashlib.sha256(raw).hexdigest()}


def source_missing(original, start, end):
    rows = Observation.objects.filter(point__source=original, quality='missing', sample_index__gte=start,
                                      sample_index__lt=end).order_by('point_id', 'sample_index')
    windows = []
    for row in rows.select_related('point'):
        if windows and windows[-1]['point_key'] == row.point.key and windows[-1]['end_index'] == row.sample_index - 1:
            windows[-1].update(end_index=row.sample_index, end_raw_time=row.raw_time)
        else:
            windows.append({'type': 'source_missing', 'synthetic': False, 'point_key': row.point.key,
                            'start_index': row.sample_index, 'end_index': row.sample_index,
                            'start_raw_time': row.raw_time, 'end_raw_time': row.raw_time})
    return windows


def expand_fault(definition, *, original, seed, ordinal, play_start, play_end):
    item = dict(definition)
    validate_fault(item)
    if item.get('point_key') not in POINTS or type(item.get('offset')) is not int or item['offset'] < 0:
        raise ValueError('invalid_fault_point_or_offset')
    start = play_start + item['offset']
    end = start + item['length'] - 1
    if end >= play_end:
        raise ValueError('fault_outside_play_range')
    query = Observation.objects.filter(point__source=original, point__key=item['point_key'])
    positions = dict(query.filter(sample_index__in=(start, end)).values_list('sample_index', 'raw_time'))
    if len(positions) != (1 if start == end else 2):
        raise ValueError('fault_source_coordinates_missing')
    item.update(start_index=start, end_index=end, rng_seed=int(seed) + ordinal,
                synthetic=True, start_raw_time=positions[start], end_raw_time=positions[end])
    if item['type'] == 'freeze':
        previous = query.filter(sample_index__lt=start, quality='good', value__isnull=False).order_by('-sample_index').first()
        if previous is None:
            raise ValueError('freeze_requires_previous_good_value')
        item['freeze_value'] = previous.value
    item['skipped_source_missing'] = list(query.filter(sample_index__range=(start, end), quality='missing')
                                        .values_list('sample_index', flat=True))
    return item


def prepare(*, variant, plan=None, train_end=43200, play_start=45540, play_end=None,
            wait=600, window_samples=12000, train=True):
    if variant not in ('clean', 'demo', 'faults'):
        raise ValueError('invalid_replay_variant')
    original = DataSource.objects.get(key=SOURCE)
    maximum = Observation.objects.filter(point__source=original).aggregate(value=Max('sample_index'))['value']
    play_end = (maximum + 1 if variant == 'demo' else play_start + 6900) if play_end is None else play_end
    seed_start = train_end - window_samples
    if not 0 <= seed_start < train_end <= play_start < play_end <= maximum + 1:
        raise ValueError('invalid_seed_bridge_play_ranges')
    if wait < 1:
        raise ValueError('training_wait_must_be_positive')
    if plan is None and variant != 'clean':
        plan = settings.PROJECT_DIR / 'data' / 'replay' / 'plans' / ('demo-v1.json' if variant == 'demo' else 'evaluation-v1.json')
    if plan and variant == 'clean':
        raise ValueError('clean_replay_forbids_synthetic_plan')
    raw = Path(plan).read_bytes() if plan else None
    definition = json.loads(raw) if raw else {'plan_id': 'clean-v1', 'seed': 20261019, 'faults': []}
    faults = [expand_fault(fault, original=original, seed=definition['seed'], ordinal=i,
                          play_start=play_start, play_end=play_end) for i, fault in enumerate(definition['faults'])]
    for i, fault in enumerate(faults):
        for other in faults[:i]:
            if fault['point_key'] == other['point_key'] and fault['start_index'] <= other['end_index'] and other['start_index'] <= fault['end_index']:
                raise ValueError('overlapping_faults_on_one_point')
    key = 'replay-zj-' + variant + '-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S') + '-' + secrets.token_hex(3)
    folder = directory(key)
    folder.mkdir(parents=True, exist_ok=False)
    metadata = {'replay_of': SOURCE, 'variant': variant, 'train_end': train_end, 'seed_start': seed_start,
                'play_start': play_start, 'play_end': play_end, 'plan_id': definition['plan_id'],
                'plan_sha256': hashlib.sha256(raw).hexdigest() if raw else None,
                'synthetic_faults': variant != 'clean', 'notify': variant == 'demo',
                'public_historical': True, 'target_factory': False, 'sampling_interval_s': 5,
                'time_semantics': 'source_local_unknown_timezone', 'sigma_diff': {}, 'seed_verification': {}}
    try:
        with transaction.atomic():
            replay = DataSource.objects.create(key=key, name='Zhejiang boiler · historical replay (' + variant + ')',
                nature='replay', enabled=False, metadata=metadata, origin_url=original.origin_url,
                license=original.license, description='Historical public data replay; not a live plant. Fault injection is synthetic.')
            assets = {asset.pk: Asset.objects.create(source=replay, key=asset.key, name=asset.name, kind=asset.kind)
                      for asset in original.assets.order_by('id')}
            batch = ImportBatch.objects.create(source=replay, idempotency_key='seed', payload_sha256='0' * 64,
                method='replay_seed', manifest={'source': SOURCE, 'start': seed_start, 'end': train_end})
            cursors = {}
            for point in original.points.order_by('id'):
                clone = MeasurementPoint.objects.create(source=replay, asset=assets[point.asset_id], key=point.key,
                    name=point.name, unit=point.unit, description=point.description)
                rows = list(Observation.objects.filter(point=point, sample_index__gte=seed_start, sample_index__lt=train_end)
                            .order_by('sample_index').values('sample_index', 'raw_time', 'value', 'quality'))
                if len(rows) != window_samples or [row['sample_index'] for row in rows] != list(range(seed_start, train_end)):
                    raise ValueError('seed_is_not_complete')
                Observation.objects.bulk_create([Observation(point=clone, batch=batch, identity='i:' + str(row['sample_index']),
                    observed_at=None, **row) for row in rows], batch_size=1000)
                copied = list(Observation.objects.filter(point=clone).order_by('sample_index')
                              .values('sample_index', 'raw_time', 'value', 'quality'))
                proof = signature(rows)
                if signature(copied) != proof:
                    raise ValueError('seed_copy_verification_failed')
                metadata['seed_verification'][point.key] = proof
                diffs = [b['value'] - a['value'] for a, b in zip(rows, rows[1:])
                         if a['quality'] == b['quality'] == 'good' and a['value'] is not None
                         and b['value'] is not None and b['sample_index'] == a['sample_index'] + 1]
                metadata['sigma_diff'][point.key] = float(np.std(diffs)) if diffs else 0.
                last = Observation.objects.filter(point=clone).order_by('-sample_index').first()
                cursors[clone.pk] = last.pk
                if point.key in POINTS:
                    ForecastTask.objects.create(point=clone, name=point.name + ' · replay', window_samples=window_samples,
                        lag_samples=12, horizon_samples=12, check_interval_seconds=5, retrain_interval_seconds=2592000,
                        min_consecutive=2, anomaly_quantile=.99, last_observation_id=last.pk)
            if len(metadata['seed_verification']) != 10 or replay.points.filter(key__in=POINTS).count() != 3:
                raise ValueError('replay_requires_ten_points_and_three_tasks')
            batch.rows_created = batch.rows_received = window_samples * 10
            batch.payload_sha256 = hashlib.sha256(json.dumps(metadata['seed_verification'], sort_keys=True).encode()).hexdigest()
            batch.save()
            secret = secrets.token_urlsafe(48)
            private = token_file(key)
            private.parent.mkdir(parents=True, exist_ok=True)
            with private.open('x', encoding='utf-8') as stream:
                stream.write(secret + '\n')
            private.chmod(0o600)
            replay.token_hash = hashlib.sha256(secret.encode()).hexdigest()
            replay.metadata, replay.enabled = metadata, True
            replay.save(update_fields=['metadata', 'enabled', 'token_hash'])
            seed_missing_rules(replay.pk)
            for rule in WarningRule.objects.filter(point__source=replay):
                rule.last_processed_id, rule.last_sample_index = cursors[rule.point_id], train_end - 1
                rule.save(update_fields=['last_processed_id', 'last_sample_index'])
        ground_truth = {'schema': 'replay-ground-truth-v1', 'session': key,
                        'disclaimer': 'Historical replay; injected faults are synthetic. Detectors do not read this file.',
                        'plan_id': definition['plan_id'], 'plan_sha256': metadata['plan_sha256'],
                        'seed': definition['seed'], 'faults': faults,
                        'source_missing': source_missing(original, play_start, play_end)}
        write_json(folder / 'ground_truth.json', ground_truth)
        write_json(folder / 'status.json', {'state': 'preparing', 'updated_at': datetime.now(timezone.utc).isoformat()})
        if train:
            call_command('request_forecast_training', source=key, wait=wait)
        write_json(folder / 'status.json', {'state': 'prepared', 'speed': None,
                   'last_sample_index': train_end - 1, 'sent_rows': 0, 'updated_at': datetime.now(timezone.utc).isoformat()})
        return replay
    except Exception:
        DataSource.objects.filter(key=key).update(enabled=False)
        (folder / 'FAILED.txt').write_text('prepare_failed; source retained and disabled\n', encoding='utf-8')
        raise
