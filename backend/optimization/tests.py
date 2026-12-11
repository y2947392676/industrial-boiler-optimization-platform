"""Phase 4 checks: configuration, curves, unit commitment against brute force, identification, MPC and the advice log."""
import copy
import itertools
import json
from datetime import timedelta
from unittest.mock import patch

import numpy as np
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from api import engine
from operations.models import AuditEvent
from . import commitment, curves, mpc, plantconfig, sysid, views
from .models import PlantConfiguration, Recommendation


def single(config_key='teaching-3', **changes):
    config = plantconfig.preset(config_key)
    config['reserve_fraction'] = 0.0
    for boiler in config['boilers']:
        boiler.update(changes)
    return config


class PlantConfigTests(SimpleTestCase):
    def test_teaching_preset_reproduces_the_original_engine_curves(self):
        config = plantconfig.preset('teaching-3')
        loads = np.linspace(0.12, 1.0, 9)
        for i, boiler in enumerate(config['boilers']):
            self.assertEqual(boiler['capacity_tph'], float(engine.CAPACITY[i]))
            ours = plantconfig.efficiency(boiler['efficiency'], loads)
            theirs = [engine.efficiency(np.full(3, u))[i] for u in loads]
            np.testing.assert_allclose(ours, theirs, atol=1e-12)
            np.testing.assert_allclose(commitment.fuel_rate(config, boiler, loads * boiler['capacity_tph']),
                                       [engine._unit_fuel(i, u) for u in loads], rtol=1e-12)

    def test_validation_lists_every_problem(self):
        config = plantconfig.preset('teaching-3')
        config['key'] = 'Bad Key'
        config['boilers'][0]['capacity_tph'] = -1
        config['boilers'][1]['efficiency']['coefficients'] = [1.5, 0, 0]
        config['boilers'][2]['key'] = config['boilers'][0]['key']
        with self.assertRaises(plantconfig.ConfigError) as caught:
            plantconfig.validate(config)
        text = ' '.join(caught.exception.errors)
        for part in ('key:', 'boilers[0].capacity_tph', 'boilers[1].efficiency', 'boilers[2].key'):
            self.assertIn(part, text)

    def test_fingerprint_changes_with_any_number(self):
        a = plantconfig.preset('teaching-3')
        b = copy.deepcopy(a)
        b['boilers'][0]['startup_fuel'] += 1
        self.assertNotEqual(plantconfig.fingerprint(a), plantconfig.fingerprint(b))


class CurveTests(SimpleTestCase):
    true = (0.62, 0.68, -0.43)

    def eta(self, u):
        return self.true[0] + self.true[1] * u + self.true[2] * u * u

    def test_report_points_recover_curve_and_band_covers_it(self):
        loads = [0.3, 0.45, 0.6, 0.75, 0.9, 1.0]
        rng = np.random.default_rng(1)
        points = [{'load': u, 'efficiency': self.eta(u) + rng.normal(0, 0.002)} for u in loads]
        fit = curves.fit_from_points(points, stated_sigma=0.005, reference='test report 2026')
        self.assertEqual(fit['source'], 'test_report')
        self.assertEqual(fit['sigma'], 0.005)  # stated uncertainty is larger than the scatter
        mean, low, high = curves.band(fit, np.array(loads))
        self.assertTrue(np.all((low <= [self.eta(u) for u in loads]) & ([self.eta(u) for u in loads] <= high)))
        self.assertAlmostEqual(fit['peak_load'], -self.true[1] / (2 * self.true[2]), delta=0.05)

    def test_three_points_have_no_uncertainty_and_say_so(self):
        fit = curves.fit_from_points([{'load': u, 'efficiency': self.eta(u)} for u in (0.4, 0.7, 1.0)])
        self.assertIsNone(fit['sigma'])
        self.assertTrue(any('no uncertainty' in w for w in fit['warnings']))

    def test_narrow_range_and_bad_points_are_reported(self):
        fit = curves.fit_from_points([{'load': u, 'efficiency': self.eta(u)} for u in (0.6, 0.65, 0.7, 0.75)])
        self.assertTrue(any('narrow' in w for w in fit['warnings']))
        with self.assertRaises(ValueError):
            curves.fit_from_points([{'load': 0.5, 'efficiency': 85}] * 3)

    def test_measurements_are_binned_and_recover_the_curve(self):
        rng = np.random.default_rng(3)
        load = rng.uniform(0.25, 1.0, 4000)
        eta = self.eta(load) + rng.normal(0, 0.01, load.size)
        eta[:50] = np.nan
        fit = curves.fit_from_measurements(load, eta)
        self.assertEqual(fit['source'], 'fitted_from_data')
        self.assertEqual(fit['samples_dropped'], 50)
        grid = np.linspace(0.3, 1.0, 8)
        np.testing.assert_allclose(curves.band(fit, grid)[0], self.eta(grid), atol=0.004)
        with self.assertRaises(ValueError):
            curves.fit_from_measurements(load[:30], eta[:30])


