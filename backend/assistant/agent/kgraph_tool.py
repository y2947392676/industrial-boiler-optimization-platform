"""Read projections of the learned knowledge graph (backend/kgraph) for the operator loop.

Only fixed keys leave this module: point and part keys, learned edge statistics, the stored evaluation and the result
of one simulated sensor fault on held-out public data. Nothing is saved; no equipment is addressed.
"""
from kgraph import learn
from replay.faults import TYPES as FAULT_TYPES
from .policy import AgentError

MEANING = ('Graph learned from the public Zhejiang boiler record (real measurements, one boiler, about five days). '
           'Edges are lagged statistical associations kept on held-out data, not proven causes; high-confidence edges '
           'agree with a hand-written process skeleton. Simulated faults are synthetic. Not target-plant evidence.')


def _graph():
    try:
        return learn.load_graph()
    except learn.GraphError:
        raise AgentError('knowledge_graph_unavailable', 503) from None


def _edge(e):
    return {k: e[k] for k in ('source', 'target', 'gain_test', 'lag_s', 'sign', 'confidence', 'on_skeleton', 'direction_basis')}


def query_knowledge_graph(args, context):
    graph = _graph()
    point = args.get('point')
    if point is not None and point not in learn.POINTS:
        raise AgentError('unknown_point')
    edges = graph['edges'] if point is None else [e for e in graph['edges'] if point in (e['source'], e['target'])]
    e = graph['evaluation']
    summary = None
    if point is not None:
        info = next(p for p in graph['points'] if p['key'] == point)
        best = info.get('best_candidate') or {}
        summary = {'point': point, 'part': info['part'],
                   'learned_edges_in': sum(1 for x in edges if x['target'] == point),
                   'learned_edges_out': sum(1 for x in edges if x['source'] == point),
                   'has_learned_relation': bool(edges),
                   'strongest_candidate_source': best.get('source'), 'strongest_candidate_target': best.get('target'),
                   'strongest_candidate_gain_test': best.get('gain_test'), 'keep_threshold_gain': learn.MIN_GAIN,
                   'rule': 'An edge is kept only if its held-out gain is at least keep_threshold_gain and positive in all three held-out blocks.'}
    return {
        'version': graph['version'], 'meaning': MEANING, 'point_summary': summary,
        'totals': {'learned_edges': len(graph['edges']),
                   'high_confidence_edges': sum(1 for x in graph['edges'] if x['confidence'] == 'high'),
                   'low_confidence_edges': sum(1 for x in graph['edges'] if x['confidence'] == 'low'),
                   'points': len(graph['points']), 'parts': len(graph['parts'])},
        'dataset': {k: graph['dataset'][k] for k in ('source_id', 'kind', 'samples_30s', 'train_samples', 'test_samples')},
        'points': [{'point': p['key'], 'part': p['part']} for p in graph['points'] if point is None or p['key'] == point],
        'skeleton': graph['skeleton'] if point is None else [],
        'edges': [_edge(x) for x in edges],
        'evaluation': {'cases': e['overall']['cases'], 'graph_top1': e['overall']['graph_top1'], 'graph_top3': e['overall']['graph_top3'],
                       'baseline_top1': e['overall']['baseline_top1'], 'baseline_top3': e['overall']['baseline_top3'],
                       'false_alarm_rate': e['false_alarm_rate'], 'block': e['block']},
        'page': '#/knowledge',
    }


def simulate_sensor_fault(args, context):
    graph = _graph()
    point, kind = args['point'], args['fault_type']
    if point not in learn.POINTS or kind not in FAULT_TYPES:
        raise AgentError('invalid_arguments')
    magnitude = float(args.get('magnitude_sigma', learn.DEFAULT_MAGNITUDE[kind]))
    series = learn.cached_series()
    start = int(args.get('start', 600))
    try:
        case = learn.run_case(graph, series, point, kind, magnitude, start, seed=1)
    except learn.GraphError as exc:
        raise AgentError(str(exc)) from None
    d = case['diagnosis']
    graph_rank = [r['point'] for r in d['ranking']]
    base_rank = [r['point'] for r in case['baseline']]
    det = case['detected_at']
    return {
        'meaning': MEANING, 'injected': {'point': point, 'fault_type': kind, 'magnitude_sigma': magnitude, 'window_start': start},
        'graph_method': {'root': d['root'], 'true_fault_rank': graph_rank.index(point) + 1, 'top5': d['ranking'][:5], 'propagation_edges': d['path']},
        'baseline_mean_shift': {'root': base_rank[0], 'true_fault_rank': base_rank.index(point) + 1, 'top5': case['baseline'][:5]},
        'alarm_minutes_after_fault': None if det is None else (det - case['alarm_at']) * learn.DT_S / 60,
        'page': '#/knowledge?view=sim',
    }
