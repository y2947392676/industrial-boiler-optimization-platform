"""Steam demand forecast, 1-24 hours ahead, hourly (2026-11-11).

Protocol: docs/research/2026-11-11/steam-demand/评估协议v2.md (v1, frozen before any model was run, is
评估协议.md; its code is kept in code-v1/). Models are fitted on the training block only and chosen per
horizon on validation and calibration; the test block is reported, never used for choosing. Intervals
are split-conformal per horizon over the errors of the last 30 days that were already known.

The forecast is advice input for the unit-commitment planner; it never reaches a control system.
"""
import hashlib
import json
import math
import threading
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
COGEN_FILE = ROOT / 'data' / 'processed' / 'demand_history.json'

HORIZON = 24            # hours ahead
WINDOW = 24             # hours of history in the features (o-23 .. o)
INTERVAL = 0.9          # two-sided prediction interval level
HOUR_COVERAGE = 0.75    # share of expected samples an hour needs to count
SPLIT = (0.60, 0.15, 0.10, 0.15)
EMBARGO_H = 24
MARGIN = 0.02           # a learned model must beat the reference baseline by 2 % on validation
SEED = 20261111
MIN_ORIGINS = 200       # fewer complete origins than this: the series is too short to evaluate
ROLLING_H = 720         # rolling interval: errors of origins in the last 30 days whose targets are already known
ROLLING_MIN = 100       # fewer known errors than this: fall back to the calibration block
REPORT_HORIZONS = (1, 6, 12, 24)
PLANNING_PEAK_SHARE = 0.8   # training-block 95th percentile maps to this share of station capacity
BASELINES = ('persistence', 'seasonal_daily')
LEARNED = ('ridge', 'mlp')

# Registered demand series. Public data only; a plant adds its own metered steam header flow here.
SERIES = {
    'cogen_process_steam': {
        'kind': 'steam', 'unit': 'klb/h', 'loader': 'file', 'nature': 'public_target', 'sampling_interval_s': 900,
        'license': 'CC BY-NC-SA 4.0 (non-commercial)',
        'note': 'SustainGym Cogen target process-steam demand; an operating target, not metered consumption.',
    },
    'tupras_steam_flow': {
        'kind': 'steam', 'unit': 't/h', 'loader': 'db', 'nature': 'public_measured', 'source': 'tupras_boiler_2013',
        'points': ('steam_flow',), 'license': 'CC0-1.0',
        'note': 'TUPRAS boiler outlet steam flow, one boiler, about one month.',
    },
    'b305_heat_load': {
        'kind': 'heat', 'unit': '%', 'loader': 'db', 'nature': 'public_measured', 'source': 'hydronic_dryad_2024_b305',
        'points': ('b1_firing_rate', 'b2_firing_rate'), 'license': 'CC0-1.0', 'time_basis': 'utc',
        'note': 'Sum of the firing rates of two hot-water boilers (building 305): a heat load, not steam.',
    },
}

_LOCK = threading.Lock()
_CACHE = {}


class DemandError(ValueError):
    def __init__(self, code, status=400):
        self.code, self.status = code, status
        super().__init__(code)


# ---------------------------------------------------------------- data

def hourly(samples, interval_s):
    """[(hour 'YYYY-MM-DDTHH', mean)] for hours with at least HOUR_COVERAGE of the expected samples."""
    need = HOUR_COVERAGE * 3600.0 / float(interval_s)
    buckets = {}
    for stamp, value in samples:
        if stamp is None or value is None:
            continue
        value = float(value)
        if not math.isfinite(value):
            continue
        hour = str(stamp)[:13]
        total, count = buckets.get(hour, (0.0, 0))
        buckets[hour] = (total + value, count + 1)
    return [(hour, total / count) for hour, (total, count) in sorted(buckets.items()) if count >= need - 1e-9]


def summed(rows, keys):
    """Sum of several points at the same source timestamp; timestamps missing any point are dropped."""
    keys = tuple(keys)
    if len(keys) == 1:
        return [(stamp, value) for key, stamp, value in rows if key == keys[0]]
    seen = {}
    for key, stamp, value in rows:
        if value is None or not math.isfinite(float(value)):
            continue
        seen.setdefault(stamp, {})[key] = float(value)
    return [(stamp, sum(parts.values())) for stamp, parts in sorted(seen.items()) if len(parts) == len(keys)]


