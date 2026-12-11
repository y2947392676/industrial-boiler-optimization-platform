"""Steam demand forecast (2026-11-11): hourly aggregation, splits without leakage, per-horizon selection,
rolling intervals, the API and the commitment checks."""
import json
from datetime import datetime, timedelta
from unittest.mock import patch

import numpy as np
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase

from industrial.models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation
from . import demand, plantconfig
from .models import Recommendation


def synthetic(days, daily=True, seed=1, level=100.0):
    rng = np.random.default_rng(seed)
    start = datetime(2024, 1, 1)
    hours = days * 24
    times = [start + timedelta(hours=i) for i in range(hours)]
    if daily:
        y = level + 30 * np.sin(2 * np.pi * np.arange(hours) / 24) + rng.normal(0, 2, hours)
    else:
        y = level + np.cumsum(rng.normal(0, 3, hours))
    return times, y


class AggregationTests(SimpleTestCase):
    def test_hour_needs_three_quarters_of_its_samples(self):
        samples = [('2024-01-01T00:%02d:00' % (15 * i), 10.0) for i in range(4)]
        samples += [('2024-01-01T01:%02d:00' % (15 * i), 20.0) for i in range(2)]   # only half of hour 01
        samples += [('2024-01-01T02:00:00', None), ('2024-01-01T02:15:00', float('nan'))]
        self.assertEqual(demand.hourly(samples, 900), [('2024-01-01T00', 10.0)])

    def test_sum_needs_every_point_at_the_timestamp(self):
        rows = [('a', 't1', 1.0), ('b', 't1', 2.0), ('a', 't2', 5.0), ('b', 't3', 7.0)]
        self.assertEqual(demand.summed(rows, ('a', 'b')), [('t1', 3.0)])
        self.assertEqual(demand.summed(rows, ('a',)), [('t1', 1.0), ('t2', 5.0)])

    def test_grid_keeps_gaps_as_nan(self):
        times, y = demand.grid([('2024-01-01T00', 1.0), ('2024-01-01T03', 4.0)])
        self.assertEqual(len(times), 4)
        self.assertTrue(np.isnan(y[1]) and np.isnan(y[2]))
        self.assertEqual(times[3], datetime(2024, 1, 1, 3))


class SplitTests(SimpleTestCase):
    def test_origins_never_span_a_gap(self):
        y = np.arange(100, dtype=float)
        y[60] = np.nan
        for o in demand.origins(y):
            self.assertTrue(np.isfinite(y[o - 23:o + 25]).all())
        self.assertNotIn(36, demand.origins(y))   # its target hours reach the gap
        self.assertIn(35, demand.origins(y))

    def test_blocks_are_chronological_with_an_embargo(self):
        points = list(range(23, 1000))
        blocks = demand.split(points)
        order = [blocks[name] for name in ('train', 'validation', 'calibration', 'test')]
        for earlier, later in zip(order, order[1:]):
            self.assertGreater(later[0] - earlier[-1], demand.EMBARGO_H)   # no shared target hours

    def test_short_series_is_refused(self):
        times, y = synthetic(5)
        with self.assertRaises(demand.DemandError) as raised:
            demand.Model(times, y)
        self.assertEqual(raised.exception.status, 409)


class ModelTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.daily = demand.Model(*synthetic(120, daily=True))
        cls.walk = demand.Model(*synthetic(120, daily=False, seed=3))

    def test_daily_pattern_is_not_left_to_persistence_at_long_horizons(self):
        card = self.daily.card()
        self.assertNotEqual(card['choice_h'][-1], 'persistence')
        self.assertLess(card['test_mae'], card['candidates']['persistence']['test_mae'] * 0.5)

    def test_choice_follows_the_rule_for_every_horizon(self):
        for fitted in (self.daily, self.walk):
            val, cal = fitted.scores['validation'], fitted.scores['calibration']
            for h, (choice, reference) in enumerate(zip(fitted.choice, fitted.references)):
                self.assertEqual(reference, min(demand.BASELINES, key=lambda name: val[name]['per_h'][h]))
                if choice in demand.LEARNED:
                    self.assertLessEqual(val[choice]['per_h'][h], (1 - demand.MARGIN) * val[reference]['per_h'][h])
                    self.assertLess(cal[choice]['per_h'][h], cal[reference]['per_h'][h])
                else:
                    self.assertEqual(choice, reference)

    def test_random_walk_keeps_persistence_for_the_next_hour(self):
        self.assertEqual(self.walk.choice[0], 'persistence')

    def test_interval_covers_about_ninety_percent(self):
        for fitted in (self.daily, self.walk):
            self.assertGreater(fitted.coverage['all'], 0.8)

    def test_rolling_interval_uses_only_known_errors(self):
        fitted = self.daily
        o = fitted.blocks['test'][-1]
        half, rolling = fitted.interval(o)
        self.assertTrue(rolling)
        known = (fitted.pool <= o - demand.HORIZON) & (fitted.pool > o - demand.HORIZON - demand.ROLLING_H)
        self.assertTrue((fitted.pool[known] + demand.HORIZON <= o).all())
        early = fitted.blocks['validation'][0]
        half_early, rolling_early = fitted.interval(early)
        self.assertFalse(rolling_early)                       # nothing known yet: calibration fallback
        np.testing.assert_allclose(half_early, fitted.half_width)

    def test_forecast_rows_and_actuals(self):
        o = self.daily.day_ahead_origins()[0]
        rows = self.daily.forecast(o)
        self.assertEqual(len(rows), 24)
        self.assertEqual(self.daily.times[o].hour, 23)
        self.assertTrue(rows[0]['time'].endswith('T00:00'))
        self.assertTrue(all(r['low'] <= r['value'] <= r['high'] and r['low'] >= 0 for r in rows))
        self.assertTrue(all(r['actual'] is not None for r in rows))
        latest = self.daily.latest_origin()
        self.assertTrue(all(r['actual'] is None for r in self.daily.forecast(latest)))

    def test_scaling_maps_the_training_peak_to_station_share(self):
        factor, values = demand.scale([self.daily.train_p95], self.daily, 63.0)
        self.assertAlmostEqual(values[0], round(0.8 * 63.0, 2), places=2)
        self.assertAlmostEqual(factor, 0.8 * 63.0 / self.daily.train_p95)

    def test_capacity_shortfall(self):
        config = plantconfig.preset('teaching-3')     # 24, 21, 18 t/h
        schedule = {'on': [[1, 1, 0], [0, 1, 0], [0, 0, 0]]}
        self.assertEqual(demand.capacity_shortfall(config, schedule, [20, 50, 5]), {'hours': 2, 'tonnes': 10.0})


