from django.test import TestCase

from alerts.models import WarningRule
from industrial.models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation


class ReadingsTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(key='readings', name='Readings', nature='replay')
        asset = Asset.objects.create(source=self.source, key='b1', name='Boiler')
        batch = ImportBatch.objects.create(source=self.source, idempotency_key='r', payload_sha256='0' * 64, method='test')
        self.point = MeasurementPoint.objects.create(source=self.source, asset=asset, key='drum_pressure', name='Drum', unit='unknown')
        Observation.objects.bulk_create([Observation(point=self.point, batch=batch, identity=f'i:{i}', sample_index=i,
            value=None if i == 50 else float(i), quality='missing' if i == 50 else 'good') for i in range(101)])
        WarningRule.objects.create(point=self.point, name='High', kind='above', threshold=95, severity='critical')
        WarningRule.objects.create(point=self.point, name='Missing', kind='missing')

    def get(self, **params):
        return self.client.get('/api/forecasting/readings/', params)

    def test_trend_band_and_limits(self):
        body = self.get(source='readings', points='drum_pressure,unknown_point').json()
        self.assertEqual(len(body['readings']), 1)
        reading = body['readings'][0]
        self.assertEqual(len(reading['trend']), 60)
        self.assertEqual(reading['trend'][-1], 100.0)
        self.assertEqual(reading['band']['basis'], 'recent_p05_p95')
        self.assertEqual(reading['band']['samples'], 100)  # the missing value is excluded
        self.assertLess(reading['band']['low'], reading['band']['high'])
        self.assertEqual(reading['limits'], [{'kind': 'above', 'threshold': 95.0, 'severity': 'critical'}])

    def test_bad_selection(self):
        self.assertEqual(self.get().status_code, 400)
        self.assertEqual(self.get(source='nope', points='x').status_code, 404)

    def test_live_source_hidden_from_anonymous(self):
        DataSource.objects.filter(pk=self.source.pk).update(nature='live')
        self.assertEqual(self.get(source='readings', points='drum_pressure').status_code, 404)
