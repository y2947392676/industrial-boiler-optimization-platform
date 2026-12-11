"""Knowledge graph learned from boiler data, first version (2026-11-26).

Two layers:
- a process skeleton written by hand (which plant part can act on which: air -> flue gas O2, steam draw -> drum
  pressure, desuperheating water -> steam temperature, ...);
- "influence" edges between measured points learned from the public Zhejiang boiler record (real measurements,
  one coal-fired boiler, about five days). An edge A -> B is kept when the change of A over the last minutes
  improves the prediction of the change of B on the held-out last 30 % of the record (a Granger-style test with
  ridge regression), in each of three held-out blocks. Its direction comes from the lead of the cross-correlation
  peak, otherwise from the larger gain. Edges that agree with the skeleton are "high" confidence and are used for
  diagnosis; the others are kept, marked "low" and not used. A learned edge is a lagged statistical association,
  not a proven cause.

Diagnosis of one window (sensor faults): each point is predicted from its high-confidence parents; the residual of
each point over the alarm window gives a z-score. For every candidate root the expected residual pattern is built
by spreading a unit fault along the learned edges (idea of Root-KGD, arXiv 2406.13664: propagate on the graph and
compare with the observed contribution pattern); the candidate whose pattern has the highest cosine similarity with
the observed pattern ranks first. The baseline is the mean-shift ranking of alerts/rootcause.py (no graph).

Testing: faults of the platform's own injector (replay/faults.py) are put into windows of the held-out block that
the learning never saw, and both methods are scored. Faults are synthetic; this is not plant evidence.
"""
import hashlib
import json
import math
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np

from replay.faults import TYPES as FAULT_TYPES, apply_fault

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data' / 'processed' / 'boiler_history.json'
GRAPH = ROOT / 'data' / 'processed' / 'knowledge_graph.json'
VERSION = 'kg-2026-11-26.1'

POINTS = {
    'primary_air_flow': 'air', 'secondary_air_flow': 'air',
    'oxygen_left': 'flue', 'oxygen_right': 'flue',
    'drum_pressure': 'drum',
    'steam_flow': 'steam', 'steam_pressure': 'steam', 'steam_temperature_c': 'steam',
    'desuperheater_valve': 'desuperheater', 'desuperheating_water_flow': 'desuperheater',
}
PARTS = ['air', 'flue', 'drum', 'steam', 'desuperheater']
# Which plant part can act on which (from -> to). Same-part edges are always allowed.
SKELETON = [
    ('air', 'flue', 'combustion air sets the excess O2 in the flue gas'),
    ('air', 'drum', 'firing (air follows fuel) adds heat to the drum'),
    ('air', 'steam', 'firing changes steam generation'),
    ('drum', 'steam', 'drum pressure drives steam to the outlet'),
    ('steam', 'drum', 'steam draw lowers drum pressure'),
    ('steam', 'air', 'combustion control follows steam demand'),
    ('drum', 'air', 'pressure control adjusts firing'),
    ('flue', 'air', 'O2 trim control adjusts air'),
    ('desuperheater', 'steam', 'spray water cools the steam'),
    ('steam', 'desuperheater', 'steam temperature control moves the spray valve'),
]
ALLOWED = {(a, b) for a, b, _ in SKELETON}

STEP = 6              # 6 x 5 s source samples -> 30 s
DT_S = 5 * STEP
H = 20                # predict the change over the last 10 minutes
LAGS = (0, 3, 6, 10)  # parent change ending 0, 1.5, 3, 5 minutes ago
MAX_XCORR = 20        # cross-correlation lead searched up to 10 minutes
TRAIN = 0.7
MIN_GAIN = 0.05
RIDGE = 1.0
REF = 120             # 1 h before the window: baseline reference and history
WINDOW = 120          # 1 h window
FAULT_AT = 20         # the fault starts 10 minutes into the window
ALARM = 30            # 15 minutes after the alarm moment are diagnosed
DETECT_FA = 0.05      # detection threshold: 95th percentile of the window peak on training-block normal windows
DEFAULT_MAGNITUDE = {'noise': 4, 'oscillation': 5, 'spike_train': 8, 'step': 6, 'drift': 10, 'freeze': 0, 'dropout': 0}


class GraphError(ValueError):
    pass


# ---------- data ----------