def exact_fuel(config, members, target, grid=0.02):
    """Brute force: best split of target over the members on a fine steam grid (last member takes the rest)."""
    boilers = config['boilers']
    axes = [np.arange(boilers[i]['min_load'] * boilers[i]['capacity_tph'], boilers[i]['capacity_tph'] + 1e-9, grid) for i in members[:-1]]
    flat = [m.ravel() for m in np.meshgrid(*axes, indexing='ij')] if axes else []
    rest = target - sum(flat) if flat else np.array([float(target)])
    last = boilers[members[-1]]
    ok = (rest >= last['min_load'] * last['capacity_tph'] - 1e-9) & (rest <= last['capacity_tph'] + 1e-9)
    if not ok.any():
        return np.inf
    fuel = commitment.fuel_rate(config, last, rest[ok])
    for i, values in zip(members[:-1], flat):
        fuel = fuel + commitment.fuel_rate(config, boilers[i], values[ok])
    return float(fuel.min())


class CommitmentTests(SimpleTestCase):
    def test_all_on_single_period_matches_the_original_engine_optimum(self):
        config = single(min_up_h=10, initial_hours=0)
        result = commitment.solve(config, [46.0])
        self.assertEqual(result['schedule']['on'], [[1], [1], [1]])
        reference = engine.compare_dispatch(46.0)['best_fuel']
        self.assertLess(abs(result['fuel_running'] - reference) / reference, 5e-4)

    def test_commitment_matches_brute_force_over_all_subsets(self):
        config = single(min_up_h=0, min_down_h=0, startup_fuel=0.0)
        for target in (9.0, 20.0, 33.0, 47.5, 58.0):
            result = commitment.solve(config, [target])
            subsets = [list(s) for k in (1, 2, 3) for s in itertools.combinations(range(3), k)]
            best = min(exact_fuel(config, s, target) for s in subsets)
            self.assertLessEqual(result['fuel_running'], best * 1.001, target)
            self.assertEqual(result['shortfall_t'], 0.0)

    def test_minimum_down_time_is_respected_where_a_heuristic_breaks_it(self):
        config = plantconfig.preset('teaching-3')
        for boiler in config['boilers']:
            boiler.update(min_down_h=3, min_up_h=3, startup_fuel=0.0)
        demand = [50, 50, 20, 50, 50, 50]
        result = commitment.solve(config, demand)
        self.assertEqual(result['violations'], [])
        heuristic = commitment.baseline(config, demand, 1.0, 'priority')
        self.assertIn('min_down', {v['rule'] for v in heuristic['violations']})

    def test_unavailable_boiler_and_shortfall(self):
        config = plantconfig.preset('teaching-3')
        config['boilers'][0]['available'] = False
        result = commitment.solve(config, [30.0, 45.0])
        self.assertEqual(result['schedule']['on'][0], [0, 0])
        self.assertAlmostEqual(result['shortfall_t'], 45.0 - 39.0, places=3)
        self.assertEqual(result['status'], 'optimal')

    def test_ramp_limit_holds_for_short_periods(self):
        config = plantconfig.preset('teaching-3')
        for boiler in config['boilers']:
            boiler['ramp_tph_per_min'] = 0.05  # 0.75 t/h per 15 minutes
        result = commitment.solve(config, [30, 30, 50, 50, 30], period_h=0.25)
        steam = np.array(result['schedule']['steam'])
        on = np.array(result['schedule']['on'])
        both = on[:, 1:] * on[:, :-1]
        self.assertTrue(np.all(np.abs(np.diff(steam, axis=1)) * both <= 0.75 + 1e-6))
        self.assertEqual([v for v in result['violations'] if v['rule'] == 'ramp'], [])

    def test_five_boilers_and_advice_with_uncertainty(self):
        config = plantconfig.preset('teaching-5')
        demand = [round(f * 81, 2) for f in commitment.EXAMPLE_DAY[:8]]
        advice = commitment.recommend(config, demand)
        self.assertEqual(len(advice['optimized']['schedule']['on']), 5)
        self.assertTrue(advice['advisory_only'])
        for kind in ('all_on', 'priority'):
            self.assertLessEqual(advice['optimized']['fuel_total'], advice['baselines'][kind]['fuel_total'] + 1e-6)
            spread = advice['uncertainty'][kind]['against']['optimized']
            self.assertLessEqual(spread['saving_p05'], spread['saving_mean'])
            self.assertLessEqual(spread['saving_mean'], spread['saving_p95'])

    def test_curve_without_uncertainty_gives_a_point_estimate(self):
        config = plantconfig.preset('teaching-3')
        for boiler in config['boilers']:
            boiler['efficiency']['sigma'] = None
        advice = commitment.recommend(config, [40.0, 30.0])
        spread = advice['uncertainty']['all_on']
        self.assertEqual(spread['curves_with_uncertainty'], [False, False, False])
        self.assertEqual(spread['against']['optimized']['saving_p05'], spread['against']['optimized']['saving_p95'])


class IdentificationTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.d = sysid.load_steamgen()
        cls.tr, cls.va = cls.d['split']['train_end'], cls.d['split']['validation_end']
        cls.arx = sysid.ARX(4, 6).fit(cls.d['y'], cls.d['u'], 0, cls.tr)

    def test_split_and_variable_roles_are_explicit(self):
        self.assertEqual(self.d['inputs'], ['fuel', 'air', 'level_ref', 'load'])
        self.assertEqual(self.d['roles']['manipulated'], ['fuel', 'air'])
        self.assertEqual(self.d['roles']['disturbance'], ['load'])
        self.assertEqual((self.tr, self.va), (6720, 8160))

    def test_arx_beats_persistence_over_sixty_seconds(self):
        y, u = self.d['y'], self.d['u']
        arx, _ = sysid.multistep_rmse(self.arx, y, u, self.tr, self.va, 20, stride=20)
        flat, _ = sysid.multistep_rmse(sysid.Persistence(), y, u, self.tr, self.va, 20, stride=20)
        self.assertLess(arx[-1, 0], 0.25 * flat[-1, 0])  # pressure
        self.assertLess(arx[-1, 3], 0.5 * flat[-1, 3])   # steam flow

    def test_json_round_trip_and_batch_simulation_agree(self):
        y, u = self.d['y'], self.d['u']
        grey = sysid.GreyBox().fit(y, u, 0, self.tr)
        model = sysid.Composite([self.arx, grey], [0, 1, 0, 0])
        again = sysid.from_json(json.loads(json.dumps(model.to_json())))
        start = self.tr + 50
        past, seq = y[start - model.order:start], u[start - model.order + 1:start + 20]
        one = sysid.simulate(model, past, seq)
        np.testing.assert_allclose(sysid.simulate(again, past, seq), one, rtol=1e-12)
        np.testing.assert_allclose(sysid.simulate_batch(model, past, np.stack([seq, seq]))[1], one, rtol=1e-12)

    def test_grey_box_parameters_have_physical_signs(self):
        grey = sysid.GreyBox().fit(self.d['y'], self.d['u'], 0, self.tr)
        k_fuel, k_steam, _ = grey.params['pressure']
        self.assertGreater(k_fuel, 0)
        self.assertGreater(k_steam, 0)
        self.assertTrue(0 <= grey.params['o2']['lag'] < 1)


class ControlTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        d = sysid.load_steamgen()
        cls.model = sysid.ARX(4, 6).fit(d['y'], d['u'], 0, d['split']['train_end'])

    def short(self):
        sc = mpc.scenario('test', steps=120)
        return sc

    def test_perturbation_with_unit_gain_and_no_delay_is_the_base_model(self):
        u0, history = mpc.operating_point(self.model)
        same = mpc.Perturbed(self.model, u0, 1.0, 1.0, 0)
        seq = np.tile(u0, (self.model.order + 9, 1))
        seq[5:, 0] += 0.05
        np.testing.assert_allclose(sysid.simulate(same, history, seq), sysid.simulate(self.model, history, seq))

    def test_mpc_respects_input_limits_and_tracks(self):
        sc = self.short()
        plant = mpc.Perturbed(self.model, mpc.operating_point(self.model)[0], 1.2, 1.0, 1)
        run = mpc.closed_loop(plant, mpc.MPC(self.model), sc)
        u = run['u'][:, :2]
        self.assertTrue(np.all((u >= 0) & (u <= 1)))
        self.assertTrue(np.all(np.abs(np.diff(u, axis=0)) <= mpc.RATE + 1e-9))
        self.assertEqual(run['kpis']['limited_steps'], 0)  # the MPC's own plan already respects the limits
        self.assertLess(abs(run['y'][-20:, 0].mean() - sc['pressure_sp'][-1]), 2.0)

    def test_pi_baseline_runs_under_the_same_limits(self):
        sc = self.short()
        u0, _ = mpc.operating_point(self.model)
        run = mpc.closed_loop(self.model, mpc.PI(0.01, 15.0, float(u0[1] / u0[0]), 0.01, 10.0), sc)
        self.assertTrue(np.all(np.abs(np.diff(run['u'][:, :2], axis=0)) <= mpc.RATE + 1e-9))
        self.assertIn('pressure_rmse_psi', run['kpis'])


class AdviceApiTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        users = get_user_model().objects
        self.admin = users.create_user('optim-admin', is_superuser=True, is_staff=True)
        self.operator = users.create_user('optim-operator', is_staff=True)
        self.viewer = users.create_user('optim-viewer')

    def post(self, path, data):
        token = self.client.get('/api/ops/session/').json()['csrf_token']
        return self.client.post(path, json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def custom(self, key='plant-a'):
        config = plantconfig.preset('teaching-3')
        config.update(key=key, name='Plant A boiler house', basis='test_report')
        return config

    def test_guest_sees_presets_and_the_example_only(self):
        listing = self.client.get('/api/optimization/configs/').json()
        self.assertEqual({row['key'] for row in listing['configs']}, set(plantconfig.PRESETS))
        example = self.client.get('/api/optimization/commitment/example/').json()
        self.assertTrue(example['advisory_only'])
        self.assertFalse(example['writes_to_control_system'])
        self.assertEqual(len(example['request']['demand']), 24)
        self.assertEqual(self.client.get('/api/optimization/recommendations/').status_code, 401)
        self.assertEqual(self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': [30]}).status_code, 401)

    def test_only_admin_saves_versions_and_errors_are_listed(self):
        self.client.force_login(self.operator)
        self.assertEqual(self.post('/api/optimization/configs/', {'config': self.custom()}).status_code, 403)
        self.client.force_login(self.admin)
        first = self.post('/api/optimization/configs/', {'config': self.custom(), 'note': 'from 2026 test report'})
        self.assertEqual(first.status_code, 201)
        changed = self.custom()
        changed['boilers'][0]['startup_fuel'] = 300.0
        second = self.post('/api/optimization/configs/', {'config': changed}).json()
        self.assertEqual(second['version'], 2)
        self.assertEqual(PlantConfiguration.objects.filter(key='plant-a').count(), 2)
        self.assertEqual(self.client.get('/api/optimization/configs/plant-a/?version=1').json()['config']['boilers'][0]['startup_fuel'], 192.0)
        bad = self.custom('plant-b')
        bad['boilers'][0]['min_load'] = 2
        response = self.post('/api/optimization/configs/', {'config': bad})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any('min_load' in e for e in response.json()['detail']))
        self.assertEqual(self.post('/api/optimization/configs/', {'config': plantconfig.preset('teaching-3')}).json()['error'], 'preset_key_reserved')
        self.client.logout()
        self.assertEqual(self.client.get('/api/optimization/configs/plant-a/').status_code, 401)
        self.assertTrue(AuditEvent.objects.filter(action='optimization.config_saved').exists())

    def test_saved_advice_and_operator_decisions(self):
        self.client.force_login(self.operator)
        response = self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': [30, 45, 50, 35], 'save': True})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        rec = body['recommendation']
        self.assertEqual(rec['status'], 'pending')
        self.assertFalse(rec['writes_to_control_system'])
        self.assertGreaterEqual(rec['saving_vs_reference'], 0)
        path = '/api/optimization/recommendations/%d/decide/' % rec['id']
        self.assertEqual(self.post(path, {'decision': 'reject'}).json()['error'], 'reason_required')
        self.assertEqual(self.post(path, {'decision': 'reject', 'reason': 'other'}).json()['error'], 'note_required')
        decided = self.post(path, {'decision': 'reject', 'reason': 'equipment_not_ready', 'note': 'B2 burner inspection'})
        self.assertEqual(decided.json()['status'], 'rejected')
        self.assertEqual(self.post(path, {'decision': 'accept'}).status_code, 409)
        self.assertTrue(AuditEvent.objects.filter(action='optimization.recommendation_rejected', target=str(rec['id'])).exists())
        self.client.force_login(self.viewer)
        listing = self.client.get('/api/optimization/recommendations/').json()
        self.assertEqual(listing['counts']['rejected'], 1)
        self.assertEqual(self.post(path, {'decision': 'accept'}).status_code, 403)
        detail = self.client.get('/api/optimization/recommendations/%d/' % rec['id']).json()
        self.assertEqual(len(detail['result']['optimized']['schedule']['on']), 3)

    def test_expired_advice_cannot_be_accepted(self):
        self.client.force_login(self.operator)
        rec = self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': [30], 'save': True}).json()['recommendation']
        Recommendation.objects.filter(pk=rec['id']).update(valid_until=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.get('/api/optimization/recommendations/').json()['recommendations'][0]['status'], 'expired')
        self.assertEqual(self.post('/api/optimization/recommendations/%d/decide/' % rec['id'], {'decision': 'accept'}).json()['error'], 'expired')

    def test_invalid_requests_and_busy_optimizer(self):
        self.client.force_login(self.operator)
        self.assertEqual(self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': []}).json()['error'], 'invalid_demand')
        self.assertEqual(self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': [30], 'period_h': 9}).json()['error'], 'invalid_period')
        self.assertEqual(self.post('/api/optimization/commitment/', {'config_key': 'nope', 'demand': [30]}).status_code, 404)
        with patch.object(views, 'BUSY') as busy:
            busy.acquire.return_value = False
            self.assertEqual(self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': [30]}).status_code, 429)
        fit = self.post('/api/optimization/curves/fit/', {'points': [{'load': u, 'efficiency': 0.8 + 0.1 * u - 0.08 * u * u} for u in (0.3, 0.5, 0.7, 0.9)]})
        self.assertEqual(fit.json()['config_curve']['source'], 'test_report')

    def test_steamgen_report_omits_model_weights(self):
        response = self.client.get('/api/optimization/steamgen/')
        if views.REPORT.exists():
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('controller_model', response.json())
            self.assertIn('closed_loop', response.json())
        else:
            self.assertEqual(response.status_code, 404)


class FitFromPlantDataTests(TestCase):
    """fit_efficiency_curve reads one boiler's own points and recovers a known curve (synthetic fixture)."""

    def setUp(self):
        from industrial.models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation
        from industrial.indicators import thermal_output_mw
        roles = {'steam': 'steam_flow', 'p': 'steam_pressure', 'ts': 'steam_temperature', 'tf': 'feedwater_temperature', 'fuel': 'fuel_flow'}
        source = DataSource.objects.create(key='fit-fixture', name='Synthetic fit fixture', nature='simulated',
                                           metadata={'point_roles': roles, 'pressure_basis': 'absolute'})
        asset = Asset.objects.create(source=source, key='b1', name='B1')
        batch = ImportBatch.objects.create(source=source, idempotency_key='fit', payload_sha256='2' * 64, method='test')
        rng = np.random.default_rng(5)
        n = 600
        load = rng.uniform(0.3, 1.0, n)
        self.eta = lambda u: 0.70 + 0.45 * u - 0.30 * u * u
        steam = 20.0 * load
        heat = np.array([thermal_output_mw(s, 1.3, 250.0, 105.0, None, unit='MPa', gauge=False) for s in steam])
        fuel = heat * 3600 / (self.eta(load) * 35.8) * (1 + rng.normal(0, 0.004, n))
        series = {'steam': (steam, 't/h'), 'p': (np.full(n, 1.3), 'MPa'), 'ts': (np.full(n, 250.0), 'degC'),
                  'tf': (np.full(n, 105.0), 'degC'), 'fuel': (fuel, 'Nm3/h')}
        for key, (values, unit) in series.items():
            point = MeasurementPoint.objects.create(source=source, asset=asset, key=key, name=key, unit=unit)
            Observation.objects.bulk_create([Observation(point=point, batch=batch, identity='s%d' % i, sample_index=i, value=float(v), quality='good')
                                             for i, v in enumerate(values)])

    def test_curve_is_recovered_and_nothing_is_saved(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command('fit_efficiency_curve', '--source', 'fit-fixture', '--asset', 'b1', '--capacity-tph', '20', '--lhv-mj', '35.8', stdout=out)
        result = json.loads(out.getvalue())
        self.assertEqual(result['mode'], 'read_only')
        grid = np.linspace(0.35, 0.95, 7)
        np.testing.assert_allclose(curves.band(result['fit'], grid)[0], self.eta(grid), atol=0.004)
        self.assertEqual(result['config_curve']['source'], 'fitted_from_data')
        self.assertEqual(PlantConfiguration.objects.count(), 0)

    def test_missing_role_is_named(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from industrial.models import DataSource
        source = DataSource.objects.get(key='fit-fixture')
        source.metadata = {'point_roles': {'steam': 'steam_flow'}}
        source.save()
        with self.assertRaisesMessage(CommandError, 'fuel_flow'):
            call_command('fit_efficiency_curve', '--source', 'fit-fixture', '--asset', 'b1', '--capacity-tph', '20', '--lhv-mj', '35.8')
