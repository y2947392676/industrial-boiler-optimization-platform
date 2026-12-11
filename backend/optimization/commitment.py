"""Unit commitment and load allocation for N boilers as a mixed-integer program.

Decides, period by period, which boilers run and how much steam each makes,
so the stated steam demand and spinning reserve are met at least fuel. The
fuel curve F_i(q) = q dh / (LHV eta_i(q)) is replaced by K linear segments; when
it is not convex the incremental (delta) formulation with segment binaries
keeps the approximation exact at the breakpoints. Solved with HiGHS through
scipy.optimize.milp. The result is advice for an operator; it is not sent to
any control system.
"""
import math
import time

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from . import plantconfig

SEGMENTS = 8
MAX_PERIODS = 96
MONTE_CARLO = 400
# Assumed hourly steam demand of a teaching day as a fraction of installed capacity; not plant data.
EXAMPLE_DAY = [0.35, 0.32, 0.30, 0.30, 0.33, 0.41, 0.54, 0.67, 0.76, 0.79, 0.81, 0.79,
               0.75, 0.73, 0.76, 0.79, 0.83, 0.86, 0.79, 0.70, 0.60, 0.51, 0.43, 0.38]


class Index:
    """Allocates contiguous variable indices with their bounds and integrality."""

    def __init__(self):
        self.lower, self.upper, self.integer, self.cost = [], [], [], []

    def add(self, low, high, integer, cost=0.0):
        self.lower.append(low)
        self.upper.append(high)
        self.integer.append(1 if integer else 0)
        self.cost.append(cost)
        return len(self.lower) - 1


class Rows:
    def __init__(self):
        self.r, self.c, self.v, self.low, self.high = [], [], [], [], []

    def add(self, terms, low, high):
        row = len(self.low)
        for column, value in terms:
            self.r.append(row)
            self.c.append(column)
            self.v.append(value)
        self.low.append(low)
        self.high.append(high)

    def constraint(self, size):
        matrix = coo_matrix((self.v, (self.r, self.c)), shape=(len(self.low), size)).tocsr()
        return LinearConstraint(matrix, np.array(self.low), np.array(self.high))


def fuel_rate(config, boiler, steam):
    """Fuel per hour (config fuel unit) for steam in t/h on the stated curve."""
    steam = np.asarray(steam, dtype=float)
    load = steam / boiler['capacity_tph']
    eta = plantconfig.efficiency(boiler['efficiency'], load)
    return np.where(steam > 0, steam * config['enthalpy_rise_mj_per_t'] / (config['fuel']['lhv_mj_per_unit'] * eta), 0.0)


def segments(config, boiler, count=SEGMENTS):
    qmin, qmax = boiler['min_load'] * boiler['capacity_tph'], boiler['capacity_tph']
    points = np.linspace(qmin, qmax, count + 1)
    fuel = fuel_rate(config, boiler, points)
    if qmin <= 0:
        fuel[0] = 0.0
    widths = np.diff(points)
    slopes = np.diff(fuel) / widths
    convex = bool(np.all(np.diff(slopes) >= -1e-9))
    return {'qmin': float(qmin), 'qmax': float(qmax), 'base_fuel': float(fuel[0]), 'widths': widths, 'slopes': slopes,
            'convex': convex, 'breakpoints': points}


def penalties(config):
    worst = config['enthalpy_rise_mj_per_t'] / (config['fuel']['lhv_mj_per_unit'] * 0.5)  # fuel per t at 50 % efficiency
    return {'unserved_per_t': 50 * worst, 'excess_per_t': 20 * worst, 'reserve_per_t_h': 2 * worst}


def _periods(hours, period_h):
    return max(0, int(math.ceil(hours / period_h - 1e-9)))


