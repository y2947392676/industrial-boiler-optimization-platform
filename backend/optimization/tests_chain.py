"""Decision chain on one plant configuration (stage 2, 2026-11-20).

Acceptance cases from the stage 1 risk check (docs/research/2026-11-18/risk-validation/): an 8-hour profile with a
period below the all-on minimum, single, two and three boilers online, and a period above capacity; teaching-3 and
teaching-5; the dynamic check fed with the plan; stale or foreign plans rejected."""
import json
from datetime import datetime, timezone as tz

import numpy as np
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase

from api import engine
from jobs import service
from . import chain, commitment, plantconfig

PROFILE3 = [6.0, 12.0, 30.0, 46.0, 58.0, 66.0, 40.0, 20.0]
PROFILE5 = [6.0, 12.0, 30.0, 46.0, 58.0, 70.0, 84.0, 40.0]


class ChainTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.c3, cls.c5 = plantconfig.preset('teaching-3'), plantconfig.preset('teaching-5')
        now = datetime(2026, 11, 20, 8, 0, tzinfo=tz.utc)
        cls.r3 = chain.run(cls.c3, 0, PROFILE3, 1.0, now=now)
        cls.r5 = chain.run(cls.c5, 0, PROFILE5, 1.0, now=now)

    def test_handoff_carries_what_lower_layers_need(self):
        hand = self.r3['handoff']
        self.assertEqual(hand['schema'], chain.HANDOFF_SCHEMA)
        self.assertEqual(hand['config_fingerprint'], plantconfig.fingerprint(self.c3))
        self.assertEqual(len(hand['periods']), len(PROFILE3))
        self.assertIn('reserve_short_th', hand)
        self.assertIn('unserved_t', hand)
        self.assertEqual(hand['valid_until'], '2026-11-20T16:00:00+00:00')
        # 66 t/h exceeds the 63 t/h of three boilers: optimal status alone must not read as feasible.
        self.assertEqual(hand['status'], 'optimal')
        self.assertGreater(hand['shortfall_t'], 0)
        self.assertFalse(hand['feasible'])
        for p in hand['periods']:
            self.assertEqual(len(p['on']), 3)
            self.assertAlmostEqual(p['shortfall_tph'], max(0.0, p['demand_tph'] - p['uc_supplied_tph']), places=3)

    def test_allocation_keeps_to_the_boilers_the_plan_keeps_on(self):
        for config, result in ((self.c3, self.r3), (self.c5, self.r5)):
            for p, a in zip(result['handoff']['periods'], result['allocation']):
                self.assertEqual(a['status'], 'ok')
                for flag, q, b in zip(p['on'], a['steam_tph'], config['boilers']):
                    if flag:
                        self.assertGreaterEqual(q, b['min_load'] * b['capacity_tph'] - 1e-4)
                        self.assertLessEqual(q, b['capacity_tph'] + 1e-4)
                    else:
                        self.assertEqual(q, 0.0)
                supplied = sum(a['steam_tph'])
                online_max = sum(b['capacity_tph'] for flag, b in zip(p['on'], config['boilers']) if flag)
                self.assertAlmostEqual(supplied + a['shortfall_tph'] - a['excess_tph'], p['demand_tph'], places=3)
                self.assertLessEqual(supplied, online_max + 1e-4)
                # Refinement on the exact curves never costs more fuel than the commitment's own split.
                self.assertLessEqual(a['fuel'], a['uc_fuel'] + 0.05)

    def test_all_on_results_match_the_original_three_boiler_engine(self):
        refined = chain.refine(self.c3, [1, 1, 1], 46)
        self.assertAlmostEqual(refined['fuel'], float(engine.fuel_rate(engine.global_dispatch(46)).sum()), places=1)
        new, old = chain.tri_objective(self.c3, [1, 1, 1], 46), engine.tri_objective(46)
        for a, b in zip(new['full_demand']['fuel_range'], old['full_demand']['fuel_range']):
            self.assertAlmostEqual(a, b, delta=0.1)
        for a, b in zip(new['full_demand']['reserve_range'], old['full_demand']['reserve_range']):
            self.assertAlmostEqual(a, b, delta=0.01)

    def test_three_objectives_on_a_subset_and_on_five_boilers(self):
        two = chain.tri_objective(self.c3, [1, 1, 0], 30)
        self.assertEqual(two['status'], 'ok')
        self.assertEqual(two['online'], ['b1', 'b2'])
        for p in two['points']:
            self.assertEqual(p['allocations'][2]['steam'], 0.0)
        self.assertEqual(chain.tri_objective(self.c3, [1, 1, 0], 4)['status'], 'below_minimum')
        self.assertEqual(chain.tri_objective(self.c3, [1, 1, 1], 70)['status'], 'shortfall')
        five = chain.tri_objective(self.c5, [1, 1, 1, 1, 1], 70)
        self.assertEqual(five['status'], 'ok')
        self.assertEqual(len(five['points'][0]['allocations']), 5)
        config = plantconfig.preset('teaching-3')
        config['key'] = 'plant-without-dynamics'
        self.assertEqual(chain.tri_objective(config, [1, 1, 1], 46)['status'], 'quality_unavailable')

    def test_ramp_limits_the_next_period(self):
        config = plantconfig.preset('teaching-3')
        for b in config['boilers']:
            b['ramp_tph_per_min'] = 0.02          # 1.2 t/h per hour
        r = chain.refine(config, [1, 1, 1], 46, previous=[10.0, 10.0, 10.0])
        self.assertTrue(r['ramp_limited'])
        for q in r['steam_tph']:
            self.assertLessEqual(abs(q - 10.0), 1.2 + 1e-4)
        self.assertGreater(r['shortfall_tph'], 0)

    def test_dynamic_plan_only_for_the_teaching3_model(self):
        plan = self.r3['dynamic_plan']
        self.assertTrue(plan['available'])
        self.assertEqual(plan['periods_used'], 4)
        self.assertEqual(plan['on'], [p['on'] for p in self.r3['handoff']['periods'][:4]])
        self.assertEqual(plan['valid_until'], self.r3['handoff']['valid_until'])
        for x, flag in zip(plan['initial_loads'], plan['on'][0]):
            self.assertTrue(.12 <= x <= 1 if flag else x == 0)
        self.assertEqual(self.r5['dynamic_plan'], {'available': False, 'reason': 'dynamic_model_teaching3_only'})


