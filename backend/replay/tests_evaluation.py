from django.test import SimpleTestCase
from .evaluation import detection_summary, false_alarm_summary, forecast_metrics, offline_episodes


class EvaluationDefinitionTests(SimpleTestCase):
    def test_detection_is_same_point_inclusive_end_plus_twelve_and_delay_is_source_time(self):
        fault = {'id': 'f', 'type': 'step', 'point_key': 'a', 'start_index': 10, 'end_index': 11}
        events = [{'point_key': point, 'sample_index': index, 'detector': 'forecast_residual'}
                  for point, index in [('a', 9), ('b', 10), ('a', 23), ('a', 24)]]
        row = detection_summary([fault], events)['faults'][0]
        self.assertTrue(row['detected'])
        self.assertEqual(row['delay_samples'], 13)
        self.assertEqual(row['delay_data_seconds'], 65)
        self.assertEqual(len(row['events']), 1)

    def test_false_alarm_excludes_only_same_point_ground_truth_and_uses_point_hours(self):
        real = {'point_key': 'c', 'start_index': 20, 'end_index': 21}
        events = [{'point_key': point, 'sample_index': index, 'detector': 'missing_rule'}
                  for point, index in [('c', 20), ('a', 20), ('c', 34), ('a', 400)]]
        row = false_alarm_summary(events, [real], 0, 360, 2)
        self.assertEqual(row['event_count'], 3)
        self.assertEqual(row['false_count'], 2)
        self.assertEqual(row['data_hours'], .5)
        self.assertEqual(row['point_hours'], 1)
        self.assertEqual(row['false_per_point_hour'], 2)

    def test_hand_computed_paired_mae_multistep_and_interval_coverage(self):
        observations = [{'sample_index': i, 'value': value, 'quality': 'good'} for i, value in enumerate([10, 12, 13, 12])]
        future = lambda step, target, prediction, lower, upper: {'step': step, 'sample_index': target, 'predicted': prediction, 'lower': lower, 'upper': upper}
        rows = [
            {'sample_index': 1, 'status': 'normal', 'predicted': 11, 'forecast': [future(1, 2, 12, 11, 13), future(2, 3, 14, 13, 15)]},
            {'sample_index': 2, 'status': 'normal', 'predicted': 13, 'forecast': [future(1, 3, 12, 11, 13)]},
            {'sample_index': 3, 'status': 'anomaly', 'predicted': 13, 'forecast': []}]
        result = forecast_metrics(rows, observations, 1, 4, horizon=2)
        self.assertAlmostEqual(result['one_step']['mae'], 2 / 3)
        self.assertAlmostEqual(result['one_step']['persistence_mae'], 4 / 3)
        self.assertAlmostEqual(result['multistep']['mae'], 1)
        self.assertAlmostEqual(result['multistep']['persistence_mae'], 2 / 3)
        self.assertAlmostEqual(result['interval_coverage']['empirical'], 2 / 3)
        self.assertEqual(result['interval_coverage']['per_horizon'], [1, 0])

    def test_offline_sensitivity_reconstructs_episodes_without_repeated_active_triggers(self):
        flags = [True, True, False, True, True, True, False]
        runs = [{'sample_index': i + 10, 'status': 'anomaly' if flag else 'normal', 'anomalous': flag} for i, flag in enumerate(flags)]
        self.assertEqual([row['sample_index'] for row in offline_episodes(runs, 'a', 1)], [10, 13])
        self.assertEqual([row['sample_index'] for row in offline_episodes(runs, 'a', 2)], [11, 14])
        self.assertEqual([row['sample_index'] for row in offline_episodes(runs, 'a', 3)], [15])
