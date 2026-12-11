import hashlib
from datetime import timedelta
from unittest.mock import patch
from django.core.exceptions import ValidationError
from django.utils import timezone
from forecasting.tests_engine import ForecastFixture
from forecasting.models import ForecastRun, TrainingJob
from forecasting.monitor import evaluate_due
from industrial.models import Observation, scope_for
from alerts.engine import seed_missing_rules, evaluate_pending
from alerts.models import AlertEpisode, WarningRule


class ReplayIngestionTests(ForecastFixture):
    def setUp(self):
        super().setUp()
        self.token = 's' * 48
        self.source.nature = 'replay'
        self.source.token_hash = hashlib.sha256(self.token.encode()).hexdigest()
        self.source.save(update_fields=['nature', 'token_hash'])
        self.url = '/api/industrial/ingest/' + self.source.key + '/'

    def post(self, records=None, key='replay:600-600', token=None):
        return self.client.post(self.url, {'records': records if records is not None else [
            {'point_key': 'flow', 'sample_index': 600, 'raw_time': 'original-time', 'value': 21., 'quality': 'good'}]},
            content_type='application/json', HTTP_AUTHORIZATION='Bearer ' + (token if token is not None else self.token),
            HTTP_IDEMPOTENCY_KEY=key)

    def test_replay_http_ingestion_has_source_coordinates_and_idempotence(self):
        response = self.post()
        self.assertEqual(response.status_code, 201)
        row = Observation.objects.get(point=self.point, sample_index=600)
        self.assertIsNone(row.observed_at)
        self.assertEqual(row.raw_time, 'original-time')
        self.assertEqual(self.post().status_code, 200)
        self.assertTrue(self.post().json()['replayed'])
        self.assertEqual(Observation.objects.filter(point=self.point, sample_index=600).count(), 1)
        conflict = self.post([{'point_key': 'flow', 'sample_index': 600, 'value': 999}])
        self.assertEqual(conflict.status_code, 409)

    def test_replay_requires_index_and_forbids_timestamp_field_even_null(self):
        self.assertEqual(self.post([{'point_key': 'flow', 'value': 1}]).json()['error'], 'replay_requires_sample_index')
        for stamp in (None, '', timezone.now().isoformat()):
            response = self.post([{'point_key': 'flow', 'sample_index': 600, 'value': 1, 'observed_at': stamp}])
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()['error'], 'replay_forbids_observed_at')

    def test_replay_requires_source_token_and_remains_publicly_readable(self):
        self.assertEqual(self.post(token='wrong').status_code, 401)
        self.assertEqual(self.client.post(self.url, {}, content_type='application/json').status_code, 401)
        self.assertEqual(self.client.get('/api/industrial/points/', {'source': self.source.key}).status_code, 200)
        self.assertIn(self.source.key, [item['key'] for item in self.client.get('/api/industrial/sources/').json()['sources']])

    def test_replay_rules_and_forecasts_use_replay_scope(self):
        self.install_persistence()
        evaluate_due()
        self.assertEqual(ForecastRun.objects.latest('id').scope, 'replay')
        self.assertEqual(ForecastRun.objects.latest('id').evidence['mode'], 'replay')
        seed_missing_rules(self.source.pk)
        self.post([{'point_key': 'flow', 'sample_index': 600, 'value': None, 'quality': 'missing'}])
        evaluate_pending(self.source.pk)
        self.assertEqual(AlertEpisode.objects.get().scope, 'replay')

    def test_replay_does_not_retrain_aged_model_after_new_data(self):
        model = self.install_persistence()
        type(model).objects.filter(pk=model.pk).update(created_at=timezone.now()-timedelta(days=2))
        evaluate_due()
        self.post()
        with patch('forecasting.monitor.request_training') as request:
            evaluate_due(timezone.now()+timedelta(seconds=31))
        request.assert_not_called()
        self.assertFalse(TrainingJob.objects.exists())

    def test_replay_cannot_have_wall_clock_stale_rule(self):
        with self.assertRaises(ValidationError):
            WarningRule(point=self.point, name='Forbidden', kind='stale', threshold=30).full_clean()
        with self.assertRaisesMessage(ValueError, 'unknown_source_nature'):
            scope_for('unregistered')