def load_series(path=DATA):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    keys = list(POINTS)
    raw = np.array([[np.nan if row.get(k) is None else float(row[k]) for k in keys] for row in data['rows']], dtype=float)
    n = len(raw) // STEP * STEP
    with np.errstate(all='ignore'), __import__('warnings').catch_warnings():
        __import__('warnings').simplefilter('ignore', RuntimeWarning)
        x = np.nanmean(raw[:n].reshape(-1, STEP, len(keys)), axis=1)
    for j in range(x.shape[1]):  # rare gaps: carry the last value
        col = x[:, j]
        for i in range(1, len(col)):
            if not np.isfinite(col[i]):
                col[i] = col[i - 1]
    return {'x': x, 'keys': keys, 'meta': data['metadata'], 'sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest()}


def features(x, parents, idx):
    """Change of each parent since t-H, ending at several lags, for target rows idx (all idx >= H)."""
    cols = [x[idx - lag, p] - x[idx - H, p] for p in parents for lag in LAGS]
    return np.column_stack(cols) if cols else np.zeros((len(idx), 0))


def target(x, b, idx):
    return x[idx, b] - x[idx - H, b]


def fit(X, y):
    if X.shape[1] == 0:
        return {'mu': [], 'sd': [], 'w': [], 'b': float(np.mean(y))}
    mu, sd = X.mean(axis=0), X.std(axis=0)
    sd[sd < 1e-12] = 1.0
    Z = (X - mu) / sd
    w = np.linalg.solve(Z.T @ Z + RIDGE * np.eye(Z.shape[1]), Z.T @ (y - y.mean()))
    return {'mu': mu.tolist(), 'sd': sd.tolist(), 'w': w.tolist(), 'b': float(y.mean())}


def predict(model, X):
    if not model['w']:
        return np.full(len(X), model['b'])
    return ((X - np.array(model['mu'])) / np.array(model['sd'])) @ np.array(model['w']) + model['b']


def _mse(y, p):
    return float(np.mean((y - p) ** 2))


def _gain(x, a, b, train_idx, test_idx):
    base = fit(features(x, [], train_idx), target(x, b, train_idx))
    full = fit(features(x, [a], train_idx), target(x, b, train_idx))
    def g(idx):
        y = target(x, b, idx)
        m0 = _mse(y, predict(base, features(x, [], idx)))
        return 0.0 if m0 <= 0 else 1 - _mse(y, predict(full, features(x, [a], idx))) / m0
    blocks = np.array_split(test_idx, 3)
    return g(train_idx), g(test_idx), [g(blk) for blk in blocks]


def _lead(x, a, b, idx):
    """Lag (samples) of the cross-correlation peak of the 30 s changes; positive means a leads b."""
    da, db = np.diff(x[idx, a]), np.diff(x[idx, b])
    da, db = (da - da.mean()) / (da.std() or 1), (db - db.mean()) / (db.std() or 1)
    best, best_k = 0.0, 0
    for k in range(-MAX_XCORR, MAX_XCORR + 1):
        if k >= 0:
            c = float(np.mean(da[:len(da) - k] * db[k:])) if k < len(da) else 0
        else:
            c = float(np.mean(da[-k:] * db[:len(db) + k]))
        if abs(c) > abs(best):
            best, best_k = c, k
    return best_k, best


# ---------- learning ----------

def build(series=None):
    s = series or load_series()
    x, keys = s['x'], s['keys']
    n = len(x)
    cut = int(TRAIN * n)
    train_idx, test_idx = np.arange(H, cut), np.arange(cut + H, n)
    edges = []
    best = {k: None for k in keys}  # strongest candidate of each point, kept or not, to explain points without edges
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            ab, ba = _gain(x, i, j, train_idx, test_idx), _gain(x, j, i, train_idx, test_idx)
            for src, dst, r in ((i, j, ab), (j, i, ba)):
                for k in (keys[src], keys[dst]):
                    if best[k] is None or r[1] > best[k]['gain_test']:
                        best[k] = {'source': keys[src], 'target': keys[dst], 'gain_test': round(r[1], 4),
                                   'gain_blocks': [round(v, 4) for v in r[2]]}
            ok = lambda r: r[0] >= MIN_GAIN and r[1] >= MIN_GAIN and min(r[2]) > 0
            if not ok(ab) and not ok(ba):
                continue
            lead, corr = _lead(x, i, j, train_idx)
            if ok(ab) and ok(ba):
                if lead != 0:
                    forward, basis = lead > 0, 'lead'
                else:
                    forward, basis = ab[1] >= ba[1], 'gain'
            else:
                forward, basis = ok(ab), 'gain'
            a, b, r = (i, j, ab) if forward else (j, i, ba)
            pa, pb = POINTS[keys[a]], POINTS[keys[b]]
            on_skeleton = pa == pb or (pa, pb) in ALLOWED
            edges.append({
                'id': f'{keys[a]}->{keys[b]}', 'source': keys[a], 'target': keys[b],
                'gain_train': round(r[0], 4), 'gain_test': round(r[1], 4), 'gain_blocks': [round(v, 4) for v in r[2]],
                'lag_s': abs(lead) * DT_S, 'sign': 1 if corr >= 0 else -1, 'xcorr': round(corr, 3),
                'direction_basis': basis, 'both_directions': bool(ok(ab) and ok(ba)),
                'on_skeleton': on_skeleton, 'confidence': 'high' if on_skeleton else 'low',
                'method': 'ridge Granger-style test on 10-min changes, held-out last 30 %',
            })
    models, sigma = {}, {}
    for b, key in enumerate(keys):
        parents = [keys.index(e['source']) for e in edges if e['target'] == key and e['confidence'] == 'high']
        m = fit(features(x, parents, train_idx), target(x, b, train_idx))
        res = target(x, b, train_idx) - predict(m, features(x, parents, train_idx))
        models[key] = {'parents': [keys[p] for p in parents], **m, 'res_sd': float(res.std() or 1.0),
                       'change_sd': float(target(x, b, train_idx).std() or 1.0)}
    graph = {
        'version': VERSION, 'built_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'dataset': {'source_id': s['meta'].get('source_id'), 'title': s['meta'].get('title'), 'kind': s['meta'].get('kind'),
                    'license': s['meta'].get('license'), 'url': s['meta'].get('landing_url'), 'sha256': s['sha256'],
                    'samples_30s': n, 'train_samples': cut, 'test_samples': n - cut},
        'parameters': {'step_s': DT_S, 'horizon_s': H * DT_S, 'lags_s': [l * DT_S for l in LAGS], 'min_gain': MIN_GAIN,
                       'ridge': RIDGE, 'train_share': TRAIN},
        'parts': PARTS, 'points': [{'key': k, 'part': POINTS[k], 'best_candidate': best[k]} for k in keys],
        'skeleton': [{'source': a, 'target': b, 'reason': r} for a, b, r in SKELETON],
        'edges': edges, 'models': models,
    }
    graph['detection'] = calibrate(graph, s)
    graph['evaluation'] = evaluate(graph, s)
    return graph


