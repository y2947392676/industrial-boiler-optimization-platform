"""Root-cause leads and the shift handover summary (synthetic fixture, no production data)."""
import re

import numpy as np
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from assistant.validate import FORBIDDEN
from industrial.models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation
from .models import AlertAction, AlertEpisode, WarningRule
from . import rootcause, shift


class Fixture(TestCase):
    def setUp(self):
        self.client = Client()
        users = get_user_model().objects
        self.operator = users.create_user('rc-operator', is_staff=True)
        self.source = DataSource.objects.create(key='rc-public', name='RC fixture', nature='public_measured')
        self.asset = Asset.objects.create(source=self.source, key='boiler-1', name='Boiler 1', kind='steam_boiler')
        batch = ImportBatch.objects.create(source=self.source, idempotency_key='rc', payload_sha256='3' * 64, method='test')
        rng = np.random.default_rng(11)
        n = 400
        series = {'o2': 3.0 + rng.normal(0, 0.1, n), 'fuel_flow': 100 + rng.normal(0, 1, n), 'steam_flow': 20 + rng.normal(0, 0.2, n),
                  'drum_level': rng.normal(0, 1, n)}
        series['o2'][370:] -= 0.6          # six reference deviations lower
        series['fuel_flow'][370:] += 4.0   # four deviations higher
        self.points = {}
        for key, values in series.items():
            point = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key=key, name=key.replace('_', ' '), unit='')
            self.points[key] = point
            rows = []
            for i, v in enumerate(values):
                missing = key == 'drum_level' and i >= 370
                rows.append(Observation(point=point, batch=batch, identity='s%d' % i, sample_index=i, value=None if missing else float(v),
                                        quality='missing' if missing else 'good'))
            Observation.objects.bulk_create(rows)
        self.rule = WarningRule.objects.create(point=self.points['o2'], name='Low O2', kind='below', threshold=2.7, severity='critical')
        self.episode = self.make_episode(self.rule, 399)

    def make_episode(self, rule, index, **values):
        arguments = {'rule': rule, 'source': rule.point.source, 'asset': rule.point.asset, 'point': rule.point,
                     'scope': 'historical', 'trigger_key': 'sample:%d' % index,
                     'rule_snapshot': {'name': rule.name, 'kind': rule.kind, 'severity': rule.severity, 'threshold': rule.threshold},
                     'location_snapshot': {}, 'trigger_position': {'sample_index': index}, 'last_position': {'sample_index': index},
                     'evidence': {}, 'trigger_value': 2.4}
        arguments.update(values)
        return AlertEpisode.objects.create(**arguments)


class RootCauseTests(Fixture):
    def test_points_that_moved_with_the_alarm_rank_first_and_map_to_parts(self):
        result = rootcause.analyse(self.episode, 'zh')
        self.assertEqual(result['status'], 'ready')
        order = [row['point_key'] for row in result['points']]
        self.assertEqual(order[0], 'drum_level')            # whole alarm window missing: acquisition lead first
        self.assertLess(order.index('o2'), order.index('steam_flow'))
        self.assertLess(order.index('fuel_flow'), order.index('steam_flow'))
        o2 = next(row for row in result['points'] if row['point_key'] == 'o2')
        self.assertEqual(o2['direction'], 'lower')
        self.assertLess(o2['shift_sd'], -4)
        self.assertTrue(o2['is_alarm_point'])
        parts = [p['part'] for p in result['parts']]
        self.assertEqual(parts[:3], ['UpperDrum', 'Economizer', 'FuelInlet'])
        self.assertEqual(result['parts'][1]['check'], rootcause.CHECKS['Economizer']['zh'])
        self.assertEqual(result['windows']['alarm'], ['370', '399'])

    def test_metadata_binding_overrides_name_rules(self):
        self.source.metadata = {'plant_binding': {'o2': 'FlueOutlet'}}
        self.source.save()
        self.episode.refresh_from_db()
        parts = {p['part'] for p in rootcause.analyse(self.episode)['parts']}
        self.assertIn('FlueOutlet', parts)

    def test_operator_actions_and_co_alarms_are_listed(self):
        AlertAction.objects.create(episode=self.episode, actor=self.operator, action='note', note='Analyser purge running')
        fuel_rule = WarningRule.objects.create(point=self.points['fuel_flow'], name='High fuel', kind='above', threshold=103)
        self.make_episode(fuel_rule, 398)
        result = rootcause.analyse(self.episode)
        self.assertEqual(result['recent_actions'][0]['note'], 'Analyser purge running')
        self.assertEqual(result['other_active_alarms'][0]['point_key'], 'fuel_flow')

    def test_check_wording_passes_the_assistant_content_policy(self):
        texts = [text for entry in list(rootcause.CHECKS.values()) + [rootcause.GENERIC] for text in entry.values()]
        for text in texts:
            self.assertFalse(any(re.search(pattern, text, re.I) for pattern in FORBIDDEN), text)

    def test_api_hides_private_sources(self):
        self.assertEqual(self.client.get('/api/alerts/episodes/%d/root-cause/?lang=ru' % self.episode.pk).json()['parts'][1]['check'],
                         rootcause.CHECKS['Economizer']['ru'])
        live = DataSource.objects.create(key='rc-live', name='Live', nature='live', token_hash='x')
        asset = Asset.objects.create(source=live, key='b', name='B')
        point = MeasurementPoint.objects.create(source=live, asset=asset, key='p', name='p', unit='bar')
        rule = WarningRule.objects.create(point=point, name='p', kind='missing')
        hidden = self.make_episode(rule, 1)
        self.assertEqual(self.client.get('/api/alerts/episodes/%d/root-cause/' % hidden.pk).status_code, 404)


class ShiftSummaryTests(Fixture):
    def test_counts_notes_and_draft(self):
        AlertAction.objects.create(episode=self.episode, actor=self.operator, action='ack', note='Checked analyser, reading plausible')
        self.client.force_login(self.operator)
        data = self.client.get('/api/alerts/shift-summary/?hours=8&lang=zh&source=rc-public').json()
        self.assertEqual(data['facts']['new'], 1)
        self.assertEqual(data['facts']['critical'], 1)
        self.assertEqual(data['facts']['acked'], 1)
        self.assertEqual(data['notes'][0]['text'], 'Checked analyser, reading plausible')
        self.assertIn('本班新出现报警 1 条，其中严重 1 条', data['draft'])
        self.assertIn('Checked analyser', data['draft'])
        self.assertFalse(data['model_used'])
        self.assertEqual(data['advice'], {'created': 0, 'accepted': 0, 'rejected': 0, 'pending': 0})

    def test_guest_gets_no_advice_counts_and_other_languages(self):
        data = self.client.get('/api/alerts/shift-summary/?lang=ru').json()
        self.assertIsNone(data['advice'])
        self.assertIn('Новых тревог за смену: 1', data['draft'])
        self.assertEqual(self.client.get('/api/alerts/shift-summary/?hours=30').status_code, 400)
        self.assertEqual(self.client.get('/api/alerts/shift-summary/?lang=de').status_code, 400)

    def test_templates_pass_the_content_policy(self):
        for template in shift.TEMPLATES.values():
            for text in template.values():
                self.assertFalse(any(re.search(pattern, text, re.I) for pattern in FORBIDDEN), text)
