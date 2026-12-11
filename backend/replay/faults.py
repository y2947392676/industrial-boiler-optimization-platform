"""Reproducible synthetic faults; never imported by the anomaly detectors."""
import math
import numpy as np

TYPES = ('noise', 'oscillation', 'spike_train', 'step', 'drift', 'freeze', 'dropout')
DEFAULTS = {'noise': (36, 4), 'oscillation': (36, 5), 'spike_train': (24, 8),
            'step': (120, 8), 'drift': (240, 10), 'freeze': (60, 0), 'dropout': (12, 0)}


def validate_fault(fault):
    if fault.get('type') not in TYPES or type(fault.get('length')) is not int or not 1 <= fault['length'] <= 12000:
        raise ValueError('invalid_fault_type_or_length')
    magnitude = fault.get('magnitude_sigma', 0)
    if type(magnitude) not in (int, float) or not math.isfinite(magnitude) or not 0 <= magnitude <= 100:
        raise ValueError('invalid_fault_magnitude')
    if fault['type'] == 'oscillation' and (type(fault.get('period', 6)) not in (int, float)
                                           or not math.isfinite(fault.get('period', 6)) or fault.get('period', 6) <= 0):
        raise ValueError('invalid_fault_period')


def apply_fault(record, fault, sigma):
    """One coordinate produces the same bits after a retry or restart."""
    result = dict(record)
    k = record['sample_index'] - fault['start_index']
    if not 0 <= k < fault['length'] or record['point_key'] != fault['point_key']:
        return result
    if record['quality'] != 'good' or record['value'] is None:
        return result
    kind, magnitude = fault['type'], fault.get('magnitude_sigma', 0) * sigma
    if kind == 'dropout':
        result.update(value=None, quality='missing')
        return result
    value = record['value']
    if kind == 'noise':
        value += float(np.random.default_rng(fault['rng_seed']).normal(0, magnitude, fault['length'])[k])
    elif kind == 'oscillation':
        value += magnitude * math.sin(2 * math.pi * k / fault.get('period', 6))
    elif kind == 'spike_train':
        value += magnitude if k % 3 == 0 else 0
    elif kind == 'step':
        value += magnitude
    elif kind == 'drift':
        value += magnitude * (k + 1) / fault['length']
    elif kind == 'freeze':
        value = fault['freeze_value']
    result['value'] = float(value)
    return result
