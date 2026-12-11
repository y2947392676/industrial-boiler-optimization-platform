import numpy as np
from django.test import SimpleTestCase

from . import learn


def synthetic(n=3000, seed=3):
    """Random walks; air drives O2 three minutes later (on the skeleton), steam temperature drives the right O2
    sensor (off the skeleton), drum and steam pressure move together."""
    rng = np.random.default_rng(seed)
    keys = list(learn.POINTS)
    x = np.cumsum(rng.normal(0, 1, (n, len(keys))), axis=0)
    k = keys.index
    lag = 6
    x[lag:, k('oxygen_left')] = -0.9 * x[:-lag, k('primary_air_flow')] + rng.normal(0, 0.3, n - lag)
    x[lag:, k('oxygen_right')] = 0.9 * x[:-lag, k('steam_temperature_c')] + rng.normal(0, 0.3, n - lag)
    x[:, k('drum_pressure')] = x[:, k('steam_pressure')] + rng.normal(0, 0.2, n)
    return {'x': x, 'keys': keys, 'meta': {'source_id': 'synthetic'}, 'sha256': '0'}


class LearnTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.series = synthetic()
        cls.graph = learn.build(cls.series)

    def edge(self, a, b):
        return next((e for e in self.graph['edges'] if e['source'] == a and e['target'] == b), None)

    def test_learns_driven_edge_with_direction_lag_and_sign(self):
        e = self.edge('primary_air_flow', 'oxygen_left')
        self.assertIsNotNone(e)
        self.assertEqual(e['confidence'], 'high')
        self.assertEqual(e['sign'], -1)
        self.assertEqual(e['lag_s'], 6 * learn.DT_S)
        self.assertGreater(e['gain_test'], 0.3)

    def test_off_skeleton_edge_is_kept_low_and_not_used(self):
        e = self.edge('steam_temperature_c', 'oxygen_right')
        self.assertIsNotNone(e)
        self.assertEqual(e['confidence'], 'low')
        self.assertNotIn('steam_temperature_c', self.graph['models']['oxygen_right']['parents'])

    def test_unrelated_points_get_no_edge(self):
        self.assertIsNone(self.edge('secondary_air_flow', 'desuperheater_valve'))
        self.assertIsNone(self.edge('desuperheater_valve', 'secondary_air_flow'))

    def test_detection_threshold_comes_from_training_block(self):
        self.assertEqual(self.graph['detection']['block'], 'training block')
        self.assertGreater(self.graph['detection']['threshold'], 1)

    def test_simulated_fault_is_found(self):
        case = learn.run_case(self.graph, self.series, 'oxygen_left', 'step', 10, 100, seed=1)
        self.assertEqual(case['diagnosis']['root'], 'oxygen_left')
        self.assertIsNotNone(case['detected_at'])
        self.assertGreaterEqual(case['detected_at'], case['alarm_at'])

    def test_dropout_is_flagged_as_missing(self):
        case = learn.run_case(self.graph, self.series, 'steam_flow', 'dropout', 0, 100, seed=1)
        self.assertEqual(case['diagnosis']['root'], 'steam_flow')
        self.assertIn('steam_flow', case['missing'])

    def test_evaluation_counts_every_case_on_held_out_block(self):
        e = self.graph['evaluation']
        self.assertEqual(e['overall']['cases'], len(learn.FAULT_TYPES) * len(learn.POINTS) * 4)
        self.assertIn('held-out', e['block'])
        self.assertGreater(e['overall']['graph_top3'], e['overall']['baseline_top3'] - 0.2)

    def test_bad_requests_are_rejected(self):
        with self.assertRaises(learn.GraphError):
            learn.run_case(self.graph, self.series, 'nope', 'step', 5, 100)
        with self.assertRaises(learn.GraphError):
            learn.run_case(self.graph, self.series, 'steam_flow', 'nope', 5, 100)
        with self.assertRaises(learn.GraphError):
            learn.run_case(self.graph, self.series, 'steam_flow', 'step', 5, 10**6)


class EndpointTests(SimpleTestCase):
    def test_graph_endpoint_is_public_and_hides_coefficients(self):
        r = self.client.get('/api/kgraph/')
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body['edges'])
        self.assertNotIn('w', next(iter(body['models'].values())))
        self.assertIn('data_note', body)

    def test_simulation_endpoint(self):
        r = self.client.get('/api/kgraph/simulate/?point=oxygen_left&type=step&magnitude=8&start=600')
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(len(body['clean']), learn.REF + learn.WINDOW)
        self.assertEqual(len(body['expected']), len(body['faulted']))
        self.assertIn(body['graph']['root'], learn.POINTS)

    def test_simulation_rejects_bad_input(self):
        for q in ('point=x', 'type=x', 'magnitude=99', 'start=-1', 'start=abc'):
            self.assertEqual(self.client.get('/api/kgraph/simulate/?' + q).status_code, 400, q)


class AgentToolTests(SimpleTestCase):
    def test_tools_are_registered_and_read_only(self):
        from assistant.agent.registry import TOOLS
        for name in ('query_knowledge_graph', 'simulate_sensor_fault'):
            self.assertIn(name, TOOLS)
            self.assertFalse(TOOLS[name].proposal)

    def test_query_and_simulate(self):
        from assistant.agent import kgraph_tool
        r = kgraph_tool.query_knowledge_graph({'point': 'oxygen_left'}, None)
        self.assertTrue(all('oxygen_left' in (e['source'], e['target']) for e in r['edges']))
        r = kgraph_tool.simulate_sensor_fault({'point': 'oxygen_left', 'fault_type': 'step', 'magnitude_sigma': 8}, None)
        self.assertIn(r['graph_method']['root'], learn.POINTS)
        self.assertGreaterEqual(r['graph_method']['true_fault_rank'], 1)
