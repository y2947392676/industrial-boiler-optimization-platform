"""Offline detector benchmark on public datasets with seeded synthetic faults.

Reads the import manifests under data/public_ingestion (no database), calibrates every
detector on the first half of each source and evaluates on the second half. Faults come
from replay.faults (the same functions the live replay uses) plus a bias fault for
correlated pairs. Detection counts only episodes that open on the faulted point (or its
pair) inside the fault window; the same windows are also checked on the clean data so
chance hits are visible. Results describe these public datasets only, not a target plant.
"""
import csv
import json
import math
from pathlib import Path

import numpy as np

from replay.faults import DEFAULTS, apply_fault
from . import detectors as D

GRACE = D.WINDOW                 # samples after a fault that still count as (late) detection
LEGACY_POINTS = {'zhejiang_boiler_2025': ('steam_flow', 'steam_pressure', 'steam_temperature_c')}
BIAS_MAGNITUDES = (.5, 1., 2., 3.)   # in standard deviations of the point's training signal


def load(manifest_path):
    manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    folder = Path(manifest_path).parent
    points = {p['key']: {'name': p['name'], 'asset': p['asset_key'], 'unit': p['unit']} for p in manifest['points']}
    rows = {}
    with (folder / manifest['observations']['path']).open(encoding='utf-8', newline='') as stream:
        for row in csv.DictReader(stream):
            good = row['quality'] == 'good' and row['value'] not in ('', None)
            rows.setdefault(row['point_key'], {})[int(row['sample_index'])] = float(row['value']) if good else None
    length = max(max(series) for series in rows.values()) + 1
    series = {key: D.as_array([rows.get(key, {}).get(i) for i in range(length)]) for key in points}
    interval = manifest['source'].get('metadata', {}).get('sampling_interval_s')
    return {'key': manifest['source']['key'], 'points': points, 'series': series, 'length': length, 'interval_s': interval}


def build(source, split):
    """Detector specifications calibrated on [0, split). Unsuitable detectors are listed, not hidden."""
    specs, unsuitable = [], []
    train = {key: values[:split] for key, values in source['series'].items()}
    for key in source['points']:
        specs.append({'kind': 'missing', 'points': [key], 'config': {}, 'min': 1, 'clear': 1})
        for kind in ('frozen', 'volatility', 'jump'):
            config = D.calibrate(kind, train[key])
            if config is None:
                unsuitable.append({'kind': kind, 'point': key})
            else:
                specs.append({'kind': kind, 'points': [key], 'config': config, 'min': 1, 'clear': D.WINDOW})
    keys = sorted(source['points'])
    for i, x in enumerate(keys):
        for y in keys[i + 1:]:
            if source['points'][x]['asset'] != source['points'][y]['asset']:
                continue
            config = D.calibrate('pair', train[x], train[y])
            if config is not None:
                specs.append({'kind': 'pair', 'points': [x, y], 'config': {**config, 'partner': y}, 'min': 1, 'clear': D.WINDOW})
    for key in LEGACY_POINTS.get(source['key'], ()):
        residual = np.abs(np.diff(train[key]))
        threshold = float(np.nanquantile(residual, .99))
        specs.append({'kind': 'legacy_residual', 'points': [key], 'config': {'threshold': threshold}, 'min': 2, 'clear': 1, 'legacy': True})
    return specs, unsuitable


