"""Measured energy-saving accounting (stage 3.2 core, 2026-11-20)."""
import json
from datetime import date, timedelta

import numpy as np
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase

from . import accounting


def synthetic_rows(days=730, noise=0.02, start=date(2021, 1, 1), seed=7, rho=0.0, reduction_from=None, reduction=0.0):
    """fuel = 2000 + 1.15 * service - 40 * t_out, multiplicative noise (optionally AR(1)); a known cut after a date."""
    rng = np.random.default_rng(seed)
    rows, e = [], 0.0
    for i in range(days):
        d = start + timedelta(days=i)
        t_out = 12 - 10 * np.cos(2 * np.pi * i / 365)
        service = max(500.0, 4000 - 150 * t_out + rng.normal(0, 200))
        e = rho * e + rng.normal(0, noise) * np.sqrt(1 - rho ** 2)
        fuel = (2000 + 1.15 * service - 40 * t_out) * (1 + e)
        if reduction_from and d >= reduction_from:
            fuel *= 1 - reduction
        rows.append({'date': d.isoformat(), 'fuel': float(fuel), 'service': float(service), 't_out': float(t_out), 'valid_hours': 24})
    return rows


WINDOWS = {'baseline': ('2021-01-01', '2021-12-31'), 'reporting': ('2022-01-01', '2022-12-31')}


class AccountingMethodTests(SimpleTestCase):
    def run_case(self, rows, **kw):
        return accounting.evaluate(accounting.validate_rows(rows), **{**WINDOWS, **kw})

    def test_no_change_is_indeterminate_and_a_known_cut_is_found(self):
        none = self.run_case(synthetic_rows())
        self.assertEqual(none['verdict'], 'indeterminate')
        self.assertEqual(none['qualification'], [])
        self.assertLess(abs(none['result']['saving']), none['result']['uncertainty'])
        cut = self.run_case(synthetic_rows(reduction_from=date(2022, 1, 1), reduction=0.06))
        self.assertEqual(cut['verdict'], 'saving')
        self.assertAlmostEqual(cut['result']['saving_pct'], 6.0, delta=1.0)
        more = self.run_case(synthetic_rows(reduction_from=date(2022, 1, 1), reduction=-0.06))
        self.assertEqual(more['verdict'], 'increase')

    def test_synthetic_reduction_option_matches_a_real_cut(self):
        injected = self.run_case(synthetic_rows(), synthetic_reduction=0.06)
        self.assertEqual(injected['verdict'], 'saving')
        self.assertEqual(injected['synthetic_reduction'], 0.06)

    def test_a_noisy_baseline_gives_no_number(self):
        noisy = self.run_case(synthetic_rows(noise=0.3))
        self.assertEqual(noisy['verdict'], 'baseline_not_qualified')
        self.assertIn('cv_rmse_above_threshold', noisy['qualification'])
        self.assertIsNone(noisy['result'])
        short = self.run_case(synthetic_rows(), baseline=('2021-12-01', '2021-12-31'))
        self.assertEqual(short['verdict'], 'baseline_not_qualified')
        self.assertIn('too_few_baseline_days', short['qualification'])
        # 61 winter days pass the size gate but cannot speak for a whole year: coverage is flagged, and the coefficient
        # term dominates the interval.
        winter = self.run_case(synthetic_rows(), baseline=('2021-11-01', '2021-12-31'))
        self.assertEqual(winter['qualification'], [])
        self.assertTrue(winter['result']['partial_coverage'])
        self.assertGreater(winter['result']['parameter_share_of_variance'], 0.5)

    def test_interval_is_calibrated_when_nothing_changes(self):
        # Nominal 90 %: about 10 % false alarms. Measured on 200 seeds while writing: 11.0 % (61-day winter baseline),
        # 10.5 % (one-year baseline); Guideline 14's 1.26 shortcut gave 24 % and 16 %. 60 seeds keep the test fast.
        for baseline in (('2021-11-01', '2021-12-31'), WINDOWS['baseline']):
            alarms = sum(self.run_case(synthetic_rows(seed=s), baseline=baseline)['verdict'] != 'indeterminate' for s in range(60))
            with self.subTest(baseline=baseline):
                self.assertLessEqual(alarms / 60, 0.2)

    def test_autocorrelation_widens_the_interval(self):
        plain = self.run_case(synthetic_rows(seed=3))
        sticky = self.run_case(synthetic_rows(seed=3, rho=0.8))
        self.assertGreater(sticky['baseline_model']['lag1_autocorrelation'], 0.5)
        self.assertLess(sticky['result']['effective_baseline_days'], plain['result']['effective_baseline_days'] / 2)
        ratio = lambda r: r['result']['uncertainty'] / r['baseline_model']['rmse']
        self.assertGreater(ratio(sticky), 2 * ratio(plain))

    def test_quality_gate_and_domain(self):
        rows = synthetic_rows()
        for r in rows[:30]:
            r['valid_hours'] = 20                       # incomplete baseline days
        rows[400]['t_out'] = None                       # missing value in the reporting window
        rows[420]['service'] = 99999.0                  # outside the baseline range
        result = self.run_case(rows)
        self.assertEqual(result['quality']['baseline']['excluded']['incomplete_day'], 30)
        self.assertEqual(result['quality']['reporting']['excluded']['missing_value'], 1)
        clean_rows = synthetic_rows()
        for r in clean_rows[:30]:
            r['valid_hours'] = 20
        clean = self.run_case(clean_rows)
        self.assertEqual(result['quality']['reporting']['days_out_of_domain'] - clean['quality']['reporting']['days_out_of_domain'], 1)
        self.assertFalse(next(d for d in result['days'] if d['date'] == rows[420]['date'])['in_domain'])
        # A model without the outdoor term ignores the missing outdoor temperature.
        self.assertEqual(self.run_case(rows, model='service')['quality']['reporting']['excluded']['missing_value'], 0)
        too_short = self.run_case(rows, reporting=('2022-01-01', '2022-01-10'))
        self.assertEqual(too_short['verdict'], 'insufficient_reporting_data')

    def test_invalid_input(self):
        rows = accounting.validate_rows(synthetic_rows(days=60))
        bad = [
            {'baseline': ('2021-01-01', '2021-06-30'), 'reporting': ('2021-06-01', '2021-12-31')},   # overlap
            {**WINDOWS, 'model': 'service_outdoor_return'},
            {**WINDOWS, 'synthetic_reduction': 0.5},
            {**WINDOWS, 'min_valid_hours': 6},
            {'baseline': ('2021-13-01', '2021-12-31'), 'reporting': WINDOWS['reporting']},
            {'baseline': ('2021-12-31', '2021-01-01'), 'reporting': WINDOWS['reporting']},
        ]
        for kw in bad:
            with self.subTest(kw=kw), self.assertRaises(accounting.AccountingError):
                accounting.evaluate(rows, **kw)
        for rows_in in ([], [{'date': '2021-01-01', 'fuel': 'x'}], [{'date': '2021-01-01'}, {'date': '2021-01-01'}],
                        [{'date': '2021-01-01', 'valid_hours': 25}], [{'date': '2021-01-01', 'fuel': float('nan')}]):
            with self.subTest(rows=rows_in), self.assertRaises(accounting.AccountingError):
                accounting.validate_rows(rows_in)

    def test_building_127_example(self):
        result = accounting.example()
        self.assertEqual(result['metadata']['source_id'], 'hydronic_dryad_2024_b127')
        self.assertEqual(result['metadata']['nature'], 'public_measured')
        self.assertEqual(result['qualification'], [])
        self.assertAlmostEqual(result['baseline_model']['cv_rmse_pct'], 3.5, delta=0.1)   # stage 1 risk check: 3.50
        self.assertEqual(result['baseline_model']['n'], 276)
        # 2020 against 2019 with nothing changed: the data cannot tell a saving from noise.
        self.assertEqual(result['verdict'], 'indeterminate')
        self.assertEqual(accounting.example(synthetic_reduction=0.05)['verdict'], 'saving')
        self.assertNotIn('return_temp', result['variables'])


class AccountingApiTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.operator = get_user_model().objects.create_user('accounting-operator', is_staff=True)

    def test_example_is_public_and_read_only(self):
        body = self.client.get('/api/optimization/accounting/example/').json()
        self.assertEqual(body['layer'], 'measured_savings')
        self.assertEqual(body['verdict'], 'indeterminate')
        self.assertIn('opportunity_layer', body)
        self.assertFalse(body['writes_to_control_system'])
        self.assertEqual(self.client.get('/api/optimization/accounting/example/?synthetic_reduction=0.05').json()['verdict'], 'saving')
        bad = self.client.get('/api/optimization/accounting/example/?reporting_start=2019-06-01')
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.client.get('/api/optimization/accounting/example/?min_valid_hours=x').status_code, 400)

    def post(self, data):
        token = self.client.get('/api/ops/session/').json()['csrf_token']
        return self.client.post('/api/optimization/accounting/', json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def test_own_rows_need_an_operator(self):
        data = {'rows': synthetic_rows(), 'baseline_start': '2021-01-01', 'baseline_end': '2021-12-31',
                'reporting_start': '2022-01-01', 'reporting_end': '2022-12-31'}
        self.assertEqual(self.post(data).status_code, 401)
        self.client.force_login(self.operator)
        body = self.post(data).json()
        self.assertEqual(body['verdict'], 'indeterminate')
        self.assertEqual(body['metadata'], {'source_id': 'user_supplied_rows'})
        self.assertEqual(self.post({**data, 'rows': []}).status_code, 400)