def grid(hours):
    """Dense hourly axis from the first to the last hour; missing hours are NaN."""
    if not hours:
        return [], np.array([])
    start = datetime.fromisoformat(hours[0][0] + ':00')
    end = datetime.fromisoformat(hours[-1][0] + ':00')
    size = int((end - start).total_seconds() // 3600) + 1
    y = np.full(size, np.nan)
    for hour, value in hours:
        y[int((datetime.fromisoformat(hour + ':00') - start).total_seconds() // 3600)] = value
    return [start + timedelta(hours=i) for i in range(size)], y


def _file_samples():
    with open(COGEN_FILE, encoding='utf-8-sig') as handle:
        rows = json.load(handle)['rows']
    return [(row['time'], row.get('steam_klb_h')) for row in rows]


def _db_rows(spec):
    from industrial.models import DataSource, Observation
    source = DataSource.objects.filter(key=spec['source'], enabled=True).first()
    if source is None:
        return None, None
    query = Observation.objects.filter(point__source=source, point__key__in=spec['points'], quality='good', value__isnull=False)
    rows = []
    for key, raw_time, observed_at, value in query.values_list('point__key', 'raw_time', 'observed_at', 'value').iterator(chunk_size=20000):
        stamp = raw_time or (observed_at.isoformat() if observed_at else None)
        rows.append((key, stamp, value))
    interval = (source.metadata or {}).get('sampling_interval_s') or 60
    return rows, interval


def _db_marker(spec):
    from django.db.models import Count, Max
    from industrial.models import Observation
    found = Observation.objects.filter(point__source__key=spec['source'], point__source__enabled=True,
                                       point__key__in=spec['points']).aggregate(n=Count('id'), last=Max('id'))
    return (found['n'], found['last'])


def marker(key):
    """Cheap fingerprint of the stored data, so unchanged data reuses the fitted model."""
    spec = SERIES[key]
    if spec['loader'] == 'file':
        return ('file', COGEN_FILE.stat().st_mtime_ns) if COGEN_FILE.is_file() else ('file', None)
    return ('db',) + _db_marker(spec)


def load(key):
    """Hourly series of a registered key: (times, values) or (None, None) when the data is not present."""
    spec = SERIES[key]
    if spec['loader'] == 'file':
        if not COGEN_FILE.is_file():
            return None, None
        return grid(hourly(_file_samples(), spec['sampling_interval_s']))
    rows, interval = _db_rows(spec)
    if not rows:
        return None, None
    return grid(hourly(summed(rows, spec['points']), interval))


# ---------------------------------------------------------------- dataset

def origins(y, future=True):
    """Hours o with y[o-23..o] present and, when `future`, y[o+1..o+24] present."""
    ok = np.isfinite(y)
    out = []
    for o in range(WINDOW - 1, len(y) - (HORIZON if future else 0)):
        if ok[o - WINDOW + 1:o + 1].all() and (not future or ok[o + 1:o + HORIZON + 1].all()):
            out.append(o)
    return out


def split(points):
    """Chronological train/validation/calibration/test blocks with a 24-hour embargo at each block start."""
    n = len(points)
    cuts = np.cumsum([int(n * share) for share in SPLIT[:-1]])
    edges = [0, *cuts.tolist(), n]
    blocks, previous = [], None
    for a, b in zip(edges[:-1], edges[1:]):
        block = points[a:b]
        if previous is not None:
            block = [o for o in block if o - previous > EMBARGO_H]
        blocks.append(block)
        if points[a:b]:
            previous = points[a:b][-1]
    return dict(zip(('train', 'validation', 'calibration', 'test'), blocks))


def features(times, y, chosen, level_mean, level_scale):
    rows = []
    for o in chosen:
        window = y[o - WINDOW + 1:o + 1]
        hour, day = times[o].hour, times[o].weekday()
        calendar = [math.sin(2 * math.pi * hour / 24), math.cos(2 * math.pi * hour / 24)] + [1.0 if d == day else 0.0 for d in range(7)]
        rows.append(list(window - y[o]) + [(y[o] - level_mean) / level_scale] + calendar)
    return np.asarray(rows, dtype=float)


def targets(y, chosen):
    return np.asarray([y[o + 1:o + HORIZON + 1] for o in chosen], dtype=float)


def baseline(name, y, chosen):
    if name == 'persistence':
        return np.asarray([np.full(HORIZON, y[o]) for o in chosen])
    if name == 'seasonal_daily':
        return np.asarray([y[o - HORIZON + 1:o + 1] for o in chosen])
    raise ValueError(name)


def mae(actual, predicted):
    error = np.abs(np.asarray(predicted) - np.asarray(actual))
    return {'mae': float(error.mean()), 'per_h': error.mean(axis=0).tolist()}


# ---------------------------------------------------------------- model

class Model:
    """The chosen predictor plus everything needed to forecast from any origin with 24 hours of history."""

    def __init__(self, times, y):
        self.times, self.y = times, y
        everything = origins(y)
        if len(everything) < MIN_ORIGINS:
            raise DemandError('insufficient_data', 409)
        self.blocks = split(everything)
        if not all(self.blocks.values()):
            raise DemandError('insufficient_data', 409)
        train = self.blocks['train']
        levels = y[train]
        self.level_mean, self.level_scale = float(levels.mean()), float(levels.std() or 1.0)
        self.train_p95 = float(np.percentile(np.concatenate([y[o - WINDOW + 1:o + 1] for o in train]), 95))
        self._fit()
        self._select()
        self._calibrate()
        self._test()

    def _x(self, chosen):
        return features(self.times, self.y, chosen, self.level_mean, self.level_scale)

    def _fit(self):
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.linear_model import RidgeCV
        from sklearn.neural_network import MLPRegressor
        train = self.blocks['train']
        x, dy = self._x(train), targets(self.y, train) - self.y[train][:, None]
        self.x_mean, self.x_scale = x.mean(axis=0), x.std(axis=0)
        self.x_scale[self.x_scale < 1e-12] = 1.0
        self.dy_mean, self.dy_scale = dy.mean(axis=0), dy.std(axis=0)
        self.dy_scale[self.dy_scale < 1e-12] = 1.0
        xn = (x - self.x_mean) / self.x_scale
        self.ridge = RidgeCV(alphas=np.logspace(-2, 3, 13)).fit(xn, dy)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', ConvergenceWarning)
            self.mlp = MLPRegressor(hidden_layer_sizes=(32,), activation='relu', early_stopping=True, validation_fraction=0.15,
                                    max_iter=500, random_state=SEED).fit(xn, (dy - self.dy_mean) / self.dy_scale)

    def predict(self, name, chosen):
        chosen = list(chosen)
        if name == 'combined':
            parts = {model: self.predict(model, chosen) for model in set(self.choice)}
            return np.column_stack([parts[model][:, h] for h, model in enumerate(self.choice)])
        if name in BASELINES:
            return baseline(name, self.y, chosen)
        xn = (self._x(chosen) - self.x_mean) / self.x_scale
        level = self.y[chosen][:, None]
        if name == 'ridge':
            return level + self.ridge.predict(xn)
        if name == 'mlp':
            return level + self.mlp.predict(xn).reshape(len(chosen), HORIZON) * self.dy_scale + self.dy_mean
        raise ValueError(name)

    def _score(self, block):
        chosen = self.blocks[block]
        actual = targets(self.y, chosen)
        return {name: mae(actual, self.predict(name, chosen)) for name in BASELINES + LEARNED}

    def _select(self):
        """Per horizon (protocol v2): the better baseline is the reference; a learned model replaces it only
        with a 2 % margin on validation and a lower error on calibration."""
        self.scores = {block: self._score(block) for block in ('validation', 'calibration')}
        val, cal = self.scores['validation'], self.scores['calibration']
        self.references, self.choice = [], []
        for h in range(HORIZON):
            reference = min(BASELINES, key=lambda name: val[name]['per_h'][h])
            eligible = [name for name in LEARNED if val[name]['per_h'][h] <= (1 - MARGIN) * val[reference]['per_h'][h]
                        and cal[name]['per_h'][h] < cal[reference]['per_h'][h]]
            self.references.append(reference)
            self.choice.append(min(eligible, key=lambda name: val[name]['per_h'][h]) if eligible else reference)

    def _calibrate(self):
        from forecasting.training import conformal_quantile
        self._quantile = conformal_quantile
        chosen = self.blocks['calibration']
        residual = np.abs(self.predict('combined', chosen) - targets(self.y, chosen))
        self.half_width = np.asarray([conformal_quantile(residual[:, h], INTERVAL) for h in range(HORIZON)])
        # Known errors after the training block, for the rolling interval (training errors are in-sample).
        last_train = self.blocks['train'][-1]
        self.pool = np.asarray([o for o in origins(self.y) if o > last_train], dtype=int)
        self.pool_residual = (np.abs(self.predict('combined', self.pool) - targets(self.y, self.pool))
                              if len(self.pool) else np.zeros((0, HORIZON)))

    def interval(self, o):
        """Half-widths for a forecast from origin o, and whether they come from the rolling window."""
        known = (self.pool <= o - HORIZON) & (self.pool > o - HORIZON - ROLLING_H)
        if known.sum() < ROLLING_MIN:
            return self.half_width, False
        residual = self.pool_residual[known]
        return np.asarray([self._quantile(residual[:, h], INTERVAL) for h in range(HORIZON)]), True

    def _test(self):
        chosen = self.blocks['test']
        actual = targets(self.y, chosen)
        self.scores['test'] = {name: mae(actual, self.predict(name, chosen)) for name in BASELINES + LEARNED}
        predicted = self.predict('combined', chosen)
        widths = [self.interval(o) for o in chosen]
        half = np.asarray([w for w, _ in widths])
        low, high = np.maximum(predicted - half, 0), predicted + half
        inside = (actual >= low) & (actual <= high)
        self.scores['test']['combined'] = mae(actual, predicted)
        self.coverage = {'all': float(inside.mean()), 'h1': float(inside[:, 0].mean()), 'h24': float(inside[:, -1].mean()),
                         'rolling_share': float(np.mean([rolling for _, rolling in widths]))}

    # -------------------------------------------------------- reporting

    def card(self):
        def stamp(o):
            return self.times[o].strftime('%Y-%m-%dT%H:00')

        test = self.scores['test']
        counts = {name: self.choice.count(name) for name in BASELINES + LEARNED if self.choice.count(name)}
        return {
            'protocol': 'v2', 'choice_h': self.choice, 'reference_h': self.references, 'choice_counts': counts,
            'test_mae': test['combined']['mae'], 'test_mae_h': {str(h): test['combined']['per_h'][h - 1] for h in REPORT_HORIZONS},
            'interval': INTERVAL, 'horizon_h': HORIZON,
            'candidates': {name: {'validation_mae': self.scores['validation'][name]['mae'], 'calibration_mae': self.scores['calibration'][name]['mae'],
                                  'test_mae': test[name]['mae'], 'test_mae_h': {str(h): test[name]['per_h'][h - 1] for h in REPORT_HORIZONS}}
                           for name in BASELINES + LEARNED},
            'skill': {name: 1 - test['combined']['mae'] / test[name]['mae'] if test[name]['mae'] else None for name in BASELINES},
            'coverage': self.coverage, 'half_width_h': {str(h): float(self.half_width[h - 1]) for h in REPORT_HORIZONS},
            'blocks': {name: {'origins': len(block), 'first': stamp(block[0]), 'last': stamp(block[-1])} for name, block in self.blocks.items()},
            'ridge_alpha': float(self.ridge.alpha_), 'mlp_iterations': int(self.mlp.n_iter_), 'train_p95': self.train_p95,
        }

    def day_ahead_origins(self):
        """Test-block origins at the last hour of a day: each forecasts the whole next calendar day."""
        return [o for o in self.blocks['test'] if self.times[o].hour == 23]

    def latest_origin(self):
        ready = origins(self.y, future=False)
        return ready[-1] if ready else None

    def forecast(self, o):
        predicted = self.predict('combined', [o])[0]
        half, self.last_rolling = self.interval(o)
        low, high = np.maximum(predicted - half, 0), predicted + half
        rows = []
        for h in range(HORIZON):
            index = o + h + 1
            actual = self.y[index] if index < len(self.y) and np.isfinite(self.y[index]) else None
            rows.append({'time': (self.times[o] + timedelta(hours=h + 1)).strftime('%Y-%m-%dT%H:00'), 'value': float(predicted[h]),
                         'low': float(low[h]), 'high': float(high[h]), 'actual': None if actual is None else float(actual)})
        return rows

    def history(self, o, hours=72):
        start = max(0, o - hours + 1)
        return [{'time': self.times[i].strftime('%Y-%m-%dT%H:00'), 'value': None if not np.isfinite(self.y[i]) else float(self.y[i])}
                for i in range(start, o + 1)]


def model(key):
    """Fitted model for a series, reused while the stored data is unchanged. None if the data is absent."""
    if key not in SERIES:
        raise DemandError('series_not_found', 404)
    tag = marker(key)
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and cached[0] == tag:
            return cached[1]
        times, y = load(key)
        if times is None or not len(times):
            _CACHE[key] = (tag, None)
            return None
        fitted = Model(times, y)
        fitted.fingerprint = hashlib.sha256(np.nan_to_num(y, nan=-1e300).tobytes()).hexdigest()[:16]
        _CACHE[key] = (tag, fitted)
        return fitted


def scale(values, fitted, capacity_tph):
    """Demonstration scaling: the training-block 95th percentile maps to PLANNING_PEAK_SHARE of station capacity."""
    factor = PLANNING_PEAK_SHARE * capacity_tph / fitted.train_p95 if fitted.train_p95 > 0 else 0.0
    return factor, [round(min(max(v * factor, 0.0), 5000.0), 2) for v in values]


def capacity_shortfall(config, schedule, demand, period_h=1.0):
    """Hours and tonnes where demand exceeds the rated output of the boilers the plan keeps on."""
    capacities = np.asarray([b['capacity_tph'] for b in config['boilers']])
    online = (np.asarray(schedule['on']) * capacities[:, None]).sum(axis=0)
    gap = np.maximum(np.asarray(demand, dtype=float) - online, 0.0)
    return {'hours': int((gap > 1e-6).sum()), 'tonnes': round(float(gap.sum() * period_h), 3)}