# ---------- diagnosis ----------

def residuals(graph, x, keys, start):
    """Residual of every point for rows start..len(x)-1, in units of its training residual spread."""
    idx = np.arange(start, len(x))
    out = {}
    for b, key in enumerate(keys):
        m = graph['models'][key]
        parents = [keys.index(p) for p in m['parents']]
        out[key] = (target(x, b, idx) - predict(m, features(x, parents, idx))) / m['res_sd']
    return out


def expected_pattern(graph, keys, root):
    v = np.zeros(len(keys))
    v[keys.index(root)] = 1.0
    for e in graph['edges']:
        if e['confidence'] == 'high' and e['source'] == root:
            v[keys.index(e['target'])] = max(v[keys.index(e['target'])], 0.5 * min(1.0, e['gain_test'] * 2))
    return v


def diagnose(graph, x, keys, alarm_at, missing=None):
    """x: window with REF rows of history first; alarm_at: row of the alarm moment."""
    res = residuals(graph, x, keys, H)
    lo, hi = alarm_at - H, min(alarm_at - H + ALARM, len(x) - H)
    z = np.array([math.sqrt(float(np.mean(res[k][lo:hi] ** 2))) for k in keys])
    excess = np.maximum(z - 1.0, 0.0)
    missing = missing or {}
    scores = []
    for k in keys:
        v = expected_pattern(graph, keys, k)
        denom = float(np.linalg.norm(v) * np.linalg.norm(excess))
        scores.append(float(v @ excess / denom) if denom > 0 else 0.0)
    for i, k in enumerate(keys):  # a point that stopped reporting is its own first suspect
        if missing.get(k, 0) > 0.2:
            scores[i] = 1.0 + missing[k]
    order = sorted(range(len(keys)), key=lambda i: (-scores[i], -z[i]))
    root = keys[order[0]]
    path = [e['id'] for e in graph['edges'] if e['confidence'] == 'high' and e['source'] == root]
    return {'ranking': [{'point': keys[i], 'score': round(scores[i], 4), 'z': round(float(z[i]), 2)} for i in order],
            'root': root, 'path': path, 'residuals': res}


