"""Indicator formulas against hand calculations and steam tables; synthetic sources only."""
from django.test import Client, SimpleTestCase, TestCase

import numpy as np
from .indicators import compute, excess_air, siegert_loss, thermal_output_mw
from .models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation


class FormulaTests(SimpleTestCase):
    def test_excess_air_and_flue_gas_loss_match_hand_calculation(self):
        self.assertAlmostEqual(excess_air(3.0), 3 / 17.9 * 100, places=9)
        # (180 - 20) * (0.66 / (21 - 3) + 0.009) = 7.3067 %
        self.assertAlmostEqual(siegert_loss(180, 20, 3, 'natural_gas'), 160 * (.66 / 18 + .009), places=9)
        values = {'flue_gas_temperature': [np.array([180.])], 'air_temperature': [np.array([20.])], 'o2': [np.array([3.])]}
        self.assertAlmostEqual(float(compute(values, 'combustion_efficiency', {'fuel': 'natural_gas'})[0]), 100 - 160 * (.66 / 18 + .009), places=9)
        self.assertIsNone(compute(values, 'combustion_efficiency', {}))

    def test_thermal_output_uses_steam_table_enthalpies(self):
        # IAPWS-IF97: h(10 MPa, 500 C) = 3375.1 kJ/kg; h(10.5 MPa, 150 C) about 640 kJ/kg -> 50 t/h gives about 38 MW.
        value = thermal_output_mw(50, 100, 500, 150, 105, unit='bar', gauge=False)
        self.assertAlmostEqual(value, 50 / 3.6 * (3375.1 - 640.0) / 1000, delta=.4)


class IndicatorApiTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(key='indicator-fixture', name='Indicator fixture', nature='public_measured', metadata={
            'sampling_interval_s': 60, 'point_roles': {'o2_a': 'o2', 'o2_b': 'o2', 'steam': 'steam_flow', 'air': 'air_flow'}})
        asset = Asset.objects.create(source=self.source, key='boiler', name='Boiler')
        batch = ImportBatch.objects.create(source=self.source, idempotency_key='f', payload_sha256='0' * 64, method='test')
        values = {'o2_a': lambda i: 3.0 + (i % 2) * .2, 'o2_b': lambda i: 3.4, 'steam': lambda i: 50.0, 'air': lambda i: 1000.0}
        for key, value in values.items():
            point = MeasurementPoint.objects.create(source=self.source, asset=asset, key=key, name=key, unit='unknown')
            Observation.objects.bulk_create([Observation(point=point, batch=batch, identity='s%d' % i, sample_index=i,
                                                         value=value(i), quality='good') for i in range(200)])
        self.live = DataSource.objects.create(key='indicator-live', name='Live', nature='live')

    def test_indicators_report_values_and_missing_inputs(self):
        data = Client().get('/api/industrial/indicators/', {'source': self.source.key, 'hours': 2}).json()
        rows = {row['key']: row for row in data['assets'][0]['indicators']}
        expected = sum(excess_air((3.0 + (i % 2) * .2 + 3.4) / 2) for i in range(80, 200)) / 120
        self.assertAlmostEqual(rows['excess_air']['summary']['mean'], expected, places=6)
        self.assertAlmostEqual(rows['o2_imbalance']['summary']['max'], .4, places=9)
        self.assertAlmostEqual(rows['air_steam_ratio']['summary']['mean'], 20.0)
        self.assertEqual(rows['thermal_output']['missing'], ['feedwater_temperature', 'steam_pressure', 'steam_temperature'])
        self.assertEqual(rows['flue_gas_loss']['missing'], ['air_temperature', 'flue_gas_temperature'])
        self.assertEqual(rows['combustion_efficiency']['missing'], ['air_temperature', 'flue_gas_temperature'])
        self.assertIsNotNone(rows['excess_air']['reference_p5_p95'])
        self.assertEqual(data['window']['samples'], 120)

    def test_each_indicator_aligns_only_the_points_it_needs(self):
        from datetime import timedelta
        from django.utils import timezone
        source = DataSource.objects.create(key='timed-fixture', name='Timed', nature='public_measured', metadata={
            'sampling_interval_s': 5, 'point_roles': {'o2_a': 'o2', 'o2_b': 'o2', 'steam': 'steam_flow', 'air': 'air_flow'}})
        asset = Asset.objects.create(source=source, key='boiler', name='Boiler')
        batch = ImportBatch.objects.create(source=source, idempotency_key='t', payload_sha256='1' * 64, method='test')
        start = timezone.now() - timedelta(hours=1)
        # Steam every 10 s on even grid cells, air every 10 s on the odd cells between them: never in the same cycle.
        for key, step, shift in (('o2_a', 5, 0), ('o2_b', 5, 0), ('steam', 10, 0), ('air', 10, 5)):
            point = MeasurementPoint.objects.create(source=source, asset=asset, key=key, name=key, unit='unknown')
            Observation.objects.bulk_create([Observation(point=point, batch=batch, identity='t%d' % i, observed_at=start + timedelta(seconds=step * i + shift),
                                                         value=3.0 if key.startswith('o2') else 50.0, quality='good') for i in range(100)])
        rows = {row['key']: row for row in Client().get('/api/industrial/indicators/', {'source': source.key, 'hours': 1}).json()['assets'][0]['indicators']}
        self.assertAlmostEqual(rows['excess_air']['summary']['mean'], excess_air(3.0))
        self.assertEqual(rows['air_steam_ratio']['missing'], ['aligned_data'])

    def test_live_sources_and_bad_requests_are_refused_for_guests(self):
        self.assertEqual(Client().get('/api/industrial/indicators/', {'source': self.live.key}).status_code, 404)
        self.assertEqual(Client().get('/api/industrial/indicators/', {'source': self.source.key, 'hours': 0}).status_code, 400)


class TimestampAlignmentTests(TestCase):
    """Live points read about a second apart within one 5 s cycle still form indicator pairs."""
    def test_live_timestamps_snap_to_the_sampling_grid(self):
        from datetime import datetime, timedelta, timezone as tz
        from django.contrib.auth import get_user_model
        source = DataSource.objects.create(key='align-live', name='Align live', nature='live', metadata={
            'sampling_interval_s': 5, 'point_roles': {'o2_left': 'o2', 'o2_right': 'o2'}})
        asset = Asset.objects.create(source=source, key='boiler', name='Boiler')
        batch = ImportBatch.objects.create(source=source, idempotency_key='align', payload_sha256='a' * 64, method='test')
        start = datetime.now(tz.utc) - timedelta(minutes=30)
        for key, offset, value in (('o2_left', 0.0, 3.0), ('o2_right', 1.2, 3.5)):
            point = MeasurementPoint.objects.create(source=source, asset=asset, key=key, name=key, unit='%')
            Observation.objects.bulk_create([Observation(point=point, batch=batch, identity=f'{key}:{i}', value=value, quality='good',
                                                         observed_at=start + timedelta(seconds=5 * i + offset)) for i in range(120)])
        client = Client()
        client.force_login(get_user_model().objects.create_user('align-operator', is_staff=True))
        data = client.get('/api/industrial/indicators/', {'source': source.key, 'hours': 1}).json()
        rows = {row['key']: row for row in data['assets'][0]['indicators']}
        self.assertEqual(rows['o2_imbalance']['missing'], [])
        self.assertAlmostEqual(rows['o2_imbalance']['summary']['mean'], .5, places=9)
