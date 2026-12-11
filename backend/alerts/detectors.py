"""Streaming data-quality detectors shared by the alert monitor and the offline benchmark.

A detector reads one point's samples in source order (a pair detector also reads the aligned
partner sample) and answers 'trigger', 'clear' or 'hold' for each sample. Configuration is
calibrated once on a clean training segment; state is plain JSON so the monitor can persist
it between batches. Episode on-delay and off-delay are applied by track(), used by both the
monitor and the benchmark. Nothing here reads the database or decides an equipment fault.
"""
import math

import numpy as np

KINDS = ('frozen', 'volatility', 'jump', 'pair')
REQUIRED_CONFIG = {'frozen': ('min_run',), 'volatility': ('scale', 'window', 'threshold', 'clear'),
                   'jump': ('scale', 'threshold'), 'pair': ('a', 'b', 'scale', 'alpha', 'threshold', 'clear')}
WINDOW = 12          # samples averaged by the volatility and pair detectors; also the off-delay
MARGIN = 1.25        # threshold = 25 % above the largest statistic seen in clean training data
MIN_RUN = 6
MAX_RUN = 600        # a point with longer natural flat runs is unsuitable for freeze detection
PAIR_MIN_CORRELATION = .9


def as_array(values):
    """None or non-finite values become NaN; a NaN breaks every window that contains it."""
    return np.array([np.nan if v is None else float(v) for v in values], dtype=float)


def noise_scale(x):
    """Standard deviation of first differences between consecutive valid samples."""
    d = np.diff(x)
    d = d[np.isfinite(d)]
    if d.size < 30:
        return None
    scale = float(np.std(d))
    return scale if scale > 0 else None


def _rolling_mean(values, window):
    """Mean over complete windows only; a window with any NaN gives NaN."""
    if values.size < window:
        return np.array([])
    kernel = np.ones(window) / window
    filled = np.where(np.isfinite(values), values, 0.)
    valid = np.convolve(np.isfinite(values).astype(float), np.ones(window), mode='valid') == window
    means = np.convolve(filled, kernel, mode='valid')
    return np.where(valid, means, np.nan)


def calibrate(kind, x, partner=None):
    """Configuration from a clean training segment, or None when the detector does not suit the point."""
    x = as_array(x)
    if kind == 'frozen':
        runs, run = [], 1
        for a, b in zip(x, x[1:]):
            if math.isfinite(a) and a == b:
                run += 1
            else:
                runs.append(run)
                run = 1
        runs.append(run)
        natural = int(max(runs)) if runs else 1
        minimum = max(MIN_RUN, math.ceil(MARGIN * natural))
        return None if minimum > MAX_RUN else {'min_run': minimum, 'natural_max_run': natural}
    scale = noise_scale(x)
    if scale is None:
        return None
    if kind == 'jump':
        jumps = np.abs(np.diff(x)) / scale
        natural = float(np.nanmax(jumps))
        return {'scale': scale, 'threshold': MARGIN * natural, 'natural_max': natural}
    if kind == 'volatility':
        stat = _rolling_mean(np.abs(np.diff(x)) / scale, WINDOW)
        if not np.isfinite(stat).any():
            return None
        natural = float(np.nanmax(stat))
        return {'scale': scale, 'window': WINDOW, 'threshold': MARGIN * natural, 'clear': natural, 'natural_max': natural}
    if kind == 'pair':
        y = as_array(partner)
        ok = np.isfinite(x) & np.isfinite(y)
        if ok.sum() < 100 or np.std(y[ok]) == 0:
            return None
        correlation = float(np.corrcoef(x[ok], y[ok])[0, 1])
        if not abs(correlation) >= PAIR_MIN_CORRELATION:
            return None
        a, b = np.polyfit(y[ok], x[ok], 1)
        alpha = 2 / (WINDOW + 1)
        config = {'a': float(a), 'b': float(b), 'scale': scale, 'alpha': alpha, 'correlation': correlation}
        state, stats = new_state('pair'), []
        for value, other in zip(x, y):
            _, score = step('pair', {**config, 'threshold': math.inf, 'clear': math.inf}, state, value, other)
            if score is not None:
                stats.append(abs(score))
        if not stats:
            return None
        natural = float(max(stats))
        return {**config, 'threshold': MARGIN * natural, 'clear': natural, 'natural_max': natural}
    raise ValueError('unknown_detector_kind')


def new_state(kind):
    return {'prev': None, 'run': 0, 'diffs': [], 'm': None, 'n': 0,
            'episode': {'active': False, 'candidates': 0, 'clears': 0}}


def _valid(value):
    return value is not None and math.isfinite(value)


def step(kind, config, state, value, partner=None):
    """Decision and score for one sample. Missing or invalid values break windows and hold."""
    if kind == 'pair':
        if not (_valid(value) and _valid(partner)):
            return 'hold', None
        residual = (value - config['a'] * partner - config['b']) / config['scale']
        state['m'] = residual if state['m'] is None else config['alpha'] * residual + (1 - config['alpha']) * state['m']
        state['n'] += 1
        if state['n'] < WINDOW:
            return 'hold', state['m']
        score = state['m']
        return ('trigger' if abs(score) > config['threshold'] else 'clear' if abs(score) <= config['clear'] else 'hold'), score
    if not _valid(value):
        state.update(prev=None, run=0, diffs=[])
        return 'hold', None
    previous, state['prev'] = state['prev'], value
    if previous is None:
        state['run'], state['diffs'] = 1, []
        return 'hold', None
    change = value - previous
    if kind == 'frozen':
        # Any run shorter than the calibrated minimum is ordinary quantisation, so it counts as clear.
        state['run'] = state['run'] + 1 if change == 0 else 1
        return ('trigger' if state['run'] >= config['min_run'] else 'clear'), state['run']
    score = abs(change) / config['scale']
    if kind == 'jump':
        return ('trigger' if score > config['threshold'] else 'clear'), score
    if kind == 'volatility':
        state['diffs'] = (state['diffs'] + [score])[-config['window']:]
        if len(state['diffs']) < config['window']:
            return 'hold', None
        score = sum(state['diffs']) / config['window']
        return ('trigger' if score > config['threshold'] else 'clear' if score <= config['clear'] else 'hold'), score
    raise ValueError('unknown_detector_kind')


def track(episode, decision, min_consecutive=1, clear_consecutive=WINDOW):
    """Apply on-delay and off-delay to decisions. Returns 'open', 'close' or None.

    An episode opens after min_consecutive consecutive triggers and closes only after
    clear_consecutive consecutive clears; a hold (missing data, hysteresis band) restarts both counts.
    """
    if decision == 'trigger':
        episode['clears'] = 0
        if episode['active']:
            return None
        episode['candidates'] += 1
        if episode['candidates'] >= min_consecutive:
            episode.update(active=True, candidates=0)
            return 'open'
        return None
    episode['candidates'] = 0
    if decision == 'clear' and episode['active']:
        episode['clears'] += 1
        if episode['clears'] >= clear_consecutive:
            episode.update(active=False, clears=0)
            return 'close'
        return None
    episode['clears'] = 0
    return None