def baseline(x, keys, alarm_at, missing=None):
    """Mean shift of the alarm window against the hour before the window, as in alerts/rootcause.py."""
    ref = x[:REF]
    win = x[alarm_at:alarm_at + ALARM]
    sd = ref.std(axis=0)
    sd[sd < 1e-9] = 1e-9
    shift = np.abs(win.mean(axis=0) - ref.mean(axis=0)) / sd
    missing = missing or {}
    score = [float(shift[i]) + (1e6 * missing[k] if missing.get(k, 0) > 0.2 else 0) for i, k in enumerate(keys)]
    order = sorted(range(len(keys)), key=lambda i: -score[i])
    return [{'point': keys[i], 'shift': round(float(shift[i]), 2)} for i in order]


def peak(res, keys, from_row):
    """Largest residual level held for two consecutive rows from from_row on (the quantity detection thresholds)."""
    stack = np.abs(np.vstack([res[k] for k in keys]))[:, max(0, from_row - H):]
    held = np.minimum(stack[:, :-1], stack[:, 1:]).max(axis=0)
    return float(held.max()) if len(held) else 0.0


def detect(res, keys, from_row, threshold):
    """First row (in window coordinates) where any residual exceeds the threshold for two consecutive rows."""
    stack = np.abs(np.vstack([res[k] for k in keys]))  # rows offset by H
    over = (stack > threshold).any(axis=0)
    for t in range(max(0, from_row - H), len(over) - 1):
        if over[t] and over[t + 1]:
            return t + H
    return None


def inject(window, keys, point, kind, magnitude, sigma, seed):
    """Apply one fault of replay/faults.py from row REF+FAULT_AT to the end; returns a copy and missing shares."""
    if point not in keys:
        raise GraphError('unknown_point')
    if kind not in FAULT_TYPES:
        raise GraphError('unknown_fault_type')
    x = window.copy()
    j = keys.index(point)
    start = REF + FAULT_AT
    fault = {'type': kind, 'point_key': point, 'start_index': start, 'length': len(x) - start,
             'magnitude_sigma': float(magnitude), 'rng_seed': int(seed), 'period': 6, 'freeze_value': float(x[start - 1, j])}
    lost = 0
    for t in range(start, len(x)):
        r = apply_fault({'sample_index': t, 'point_key': point, 'quality': 'good', 'value': float(x[t, j])}, fault, sigma)
        if r['value'] is None:
            x[t, j] = x[t - 1, j]  # the platform holds the last value for a missing reading
            lost += 1
        else:
            x[t, j] = r['value']
    alarm_rows = len(x) - start
    return x, {point: lost / alarm_rows} if lost else {}


def expected_level(graph, x, keys, point):
    """What the graph expects the point to read, from its value 10 minutes earlier and its parents' changes."""
    b = keys.index(point)
    m = graph['models'][point]
    idx = np.arange(H, len(x))
    return x[idx - H, b] + predict(m, features(x, [keys.index(p) for p in m['parents']], idx))


def test_block(graph, series):
    return series['x'][graph['dataset']['train_samples']:]


def run_case(graph, series, point, kind, magnitude, start, seed=0):
    keys = series['keys']
    if point not in keys:
        raise GraphError('unknown_point')
    block = test_block(graph, series)
    span = REF + WINDOW
    if not 0 <= start <= len(block) - span:
        raise GraphError('window_out_of_range')
    clean = block[start:start + span]
    sigma = graph['models'][point]['change_sd']
    x, missing = inject(clean, keys, point, kind, magnitude, sigma, seed)
    alarm = REF + FAULT_AT
    d = diagnose(graph, x, keys, alarm, missing)
    det = detect(d['residuals'], keys, REF, graph['detection']['threshold'])
    if missing:  # a reading that stops arriving is raised by the data-quality check at once
        det = alarm if det is None or det > alarm else det
    b = baseline(x, keys, alarm, missing)
    return {'x': x, 'clean': clean, 'diagnosis': d, 'baseline': b, 'detected_at': det, 'alarm_at': alarm, 'missing': missing}


