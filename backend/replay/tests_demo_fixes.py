import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from forecasting.models import ForecastTask
from alerts.models import WarningRule
from industrial.models import Observation

from .demo_state import build_timeline, phase
from .liveness import player_liveness, recover_demo
from .storage import directory, utc_now, write_json
from .demo_progress import detector_progress
from . import tests_demo_web


class DelayedDetectorTests(SimpleTestCase):
    def test_a_late_valid_alarm_is_not_preceded_by_a_false_final_miss(self):
        fault = {'id': 'I1', 'origin': 'interactive', 'type': 'noise', 'point_key': 'steam_flow', 'start_index': 100, 'end_index': 110}
        def verdict(processing, events=()):
            return build_timeline([fault], events, 123, tolerance=12, cadence=5, processing=processing)[0]['verdict']
        self.assertEqual(verdict({}), 'watching')
        self.assertEqual(verdict({'steam_flow': {'through': 105}}), 'watching')
        event = {'id': 1, 'event_type': 'forecast', 'point_key': 'steam_flow', 'sample_index': 105}
        self.assertEqual(verdict({'steam_flow': {'through': 105}}, [event]), 'detected')
        self.assertEqual(verdict({'steam_flow': {'through': 122}}), 'missed')

    def test_failure_unknown_identity_and_manual_stop_have_distinct_states(self):
        common = dict(busy=False, action=None, finished_action=None, error=None, preparing=False,
                      running=False, enabled=True, now_seconds=100, action_seconds=None)
        self.assertEqual(phase(player_state='failed', **common), 'failed')
        self.assertEqual(phase(player_state='playing', liveness='orphaned', **common), 'interrupted')
        self.assertEqual(phase(player_state='playing', liveness='unknown', **common), 'unverified')
        self.assertEqual(phase(player_state='stopped', **common), 'stopped')


class DemoFixWebTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        tests_demo_web.DemoWebTests.setUpTestData.__func__(cls)

    setUp = tests_demo_web.DemoWebTests.setUp
    running_demo = tests_demo_web.DemoWebTests.running_demo
    def test_arrays_objects_and_nonstring_choices_return_400(self):
        self.client.force_login(self.operator)
        for choice in ([], {}, True, None, 1, '9'):
            response = self.client.post('/api/replay/demo/inject/', {'choice': choice}, content_type='application/json')
            self.assertEqual(response.status_code, 400, choice)
        self.assertFalse(self.console.exists())

    def test_pending_and_disabled_detectors_cannot_finalize_misses(self):
        source = self.running_demo()
        progress = detector_progress(source)['steam_flow']
        self.assertEqual(progress['through'], 599)
        point = source.points.get(key='steam_flow')
        cursor = point.observations.order_by('-sample_index').first()
        # A wrong point's observation id is never accepted as this detector's cursor.
        other = source.points.exclude(pk=point.pk).first().observations.order_by('-sample_index').first()
        task = ForecastTask.objects.get(point=point)
        task.last_observation_id = other.pk
        task.save(update_fields=['last_observation_id'])
        self.assertIsNone(detector_progress(source)['steam_flow']['through'])
        task.last_observation_id = cursor.pk
        task.enabled = False
        task.save(update_fields=['last_observation_id', 'enabled'])
        self.assertIsNone(detector_progress(source)['steam_flow']['through'])
        task.enabled = True
        task.save(update_fields=['enabled'])
        WarningRule.objects.filter(point=point).update(enabled=False)
        self.assertIsNone(detector_progress(source)['steam_flow']['through'])

    def test_get_only_reports_orphan_but_explicit_recovery_archives_lock_and_retains_rows(self):
        source = self.running_demo()
        folder = directory(source.key)
        before = Observation.objects.filter(point__source=source).count()
        with patch('replay.liveness.process_identity', return_value={'exists': False, 'created_at': None}):
            response = self.client.get('/api/replay/demo/').json()
            self.assertEqual(response['phase'], 'interrupted')
            self.assertFalse(response['session']['running'])
            self.assertTrue((folder / 'RUNNING.lock').exists())
            source.refresh_from_db()
            self.assertTrue(source.enabled)
            result = recover_demo(source)
        source.refresh_from_db()
        self.assertFalse(source.enabled)
        self.assertTrue(result['records_retained'])
        self.assertFalse((folder / 'RUNNING.lock').exists())
        self.assertEqual(len(list(folder.glob('orphan-RUNNING-*.json'))), 1)
        self.assertEqual(Observation.objects.filter(point__source=source).count(), before)

    def test_a_live_slow_player_is_never_retired_as_an_orphan(self):
        source = self.running_demo()
        folder = directory(source.key)
        state = {'state': 'playing', 'updated_at': (datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat()}
        self.assertEqual(player_liveness(folder, state)['state'], 'unresponsive')
        with self.assertRaisesMessage(ValueError, 'demo_recovery_identity_not_proven'):
            recover_demo(source)
        source.refresh_from_db()
        self.assertTrue(source.enabled)
        self.assertTrue((folder / 'RUNNING.lock').exists())

    def test_reused_pid_is_an_orphan_and_is_not_killed(self):
        source = self.running_demo()
        folder = directory(source.key)
        with patch('replay.liveness.process_identity', return_value={'exists': True, 'created_at': '2099-01-01T00:00:00+00:00'}):
            self.assertEqual(player_liveness(folder)['state'], 'orphaned')
            self.assertTrue(recover_demo(source)['records_retained'])

    def test_unknown_process_identity_blocks_controls_and_does_not_archive(self):
        source = self.running_demo()
        self.client.force_login(self.operator)
        with patch('replay.liveness.process_identity', return_value={'exists': None, 'created_at': None}):
            self.assertEqual(self.client.get('/api/replay/demo/').json()['phase'], 'unverified')
            self.assertEqual(self.client.post('/api/replay/demo/start/').json()['error'], 'demo_state_unverified')
            with self.assertRaisesMessage(ValueError, 'demo_recovery_identity_not_proven'):
                recover_demo(source)
        self.assertTrue((directory(source.key) / 'RUNNING.lock').exists())

    def test_player_error_survives_successful_launcher_result(self):
        source = self.running_demo()
        folder = directory(source.key)
        (folder / 'RUNNING.lock').unlink()
        write_json(folder / 'status.json', {'state': 'failed', 'error_code': 'http_ingestion_retries_exhausted'})
        body = self.client.get('/api/replay/demo/').json()
        self.assertEqual(body['phase'], 'failed')
        self.assertEqual(body['session']['player']['error_code'], 'http_ingestion_retries_exhausted')
