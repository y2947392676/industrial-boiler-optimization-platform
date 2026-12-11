"""Unified alarm list for the redesigned operator UI."""
from datetime import timedelta
from django.test import TestCase
from django.utils import timezone
from alerts.models import AlertEpisode
from forecasting.models import ForecastRun, ForecastEpisode
from assistant.agent import tests as agent_fixture

URL = '/api/alerts/unified/'


class UnifiedAlarmTests(TestCase):
    setUp = agent_fixture.ReadToolsTest.setUp

    def rule_event(self, key, active=True, acknowledged=False, age_hours=48, severity=None):
        snapshot = {**self.episode.rule_snapshot, **({'severity': severity} if severity else {})}
        row = AlertEpisode.objects.create(rule=self.rule, source=self.source, asset=self.asset, point=self.point, scope='replay',
                                          trigger_key=key, condition_active=active, acknowledged=acknowledged, rule_snapshot=snapshot)
        AlertEpisode.objects.filter(pk=row.pk).update(detected_at=timezone.now() - timedelta(hours=age_hours))
        return row

    def forecasts(self, count, active=True):
        run = ForecastRun.objects.create(task=self.task, status='anomaly', scope='replay', anomalous=True, data_position={'sample_index': 125})
        return [ForecastEpisode.objects.create(task=self.task, source=self.source, asset=self.asset, point=self.point,
                                               trigger_run=run, last_run=run, condition_active=active) for _ in range(count)]

    def get(self, **params):
        self.client.force_login(self.operator)
        reply = self.client.get(URL, params)
        return reply

    def test_pending_rule_first_and_priority_levels(self):
        AlertEpisode.objects.update(condition_active=False, acknowledged=True)
        pending = self.rule_event('pending', severity='warning')
        critical = self.rule_event('critical', age_hours=60, severity='critical')
        self.forecasts(30)
        data = self.get(limit=5).json()
        keys = [row['key'] for row in data['alarms']]
        self.assertEqual(keys[:2], [f'rule:{critical.pk}', f'rule:{pending.pk}'])
        self.assertEqual([row['priority'] for row in data['alarms'][:3]], ['high', 'medium', 'low'])
        self.assertTrue(data['has_more'])
        self.assertEqual(data['counts']['active_unacknowledged'], 2)
        self.assertEqual(data['alarms'][0]['source']['key'], self.source.key)

    def test_pagination_has_no_gaps_or_repeats(self):
        AlertEpisode.objects.update(condition_active=False, acknowledged=True)
        self.rule_event('a')
        self.forecasts(12)
        first = self.get(limit=7).json()
        second = self.get(limit=7, offset=7).json()
        keys = [r['key'] for r in first['alarms'] + second['alarms']]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(len(keys), first['total'])

    def test_filters(self):
        AlertEpisode.objects.update(condition_active=False, acknowledged=True)
        self.rule_event('active')
        self.forecasts(2)
        self.forecasts(1, active=False)
        self.assertTrue(all(r['type'] == 'forecast' for r in self.get(type='forecast').json()['alarms']))
        self.assertTrue(all(r['active'] for r in self.get(state='active').json()['alarms']))
        unacked = self.get(state='active_unacknowledged').json()['alarms']
        self.assertTrue(unacked and all(r['type'] == 'rule' and r['acknowledged'] is False for r in unacked))
        self.assertTrue(all(not r['active'] for r in self.get(state='cleared').json()['alarms']))

    def test_invalid_parameters_are_client_errors(self):
        for params in ({'limit': 0}, {'limit': 101}, {'offset': -1}, {'state': 'x'}, {'type': 'x'}, {'limit': 'nan'}):
            with self.subTest(params=params):
                self.assertEqual(self.get(**params).status_code, 400)

    def test_live_alarms_hidden_from_anonymous(self):
        AlertEpisode.objects.update(condition_active=False, acknowledged=True)
        pending = self.rule_event('live')
        self.source.nature = 'live'
        self.source.save(update_fields=['nature'])
        anonymous = self.client.get(URL).json()
        self.assertNotIn(f'rule:{pending.pk}', [r['key'] for r in anonymous['alarms']])
        self.assertIn(f'rule:{pending.pk}', [r['key'] for r in self.get().json()['alarms']])