def solve(config, demand, period_h=1.0, time_limit=20.0, mip_gap=1e-4, count=SEGMENTS):
    config = plantconfig.validate(config)
    demand = [float(d) for d in demand]
    if not 1 <= len(demand) <= MAX_PERIODS or not all(math.isfinite(d) and 0 <= d <= 5000 for d in demand):
        raise ValueError('demand: 1-%d finite values between 0 and 5000 t/h' % MAX_PERIODS)
    if not 0.25 <= period_h <= 4:
        raise ValueError('period_h: 0.25-4 hours')
    started = time.perf_counter()
    boilers, T = config['boilers'], len(demand)
    penalty = penalties(config)
    var, rows = Index(), Rows()
    seg = [segments(config, b, count) for b in boilers]
    x, s, w, delta, ybin = {}, {}, {}, {}, {}
    for i, b in enumerate(boilers):
        fixed_on = _periods(b['min_up_h'] - b['initial_hours'], period_h) if b['initial_on'] else 0
        fixed_off = _periods(b['min_down_h'] - b['initial_hours'], period_h) if not b['initial_on'] else 0
        for t in range(T):
            high = 0 if not b['available'] or t < fixed_off else 1
            low = 1 if b['available'] and t < fixed_on else 0
            x[i, t] = var.add(low, high, True, period_h * seg[i]['base_fuel'])
            s[i, t] = var.add(0, 1, True, b['startup_fuel'])
            w[i, t] = var.add(0, 1, True)
            for k in range(count):
                delta[i, t, k] = var.add(0, float(seg[i]['widths'][k]), False, period_h * float(seg[i]['slopes'][k]))
            if not seg[i]['convex']:
                for k in range(count - 1):
                    ybin[i, t, k] = var.add(0, 1, True)
    unserved = [var.add(0, np.inf, False, period_h * penalty['unserved_per_t']) for _ in range(T)]
    excess = [var.add(0, np.inf, False, period_h * penalty['excess_per_t']) for _ in range(T)]
    short = [var.add(0, np.inf, False, period_h * penalty['reserve_per_t_h']) for _ in range(T)]

    def steam_terms(i, t, sign=1.0):
        return [(x[i, t], sign * seg[i]['qmin'])] + [(delta[i, t, k], sign) for k in range(count)]

    for t in range(T):
        rows.add([term for i in range(len(boilers)) for term in steam_terms(i, t)] + [(unserved[t], 1), (excess[t], -1)], demand[t], demand[t])
        rows.add([(x[i, t], b['capacity_tph']) for i, b in enumerate(boilers)] + [(short[t], 1)],
                 (1 + config['reserve_fraction']) * demand[t], np.inf)
    for i, b in enumerate(boilers):
        widths = seg[i]['widths']
        up, down = _periods(b['min_up_h'], period_h), _periods(b['min_down_h'], period_h)
        ramp = b['ramp_tph_per_min'] * 60 * period_h
        startup_step = max(seg[i]['qmin'], ramp)
        for t in range(T):
            if seg[i]['convex']:
                for k in range(count):
                    rows.add([(delta[i, t, k], 1), (x[i, t], -widths[k])], -np.inf, 0)
            else:
                rows.add([(delta[i, t, 0], 1), (x[i, t], -widths[0])], -np.inf, 0)
                for k in range(count - 1):
                    rows.add([(delta[i, t, k], 1), (ybin[i, t, k], -widths[k])], 0, np.inf)
                    rows.add([(delta[i, t, k + 1], 1), (ybin[i, t, k], -widths[k + 1])], -np.inf, 0)
            previous = 1.0 if b['initial_on'] else 0.0
            if t == 0:
                rows.add([(x[i, t], 1), (s[i, t], -1), (w[i, t], 1)], previous, previous)
            else:
                rows.add([(x[i, t], 1), (x[i, t - 1], -1), (s[i, t], -1), (w[i, t], 1)], 0, 0)
            rows.add([(s[i, t], 1), (w[i, t], 1)], -np.inf, 1)
            if up > 1:
                rows.add([(s[i, tau], 1) for tau in range(max(0, t - up + 1), t + 1)] + [(x[i, t], -1)], -np.inf, 0)
            if down > 1:
                rows.add([(w[i, tau], 1) for tau in range(max(0, t - down + 1), t + 1)] + [(x[i, t], 1)], -np.inf, 1)
            if t > 0 and ramp < seg[i]['qmax'] - 1e-9:
                # q_t - q_{t-1} <= ramp x_{t-1} + startup_step s_t ; q_{t-1} - q_t <= ramp x_t + startup_step w_t
                rows.add(steam_terms(i, t) + steam_terms(i, t - 1, -1) + [(x[i, t - 1], -ramp), (s[i, t], -startup_step)], -np.inf, 0)
                rows.add(steam_terms(i, t - 1) + steam_terms(i, t, -1) + [(x[i, t], -ramp), (w[i, t], -startup_step)], -np.inf, 0)
    size = len(var.cost)
    result = milp(np.array(var.cost), integrality=np.array(var.integer), bounds=Bounds(np.array(var.lower), np.array(var.upper)),
                  constraints=[rows.constraint(size)], options={'time_limit': float(time_limit), 'mip_rel_gap': float(mip_gap), 'disp': False})
    elapsed = time.perf_counter() - started
    if result.x is None:
        return {'status': 'no_solution', 'message': str(result.message), 'solve_seconds': elapsed}
    z = result.x
    steam = np.zeros((len(boilers), T))
    on = np.zeros((len(boilers), T), dtype=int)
    for i in range(len(boilers)):
        for t in range(T):
            on[i, t] = int(round(z[x[i, t]]))
            steam[i, t] = on[i, t] * seg[i]['qmin'] + sum(z[delta[i, t, k]] for k in range(count))
    schedule = {'on': on.tolist(), 'steam': np.round(steam, 4).tolist()}
    summary = evaluate(config, demand, period_h, schedule)
    summary.update({
        'status': 'optimal' if result.status == 0 else 'time_limit' if result.status == 1 else 'other',
        'solver': 'HiGHS (scipy.optimize.milp)', 'message': str(result.message), 'solve_seconds': round(elapsed, 3),
        'mip_gap': float(getattr(result, 'mip_gap', 0.0) or 0.0), 'objective_linearized': float(result.fun),
        'variables': size, 'binaries': int(sum(var.integer)), 'constraints': len(rows.low), 'segments': count,
        'convex_curves': [bool(item['convex']) for item in seg],
        'unserved_t': round(float(sum(z[v] for v in unserved) * period_h), 4),
        'excess_t': round(float(sum(z[v] for v in excess) * period_h), 4),
        'reserve_short_th': round(float(sum(z[v] for v in short) * period_h), 4),
        'penalties': penalty,
    })
    return summary


