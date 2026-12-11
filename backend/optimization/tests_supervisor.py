import json
from pathlib import Path

import numpy as np
from django.test import SimpleTestCase, TestCase

from . import mpc, supervisor, sysid

MODEL = Path(__file__).resolve().parents[2] / 'data' / 'models' / 'steamgen_mpc_v3.json'


class SupervisorTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        report = json.loads(MODEL.read_text(encoding='utf-8'))
        cls.model = sysid.from_json(report['controller_model'])
        tuning = report['closed_loop']['tuning']
        cls.pi_gains, cls.weights = tuning['pi']['gains'], tuning['mpc_data_driven']['weights']
        cls.sc = mpc.scenario('test', steps=320)

    def run_loop(self, plant, threshold):
        watcher = supervisor.Supervised(mpc.MPC(self.model, self.weights), mpc.PI(**self.pi_gains), threshold)
        start = mpc.operating_point(plant, self.sc['pressure_sp'][0], self.sc['o2_sp'][0], self.sc['load'][0])
        result = mpc.closed_loop(plant, watcher, self.sc, seed=7, start=start)
        return watcher, result

    def test_no_fallback_when_the_plant_matches_the_model(self):
        watcher, _ = self.run_loop(self.model, threshold=5.0)
        self.assertIsNone(watcher.fallback_step)
        self.assertLess(watcher.peak, 5.0)

    def test_unmodelled_delay_triggers_a_latched_bumpless_fallback(self):
        nominal, _ = mpc.operating_point(self.model)
        # Inputs act 50 % / 30 % stronger and 9 s later than the controller's model: MPC alone oscillates.
        plant = mpc.Perturbed(self.model, nominal, fuel_gain=1.5, air_gain=1.3, delay=3)
        watcher, result = self.run_loop(plant, threshold=5.0)
        self.assertIsNotNone(watcher.fallback_step)
        k = watcher.fallback_step
        # Bumpless: the first PI command equals the inputs in use, so the applied step change stays within the rate limit.
        self.assertTrue(np.all(np.abs(result['u'][k, :2] - result['u'][k - 1, :2]) <= mpc.RATE + 1e-9))
        # Latched: the statistic is no longer updated after the switch.
        peak = watcher.peak
        watcher.act(k + 1, result['y'][-1], result['u'][-1], {'pressure': 330.0, 'o2': 3.0}, 0.005)
        self.assertEqual(watcher.peak, peak)

    def test_bumpless_transfer_reproduces_the_last_inputs(self):
        pi = mpc.PI(**self.pi_gains)
        y0 = np.array([328.0, 3.4, 0.0, 0.0])
        pi.reset(np.array([0.5, 0.6, 0.0, 0.0]), None)
        watcher = supervisor.Supervised(mpc.MPC(self.model, self.weights), pi, 1.0)
        u_prev = np.array([0.42, 0.57, 0.0, 0.005])
        sp = {'pressure': 330.0, 'o2': 3.0}
        watcher._bumpless(y0, u_prev, sp)
        command, _ = pi.act(0, y0, u_prev, sp, 0.005)
        np.testing.assert_allclose(command, u_prev[:2], atol=1e-12)

    def test_threshold_is_calibrated_from_tuning_plants_only(self):
        sc = mpc.scenario('tuning', steps=120)
        threshold, peak = supervisor.calibrate(self.model, self.weights, self.pi_gains, [self.model], sc, seeds=(7,))
        self.assertAlmostEqual(threshold, supervisor.MARGIN * peak)
        self.assertGreater(peak, 0)


class SteamGenReportApiTests(SimpleTestCase):
    def test_report_adds_watchdog_rows_for_the_frozen_plants_only(self):
        from django.test import Client
        data = Client().get('/api/optimization/steamgen/').json()
        runs = data['closed_loop']['runs']
        plants = {row['plant'] for row in runs if row['controller'] == 'pi'}
        supervised = {row['plant'] for row in runs if row['controller'] == 'mpc_supervised'}
        self.assertEqual(supervised, plants)
        self.assertIn('slower_stronger', data['supervisor']['fallback_s'])
        self.assertNotIn('controller_model', data)


class AdoptionStatsTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.test import Client
        self.client = Client(enforce_csrf_checks=True)
        self.operator = get_user_model().objects.create_user('adopt-operator', is_staff=True)
        self.client.force_login(self.operator)

    def post(self, path, data):
        token = self.client.get('/api/ops/session/').json()['csrf_token']
        return self.client.post(path, json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def save(self, demand):
        return self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': demand, 'save': True}).json()['recommendation']

    def test_adoption_rate_reasons_and_model_estimated_savings(self):
        from datetime import timedelta
        from django.utils import timezone
        from .models import Recommendation
        first, second, third, fourth = (self.save(d) for d in ([30, 45, 50, 35], [40, 40], [35], [20]))
        self.post('/api/optimization/recommendations/%d/decide/' % first['id'], {'decision': 'accept'})
        self.post('/api/optimization/recommendations/%d/decide/' % second['id'], {'decision': 'reject', 'reason': 'curve_doubt'})
        Recommendation.objects.filter(pk=third['id']).update(valid_until=timezone.now() - timedelta(minutes=1))
        stats = self.client.get('/api/optimization/recommendations/').json()['adoption']
        self.assertEqual((stats['accepted'], stats['rejected'], stats['expired_without_decision'], stats['closed']), (1, 1, 1, 3))
        self.assertAlmostEqual(stats['adoption_rate'], 1 / 3, places=4)
        self.assertEqual(stats['rejection_reasons'], {'curve_doubt': 1})
        self.assertAlmostEqual(stats['estimated_saving_vs_all_on'], first['saving_vs_reference'], places=3)
        self.assertEqual(stats['saving_basis'], 'model_estimate_of_accepted_plans_not_metered')
        self.assertEqual(fourth['status'], 'pending')
