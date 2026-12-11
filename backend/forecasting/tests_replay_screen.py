from datetime import timedelta
from pathlib import Path
import tempfile
from django.test import override_settings
from django.utils import timezone
from industrial.models import Observation, DataSource
from replay.storage import write_json
from .tests_engine import ForecastFixture
from .models import ForecastRun


class ReplayScreenTests(ForecastFixture):
    def setUp(self):
        super().setUp()
        self.source.nature = 'replay'
        self.source.metadata.update(replay_of='zhejiang_boiler_2025', variant='demo', notify=True, play_end=601, play_start=590)
        self.source.save()
        self.install_persistence()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.override = override_settings(REPLAY_RUNTIME_DIR=self.root)
        self.override.enable()
        self.addCleanup(self.override.disable)

    def screen(self):
        response = self.client.get('/api/forecasting/screen/', {'source': self.source.key})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_freshness_is_receipt_based_and_end_has_priority(self):
        self.assertEqual(self.screen()['freshness']['status'], 'replaying')
        Observation.objects.filter(point=self.point).update(received_at=timezone.now()-timedelta(seconds=11))
        self.assertEqual(self.screen()['freshness']['status'], 'replay_paused')
        self.samples(600, 1)
        self.assertEqual(self.screen()['freshness']['status'], 'replay_finished')
        self.assertIsNone(self.screen()['freshness']['latest_observed_at'])

    def test_history_current_model_only_is_in_source_order(self):
        for index in (595, 596):
            ForecastRun.objects.create(task=self.task, model=self.model, scope='replay', status='normal',
                data_position={'sample_index': index, 'raw_time': str(index)},
                actual=20, predicted=19, residual=1, threshold=2, anomalous=False)
        ForecastRun.objects.create(task=self.task, model=self.model, scope='replay', status='data_unchanged')
        history = self.screen()['prediction_history']
        self.assertEqual([row['sample_index'] for row in history], [595, 596])
        self.assertEqual(set(history[0]), {'sample_index', 'raw_time', 'actual', 'predicted', 'residual', 'threshold', 'anomalous'})

    def test_runtime_block_absent_until_file_exists_and_never_contains_paths(self):
        self.assertIsNone(self.screen()['replay'])
        folder = self.root / self.source.key
        write_json(folder/'status.json', {'state': 'playing', 'speed': 10, 'updated_at': 'now'})
        write_json(folder/'ground_truth.json', {'faults': [
            {'id': 'past', 'start_index': 595, 'end_index': 598, 'type': 'noise', 'point_key': 'flow'},
            {'id': 'future', 'start_index': 605, 'end_index': 610, 'type': 'noise', 'point_key': 'flow'}]})
        value = self.screen()['replay']
        self.assertEqual(value['speed'], 10)
        self.assertEqual([item['id'] for item in value['injections']], ['past'])
        self.assertNotIn(str(self.root), str(value))

    def test_default_source_prefers_recent_enabled_replay_and_ignores_retired(self):
        public = DataSource.objects.create(key='public-original', name='Original', nature='public_measured')
        self.assertEqual(self.client.get('/api/forecasting/screen/').json()['source']['key'], self.source.key)
        self.source.enabled = False
        self.source.save(update_fields=['enabled'])
        self.assertEqual(self.client.get('/api/forecasting/screen/').json()['source']['key'], public.key)