def evaluate(config, demand, period_h, schedule):
    """Fuel on the stated curves (not the linear segments) and rule checks for any schedule."""
    boilers = config['boilers']
    on, steam = np.asarray(schedule['on'], dtype=int), np.asarray(schedule['steam'], dtype=float)
    fuel = np.array([fuel_rate(config, b, steam[i]) for i, b in enumerate(boilers)]) * period_h
    starts = np.zeros_like(on)
    for i, b in enumerate(boilers):
        previous = 1 if b['initial_on'] else 0
        for t in range(on.shape[1]):
            starts[i, t] = 1 if on[i, t] and not previous else 0
            previous = on[i, t]
    startup_fuel = float(sum(starts[i].sum() * b['startup_fuel'] for i, b in enumerate(boilers)))
    supplied = steam.sum(axis=0)
    violations = check(config, period_h, on, steam)
    return {'schedule': {'on': on.tolist(), 'steam': np.round(steam, 4).tolist(), 'starts': starts.tolist()},
            'period_h': period_h, 'demand': demand,
            'fuel_running': round(float(fuel.sum()), 3), 'fuel_startup': round(startup_fuel, 3),
            'fuel_total': round(float(fuel.sum()) + startup_fuel, 3), 'starts': int(starts.sum()),
            'shortfall_t': round(float(np.maximum(np.asarray(demand) - supplied, 0).sum() * period_h), 4),
            'excess_t': round(float(np.maximum(supplied - np.asarray(demand), 0).sum() * period_h), 4),
            'violations': violations, 'fuel_unit': config['fuel']['unit']}