class ApiTests(TestCase):
    def setUp(self):
        demand._CACHE.clear()
        self.client = Client(enforce_csrf_checks=True)
        self.operator = get_user_model().objects.create_user('demand-operator', is_staff=True)

    def post(self, path, data):
        token = self.client.get('/api/ops/session/').json()['csrf_token']
        return self.client.post(path, json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def seed_db_series(self, days=40):
        source = DataSource.objects.create(key='tupras_boiler_2013', name='TUPRAS', nature='public_measured', metadata={'sampling_interval_s': 3600})
        asset = Asset.objects.create(source=source, key='b', name='B')
        point = MeasurementPoint.objects.create(asset=asset, source=source, key='steam_flow', name='Steam', unit='t/h')
        batch = ImportBatch.objects.create(source=source, idempotency_key='demand-test', payload_sha256='0' * 64, method='file')
        _, y = synthetic(days)
        start = datetime(2024, 1, 1)
        Observation.objects.bulk_create([
            Observation(point=point, batch=batch, identity='steam_flow:%d' % i, sample_index=i, value=float(v), quality='good',
                        raw_time=(start + timedelta(hours=i)).strftime('%Y-%m-%dT%H:00:00')) for i, v in enumerate(y)])

    def test_listing_is_public_and_marks_missing_data(self):
        body = self.client.get('/api/optimization/demand/').json()
        rows = {row['key']: row for row in body['series']}
        self.assertEqual(set(rows), set(demand.SERIES))
        self.assertFalse(rows['tupras_steam_flow']['available'])
        self.assertTrue(body['advisory_only'])
        self.assertEqual(self.client.get('/api/optimization/demand/tupras_steam_flow/').json()['error'], 'series_unavailable')
        self.assertEqual(self.client.get('/api/optimization/demand/nope/').status_code, 404)

    def test_forecast_from_database_series(self):
        self.seed_db_series()
        body = self.client.get('/api/optimization/demand/tupras_steam_flow/').json()
        self.assertEqual(len(body['forecast']), 24)
        self.assertEqual(len(body['planning']['demand']), 24)
        self.assertIsNotNone(body['planning']['actual'])                 # default origin is a complete test day
        self.assertEqual(body['planning']['capacity_tph'], 63.0)
        self.assertTrue(all(u >= d for u, d in zip(body['planning']['upper'], body['planning']['demand'])))
        self.assertIn(body['origin'], [row['time'] for row in body['origins']])
        self.assertEqual(body['origins'][-1]['kind'], 'latest')
        latest = self.client.get('/api/optimization/demand/tupras_steam_flow/?' + 'origin=' + body['origins'][-1]['time']).json()
        self.assertIsNone(latest['planning']['actual'])
        self.assertEqual(self.client.get('/api/optimization/demand/tupras_steam_flow/?origin=2030-01-01T00:00').json()['error'], 'invalid_origin')

    def test_model_is_reused_until_the_data_changes(self):
        self.seed_db_series()
        with patch.object(demand.Model, '__init__', wraps=demand.Model.__init__, autospec=True) as built:
            self.client.get('/api/optimization/demand/tupras_steam_flow/')
            self.client.get('/api/optimization/demand/tupras_steam_flow/')
        self.assertEqual(built.call_count, 1)

    def test_commitment_reports_checks_and_keeps_the_basis(self):
        self.client.force_login(self.operator)
        demand_curve = [30.0] * 24
        upper = [30.0] * 23 + [70.0]
        response = self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': demand_curve, 'save': True,
                                                               'demand_basis': 'forecast test', 'checks': {'upper': upper}})
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body['checks']['upper']['hours'], 1)
        self.assertGreater(body['checks']['upper']['tonnes'], 0)
        row = Recommendation.objects.get()
        self.assertEqual(row.request['demand_basis'], 'forecast test')
        bad = self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': demand_curve, 'checks': {'upper': [1, 2]}})
        self.assertEqual(bad.json()['error'], 'invalid_checks')
        bad = self.post('/api/optimization/commitment/', {'config_key': 'teaching-3', 'demand': demand_curve, 'checks': {'other': demand_curve}})
        self.assertEqual(bad.json()['error'], 'invalid_checks')
