"""Read-only endpoints: the learned knowledge graph and one simulated sensor fault diagnosed with it.

Both are calculations on public data and synthetic faults; nothing is saved and no equipment is addressed.
"""
import numpy as np
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from replay.faults import TYPES as FAULT_TYPES
from . import learn

NOTE = {'data_note': 'Learned from the public Zhejiang boiler record (real measurements, one boiler, about five days); '
                     'simulated faults are synthetic. Not evidence from the target plant.'}


def _error(code, status=400):
    return JsonResponse({'error': code}, status=status)


def _graph():
    try:
        return learn.load_graph(), None
    except learn.GraphError as exc:
        return None, _error(str(exc), 503)


@require_http_methods(['GET'])
def graph_view(request):
    graph, error = _graph()
    if error:
        return error
    models = {k: {'parents': m['parents'], 'res_sd': m['res_sd'], 'change_sd': m['change_sd']} for k, m in graph['models'].items()}
    body = {k: v for k, v in graph.items() if k != 'models'}
    return JsonResponse({**body, 'models': models, **NOTE})


def _round(values, digits=4):
    return [None if not np.isfinite(v) else round(float(v), digits) for v in values]


@require_http_methods(['GET'])
def simulate_view(request):
    graph, error = _graph()
    if error:
        return error
    q = request.GET
    point, kind = q.get('point', 'oxygen_left'), q.get('type', 'drift')
    if point not in learn.POINTS:
        return _error('unknown_point')
    if kind not in FAULT_TYPES:
        return _error('unknown_fault_type')
    try:
        magnitude = float(q.get('magnitude', learn.DEFAULT_MAGNITUDE[kind]))
        start = int(q.get('start', 600))
    except ValueError:
        return _error('invalid_request')
    if not 0 <= magnitude <= 20:
        return _error('invalid_magnitude')
    series = learn.cached_series()
    block_len = len(learn.test_block(graph, series))
    max_start = block_len - learn.REF - learn.WINDOW
    if not 0 <= start <= max_start:
        return _error('window_out_of_range')
    case = learn.run_case(graph, series, point, kind, magnitude, start, seed=1)
    keys = series['keys']
    j = keys.index(point)
    d = case['diagnosis']
    expected = learn.expected_level(graph, case['x'], keys, point)
    rows = len(case['x'])
    minutes = [(t - case['alarm_at']) * learn.DT_S / 60 for t in range(rows)]
    graph_rank = [r['point'] for r in d['ranking']]
    base_rank = [r['point'] for r in case['baseline']]
    det = case['detected_at']
    return JsonResponse({
        'point': point, 'type': kind, 'magnitude_sigma': magnitude, 'start': start, 'max_start': max_start,
        'step_s': learn.DT_S, 'minutes': [round(m, 2) for m in minutes],
        'clean': _round(case['clean'][:, j]), 'faulted': _round(case['x'][:, j]),
        'expected': [None] * learn.H + _round(expected),
        'residual_point': [None] * learn.H + _round(np.abs(d['residuals'][point]), 3),
        'residual_others': [None] * learn.H + _round(np.max(np.abs(np.vstack([d['residuals'][k] for k in keys if k != point])), axis=0), 3),
        'residual_all': {k: [None] * learn.H + _round(np.abs(d['residuals'][k]), 2) for k in keys},
        'fault_index': case['alarm_at'], 'diagnosis_index': min(rows - 1, case['alarm_at'] + learn.ALARM),
        'detected_index': det,
        'fault_at_min': 0.0, 'detected_at_min': None if det is None else round((det - case['alarm_at']) * learn.DT_S / 60, 2),
        'threshold': graph['detection']['threshold'],
        'graph': {'ranking': d['ranking'], 'root': d['root'], 'path': d['path'], 'top1': graph_rank[0] == point, 'top3': point in graph_rank[:3],
                  'rank': graph_rank.index(point) + 1},
        'baseline': {'ranking': case['baseline'], 'top1': base_rank[0] == point, 'top3': point in base_rank[:3], 'rank': base_rank.index(point) + 1},
        'missing': case['missing'], **NOTE,
    })
