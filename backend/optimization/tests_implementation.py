"""From accepted advice to measured savings: implementation records, fixed protocol, stored assessments (3.3, 2026-11-20)."""
import json
from datetime import date, datetime, timezone as tz

from django.contrib.auth import get_user_model
from django.db.models import ProtectedError
from django.test import Client, TestCase

from operations.models import AuditEvent
from .models import Implementation, Recommendation, SavingsAssessment
from .tests_accounting import synthetic_rows

PROTOCOL = {'baseline_start': '2021-01-01', 'baseline_end': '2021-12-31', 'reporting_start': '2022-01-01', 'reporting_end': '2022-12-31',
            'model': 'service_outdoor', 'min_valid_hours': 22, 'metering_boundary': 'Station gas meter and steam header flow meter',
            'service_conditions': 'Same building use; no new consumers', 'data_plan': 'Daily totals from the site historian'}
IMPLEMENT = {'implemented_at': '2022-01-01T08:00:00+00:00', 'followed': 'as_recommended',
             'actual_state': 'Boilers 1 and 2 on, boiler 3 off from 08:00', 'protocol': PROTOCOL}


class ImplementationTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        users = get_user_model().objects
        self.operator = users.create_user('impl-operator', is_staff=True)
        self.viewer = users.create_user('impl-viewer')
        self.rec = self.recommendation(Recommendation.Status.ACCEPTED)

    def recommendation(self, status):
        rec = Recommendation.objects.create(config_key='teaching-3', config_version=0, config_fingerprint='f' * 64,
                                            request={'demand': [30, 40], 'period_h': 1}, result={'baselines': {}},
                                            fuel_optimized=900.0, fuel_reference=1000.0, status=status,
                                            valid_until=datetime(2021, 12, 21, tzinfo=tz.utc))
        Recommendation.objects.filter(pk=rec.pk).update(created_at=datetime(2021, 12, 20, tzinfo=tz.utc))
        return Recommendation.objects.get(pk=rec.pk)

    def post(self, path, data):
        token = self.client.get('/api/ops/session/').json()['csrf_token']
        return self.client.post(path, json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def url(self, action, rec=None):
        return f'/api/optimization/recommendations/{(rec or self.rec).pk}/{action}/'

    def test_record_needs_an_operator_and_an_accepted_recommendation(self):
        self.assertEqual(self.post(self.url('implement'), IMPLEMENT).status_code, 401)
        self.client.force_login(self.viewer)
        self.assertEqual(self.post(self.url('implement'), IMPLEMENT).status_code, 403)
        self.client.force_login(self.operator)
        pending = self.recommendation(Recommendation.Status.PENDING)
        self.assertEqual(self.post(self.url('implement', pending), IMPLEMENT).json()['error'], 'not_accepted')
        body = self.post(self.url('implement'), IMPLEMENT).json()
        impl = body['implementation']
        self.assertEqual(impl['status'], 'implemented')
        self.assertEqual(impl['implemented_by'], 'impl-operator')
        self.assertEqual(impl['protocol']['baseline_end'], '2021-12-31')
        self.assertEqual(impl['protocol']['thresholds']['max_cv_rmse_pct'], 15.0)
        self.assertTrue(impl['method_version'].startswith('accounting-'))
        self.assertEqual(self.post(self.url('implement'), IMPLEMENT).json()['error'], 'already_recorded')
        self.assertTrue(AuditEvent.objects.filter(action='optimization.implementation_recorded', target=str(self.rec.pk)).exists())
        # The record and its protocol stay; the recommendation cannot be deleted from under them.
        with self.assertRaises(ProtectedError):
            self.rec.delete()

    def test_protocol_is_checked_before_anything_is_stored(self):
        self.client.force_login(self.operator)
        bad = [
            {**IMPLEMENT, 'protocol': {**PROTOCOL, 'baseline_end': '2022-01-01'}},              # baseline reaches the change day
            {**IMPLEMENT, 'protocol': {**PROTOCOL, 'reporting_start': '2021-12-31'}},           # reporting before the change
            {**IMPLEMENT, 'protocol': {**PROTOCOL, 'baseline_start': '2021-12-01'}},            # 31-day baseline
            {**IMPLEMENT, 'protocol': {**PROTOCOL, 'reporting_end': '2022-01-05'}},             # 5-day reporting window
            {**IMPLEMENT, 'protocol': {**PROTOCOL, 'model': 'service_outdoor_return'}},
            {**IMPLEMENT, 'protocol': {**PROTOCOL, 'metering_boundary': ''}},
            {**IMPLEMENT, 'implemented_at': '2999-01-01T00:00:00+00:00'},
            {**IMPLEMENT, 'implemented_at': '2022-01-01T08:00:00'},                             # no time zone
            {**IMPLEMENT, 'implemented_at': '2021-12-01T08:00:00+00:00', 'protocol': {**PROTOCOL, 'baseline_end': '2021-11-30',
                                                                                     'reporting_start': '2021-12-01'}},  # before the advice
            {**IMPLEMENT, 'followed': 'partial'},                                                # deviation without a note
            {**IMPLEMENT, 'actual_state': ''},
        ]
        for data in bad:
            with self.subTest(data=data):
                response = self.post(self.url('implement'), data)
                self.assertIn(response.status_code, (400,), response.json())
        self.assertFalse(Implementation.objects.exists())
        ok = self.post(self.url('implement'), {**IMPLEMENT, 'followed': 'partial', 'change_note': 'Boiler 3 kept warm for 2 hours'})
        self.assertEqual(ok.status_code, 200)

    def test_days_are_site_local(self):
        # 01:00 on 1 January at UTC+3 is still 31 December in UTC; the protocol counts the site's calendar day.
        self.client.force_login(self.operator)
        body = self.post(self.url('implement'), {**IMPLEMENT, 'implemented_at': '2022-01-01T01:00:00+03:00'}).json()
        self.assertEqual(body['implementation']['protocol']['site_utc_offset_minutes'], 180)
        # Withdrawn at 01:00 on 1 July site time (30 June 22:00 UTC): the last counted day is 30 June.
        self.post(self.url('withdraw'), {'withdrawn_at': '2022-07-01T01:00:00+03:00', 'reason': 'test'})
        result = self.post(self.url('assess'), {'data_source': 'Synthetic', 'rows': synthetic_rows()}).json()['assessment']
        self.assertEqual(result['reporting_end_used'], '2022-06-30')

    def test_assessments_use_the_fixed_protocol_and_are_kept(self):
        self.client.force_login(self.operator)
        self.post(self.url('implement'), IMPLEMENT)
        rows = synthetic_rows(reduction_from=date(2022, 1, 1), reduction=0.06)
        first = self.post(self.url('assess'), {'data_source': 'Synthetic test rows (known 6 % cut)', 'rows': rows}).json()['assessment']
        self.assertEqual(first['verdict'], 'saving')
        self.assertAlmostEqual(first['saving_pct'], 6.0, delta=1.0)
        self.assertFalse(first['interim'])
        self.assertEqual(first['reporting_end_used'], '2022-12-31')
        self.assertEqual(len(first['data_sha256']), 64)
        self.assertEqual(first['result']['windows']['baseline'], ['2021-01-01', '2021-12-31'])
        # Half a year of data: an interim assessment, stored next to the first.
        half = [r for r in rows if r['date'] <= '2022-06-30']
        second = self.post(self.url('assess'), {'data_source': 'Synthetic, first half year', 'rows': half}).json()['assessment']
        self.assertTrue(second['interim'])
        self.assertEqual(second['reporting_end_used'], '2022-06-30')
        self.assertEqual(SavingsAssessment.objects.count(), 2)
        detail = self.client.get(f'/api/optimization/recommendations/{self.rec.pk}/').json()['implementation']
        self.assertEqual(detail['assessments'], 2)
        self.assertEqual(detail['latest_assessment']['id'], second['id'])
        self.assertEqual(len(detail['assessment_history']), 2)
        # Same rows, same fingerprint; any change in the rows changes it.
        again = self.post(self.url('assess'), {'data_source': 'repeat', 'rows': rows}).json()['assessment']
        self.assertEqual(again['data_sha256'], first['data_sha256'])
        rows[500]['fuel'] += 1
        self.assertNotEqual(self.post(self.url('assess'), {'data_source': 'edited', 'rows': rows}).json()['assessment']['data_sha256'], first['data_sha256'])
        # Errors: no description, no reporting rows, no implementation.
        self.assertEqual(self.post(self.url('assess'), {'rows': rows}).status_code, 400)
        only_base = [r for r in rows if r['date'] <= '2021-12-31']
        self.assertEqual(self.post(self.url('assess'), {'data_source': 'x', 'rows': only_base}).json()['error'], 'no_reporting_data')
        other = self.recommendation(Recommendation.Status.ACCEPTED)
        self.assertEqual(self.post(self.url('assess', other), {'data_source': 'x', 'rows': rows}).status_code, 404)
        self.assertEqual(AuditEvent.objects.filter(action='optimization.savings_assessed').count(), 4)

    def test_withdrawal_cuts_later_assessments(self):
        self.client.force_login(self.operator)
        self.post(self.url('implement'), IMPLEMENT)
        self.assertEqual(self.post(self.url('withdraw'), {'withdrawn_at': '2021-12-31T00:00:00+00:00', 'reason': 'x'}).status_code, 400)
        self.assertEqual(self.post(self.url('withdraw'), {'withdrawn_at': '2022-07-01T06:00:00+00:00'}).status_code, 400)   # no reason
        body = self.post(self.url('withdraw'), {'withdrawn_at': '2022-07-01T06:00:00+00:00', 'reason': 'Boiler 3 needed for maintenance cover'}).json()
        self.assertEqual(body['implementation']['status'], 'withdrawn')
        self.assertEqual(self.post(self.url('withdraw'), {'withdrawn_at': '2022-07-02T06:00:00+00:00', 'reason': 'again'}).json()['error'], 'already_withdrawn')
        result = self.post(self.url('assess'), {'data_source': 'Synthetic', 'rows': synthetic_rows()}).json()['assessment']
        self.assertEqual(result['reporting_end_used'], '2022-06-30')
        self.assertFalse(result['interim'])
        self.assertTrue(result['result']['cut_by_withdrawal'])
        self.assertTrue(AuditEvent.objects.filter(action='optimization.implementation_withdrawn').exists())

    def test_measured_counts_stay_apart_from_model_estimates(self):
        self.client.force_login(self.operator)
        self.post(self.url('implement'), IMPLEMENT)
        before = self.client.get('/api/optimization/recommendations/').json()['adoption']
        self.assertEqual(before['measured'], {'implemented': 1, 'withdrawn': 0, 'latest_verdicts': {'not_assessed': 1}})
        self.post(self.url('assess'), {'data_source': 'Synthetic', 'rows': synthetic_rows()})
        after = self.client.get('/api/optimization/recommendations/').json()['adoption']
        self.assertEqual(after['measured']['latest_verdicts'], {'indeterminate': 1})
        self.assertEqual(after['estimated_saving_vs_all_on'], before['estimated_saving_vs_all_on'])
        listed = self.client.get('/api/optimization/recommendations/').json()['recommendations'][0]
        self.assertEqual(set(listed['gaps']), {'solver_status', 'shortfall_t', 'reserve_short_th', 'violations'})
        self.assertEqual(listed['implementation']['latest_assessment']['verdict'], 'indeterminate')


class RecommendationGapTests(TestCase):
    def test_list_shows_what_the_plan_leaves_uncovered(self):
        viewer = get_user_model().objects.create_user('gap-viewer')
        Recommendation.objects.create(config_key='teaching-3', config_version=0, config_fingerprint='f' * 64,
                                      request={'demand': [66], 'period_h': 1, 'demand_basis': 'forecast_upper'},
                                      result={'optimized': {'status': 'optimal', 'shortfall_t': 3.0, 'reserve_short_th': 10.4,
                                                            'violations': [{'boiler': 'b1', 'period': 0, 'rule': 'min_up'}]}},
                                      fuel_optimized=900.0, fuel_reference=1000.0, valid_until=datetime(2999, 1, 1, tzinfo=tz.utc))
        client = Client()
        client.force_login(viewer)
        row = client.get('/api/optimization/recommendations/').json()['recommendations'][0]
        self.assertEqual(row['gaps'], {'solver_status': 'optimal', 'shortfall_t': 3.0, 'reserve_short_th': 10.4, 'violations': 1})
        self.assertEqual(row['demand_basis'], 'forecast_upper')


class RecommendationListQueryTests(TestCase):
    def test_query_count_does_not_grow_with_the_number_of_records(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        viewer = get_user_model().objects.create_user('query-viewer')
        client = Client()
        client.force_login(viewer)

        def add(n):
            for i in range(n):
                rec = Recommendation.objects.create(config_key='teaching-3', config_version=0, config_fingerprint='f' * 64,
                                                    request={'demand': [30], 'period_h': 1}, result={'optimized': {}},
                                                    fuel_optimized=900.0, fuel_reference=1000.0, status='accepted',
                                                    valid_until=datetime(2999, 1, 1, tzinfo=tz.utc))
                if i % 2 == 0:
                    impl = Implementation.objects.create(recommendation=rec, implemented_at=datetime(2026, 1, 1, tzinfo=tz.utc),
                                                         followed='as_recommended', actual_state='x', protocol={}, method_version='v')
                    SavingsAssessment.objects.create(implementation=impl, method_version='v', data_source='x', data_sha256='0' * 64,
                                                     data_rows=1, reporting_end_used=date(2026, 2, 1), interim=False,
                                                     verdict='indeterminate', result={})

        def count():
            with CaptureQueriesContext(connection) as q:
                self.assertEqual(client.get('/api/optimization/recommendations/?limit=100').status_code, 200)
            return len(q.captured_queries)
        add(4)
        few = count()
        add(40)
        self.assertEqual(count(), few)
