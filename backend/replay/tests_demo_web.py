import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import numpy as np
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from industrial.models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation
from operations.models import AuditEvent
from .demo_state import build_timeline, phase, score, unmatched_events
from .prepare import POINTS, prepare
from .storage import directory


class DemoStateTests(SimpleTestCase):
    faults = [{'id': 'D1', 'origin': 'plan', 'type': 'noise', 'point_key': 'steam_flow', 'start_index': 100, 'end_index': 135},
              {'id': 'I1', 'origin': 'interactive', 'type': 'freeze', 'point_key': 'steam_flow', 'start_index': 200, 'end_index': 259}]
    events = [{'event_type': 'forecast', 'id': 5, 'point_key': 'steam_flow', 'sample_index': 103,
               'detected_at': '2026-10-19T10:00:05+00:00', 'condition_active': False, 'recovered_index': 140},
              {'event_type': 'forecast', 'id': 6, 'point_key': 'steam_temperature_c', 'sample_index': 150,
               'detected_at': '2026-10-19T10:00:09+00:00', 'condition_active': False, 'recovered_index': 151}]

    def rows(self, cursor):
        requests = {'I1': {'requested_at': '2026-10-19T10:00:00+00:00', 'committed_at': '2026-10-19T10:00:00.5+00:00'}}
        return {row['id']: row for row in build_timeline(self.faults, self.events, cursor, tolerance=12, cadence=5, requests=requests,
            processing={'steam_flow': {'through': cursor}})}

    def test_nothing_is_detected_before_its_data_is_played(self):
        self.assertEqual(self.rows(None)['D1']['verdict'], 'scheduled')
        self.assertEqual(self.rows(102)['D1']['verdict'], 'watching')
        detected = self.rows(103)['D1']
        self.assertEqual(detected['verdict'], 'detected')
        self.assertEqual(detected['detection']['delay_data_seconds'], 15)
        self.assertTrue(detected['detection']['recovered'])

    def test_miss_is_reported_after_the_evaluation_tolerance(self):
        self.assertEqual(self.rows(271)['I1']['verdict'], 'watching')
        self.assertEqual(self.rows(272)['I1']['verdict'], 'missed')

    def test_unmatched_alarm_and_score(self):
        stray = unmatched_events(self.events, self.faults, play_start=90, tolerance=12)
        self.assertEqual([event['id'] for event in stray], [6])
        value = score(list(self.rows(300).values()), stray)
        self.assertEqual((value['synthetic_detected'], value['synthetic_missed'], value['unmatched_alarms']), (1, 1, 1))

    def test_phase(self):
        common = dict(finished_action=None, error=None, preparing=False, enabled=True, now_seconds=100, action_seconds=None)
        self.assertEqual(phase(busy=False, action=None, running=True, player_state='playing', **common), 'playing')
        self.assertEqual(phase(busy=False, action=None, running=True, player_state='bridge', **common), 'warming')
        self.assertEqual(phase(busy=True, action={'action': 'stop'}, running=True, player_state='playing', **common), 'stopping')
        self.assertEqual(phase(busy=False, action=None, running=False, player_state='finished', **common), 'ended')


class DemoWebTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.original = DataSource.objects.create(key='zhejiang_boiler_2025', name='Synthetic test fixture',
            nature='public_measured', metadata={'sampling_interval_s': 5})
        asset = Asset.objects.create(source=cls.original, key='test-boiler', name='Test boiler')
        batch = ImportBatch.objects.create(source=cls.original, idempotency_key='fixture', payload_sha256='f' * 64, method='test')
        for point_index, key in enumerate(POINTS + tuple('other_' + str(i) for i in range(7))):
            point = MeasurementPoint.objects.create(source=cls.original, asset=asset, key=key, name=key, unit='unknown')
            Observation.objects.bulk_create([Observation(point=point, batch=batch, identity='i:' + str(i), sample_index=i,
                raw_time='fixture-' + str(i), value=10 + point_index + np.sin(i / 10), quality='good') for i in range(700)],
                batch_size=1000)
        cls.operator = get_user_model().objects.create_user('demo-operator', is_staff=True)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.console = root / 'console'
        override = override_settings(REPLAY_RUNTIME_DIR=root / 'runtime', REPLAY_TOKEN_DIR=root / 'private',
                                     REPLAY_DEMO_CONSOLE_DIR=self.console, REPLAY_DEMO_LOCAL_HOSTS=('testserver',))
        override.enable()
        self.addCleanup(override.disable)
        # Django's test client sends no Host header; a browser on this computer always does.
        self.client.defaults['HTTP_HOST'] = 'testserver'
        self.plan = root / 'plan.json'
        self.plan.write_text(json.dumps({'plan_id': 'fixture', 'seed': 20261019, 'faults': []}))

    def running_demo(self):
        source = prepare(variant='demo', plan=self.plan, train_end=600, play_start=620, window_samples=600, train=False)
        folder = directory(source.key)
        from .liveness import process_identity
        from .storage import utc_now
        (folder / 'RUNNING.lock').write_text(json.dumps({'pid': os.getpid(), 'started_at': utc_now(),
            'process_created_at': process_identity(os.getpid())['created_at']}))
        (folder / 'status.json').write_text(json.dumps({'state': 'playing', 'speed': 10, 'last_sample_index': 625}))
        self.console.mkdir(parents=True, exist_ok=True)
        (self.console / 'active.json').write_text(json.dumps({'session': source.key, 'state': 'launched'}))
        return source

    def test_state_is_readable_without_login_but_controls_are_not(self):
        body = self.client.get('/api/replay/demo/').json()
        self.assertEqual(body['phase'], 'idle')
        self.assertIsNone(body['session'])
        self.assertEqual(body['control'], {'local': True, 'role': None, 'allowed': False, 'reason': 'login_required'})
        self.assertEqual(self.client.post('/api/replay/demo/start/').status_code, 401)

    def test_remote_or_forwarded_requests_cannot_control_the_demo(self):
        self.client.force_login(self.operator)
        with patch('replay.demo_web.spawn_launcher') as spawn:
            for extra in ({'REMOTE_ADDR': '192.168.1.20'}, {'HTTP_HOST': '192.168.1.5:8000'},
                          {'HTTP_X_FORWARDED_FOR': '203.0.113.9'}):
                response = self.client.post('/api/replay/demo/start/', **extra)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()['error'], 'demo_control_not_local')
            spawn.assert_not_called()

    def test_local_operator_start_spawns_the_shared_launcher_and_is_audited(self):
        self.client.force_login(self.operator)
        with patch('replay.demo_web.spawn_launcher', return_value=True) as spawn:
            response = self.client.post('/api/replay/demo/start/')
            self.assertEqual(response.status_code, 202)
            spawn.assert_called_once_with(['start', '--no-browser', '--retire-previous'])
            # A second click while the first request has not settled is refused.
            self.assertEqual(self.client.post('/api/replay/demo/start/').status_code, 409)
        self.assertEqual(json.loads((self.console / 'web-action.json').read_text())['action'], 'start')
        self.assertTrue(AuditEvent.objects.filter(action='replay_demo_start').exists())

    def test_web_injection_uses_the_menu_and_is_shown_on_the_timeline(self):
        source = self.running_demo()
        self.client.force_login(self.operator)
        response = self.client.post('/api/replay/demo/inject/', {'choice': '3'}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        fault = response.json()['fault']
        self.assertEqual((fault['type'], fault['point_key'], fault['start_index']), ('dropout', 'steam_pressure', 620))
        again = self.client.post('/api/replay/demo/inject/', {'choice': '3'}, content_type='application/json')
        self.assertEqual(again.json()['error'], 'injection_overlaps_existing_fault_on_point')
        self.assertEqual(self.client.post('/api/replay/demo/inject/', {'choice': '9'}, content_type='application/json').status_code, 400)
        record = json.loads(next(directory(source.key).glob('demo-injection-*.json')).read_text())
        self.assertEqual(record['origin'], 'web')
        body = self.client.get('/api/replay/demo/').json()
        self.assertEqual(body['phase'], 'playing')
        row = next(row for row in body['session']['timeline'] if row['id'] == fault['id'])
        self.assertEqual((row['origin'], row['stage'], row['verdict']), ('interactive', 'active', 'watching'))
        self.assertIsNotNone(row['committed_at'])
        self.assertTrue(AuditEvent.objects.filter(action='replay_demo_inject', target=source.key).exists())

    def test_injection_requires_a_running_demo(self):
        self.client.force_login(self.operator)
        response = self.client.post('/api/replay/demo/inject/', {'choice': '1'}, content_type='application/json')
        self.assertEqual(response.json()['error'], 'demo_not_running')
        self.assertEqual(self.client.post('/api/replay/demo/stop/').json()['state'], 'no_demo')