def episodes(spec, series, start, end):
    """Open/close sample indices of the episodes one detector produces on [start, end)."""
    x = series[spec['points'][0]]
    y = series[spec['points'][1]] if spec['kind'] == 'pair' else None
    state, result, current = D.new_state(spec['kind']), [], None
    # Warm the detector on the samples just before the evaluated range, as the monitor would have.
    warm = max(0, start - 4 * D.WINDOW)
    for index in range(warm, end):
        value = None if not math.isfinite(x[index]) else float(x[index])
        if spec['kind'] == 'missing':
            decision = 'trigger' if value is None else 'clear'
        elif spec['kind'] == 'legacy_residual':
            previous = x[index - 1] if index else math.nan
            if value is None or not math.isfinite(previous):
                decision = 'hold'
            else:
                decision = 'trigger' if abs(value - previous) > spec['config']['threshold'] else 'clear'
        else:
            other = None if y is None or not math.isfinite(y[index]) else float(y[index])
            decision, _ = D.step(spec['kind'], spec['config'], state, value, other)
        event = D.track(state['episode'], decision, spec['min'], spec['clear'])
        if index < start:
            continue
        if event == 'open':
            current = [index, None]
            result.append(current)
        elif event == 'close' and current is not None:
            current[1] = index
            current = None
    return result


def plan(source, split, kind, count, rng, points=None):
    """Seeded, non-overlapping fault instances in equal slots of the evaluation range."""
    keys = sorted(points or source['points'])
    length = DEFAULTS[kind][0] if kind in DEFAULTS else 240
    slot = (source['length'] - split) // count
    margin = 4 * D.WINDOW
    if slot < length + 2 * margin:
        raise ValueError('evaluation_range_too_short')
    faults = []
    for i in range(count):
        for _ in range(50):
            point = keys[int(rng.integers(len(keys)))]
            start = split + i * slot + margin + int(rng.integers(slot - length - 2 * margin))
            window = source['series'][point][start - margin:start + length]
            if np.isfinite(window).all():
                faults.append({'type': kind, 'point_key': point, 'start_index': start, 'length': length,
                               'magnitude_sigma': DEFAULTS[kind][1] if kind in DEFAULTS else 0, 'period': 6,
                               'rng_seed': int(rng.integers(2**31))})
                break
    return faults


def inject(source, faults, sigma):
    series = {key: values.copy() for key, values in source['series'].items()}
    for fault in faults:
        x, key = series[fault['point_key']], fault['point_key']
        if fault['type'] == 'freeze':
            fault['freeze_value'] = float(x[fault['start_index'] - 1])
        for index in range(fault['start_index'], fault['start_index'] + fault['length']):
            if fault['type'] == 'bias':
                x[index] = x[index] + fault['magnitude']
                continue
            value = None if not math.isfinite(x[index]) else float(x[index])
            record = apply_fault({'sample_index': index, 'point_key': key, 'value': value,
                                  'quality': 'good' if value is not None else 'missing'}, fault, sigma[key])
            x[index] = math.nan if record['value'] is None else record['value']
    return series


def hits(specs, runs, fault):
    """First episode opening on the faulted point inside the fault window plus grace."""
    start, end = fault['start_index'], fault['start_index'] + fault['length'] - 1
    found = []
    for spec, opened in zip(specs, runs):
        if fault['point_key'] not in spec['points']:
            continue
        found += [(index, spec['kind']) for index, _ in opened if start <= index <= end + GRACE]
    return min(found) if found else None