def calibrate(graph, series, windows=200, seed=7):
    """Detection threshold from normal windows of the training block only."""
    keys = series['keys']
    block = series['x'][:graph['dataset']['train_samples']]
    span = REF + WINDOW
    rng = np.random.default_rng(seed)
    peaks = [peak(residuals(graph, block[s:s + span], keys, H), keys, REF)
             for s in rng.integers(0, len(block) - span, windows)]
    return {'threshold': round(float(np.quantile(peaks, 1 - DETECT_FA)), 3), 'target_false_alarm': DETECT_FA,
            'windows': windows, 'block': 'training block'}


def evaluate(graph, series, per_type_point=4, normal=100, seed=20261126):
    keys = series['keys']
    block = test_block(graph, series)
    span = REF + WINDOW
    rng = np.random.default_rng(seed)
    rows, cases = [], 0
    for kind in FAULT_TYPES:
        for point in keys:
            for _ in range(per_type_point):
                start = int(rng.integers(0, len(block) - span))
                case = run_case(graph, series, point, kind, DEFAULT_MAGNITUDE[kind], start, seed=int(rng.integers(1, 2**31)))
                g = [r['point'] for r in case['diagnosis']['ranking']]
                bl = [r['point'] for r in case['baseline']]
                det = case['detected_at']
                rows.append({'type': kind, 'point': point, 'g1': g[0] == point, 'g3': point in g[:3], 'b1': bl[0] == point,
                             'b3': point in bl[:3], 'part': POINTS[g[0]] == POINTS[point],
                             'detected': det is not None and det >= case['alarm_at'],
                             'delay_s': (det - case['alarm_at']) * DT_S if det is not None and det >= case['alarm_at'] else None})
                cases += 1
    false_alarms = 0
    for _ in range(normal):
        start = int(rng.integers(0, len(block) - span))
        x = block[start:start + span]
        res = residuals(graph, x, keys, H)
        if detect(res, keys, REF, graph['detection']['threshold']) is not None:
            false_alarms += 1

    def summary(sel):
        n = len(sel)
        delays = [r['delay_s'] for r in sel if r['delay_s'] is not None]
        return {'cases': n, 'graph_top1': sum(r['g1'] for r in sel) / n, 'graph_top3': sum(r['g3'] for r in sel) / n,
                'baseline_top1': sum(r['b1'] for r in sel) / n, 'baseline_top3': sum(r['b3'] for r in sel) / n,
                'graph_part': sum(r['part'] for r in sel) / n, 'detected': sum(r['detected'] for r in sel) / n,
                'median_delay_s': float(np.median(delays)) if delays else None}
    return {'seed': seed, 'block': 'held-out last 30 % (never used for learning)', 'window_s': WINDOW * DT_S,
            'fault_types': list(FAULT_TYPES), 'magnitudes_sigma': DEFAULT_MAGNITUDE,
            'overall': summary(rows), 'by_type': {k: summary([r for r in rows if r['type'] == k]) for k in FAULT_TYPES},
            'by_point': {k: summary([r for r in rows if r['point'] == k]) for k in keys},
            'normal_windows': normal, 'false_alarm_windows': false_alarms, 'false_alarm_rate': false_alarms / normal,
            'note': 'Synthetic sensor faults of replay/faults.py on real held-out data; not plant fault evidence.'}


# ---------- storage ----------

def save(graph, path=GRAPH):
    text = json.dumps(graph, ensure_ascii=False, indent=1)
    Path(path).write_bytes(text.encode('utf-8'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


@lru_cache(maxsize=1)
def _cached(path, mtime):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def load_graph(path=GRAPH):
    p = Path(path)
    if not p.exists():
        raise GraphError('graph_not_built')
    return _cached(str(p), p.stat().st_mtime)


@lru_cache(maxsize=1)
def cached_series():
    return load_series()
