"""Calibrated signal-pattern detectors, shelving and alarm-quality figures; synthetic data only."""
import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import numpy as np
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from industrial.models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation
from . import benchmark, detectors as D
from .engine import evaluate_pending
from .models import AlertEpisode, WarningRule


def walk(n, seed):
    rng = np.random.default_rng(seed)
    return 20 + np.cumsum(rng.normal(0, .05, n)) + rng.normal(0, .02, n)


class DetectorUnitTests(SimpleTestCase):
    def test_frozen_minimum_run_follows_clean_history_and_rejects_flat_signals(self):
        self.assertEqual(D.calibrate('frozen', [1, 1, 1, 2, 3, 3, 4] * 20), {'min_run': 6, 'natural_max_run': 3})
        self.assertEqual(D.calibrate('frozen', [1, 1, 1, 1, 1, 1, 1, 1, 2, 3])['min_run'], 10)
        self.assertIsNone(D.calibrate('frozen', [5.0] * 700 + [6.0]))

    def test_frozen_triggers_after_minimum_run_and_clears_on_change(self):
        state, config = D.new_state('frozen'), {'min_run': 4}
        decisions = [D.step('frozen', config, state, v)[0] for v in [1, 2, 2, 2, 2, 3]]
        self.assertEqual(decisions, ['hold', 'clear', 'clear', 'clear', 'trigger', 'clear'])
        self.assertEqual(D.step('frozen', config, state, None)[0], 'hold')

    def test_volatility_and_jump_flag_bursts_beyond_clean_history(self):
        clean = walk(2000, 1)
        volatility, jump = D.calibrate('volatility', clean), D.calibrate('jump', clean)
        rng = np.random.default_rng(2)
        burst = clean[-1] + rng.normal(0, 8 * volatility['scale'], 40)
        state = D.new_state('volatility')
        decisions = [D.step('volatility', volatility, state, v)[0] for v in list(clean[-20:]) + list(burst)]
        self.assertNotIn('trigger', decisions[:20])
        self.assertIn('trigger', decisions[20:])
        state = D.new_state('jump')
        D.step('jump', jump, state, 10.0)
        self.assertEqual(D.step('jump', jump, state, 10.0 + 2 * jump['threshold'] * jump['scale'])[0], 'trigger')

    def test_pair_needs_a_strong_correlation(self):
        a = walk(1000, 3)
        self.assertIsNotNone(D.calibrate('pair', a, 2 * a + np.random.default_rng(4).normal(0, .01, 1000)))
        self.assertIsNone(D.calibrate('pair', a, walk(1000, 5)))

    def test_track_applies_on_and_off_delays(self):
        episode = {'active': False, 'candidates': 0, 'clears': 0}
        events = [D.track(episode, d, 2, 3) for d in ['trigger', 'clear', 'trigger', 'trigger', 'clear', 'clear', 'hold', 'clear', 'clear', 'clear']]
        self.assertEqual(events, [None, None, None, 'open', None, None, None, None, None, 'close'])


class DetectorEngineTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(key='detector-fixture', name='Detector fixture', nature='public_measured', metadata={'sampling_interval_s': 5})
        asset = Asset.objects.create(source=self.source, key='boiler', name='Boiler')
        self.a = MeasurementPoint.objects.create(source=self.source, asset=asset, key='a', name='A', unit='unknown')
        self.b = MeasurementPoint.objects.create(source=self.source, asset=asset, key='b', name='B', unit='unknown')
        self.batch = ImportBatch.objects.create(source=self.source, idempotency_key='fixture', payload_sha256='0' * 64, method='test')
        a = walk(600, 7)
        b = 2 * a + np.random.default_rng(8).normal(0, .01, 600)
        a[400:460] = a[399]          # frozen sensor
        self.series = {'a': a, 'b': b}
        self.add(self.a, a, 0)
        self.add(self.b, b, 0)

    def add(self, point, values, start):
        Observation.objects.bulk_create([Observation(point=point, batch=self.batch, identity='s:%d' % (start + i), sample_index=start + i,
                                                     value=float(v), quality='good') for i, v in enumerate(values)])

    def calibrate(self, *extra):
        out = StringIO()
        call_command('calibrate_detectors', '--source', self.source.key, '--train-end', '300', *extra, stdout=out)
        return json.loads(out.getvalue())

    def run_monitor(self):
        while evaluate_pending(batch_size=10000)['processed']:
            pass

    def test_dry_run_plans_without_writing_and_apply_creates_valid_rules(self):
        plan = self.calibrate()
        self.assertEqual(plan['mode'], 'dry_run')
        self.assertEqual(WarningRule.objects.count(), 0)
        self.assertIn({'kind': 'pair', 'point': 'a', 'partner': 'b', 'threshold': plan['create'][-1]['threshold']}, plan['create'])
        self.calibrate('--apply')
        self.assertEqual(sorted(WarningRule.objects.values_list('kind', flat=True)),
                         ['frozen', 'frozen', 'jump', 'jump', 'pair', 'volatility', 'volatility'])
        self.assertEqual(self.calibrate('--apply')['create'], [])

    def test_frozen_sensor_opens_and_recovers_an_explained_episode(self):
        self.calibrate('--apply')
        self.run_monitor()
        rule = WarningRule.objects.get(point=self.a, kind='frozen')
        episode = AlertEpisode.objects.get(rule=rule)
        # Samples 399..459 share one value, so the run reaches min_run at 399 + min_run - 1.
        self.assertEqual(episode.trigger_position['sample_index'], 399 + rule.config['min_run'] - 1)
        self.assertFalse(episode.condition_active)
        self.assertEqual(episode.evidence['type'], 'signal_pattern')
        self.assertFalse(episode.evidence['confirmed_equipment_fault'])
        self.assertEqual(episode.evidence['detector'], 'frozen')

    def test_monitor_matches_the_offline_benchmark(self):
        self.calibrate('--apply')
        self.run_monitor()
        for rule in WarningRule.objects.all():
            spec = {'kind': rule.kind, 'points': [rule.point.key] + ([rule.partner.key] if rule.partner_id else []),
                    'config': rule.config, 'min': rule.min_consecutive, 'clear': rule.config['clear_consecutive']}
            offline = [opened for opened, _ in benchmark.episodes(spec, self.series, 0, 600)]
            online = sorted(item.trigger_position['sample_index'] for item in AlertEpisode.objects.filter(rule=rule))
            self.assertEqual(online, offline, rule.kind)

    def test_pair_rule_waits_for_the_partner_reading(self):
        self.calibrate('--apply', '--kinds', 'pair')
        self.run_monitor()
        rule = WarningRule.objects.get(kind='pair')
        self.assertEqual(rule.last_sample_index, 599)
        self.add(self.a, [self.series['a'][-1]], 600)
        self.run_monitor()
        rule.refresh_from_db()
        self.assertEqual(rule.last_sample_index, 599)
        self.add(self.b, [self.series['b'][-1]], 600)
        self.run_monitor()
        rule.refresh_from_db()
        self.assertEqual(rule.last_sample_index, 600)

    def test_detector_rules_require_calibrated_configuration(self):
        with self.assertRaises(ValidationError):
            WarningRule(name='x', point=self.a, kind='frozen').full_clean()
        with self.assertRaises(ValidationError):
            WarningRule(name='x', point=self.a, kind='pair', config={'a': 1, 'b': 0, 'scale': 1, 'alpha': .1, 'threshold': 2, 'clear': 1}).full_clean()
        with self.assertRaises(ValidationError):
            WarningRule(name='x', point=self.a, kind='above', threshold=1, partner=self.b).full_clean()


class LiveDetectorTests(DetectorEngineTests):
    """The same checks on a time-stamped live source, as the read-only gateway delivers it."""

    def setUp(self):
        self.start = timezone.now() - timedelta(hours=2)
        super().setUp()       # its add() calls go to the time-stamped version below
        DataSource.objects.filter(pk=self.source.pk).update(nature='live')

    def add(self, point, values, start):
        Observation.objects.bulk_create([Observation(point=point, batch=self.batch, identity='t:%d' % (start + i), value=float(v), quality='good',
                                                     observed_at=self.start + timedelta(seconds=5 * (start + i))) for i, v in enumerate(values)])

    def calibrate(self, *extra):
        out = StringIO()
        call_command('calibrate_detectors', '--source', self.source.key, '--train-until', (self.start + timedelta(seconds=5 * 300)).isoformat(), *extra, stdout=out)
        return json.loads(out.getvalue())

    def test_pair_rule_waits_for_the_partner_reading(self):
        self.calibrate('--apply', '--kinds', 'pair')
        self.run_monitor()
        rule = WarningRule.objects.get(kind='pair')
        self.add(self.a, [self.series['a'][-1]], 600)
        self.run_monitor()
        rule.refresh_from_db()
        self.assertEqual(rule.last_observed_at, self.start + timedelta(seconds=5 * 599))
        self.add(self.b, [self.series['b'][-1]], 600)
        self.run_monitor()
        rule.refresh_from_db()
        self.assertEqual(rule.last_observed_at, self.start + timedelta(seconds=5 * 600))

    def test_frozen_sensor_opens_and_recovers_an_explained_episode(self):
        self.calibrate('--apply')
        self.run_monitor()
        episode = AlertEpisode.objects.get(rule__point=self.a, rule__kind='frozen')
        self.assertFalse(episode.condition_active)
        self.assertEqual(episode.evidence['detector'], 'frozen')

    def test_monitor_matches_the_offline_benchmark(self):
        self.calibrate('--apply')
        self.run_monitor()
        for rule in WarningRule.objects.all():
            spec = {'kind': rule.kind, 'points': [rule.point.key] + ([rule.partner.key] if rule.partner_id else []),
                    'config': rule.config, 'min': rule.min_consecutive, 'clear': rule.config['clear_consecutive']}
            offline = [self.start + timedelta(seconds=5 * opened) for opened, _ in benchmark.episodes(spec, self.series, 0, 600)]
            online = sorted(Observation.objects.get(pk=item.trigger_position['observation_id']).observed_at for item in AlertEpisode.objects.filter(rule=rule))
            self.assertEqual(online, offline, rule.kind)


class ShelvingAndQualityTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.operator = get_user_model().objects.create_user('shelve-operator', is_staff=True)
        source = DataSource.objects.create(key='shelve-source', name='Shelve source', nature='public_measured')
        asset = Asset.objects.create(source=source, key='unit', name='Unit')
        point = MeasurementPoint.objects.create(source=source, asset=asset, key='p', name='P', unit='unknown')
        self.rule = WarningRule.objects.create(point=point, name='Missing P', kind='missing')
        self.episode = self.episode_at(timezone.now(), 'k0')
        patcher = patch('alerts.runtime.monitor_snapshot', return_value={'status': 'ready', 'heartbeat_at': None, 'error_code': None})
        patcher.start()
        self.addCleanup(patcher.stop)

    def episode_at(self, when, key, rule=None, active=True):
        rule = rule or self.rule
        episode = AlertEpisode.objects.create(rule=rule, source=rule.point.source, asset=rule.point.asset, point=rule.point, scope='historical',
                                              trigger_key=key, condition_active=active, rule_snapshot={'name': rule.name, 'kind': rule.kind},
                                              trigger_position={'sample_index': 1})
        AlertEpisode.objects.filter(pk=episode.pk).update(detected_at=when)
        return episode

    def act(self, **data):
        self.client.force_login(self.operator)
        token = self.client.get('/api/ops/session/').json()['csrf_token']
        self.episode.refresh_from_db()
        data.setdefault('expected_revision', self.episode.revision)
        return self.client.post('/api/alerts/episodes/%d/actions/' % self.episode.pk, json.dumps(data),
                                content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def test_shelving_needs_reason_and_bounded_time_and_leaves_condition_active(self):
        self.assertEqual(self.act(action='shelve', hours=2, note='').status_code, 400)
        self.assertEqual(self.act(action='shelve', hours=100, note='maintenance').status_code, 400)
        response = self.act(action='shelve', hours=2, note='Sensor under maintenance')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['condition_active'])
        self.assertIsNotNone(response.json()['shelved_until'])
        data = self.client.get('/api/alerts/unified/?state=active_unacknowledged').json()
        self.assertEqual((data['total'], data['counts']['shelved']), (0, 1))
        self.assertEqual(self.client.get('/api/alerts/unified/?state=shelved').json()['total'], 1)
        self.assertEqual(self.act(action='unshelve', note='').status_code, 200)
        self.assertEqual(self.client.get('/api/alerts/unified/?state=active_unacknowledged').json()['total'], 1)
        self.assertEqual(list(self.episode.actions.values_list('action', flat=True)), ['shelve', 'unshelve'])

    def test_cleared_alarm_cannot_be_shelved(self):
        AlertEpisode.objects.filter(pk=self.episode.pk).update(condition_active=False)
        self.assertEqual(self.act(action='shelve', hours=1, note='x').status_code, 409)

    def test_quality_figures_report_flood_chattering_and_standing(self):
        now = timezone.now()
        AlertEpisode.objects.filter(pk=self.episode.pk).update(detected_at=now - timedelta(hours=30))
        other = WarningRule.objects.create(point=self.rule.point, name='Missing P again', kind='missing')
        for i in range(12):
            self.episode_at(now - timedelta(minutes=5, seconds=i), 'f%d' % i, rule=other, active=False)
        data = self.client.get('/api/alerts/kpi/?hours=48').json()
        self.assertEqual(data['alarms'], 13)
        self.assertEqual(data['standing'], 1)
        self.assertGreaterEqual(data['flood_periods'], 1)
        self.assertEqual(data['chattering'], 1)
        self.assertEqual(data['bad_actors'][0]['alarms'], 12)
        self.assertEqual(data['time_basis'], 'platform_detection_time')
        self.assertEqual(self.client.get('/api/alerts/kpi/?hours=0').status_code, 400)