def evaluate(manifest_path, instances=10, seed=20261101):
    source = load(manifest_path)
    split = source['length'] // 2
    specs, unsuitable = build(source, split)
    sigma = {key: D.noise_scale(values[:split]) or 0. for key, values in source['series'].items()}
    hours = (source['length'] - split) * (source['interval_s'] or 0) / 3600
    clean = [episodes(spec, source['series'], split, source['length']) for spec in specs]
    current = [spec for spec in specs if not spec.get('legacy')]
    legacy = [spec for spec in specs if spec['kind'] in ('missing', 'legacy_residual')]
    per_detector = {}
    for spec, opened in zip(specs, clean):
        entry = per_detector.setdefault(spec['kind'], {'detectors': 0, 'episodes': 0})
        entry['detectors'] += 1
        entry['episodes'] += len(opened)
    point_hours = len(source['points']) * hours
    new_alarm_kinds = ('frozen', 'volatility', 'jump', 'pair')
    new_clean = sorted(index for spec, opened in zip(specs, clean) if spec['kind'] in new_alarm_kinds for index, _ in opened)
    ten_minutes = max(1, round(600 / (source['interval_s'] or 600)))
    peak = max((sum(1 for other in new_clean if index <= other < index + ten_minutes) for index in new_clean), default=0)
    result = {'source': source['key'], 'points': len(source['points']), 'samples': source['length'],
              'train': [0, split], 'evaluation': [split, source['length']], 'interval_s': source['interval_s'],
              'evaluation_hours': hours, 'detectors': {kind: value['detectors'] for kind, value in per_detector.items()},
              'unsuitable': unsuitable, 'pairs': [spec['points'] for spec in specs if spec['kind'] == 'pair'],
              'clean': {'episodes_by_kind': {kind: value['episodes'] for kind, value in per_detector.items()},
                        'new_detector_alarms_per_point_hour': len(new_clean) / point_hours if point_hours else None,
                        'new_detector_alarms_per_hour': len(new_clean) / hours if hours else None,
                        'peak_new_alarms_in_10_minutes': peak},
              'faults': {}, 'bias': {}}
    rng = np.random.default_rng(seed)
    for kind in DEFAULTS:
        faults = plan(source, split, kind, instances, rng)
        faulted = inject(source, faults, sigma)
        touched = {fault['point_key'] for fault in faults}
        runs = [episodes(spec, faulted, split, source['length']) if set(spec['points']) & touched else opened
                for spec, opened in zip(specs, clean)]
        rows = []
        for fault in faults:
            end = fault['start_index'] + fault['length'] - 1
            new, old = hits(current, [r for s, r in zip(specs, runs) if not s.get('legacy')], fault), \
                hits(legacy, [r for s, r in zip(specs, runs) if s['kind'] in ('missing', 'legacy_residual')], fault)
            chance = hits(current, [r for s, r in zip(specs, clean) if not s.get('legacy')], fault)
            rows.append({'point': fault['point_key'], 'start': fault['start_index'], 'length': fault['length'],
                         'new': None if new is None else {'delay': new[0] - fault['start_index'], 'kind': new[1], 'during': new[0] <= end},
                         'legacy': None if old is None else {'delay': old[0] - fault['start_index'], 'kind': old[1]},
                         'clean_hit_same_window': chance is not None})
        # Only an alarm while the fault lasts counts. Injected faults end by snapping back to the
        # original data, an artefact a real drift or step would not have, so later alarms are listed apart.
        detected = [row for row in rows if row['new'] and row['new']['during']]
        result['faults'][kind] = {
            'instances': len(rows), 'detected': len(detected),
            'alarm_only_after_end': sum(1 for row in rows if row['new'] and not row['new']['during']),
            'legacy_detected': sum(1 for row in rows if row['legacy'] and row['legacy']['delay'] < row['length']),
            'clean_hits_same_window': sum(row['clean_hit_same_window'] for row in rows),
            'median_delay_samples': float(np.median([row['new']['delay'] for row in detected])) if detected else None,
            'first_detector': {k: sum(1 for row in detected if row['new']['kind'] == k) for k in sorted({row['new']['kind'] for row in detected})},
            'rows': rows}
    for spec in [s for s in specs if s['kind'] == 'pair']:
        x, y = spec['points']
        sd = float(np.nanstd(source['series'][x][:split]))
        name = x + '~' + y
        result['bias'][name] = {}
        for magnitude in BIAS_MAGNITUDES:
            faults = [{**fault, 'type': 'bias', 'magnitude': magnitude * sd}
                      for fault in plan(source, split, 'bias', instances, rng, points=[x])]
            faulted = inject(source, faults, sigma)
            opened = episodes(spec, faulted, split, source['length'])
            detected = sum(1 for fault in faults if hits([spec], [opened], fault) is not None)
            result['bias'][name][str(magnitude)] = {'instances': len(faults), 'detected_by_pair': detected}
    return result
