"""Decision chain on one plant configuration (stage 2, 2026-11-20).

demand -> unit commitment (commitment.recommend) -> hand-off -> per-period allocation among the boilers the plan
keeps online -> three-objective trade-off for one period -> plan for the dynamic check.

Every step reads the same plant configuration (optimization/plantconfig.py). Before this module, static allocation
and the three-objective view lived in api/engine.py with three fixed boilers and ignored which boilers the plan
switched off (stage 1 risk check, docs/research/2026-11-18/risk-validation/). Results are advice for an operator and,
with teaching configurations, model results; nothing is written to a control system.
"""
import math
from datetime import timedelta

import numpy as np
from scipy.optimize import minimize

from . import commitment, plantconfig

HANDOFF_SCHEMA = 'uc-handoff-1'
RESERVE_WINDOW_S = 120.0
TAU_LOAD_COEFFICIENT = 0.28          # same load dependence as the simulated plant (api/plant.py)
TRI_STEAM_LEVELS = 7
TRI_RESERVE_LEVELS = 8
TRI_MIN_SHARE = 0.9
DYNAMIC_PERIODS_MAX = 4              # the dynamic check runs at most 240 minutes
DYNAMIC_PRESET = 'teaching-3'        # the only configuration the dynamic plant model (api/plant.py) represents

# First-order steam response time constants per boiler, seconds. teaching-3 uses the simulated plant's values
# (api/plant.py DEFAULT_PARAMETERS["boiler_tau_s"]); boilers 4 and 5 of teaching-5 are additional teaching
# assumptions so that the quality objective can be computed for N boilers. A real plant states its own.
RESPONSE_TAU_S = {
    'teaching-3': {'b1': 264.0, 'b2': 378.0, 'b3': 300.0},
    'teaching-5': {'b1': 264.0, 'b2': 378.0, 'b3': 300.0, 'b4': 240.0, 'b5': 210.0},
}
RESPONSE_SOURCE = {
    'teaching-3': 'simulated plant time constants (api/plant.py)',
    'teaching-5': 'b1-b3: simulated plant time constants; b4, b5: assumed teaching values',
}


class ChainError(ValueError):
    pass


# --------------------------------------------------------------------------------------------- per-boiler model

def _limits(boiler):
    return boiler['min_load'] * boiler['capacity_tph'], boiler['capacity_tph']


def _fuel(config, boilers, steam):
    return float(sum(commitment.fuel_rate(config, b, q) for b, q in zip(boilers, steam)))


def _eta(boiler, steam):
    return float(plantconfig.efficiency(boiler['efficiency'], steam / boiler['capacity_tph']))


def _tau(config, boiler, load):
    table = RESPONSE_TAU_S.get(config['key'], {})
    if boiler['key'] not in table:
        return None
    return table[boiler['key']] * (1 + TAU_LOAD_COEFFICIENT * (load - 0.65) ** 2)


def reserve_by_boiler(config, boilers, steam):
    """Extra steam (t/h) each online boiler could add within RESERVE_WINDOW_S if fired to full at once."""
    out = []
    for b, q in zip(boilers, steam):
        tau = _tau(config, b, q / b['capacity_tph'])
        out.append(None if tau is None else float((b['capacity_tph'] - q) * (1 - math.exp(-RESERVE_WINDOW_S / tau))))
    return out


# --------------------------------------------------------------------------------------------- hand-off

def handoff(config, version, demand, period_h, recommendation, valid_hours=None, now=None):
    """What the lower layers need from a unit-commitment result, and nothing they would have to guess."""
    best = recommendation['optimized']
    if best.get('status') == 'no_solution':
        raise ChainError('no_commitment_plan')
    on, steam = best['schedule']['on'], best['schedule']['steam']
    boilers = config['boilers']
    periods = []
    for t, d in enumerate(demand):
        supplied = sum(steam[i][t] for i in range(len(boilers)))
        online_capacity = sum(b['capacity_tph'] for i, b in enumerate(boilers) if on[i][t])
        periods.append({'period': t, 'demand_tph': float(d), 'on': [int(on[i][t]) for i in range(len(boilers))],
                        'uc_steam_tph': [float(steam[i][t]) for i in range(len(boilers))], 'uc_supplied_tph': round(supplied, 4),
                        'online_capacity_tph': online_capacity,
                        'reserve_required_tph': round(config['reserve_fraction'] * float(d), 4),
                        'reserve_online_tph': round(online_capacity - supplied, 4),
                        'shortfall_tph': round(max(0.0, float(d) - supplied), 4), 'excess_tph': round(max(0.0, supplied - float(d)), 4)})
    hours = len(demand) * period_h if valid_hours is None else valid_hours
    out = {'schema': HANDOFF_SCHEMA, 'config_key': config['key'], 'config_version': version,
           'config_fingerprint': plantconfig.fingerprint(config), 'period_h': period_h,
           'boilers': [{'key': b['key'], 'name': b['name'], 'capacity_tph': b['capacity_tph'], 'min_load': b['min_load'],
                        'ramp_tph_per_period': round(b['ramp_tph_per_min'] * 60 * period_h, 4)} for b in boilers],
           'status': best.get('status'), 'shortfall_t': best.get('shortfall_t'), 'unserved_t': best.get('unserved_t'),
           'excess_t': best.get('excess_t'), 'reserve_short_th': best.get('reserve_short_th'), 'violations': best.get('violations', []),
           'periods': periods}
    if now is not None:
        out['created_at'] = now.isoformat()
        out['valid_until'] = (now + timedelta(hours=min(hours, 24))).isoformat()
    # status='optimal' is not enough: report what the plan actually leaves uncovered.
    out['feasible'] = (best.get('status') in ('optimal', 'time_limit') and (best.get('shortfall_t') or 0) <= 1e-6
                       and (best.get('reserve_short_th') or 0) <= 1e-6 and not out['violations'])
    return out