def check(config, period_h, on, steam):
    out = []
    for i, b in enumerate(config['boilers']):
        qmin, qmax = b['min_load'] * b['capacity_tph'], b['capacity_tph']
        ramp = b['ramp_tph_per_min'] * 60 * period_h
        up, down = _periods(b['min_up_h'], period_h), _periods(b['min_down_h'], period_h)
        run_state, run_length = (1 if b['initial_on'] else 0), _periods(b['initial_hours'], period_h)
        for t in range(on.shape[1]):
            if on[i, t] and not b['available']:
                out.append({'boiler': b['key'], 'period': t, 'rule': 'unavailable'})
            if on[i, t] and not qmin - 1e-6 <= steam[i, t] <= qmax + 1e-6 or not on[i, t] and steam[i, t] > 1e-6:
                out.append({'boiler': b['key'], 'period': t, 'rule': 'load_range'})
            if on[i, t] != run_state:
                limit = up if run_state else down
                if run_length < limit:
                    out.append({'boiler': b['key'], 'period': t, 'rule': 'min_up' if run_state else 'min_down'})
                run_state, run_length = on[i, t], 1
            else:
                run_length += 1
            if t > 0 and on[i, t] and on[i, t - 1] and abs(steam[i, t] - steam[i, t - 1]) > ramp + 1e-6:
                out.append({'boiler': b['key'], 'period': t, 'rule': 'ramp'})
    return out


def _proportional(config, members, target):
    """Split target over the given boilers in proportion to capacity, within their load range."""
    boilers = config['boilers']
    steam = np.zeros(len(boilers))
    if not members:
        return steam
    low = np.array([boilers[i]['min_load'] * boilers[i]['capacity_tph'] for i in members])
    high = np.array([boilers[i]['capacity_tph'] for i in members])
    share = np.clip(target * high / high.sum(), low, high)
    for _ in range(20):  # redistribute what clipping removed
        gap = target - share.sum()
        free = (share < high - 1e-9) if gap > 0 else (share > low + 1e-9)
        if abs(gap) < 1e-9 or not free.any():
            break
        share[free] = np.clip(share[free] + gap * high[free] / high[free].sum(), low[free], high[free])
    steam[members] = share
    return steam


def baseline(config, demand, period_h, kind):
    """Common manual practice, for comparison: all available boilers on, or a fixed priority list."""
    config = plantconfig.validate(config)
    boilers = config['boilers']
    available = [i for i, b in enumerate(boilers) if b['available']]
    on = np.zeros((len(boilers), len(demand)), dtype=int)
    steam = np.zeros((len(boilers), len(demand)))
    if kind == 'all_on':
        order = available
    elif kind == 'priority':
        # Best mean efficiency over its own load range first; ties by size.
        def score(i):
            b = boilers[i]
            grid = np.linspace(b['min_load'], 1.0, 21)
            return (-float(np.mean(plantconfig.efficiency(b['efficiency'], grid))), -b['capacity_tph'])
        order = sorted(available, key=score)
    else:
        raise ValueError('unknown baseline')
    for t, d in enumerate(demand):
        if kind == 'all_on':
            members = list(order)
        else:
            members, capacity = [], 0.0
            for i in order:
                if capacity >= (1 + config['reserve_fraction']) * d and members:
                    break
                members.append(i)
                capacity += boilers[i]['capacity_tph']
        on[members, t] = 1
        steam[:, t] = _proportional(config, members, d)
    result = evaluate(config, list(demand), period_h, {'on': on.tolist(), 'steam': steam.tolist()})
    result['status'] = 'heuristic'
    return result