class PlanScenarioTests(SimpleTestCase):
    def plan(self, on, demand=(30.0, 40.0), minutes=15):
        return {'config_key': 'teaching-3', 'config_fingerprint': plantconfig.fingerprint(plantconfig.preset('teaching-3')),
                'period_minutes': minutes, 'demand_tph': list(demand), 'on': on}

    def test_validation(self):
        good = engine.validate_configuration({'scenario': 'plan', 'plan': self.plan([[1, 1, 0], [1, 1, 1]]), 'selected_loads': [.5, .5, 0]})
        self.assertEqual(good['horizon'], 30)
        self.assertEqual(good['demand_scale'], 1.0)
        bad = [
            {'scenario': 'plan'},
            {'scenario': 'plan', 'plan': {**self.plan([[1, 1, 0], [1, 1, 1]]), 'config_fingerprint': 'x'}},
            {'scenario': 'plan', 'plan': {**self.plan([[1, 1, 0], [1, 1, 1]]), 'config_key': 'teaching-5'}},
            {'scenario': 'plan', 'plan': self.plan([[0, 0, 0], [1, 1, 1]])},
            {'scenario': 'plan', 'plan': self.plan([[1, 1, 0]], demand=(30.0,))},          # 15 minutes is too short
            {'scenario': 'plan', 'plan': self.plan([[1, 1, 1]] * 5, demand=(30.0,) * 5, minutes=60)},  # 300 minutes
            {'scenario': 'plan', 'plan': self.plan([[1, 1, 0], [1, 1, 1]]), 'selected_loads': [.5, .5, .5]},  # off boiler with load
            {'scenario': 'surge', 'plan': self.plan([[1, 1, 0], [1, 1, 1]])},
        ]
        for config in bad:
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    engine.validate_configuration(config)

    def test_expired_plan_is_refused(self):
        loads = {'selected_loads': [.5, .5, 0]}
        past = {**self.plan([[1, 1, 0], [1, 1, 1]]), 'valid_until': '2020-01-01T00:00:00+00:00'}
        with self.assertRaisesRegex(ValueError, 'expired'):
            engine.validate_configuration({'scenario': 'plan', 'plan': past, **loads})
        for bad in ('not a time', '2999-01-01T00:00:00'):          # unparsable, or no time zone
            with self.assertRaises(ValueError):
                engine.validate_configuration({'scenario': 'plan', 'plan': {**past, 'valid_until': bad}, **loads})
        future = {**past, 'valid_until': '2999-01-01T00:00:00+00:00'}
        self.assertEqual(engine.validate_configuration({'scenario': 'plan', 'plan': future, **loads})['plan']['valid_until'], future['valid_until'])

    def test_shutdown_and_restart(self):
        # Allocation: a boiler that was off in the period before restarts anywhere in its load range (no ramp from 0).
        config = plantconfig.preset('teaching-3')
        for b in config['boilers']:
            b['ramp_tph_per_min'] = 0.02
        r = chain.refine(config, [1, 1, 1], 30, previous=[10.0, 0.0, 10.0])
        self.assertGreater(r['steam_tph'][1], 1.2)
        # Dynamic check: boiler 3 is on, kept off for 15 minutes, then on again.
        result = engine.simulate({'scenario': 'plan', 'plan': self.plan([[1, 1, 1], [1, 1, 0], [1, 1, 1]], demand=(40.0, 30.0, 40.0)),
                                  'selected_loads': [.6, .6, .6], 'predictor': 'physics'})
        steps = result['timesteps']
        self.assertEqual(len(steps), 45)
        self.assertEqual([b['available'] for b in steps[20]['boilers']], [1.0, 1.0, 0.0])
        self.assertEqual([b['available'] for b in steps[40]['boilers']], [1.0, 1.0, 1.0])
        self.assertLess(steps[29]['boilers'][2]['steam'], steps[44]['boilers'][2]['steam'])

    def test_simulation_follows_the_plan(self):
        result = engine.simulate({'scenario': 'plan', 'plan': self.plan([[1, 1, 0], [1, 1, 1]]), 'selected_loads': [.7, .55, 0],
                                  'predictor': 'physics'})
        steps = result['timesteps']
        self.assertEqual(len(steps), 30)
        self.assertEqual([s['demand'] for s in steps[:15]], [30.0] * 15)
        self.assertEqual([b['available'] for b in steps[0]['boilers']], [1.0, 1.0, 0.0])
        self.assertEqual([b['available'] for b in steps[20]['boilers']], [1.0, 1.0, 1.0])
        self.assertEqual(result['metadata']['demand_boundary']['source_id'], 'unit_commitment_plan')
        self.assertLess(steps[5]['boilers'][2]['steam'], 0.5)    # the boiler kept off makes (almost) no steam

    def test_jobs_accept_plan_in_standard_mode_only(self):
        config = {'scenario': 'plan', 'plan': self.plan([[1, 1, 0], [1, 1, 1]]), 'predictor': 'physics'}
        self.assertEqual(service.validate('simulation', dict(config))['scenario'], 'plan')
        with self.assertRaises(service.JobError):
            service.validate('simulation', {**config, 'controller_mode': 'estimated_sequence'})


class ChainApiTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.operator = get_user_model().objects.create_user('chain-operator', is_staff=True)

    def post(self, data):
        token = self.client.get('/api/ops/session/').json()['csrf_token']
        return self.client.post('/api/optimization/chain/', json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def test_guest_is_refused_and_operator_gets_the_chain(self):
        self.assertEqual(self.post({'config_key': 'teaching-3', 'demand': [30, 46]}).status_code, 401)
        self.client.force_login(self.operator)
        body = self.post({'config_key': 'teaching-3', 'demand': [12, 30, 46, 40], 'tri_period': 2}).json()
        self.assertTrue(body['advisory_only'])
        self.assertFalse(body['writes_to_control_system'])
        self.assertEqual(body['handoff']['schema'], chain.HANDOFF_SCHEMA)
        self.assertIn('reserve_short_th', body['commitment']['optimized'])
        self.assertIn('unserved_t', body['commitment']['optimized'])
        self.assertEqual(len(body['allocation']), 4)
        self.assertEqual(body['tri_objective']['period'], 2)
        self.assertTrue(body['dynamic_plan']['available'])
        self.assertEqual(self.post({'config_key': 'teaching-3', 'demand': [30], 'tri_period': 3}).json()['error'], 'invalid_tri_period')
        five = self.post({'config_key': 'teaching-5', 'demand': [30, 46]}).json()
        self.assertFalse(five['dynamic_plan']['available'])