# --------------------------------------------------------------------------------------------- allocation

def _bounds(boilers, previous, ramp_steps):
    """Steam bounds per online boiler: load range, narrowed by the reachable band from the previous period."""
    out = []
    for b, prev, ramp in zip(boilers, previous, ramp_steps):
        lo, hi = _limits(b)
        if prev is not None and prev > 0:
            lo, hi = max(lo, prev - ramp), min(hi, prev + ramp)
        out.append((lo, hi))
    return out


def refine(config, on, target, seed_steam=None, previous=None, period_h=1.0):
    """Least fuel split of `target` t/h among the boilers marked on, on the configured curves (not the UC segments).

    previous: steam of each boiler in the period before (None for unknown); limits each change to its ramp.
    Returns steam for every boiler of the configuration (0 for off) and what could not be met."""
    boilers = config['boilers']
    idx = [i for i, flag in enumerate(on) if flag]
    if not idx:
        return {'status': 'no_unit_online', 'steam_tph': [0.0] * len(boilers), 'fuel': 0.0, 'shortfall_tph': float(target), 'excess_tph': 0.0}
    online = [boilers[i] for i in idx]
    prev = [None if previous is None else previous[i] for i in idx]
    ramps = [b['ramp_tph_per_min'] * 60 * period_h for b in online]
    bounds = _bounds(online, prev, ramps)
    lo, hi = sum(b[0] for b in bounds), sum(b[1] for b in bounds)
    goal = min(max(float(target), lo), hi)
    starts = []
    if seed_steam is not None:
        starts.append(np.clip([seed_steam[i] for i in idx], [b[0] for b in bounds], [b[1] for b in bounds]))
    span = np.array([b[1] - b[0] for b in bounds])
    share = (goal - lo) / span.sum() if span.sum() > 1e-9 else 0.0
    starts.append(np.array([b[0] for b in bounds]) + share * span)
    rng = np.random.default_rng(2026)
    for _ in range(4):
        w = rng.uniform(0, 1, len(idx))
        starts.append(np.array([b[0] for b in bounds]) + (goal - lo) * w / w.sum() if w.sum() > 0 else starts[-1])
    best = None
    for x0 in starts:
        x0 = np.clip(x0, [b[0] for b in bounds], [b[1] for b in bounds])
        res = minimize(lambda q: _fuel(config, online, q), x0, method='SLSQP', bounds=bounds,
                       constraints=[{'type': 'eq', 'fun': lambda q: float(np.sum(q) - goal)}], options={'maxiter': 300, 'ftol': 1e-10})
        q = np.clip(res.x, [b[0] for b in bounds], [b[1] for b in bounds])
        if abs(q.sum() - goal) < 1e-4 and (best is None or _fuel(config, online, q) < _fuel(config, online, best)):
            best = q
    if best is None:
        return {'status': 'no_solution', 'steam_tph': [0.0] * len(boilers), 'fuel': None, 'shortfall_tph': float(target), 'excess_tph': 0.0}
    steam = [0.0] * len(boilers)
    for k, i in enumerate(idx):
        steam[i] = float(best[k])
    ramp_limited = any(prev[k] is not None and prev[k] > 0 and (bounds[k][0] > _limits(online[k])[0] + 1e-9 or bounds[k][1] < _limits(online[k])[1] - 1e-9)
                       for k in range(len(idx)))
    return {'status': 'ok', 'steam_tph': [round(x, 4) for x in steam], 'fuel': round(_fuel(config, online, best), 3),
            'efficiency': [None if not on[i] else round(_eta(boilers[i], steam[i]), 4) for i in range(len(boilers))],
            'shortfall_tph': round(max(0.0, float(target) - goal), 4), 'excess_tph': round(max(0.0, goal - float(target)), 4),
            'ramp_limited': bool(ramp_limited)}


