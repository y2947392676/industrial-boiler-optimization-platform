import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import numpy as np
from django.test import TestCase, SimpleTestCase, override_settings
from industrial.models import DataSource, Asset, MeasurementPoint, ImportBatch, Observation
from forecasting.models import ModelVersion, ForecastTask
from forecasting.training import configuration
from .faults import apply_fault
from .prepare import prepare, signature, POINTS
from .player import play, inject
from .storage import directory


class FaultFunctionTests(SimpleTestCase):
    def test_fault_formulas_and_missing_values(self):
        row = {'point_key': 'steam_flow', 'sample_index': 101, 'raw_time': 'source', 'value': 10., 'quality': 'good'}
        base = {'point_key': 'steam_flow', 'start_index': 100, 'length': 12, 'magnitude_sigma': 4,
                'rng_seed': 20261019, 'period': 6, 'freeze_value': 8.}
        for kind, expected in [('oscillation', 10 + 8 * np.sin(np.pi / 3)), ('step', 18.),
                               ('drift', 10 + 8 * 2 / 12), ('freeze', 8.), ('spike_train', 10.)]:
            self.assertAlmostEqual(apply_fault(row, dict(base, type=kind), 2)['value'], expected)
        spike = dict(row, sample_index=100)
        self.assertEqual(apply_fault(spike, dict(base, type='spike_train'), 2)['value'], 18.)
        self.assertIsNone(apply_fault(row, dict(base, type='dropout'), 2)['value'])
        self.assertEqual(apply_fault(row, dict(base, type='dropout'), 2)['quality'], 'missing')
        a = apply_fault(row, dict(base, type='noise'), 2)
        self.assertEqual(a, apply_fault(row, dict(base, type='noise'), 2))
        self.assertEqual(a['value'], 10 + float(np.random.default_rng(20261019).normal(0, 8, 12)[1]))
        missing = dict(row, value=None, quality='missing')
        for kind in ('noise', 'step', 'drift', 'freeze', 'dropout', 'oscillation', 'spike_train'):
            self.assertEqual(apply_fault(missing, dict(base, type=kind), 2), missing)


class ReplayLifecycleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.original = DataSource.objects.create(key='zhejiang_boiler_2025', name='Synthetic test fixture',
            nature='public_measured', metadata={'sampling_interval_s': 5})
        asset = Asset.objects.create(source=cls.original, key='test-boiler', name='Test boiler')
        batch = ImportBatch.objects.create(source=cls.original, idempotency_key='fixture', payload_sha256='f' * 64, method='test')
        for point_index, key in enumerate(POINTS + tuple('other_' + str(i) for i in range(7))):
            point = MeasurementPoint.objects.create(source=cls.original, asset=asset, key=key, name=key, unit='unknown')
            Observation.objects.bulk_create([Observation(point=point, batch=batch, identity='i:' + str(i), sample_index=i,
                raw_time='fixture-' + str(i), value=10 + point_index + np.sin(i / 10), quality='good') for i in range(700)], batch_size=1000)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.override = override_settings(REPLAY_RUNTIME_DIR=root / 'runtime', REPLAY_TOKEN_DIR=root / 'private')
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.empty_plan = root / 'plan.json'
        self.empty_plan.write_text(json.dumps({'plan_id': 'fixture', 'seed': 20261019, 'faults': []}))
        self.keys = []

    def create(self, variant='clean'):
        source = prepare(variant=variant, plan=self.empty_plan if variant != 'clean' else None,
            train_end=600, play_start=620, play_end=650, window_samples=600, train=False)
        for task in ForecastTask.objects.filter(point__source=source):
            row = Observation.objects.filter(point=task.point).order_by('-sample_index').first()
            model = ModelVersion.objects.create(task=task, revision=1, algorithm='persistence', configuration=configuration(task),
                parameters={'kind': 'persistence', 'horizon': 12}, threshold=.5, interval_widths=[.5] * 12,
                cadence_seconds=5, training_position={'sample_index': 359}, data_position={'sample_index': 599, 'observation_id': row.pk})
            task.current_model = model
            task.save(update_fields=['current_model'])
        return source

    def transport(self, source, key, payload, secret):
        self.keys.append((key, len(payload['records'])))
        response = self.client.post('/api/industrial/ingest/' + source + '/', payload, content_type='application/json',
            HTTP_AUTHORIZATION='Bearer ' + secret, HTTP_IDEMPOTENCY_KEY=key)
        if response.status_code not in (200, 201):
            raise ValueError('test_http_ingestion_failed')
        return response.json()

    def test_seed_verified_and_never_uses_wall_clock_timestamp(self):
        source = self.create()
        self.assertEqual(Observation.objects.filter(point__source=source).count(), 6000)
        self.assertFalse(Observation.objects.filter(point__source=source, observed_at__isnull=False).exists())
        for point in source.points.all():
            rows = list(point.observations.order_by('sample_index').values('sample_index', 'raw_time', 'value', 'quality'))
            self.assertEqual(signature(rows), source.metadata['seed_verification'][point.key])
        self.assertFalse(source.metadata['notify'])
        self.assertEqual(Observation.objects.filter(point__source=self.original).count(), 7000)

    def test_clean_replay_stop_resume_is_complete_unique_and_idempotent(self):
        source = self.create()
        folder = directory(source.key)
        def stop(cursor):
            if cursor == 624:
                (folder / 'stop.request').write_text('stop')
        first = play(source.key, 1000, transport=self.transport, drain=False, after_frame=stop)
        self.assertEqual(first['state'], 'stopped')
        self.assertFalse((folder / 'RUNNING.lock').exists())
        second = play(source.key, 1000, transport=self.transport, drain=False)
        self.assertEqual(second['state'], 'finished')
        self.assertTrue((folder / 'DONE.txt').exists())
        for point in source.points.all():
            coordinates = list(point.observations.order_by('sample_index').values_list('sample_index', flat=True))
            self.assertEqual(coordinates, list(range(650)))
        self.assertTrue(all(count <= 1000 for _, count in self.keys))
        self.assertTrue(self.keys[0][0].endswith(':600-619'))

    def test_lost_http_response_retries_the_same_key_without_duplicate_rows(self):
        source = self.create()
        attempts = []
        def transport(*args):
            attempts.append(args[1])
            result = self.transport(*args)
            if len(attempts) == 1:
                raise OSError('response lost after commit')
            return result
        with patch('replay.player.time.sleep'):
            result = play(source.key, 1000, transport=transport, drain=False)
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual(result['http_errors'], 1)
        self.assertEqual(Observation.objects.filter(point__source=source).count(), 6500)

    def test_changed_model_stops_before_next_frame(self):
        source = self.create()
        def change(_):
            ForecastTask.objects.filter(point__source=source).update(current_model=None)
        with self.assertRaisesMessage(ValueError, 'replay_model_changed'):
            play(source.key, 1000, transport=self.transport, drain=False, after_frame=change)
        self.assertTrue((directory(source.key) / 'FAILED.txt').exists())
        self.assertFalse((directory(source.key) / 'RUNNING.lock').exists())

    def test_interactive_injection_is_persisted_and_replayed_from_next_frame(self):
        source = self.create('demo')
        injected = []
        def callback(cursor):
            if cursor == 624:
                injected.append(inject(source.key, 'dropout', 'steam_pressure', length=2))
        play(source.key, 1000, transport=self.transport, drain=False, after_frame=callback)
        self.assertEqual(injected[0]['start_index'], 624)
        self.assertEqual(list(Observation.objects.filter(point__source=source, point__key='steam_pressure', quality='missing')
                              .order_by('sample_index').values_list('sample_index', flat=True)), [624, 625])
        truth = json.loads((directory(source.key) / 'ground_truth.json').read_text())
        self.assertEqual(truth['injections'][0]['start_index'], 624)

    def test_duplicate_player_and_clean_injection_are_refused(self):
        source = self.create()
        with self.assertRaisesMessage(ValueError, 'interactive_injection_requires'):
            inject(source.key, 'noise', 'steam_flow')
        path = directory(source.key) / 'RUNNING.lock'
        path.write_text('existing-owner')
        with self.assertRaisesMessage(ValueError, 'replay_already_running'):
            play(source.key, 1000, transport=self.transport, drain=False)
        self.assertEqual(path.read_text(), 'existing-owner')