def _sample_curves(config, rng, size):
    """Per-boiler efficiency samples: from the fit covariance when stored, else a constant offset of sigma."""
    draws, known = [], []
    for b in config['boilers']:
        curve = b['efficiency']
        mean = np.asarray(curve['coefficients'], dtype=float)
        cov = curve.get('covariance')
        if cov is not None and np.any(np.asarray(cov)):
            draws.append(rng.multivariate_normal(mean, np.asarray(cov), size))
            known.append(True)
        elif curve.get('sigma'):
            offset = rng.normal(0, curve['sigma'], size)
            sample = np.tile(mean, (size, 1))
            sample[:, 0] += offset
            draws.append(sample)
            known.append(True)
        else:
            draws.append(np.tile(mean, (size, 1)))
            known.append(False)
    return draws, known


def uncertainty(config, period_h, schedules, reference, samples=MONTE_CARLO, seed=2026):
    """Fuel difference of each schedule against the reference under efficiency-curve uncertainty.

    The schedules stay fixed; only the curves are resampled, so this shows how
    sure the ranking is, not what a re-optimization would give.
    """
    rng = np.random.default_rng(seed)
    draws, known = _sample_curves(config, rng, samples)
    lhv, dh = config['fuel']['lhv_mj_per_unit'], config['enthalpy_rise_mj_per_t']

    def fuel(schedule, n):
        steam = np.asarray(schedule['schedule']['steam'], dtype=float)
        total = schedule['fuel_startup']
        for i, b in enumerate(config['boilers']):
            c0, c1, c2 = draws[i][n]
            load = steam[i] / b['capacity_tph']
            eta = np.clip(c0 + c1 * load + c2 * load * load, 0.3, 1.0)
            total += float(np.sum(np.where(steam[i] > 0, steam[i] * dh / (lhv * eta), 0.0)) * period_h)
        return total

    reference_fuel = np.array([fuel(reference, n) for n in range(samples)])
    out = {}
    for name, schedule in schedules.items():
        saving = reference_fuel - np.array([fuel(schedule, n) for n in range(samples)])
        out[name] = {'saving_mean': round(float(saving.mean()), 3), 'saving_p05': round(float(np.percentile(saving, 5)), 3),
                     'saving_p95': round(float(np.percentile(saving, 95)), 3),
                     'probability_saving': round(float(np.mean(saving > 0)), 3)}
    return {'samples': samples, 'seed': seed, 'curves_with_uncertainty': known, 'against': out,
            'method': 'Efficiency curves resampled (fit covariance, or constant offset with the stated sigma); schedules fixed.'}


def recommend(config, demand, period_h=1.0, time_limit=20.0):
    """Optimized schedule with the two manual baselines and how sure the saving is."""
    config = plantconfig.validate(config)
    best = solve(config, demand, period_h, time_limit)
    if best.get('status') == 'no_solution':
        return {'optimized': best}
    baselines = {kind: baseline(config, demand, period_h, kind) for kind in ('all_on', 'priority')}
    spread = {kind: uncertainty(config, period_h, {'optimized': best}, reference) for kind, reference in baselines.items()}
    return {'optimized': best, 'baselines': baselines, 'uncertainty': spread,
            'config': {'key': config['key'], 'name': config['name'], 'basis': config.get('basis'), 'fingerprint': plantconfig.fingerprint(config),
                       'boilers': [{'key': b['key'], 'name': b['name'], 'capacity_tph': b['capacity_tph'], 'min_load': b['min_load'],
                                    'curve_source': b['efficiency']['source'], 'sigma': b['efficiency'].get('sigma')} for b in config['boilers']]},
            'advisory_only': True,
            'notes': ['Advice for the operator. Nothing is written to a DCS, PLC or any control system.',
                      'Fuel is computed on the configured efficiency curves; with teaching curves it is a model result, not a measured saving.',
                      'Baselines are common manual practice (all available boilers on; a fixed priority list) and may break minimum up/down rules.']}