def refine_plan(config, hand):
    """Refine every period of a hand-off; each period starts from the refined steam of the period before."""
    out, previous = [], None
    for p in hand['periods']:
        r = refine(config, p['on'], p['demand_tph'], p['uc_steam_tph'], previous, hand['period_h'])
        uc_fuel = _fuel(config, config['boilers'], p['uc_steam_tph'])
        r.update({'period': p['period'], 'uc_fuel': round(uc_fuel, 3),
                  'fuel_change_vs_uc': None if r.get('fuel') is None else round(r['fuel'] - uc_fuel, 3)})
        out.append(r)
        previous = r['steam_tph'] if r['status'] == 'ok' else None
    return out


# --------------------------------------------------------------------------------------------- three objectives

def tri_objective(config, on, demand):
    """Pareto set over fuel, delivered steam and fast reserve among the boilers marked on (any number)."""
    boilers = config['boilers']
    idx = [i for i, flag in enumerate(on) if flag]
    online = [boilers[i] for i in idx]
    if not online:
        return {'status': 'no_unit_online', 'points': [], 'full_demand': None}
    if any(_tau(config, b, 0.5) is None for b in online):
        return {'status': 'quality_unavailable', 'points': [], 'full_demand': None,
                'message': 'No response time constant is configured for every online boiler; the quality objective cannot be computed.'}
    demand = float(demand)
    lim = [_limits(b) for b in online]
    minimum, capacity = sum(a for a, _ in lim), sum(b for _, b in lim)
    if demand < minimum - 1e-9:
        return {'status': 'below_minimum', 'minimum_output': minimum, 'points': [], 'full_demand': None}
    upper = min(demand, capacity)
    lower = min(upper, max(minimum, demand * TRI_MIN_SHARE))
    lo_b, hi_b = [a for a, _ in lim], [b for _, b in lim]

    def fuel(q):
        return _fuel(config, online, q)

    def reserve(q):
        return float(sum(r for r in reserve_by_boiler(config, online, q)))

    def solve(target, floor, starts, objective=fuel, sign=1.0):
        cons = [{'type': 'eq', 'fun': lambda q: float(np.sum(q) - target)}]
        if floor is not None:
            cons.append({'type': 'ineq', 'fun': lambda q: reserve(q) - floor})
        best = None
        for x0 in starts:
            res = minimize(lambda q: sign * objective(q), np.clip(x0, lo_b, hi_b), method='SLSQP', bounds=list(zip(lo_b, hi_b)),
                           constraints=cons, options={'maxiter': 300, 'ftol': 1e-11})
            q = np.clip(res.x, lo_b, hi_b)
            if abs(q.sum() - target) < 1e-4 and (floor is None or reserve(q) >= floor - 1e-4):
                if best is None or sign * objective(q) < sign * objective(best):
                    best = q
        return best

    rng = np.random.default_rng(2026)
    raw = []
    for target in np.linspace(lower, upper, TRI_STEAM_LEVELS):
        span = np.array(hi_b) - np.array(lo_b)
        even = np.array(lo_b) + (target - minimum) / max(span.sum(), 1e-9) * span
        rand = [np.array(lo_b) + (target - minimum) * (w / w.sum()) for w in (rng.uniform(0.05, 1, len(online)) for _ in range(4))]
        cheapest = solve(target, None, [even, *rand])
        richest = solve(target, None, [even, *rand], objective=reserve, sign=-1.0)
        if cheapest is None or richest is None:
            continue
        previous = cheapest
        for k, floor in enumerate(np.linspace(reserve(cheapest), reserve(richest), TRI_RESERVE_LEVELS)):
            q = cheapest if k == 0 else solve(target, floor, [previous, richest, even])
            if q is None:
                continue
            previous = q
            raw.append({'steam': float(q.sum()), 'fuel': fuel(q), 'reserve': reserve(q), 'q': q})
    keep = [p for p in raw if not any(o is not p and o['fuel'] <= p['fuel'] + 1e-6 and o['steam'] >= p['steam'] - 1e-6
                                      and o['reserve'] >= p['reserve'] - 1e-6 and (o['fuel'] < p['fuel'] - 1e-3 or o['steam'] > p['steam'] + 1e-3
                                                                                  or o['reserve'] > p['reserve'] + 1e-3) for o in raw)]
    keep.sort(key=lambda p: (p['steam'], p['reserve']))
    if not keep:
        return {'status': 'no_solution', 'minimum_output': minimum, 'points': [], 'full_demand': None}
    points = []
    for j, p in enumerate(keep):
        steam = [0.0] * len(boilers)
        for k, i in enumerate(idx):
            steam[i] = float(p['q'][k])
        res = reserve_by_boiler(config, online, p['q'])
        points.append({'id': j, 'steam': p['steam'], 'fuel': p['fuel'], 'fast_reserve': p['reserve'], 'unmet': max(0.0, demand - p['steam']),
                       'allocations': [{'id': b['key'], 'name': b['name'], 'on': bool(on[i]), 'steam': steam[i],
                                        'load': steam[i] / b['capacity_tph'], 'fuel': float(commitment.fuel_rate(config, b, steam[i])),
                                        'efficiency': None if not on[i] else _eta(b, steam[i]),
                                        'fast_reserve': None if not on[i] else res[idx.index(i)]} for i, b in enumerate(boilers)]})
    full = [p for p in points if p['unmet'] < 1e-4]
    meets = bool(full)
    cause = None if meets else ('capacity' if demand > capacity + 1e-9 else 'solver')
    if not meets:
        top = max(p['steam'] for p in points)
        full = [p for p in points if p['steam'] >= top - 1e-6]
    full.sort(key=lambda p: p['fast_reserve'])
    cheap, rich = full[0], full[-1]
    sf, sr = max(rich['fuel'] - cheap['fuel'], 1e-9), max(rich['fast_reserve'] - cheap['fast_reserve'], 1e-9)
    rec = max(full, key=lambda p: (p['fast_reserve'] - cheap['fast_reserve']) / sr - (p['fuel'] - cheap['fuel']) / sf) if len(full) > 2 else cheap
    return {'status': 'ok' if meets else ('shortfall' if cause == 'capacity' else 'solver_incomplete'),
            'minimum_output': minimum, 'reserve_window_s': RESERVE_WINDOW_S, 'online': [boilers[i]['key'] for i in idx],
            'response_source': RESPONSE_SOURCE.get(config['key']), 'points': points,
            'full_demand': {'meets_demand': meets, 'shortfall_cause': cause, 'shortfall': 0.0 if meets else float(cheap['unmet']),
                            'cheapest_id': cheap['id'], 'max_reserve_id': rich['id'], 'recommended_id': rec['id'],
                            'fuel_range': [cheap['fuel'], rich['fuel']], 'reserve_range': [cheap['fast_reserve'], rich['fast_reserve']]},
            'recommendation_rule': ('Among points meeting demand: the knee of the fuel vs fast-reserve curve.' if meets else
                                    'No point meets demand: the knee among the highest-output points is marked for analysis only; it is not a recommendation.')}


