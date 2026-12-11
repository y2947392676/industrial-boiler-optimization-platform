"""Versionable description of an N-boiler plant for commitment and dispatch.

A configuration states every number the optimizer uses and where it came from.
The teaching preset reproduces the assumed curves of api/engine.py (three
boilers) so results can be cross-checked; it is not a description of any plant.
"""
import copy
import hashlib
import json
import math

SCHEMA = 'plant-config-1'
CURVE_SOURCES = ('teaching_assumption', 'test_report', 'fitted_from_data', 'manufacturer')
MAX_BOILERS = 12
KEY_CHARS = set('abcdefghijklmnopqrstuvwxyz0123456789-_')


def _teaching_curve(peak, curvature, centre=0.78):
    # eta(u) = peak - k (u - centre)^2 written as c0 + c1 u + c2 u^2.
    return [peak - curvature * centre ** 2, 2 * curvature * centre, -curvature]


def _teaching_boiler(index, capacity, peak, curvature, **extra):
    boiler = {
        'key': 'b%d' % index, 'name': 'Boiler %02d' % index, 'capacity_tph': capacity, 'min_load': 0.12,
        'efficiency': {'coefficients': _teaching_curve(peak, curvature), 'valid_load': [0.12, 1.0], 'sigma': 0.01,
                       'source': 'teaching_assumption', 'reference': 'api/engine.py efficiency(); assumed part-load curve'},
        # Not in api/engine.py: assumed teaching values, stated so the commitment can be computed.
        'ramp_tph_per_min': round(capacity * 0.05, 3), 'startup_fuel': round(capacity * 8.0, 1),
        'min_up_h': 2, 'min_down_h': 2, 'available': True, 'initial_on': True, 'initial_hours': 24,
    }
    boiler.update(extra)
    return boiler


PRESETS = {
    'teaching-3': {
        'schema': SCHEMA, 'key': 'teaching-3', 'name': 'Teaching station, 3 boilers (assumed)',
        'basis': 'teaching_assumption',
        'note': 'Same capacities and part-load curves as the original teaching engine; ramp, start-up fuel and minimum '
                'up/down times are additional teaching assumptions. Not a description of a real plant.',
        'enthalpy_rise_mj_per_t': 2400.0,
        'fuel': {'name': 'natural_gas', 'unit': 'kg', 'lhv_mj_per_unit': 50.0},
        'reserve_fraction': 0.10,
        'boilers': [_teaching_boiler(1, 24.0, 0.925, 0.17), _teaching_boiler(2, 21.0, 0.902, 0.19),
                    _teaching_boiler(3, 18.0, 0.875, 0.21)],
    },
    'teaching-5': {
        'schema': SCHEMA, 'key': 'teaching-5', 'name': 'Teaching station, 5 boilers (assumed)',
        'basis': 'teaching_assumption',
        'note': 'Three teaching boilers plus two assumed smaller boilers with different curves, to exercise N other '
                'than three. Not a description of a real plant.',
        'enthalpy_rise_mj_per_t': 2400.0,
        'fuel': {'name': 'natural_gas', 'unit': 'kg', 'lhv_mj_per_unit': 50.0},
        'reserve_fraction': 0.10,
        'boilers': [_teaching_boiler(1, 24.0, 0.925, 0.17), _teaching_boiler(2, 21.0, 0.902, 0.19),
                    _teaching_boiler(3, 18.0, 0.875, 0.21),
                    _teaching_boiler(4, 10.0, 0.89, 0.15, min_load=0.25, min_up_h=1, min_down_h=1),
                    _teaching_boiler(5, 8.0, 0.86, 0.12, min_load=0.3, min_up_h=1, min_down_h=1, initial_on=False)],
    },
}


