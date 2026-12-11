"""Assistant event picker keeps unrecovered events selectable (Claude review 4.1)."""
from datetime import timedelta
from django.test import TestCase
from django.utils import timezone
from alerts.models import AlertEpisode
from forecasting.models import ForecastRun, ForecastEpisode
from . import tests as agent_fixture


class EventChoiceTests(TestCase):
    setUp = agent_fixture.ReadToolsTest.setUp

    def forecasts(self, count, active=True):
        run = ForecastRun.objects.create(task=self.task, status='anomaly', scope='replay', anomalous=True)
        rows = [ForecastEpisode.objects.create(task=self.task, source=self.source, asset=self.asset, point=self.point,
                                               trigger_run=run, last_run=run, condition_active=active) for _ in range(count)]
        ForecastEpisode.objects.filter(pk__in=[r.pk for r in rows]).update(detected_at=timezone.now())
        return rows

    def rule_event(self, key, active=True, acknowledged=False, age_hours=48, severity=None):
        snapshot = {**self.episode.rule_snapshot, **({'severity': severity} if severity else {})}
        row = AlertEpisode.objects.create(rule=self.rule, source=self.source, asset=self.asset, point=self.point, scope='replay',
                                          trigger_key=key, condition_active=active, acknowledged=acknowledged, rule_snapshot=snapshot)
        AlertEpisode.objects.filter(pk=row.pk).update(detected_at=timezone.now() - timedelta(hours=age_hours))
        return row

    def choices(self):
        self.client.force_login(self.operator)
        reply = self.client.get('/api/assistant/agent/event-choices/')
        self.assertEqual(reply.status_code, 200)
        return reply.json()

    def test_unrecovered_rule_event_first_despite_fifty_newer_forecasts(self):
        AlertEpisode.objects.update(condition_active=False, acknowledged=True)
        pending = self.rule_event('old-pending')
        self.forecasts(50)
        data = self.choices()
        keys = [row['key'] for row in data['events']]
        self.assertEqual(keys[0], f'rule:{pending.pk}')
        self.assertEqual(len(keys), 10)
        self.assertEqual(len(set(keys)), 10)
        self.assertTrue(data['has_more'])
        self.assertEqual(data['events'][0]['priority'], 0)
        self.assertFalse(data['events'][0]['acknowledged'])

    def test_priority_tiers_then_severity_then_time(self):
        AlertEpisode.objects.update(condition_active=False, acknowledged=True)
        cleared = self.rule_event('cleared', active=False, acknowledged=True, age_hours=1)
        acknowledged = self.rule_event('acknowledged', acknowledged=True, age_hours=10)
        warning = self.rule_event('warning', age_hours=2, severity='warning')
        critical = self.rule_event('critical', age_hours=30, severity='critical')
        forecast, = self.forecasts(1)
        keys = [row['key'] for row in self.choices()['events']]
        order = [f'rule:{critical.pk}', f'rule:{warning.pk}', f'forecast:{forecast.pk}', f'rule:{acknowledged.pk}']
        self.assertEqual(keys[:4], order)
        self.assertLess(keys.index(f'rule:{acknowledged.pk}'), keys.index(f'rule:{cleared.pk}'))

    def test_live_events_hidden_from_anonymous_like_event_center(self):
        AlertEpisode.objects.update(condition_active=False, acknowledged=True)
        pending = self.rule_event('live-pending')
        self.source.nature = 'live'
        self.source.save(update_fields=['nature'])
        anonymous = self.client.get('/api/assistant/agent/event-choices/').json()
        self.assertNotIn(f'rule:{pending.pk}', [row['key'] for row in anonymous['events']])
        self.assertEqual(anonymous['events'], [])
        self.assertIn(f'rule:{pending.pk}', [row['key'] for row in self.choices()['events']])