# --------------------------------------------------------------------------------------------- dynamic check

def dynamic_plan(config, hand, refined, periods=DYNAMIC_PERIODS_MAX):
    """Payload for the dynamic check (api.engine scenario 'plan'), or the reason it cannot be built."""
    if config['key'] != DYNAMIC_PRESET or hand['config_fingerprint'] != plantconfig.fingerprint(plantconfig.preset(DYNAMIC_PRESET)):
        return {'available': False, 'reason': 'dynamic_model_teaching3_only'}
    n = min(periods, len(hand['periods']))
    minutes = int(round(hand['period_h'] * 60))
    if minutes not in (15, 30, 60) or n * minutes < 30:
        return {'available': False, 'reason': 'period_not_supported'}
    first = refined[0]['steam_tph'] if refined and refined[0]['status'] == 'ok' else hand['periods'][0]['uc_steam_tph']
    loads = [round(q / b['capacity_tph'], 4) if q > 0 else 0.0 for q, b in zip(first, config['boilers'])]
    return {'available': True, 'config_key': config['key'], 'config_fingerprint': hand['config_fingerprint'], 'period_minutes': minutes,
            'demand_tph': [p['demand_tph'] for p in hand['periods'][:n]], 'on': [p['on'] for p in hand['periods'][:n]],
            'initial_loads': loads, 'periods_used': n, 'periods_total': len(hand['periods']),
            **({'valid_until': hand['valid_until']} if 'valid_until' in hand else {})}


def run(config, version, demand, period_h, tri_period=0, now=None, time_limit=10.0):
    recommendation = commitment.recommend(config, demand, period_h, time_limit)
    hand = handoff(plantconfig.validate(config), version, demand, period_h, recommendation, now=now)
    refined = refine_plan(config, hand)
    tri_period = max(0, min(int(tri_period), len(demand) - 1))
    tri = tri_objective(config, hand['periods'][tri_period]['on'], hand['periods'][tri_period]['demand_tph'])
    tri['period'] = tri_period
    return {'handoff': hand, 'allocation': refined, 'tri_objective': tri, 'dynamic_plan': dynamic_plan(config, hand, refined),
            'recommendation': recommendation}