class ConfigError(ValueError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__('; '.join(errors))


def _number(value, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return False
    return (low is None or value >= low) and (high is None or value <= high)


def efficiency(curve, load):
    c0, c1, c2 = curve['coefficients']
    return c0 + c1 * load + c2 * load * load


def validate(config):
    """Return a normalized copy or raise ConfigError listing every problem."""
    errors = []
    if not isinstance(config, dict):
        raise ConfigError(['config must be an object'])
    data = copy.deepcopy(config)
    data.setdefault('schema', SCHEMA)
    if data['schema'] != SCHEMA:
        errors.append('schema must be %s' % SCHEMA)
    key = data.get('key')
    if not isinstance(key, str) or not 1 <= len(key) <= 60 or not set(key) <= KEY_CHARS:
        errors.append('key: 1-60 lowercase letters, digits, - or _')
    if not isinstance(data.get('name'), str) or not 1 <= len(data['name']) <= 120:
        errors.append('name: 1-120 characters')
    if not _number(data.get('enthalpy_rise_mj_per_t'), 500, 4000):
        errors.append('enthalpy_rise_mj_per_t: 500-4000 MJ per tonne of steam')
    fuel = data.get('fuel')
    if not isinstance(fuel, dict) or not _number(fuel.get('lhv_mj_per_unit'), 1, 200) or not isinstance(fuel.get('unit'), str):
        errors.append('fuel: needs unit and lhv_mj_per_unit (1-200)')
    elif fuel.get('price_per_unit') is not None and not _number(fuel['price_per_unit'], 0):
        errors.append('fuel.price_per_unit must be a non-negative number or omitted')
    data.setdefault('reserve_fraction', 0.0)
    if not _number(data['reserve_fraction'], 0, 1):
        errors.append('reserve_fraction: 0-1')
    boilers = data.get('boilers')
    if not isinstance(boilers, list) or not 1 <= len(boilers) <= MAX_BOILERS:
        errors.append('boilers: 1-%d entries' % MAX_BOILERS)
        boilers = []
    seen = set()
    for index, boiler in enumerate(boilers):
        where = 'boilers[%d]' % index
        if not isinstance(boiler, dict):
            errors.append(where + ' must be an object')
            continue
        bkey = boiler.get('key')
        if not isinstance(bkey, str) or not 1 <= len(bkey) <= 40 or not set(bkey) <= KEY_CHARS or bkey in seen:
            errors.append(where + '.key: unique, lowercase letters, digits, - or _')
        seen.add(bkey)
        boiler.setdefault('name', bkey)
        if not _number(boiler.get('capacity_tph'), 0.1, 1000):
            errors.append(where + '.capacity_tph: 0.1-1000 t/h')
        if not _number(boiler.get('min_load'), 0.0, 0.95):
            errors.append(where + '.min_load: fraction of capacity, 0-0.95')
        for field, low, high, default in (('ramp_tph_per_min', 0.001, 1000, None), ('startup_fuel', 0, 1e7, 0.0),
                                          ('min_up_h', 0, 168, 0), ('min_down_h', 0, 168, 0), ('initial_hours', 0, 1e5, 1e5)):
            if default is not None:
                boiler.setdefault(field, default)
            if not _number(boiler.get(field), low, high):
                errors.append('%s.%s: %s-%s' % (where, field, low, high))
        for field, default in (('available', True), ('initial_on', True)):
            boiler.setdefault(field, default)
            if not isinstance(boiler[field], bool):
                errors.append('%s.%s must be true or false' % (where, field))
        curve = boiler.get('efficiency')
        if not isinstance(curve, dict) or not isinstance(curve.get('coefficients'), list) or len(curve['coefficients']) != 3 \
                or not all(_number(c) for c in curve['coefficients']):
            errors.append(where + '.efficiency.coefficients: three numbers c0, c1, c2 (eta = c0 + c1 u + c2 u^2)')
            continue
        if curve.get('source') not in CURVE_SOURCES:
            errors.append(where + '.efficiency.source: one of ' + ', '.join(CURVE_SOURCES))
        curve.setdefault('sigma', None)
        if curve['sigma'] is not None and not _number(curve['sigma'], 0, 0.2):
            errors.append(where + '.efficiency.sigma: absolute efficiency standard deviation 0-0.2, or null if unknown')
        valid = curve.setdefault('valid_load', [boiler.get('min_load', 0), 1.0])
        if not (isinstance(valid, list) and len(valid) == 2 and all(_number(v, 0, 1.2) for v in valid) and valid[0] < valid[1]):
            errors.append(where + '.efficiency.valid_load: [low, high] fractions')
            continue
        if _number(boiler.get('min_load'), 0, 1):
            grid = [boiler['min_load'] + (1 - boiler['min_load']) * k / 20 for k in range(21)]
            values = [efficiency(curve, u) for u in grid]
            if min(values) <= 0.3 or max(values) >= 1.0:
                errors.append(where + '.efficiency: curve must stay within 0.3-1.0 between minimum load and full load')
    if errors:
        raise ConfigError(errors)
    return data


def fingerprint(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def preset(key):
    if key not in PRESETS:
        raise ConfigError(['unknown preset'])
    return validate(PRESETS[key])
