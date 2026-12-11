"""Indirect (heat-loss) efficiency method (2026-11-21)."""
import copy
import json

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase

from . import heatloss, plantconfig

COAL = {'mass_pct': {'C': 58.6, 'H': 3.8, 'O': 7.4, 'N': 1.0, 'S': 0.9, 'W': 8.0, 'A': 20.3}}


def calc(**kw):
    args = {'fuel': 'natural_gas', 'flue_temp_c': 150, 'o2_dry_pct': 3, 'air_temp_c': 20, 'q5_rated_pct': 1.0}
    return heatloss.calculate(**{**args, **kw})


class HeatLossMethodTests(SimpleTestCase):
    def test_flue_gas_loss_agrees_with_siegert(self):
        # Siegert's formula is an approximation of the same physics with constant heat capacities; it falls short as
        # temperature and excess air rise (6.5 % at 250 C, 8 % O2 for gas). Agreement within 0.5 point or 7 % is expected.
        for fuel in ('natural_gas', 'light_oil', 'heavy_oil'):
            for t in (120, 160, 200, 250):
                for o2 in (2, 4, 6, 8):
                    r = calc(fuel=fuel, flue_temp_c=t, o2_dry_pct=o2)
                    q2, check = r['losses_pct']['q2_flue_gas'], r['siegert_q2_check_pct']
                    with self.subTest(fuel=fuel, t=t, o2=o2):
                        self.assertLessEqual(abs(q2 - check), max(0.5, 0.07 * check))

    def test_stoichiometry_and_heating_values(self):
        methane = calc(fuel={'volume_pct': {'CH4': 100}})
        self.assertAlmostEqual(methane['theoretical_air_nm3_per_kg'], 13.30, delta=0.1)      # 9.52 Nm3/Nm3
        self.assertAlmostEqual(methane['lhv_kj_per_kg'], 50030, delta=50)
        self.assertAlmostEqual(methane['hhv_kj_per_kg'] / methane['lhv_kj_per_kg'], 1.110, delta=0.006)
        gas = calc()
        self.assertTrue(1.10 <= gas['hhv_kj_per_kg'] / gas['lhv_kj_per_kg'] <= 1.12)
        self.assertTrue(50 <= gas['flue_dew_point_c'] <= 62)
        self.assertAlmostEqual(gas['excess_air_ratio'], 21 / 18, places=4)
        coal = calc(fuel=COAL, o2_dry_pct=6)
        self.assertTrue(20000 <= coal['lhv_kj_per_kg'] <= 25000)                           # Mendeleev's formula

    def test_losses_move_the_right_way(self):
        base = calc()
        self.assertGreater(calc(flue_temp_c=200)['losses_pct']['q2_flue_gas'], base['losses_pct']['q2_flue_gas'])
        self.assertGreater(calc(o2_dry_pct=6)['losses_pct']['q2_flue_gas'], base['losses_pct']['q2_flue_gas'])
        self.assertLess(calc(air_temp_c=30)['losses_pct']['q2_flue_gas'], base['losses_pct']['q2_flue_gas'])
        self.assertTrue(0.3 <= calc(co_ppm=1000)['losses_pct']['q3_incomplete'] <= 0.45)
        self.assertAlmostEqual(calc(load_ratio=0.5)['losses_pct']['q5_radiation'], 2.0)
        self.assertLess(base['efficiency_hhv_pct'], base['efficiency_lhv_pct'])
        total = sum(base['losses_pct'].values())
        self.assertAlmostEqual(base['efficiency_lhv_pct'], 100 - total, places=2)

    def test_solid_fuel_terms_and_condensing_flag(self):
        coal = calc(fuel=COAL, o2_dry_pct=6, q4_pct=4.0, q6_pct=0.3)
        plain = calc(fuel=COAL, o2_dry_pct=6)
        self.assertAlmostEqual(coal['losses_pct']['q2_flue_gas'], plain['losses_pct']['q2_flue_gas'] * 0.96, places=2)
        self.assertEqual(coal['losses_pct']['q4_unburned_carbon'], 4.0)
        self.assertFalse(calc()['condensing'])
        self.assertTrue(calc(flue_temp_c=45)['condensing'])

    def test_inputs_outside_the_method_are_refused(self):
        bad = [{'q5_rated_pct': None}, {'flue_temp_c': 15}, {'flue_temp_c': 700}, {'o2_dry_pct': 19}, {'co_ppm': -1},
               {'load_ratio': 0}, {'fuel': 'wood'}, {'fuel': {'mass_pct': {'C': 50}}}, {'fuel': {'volume_pct': {'CH4': 60}}},
               {'flue_temp_c': 40, 'air_temp_c': 45}, {'q4_pct': 40}, {'o2_dry_pct': True}]
        for kw in bad:
            with self.subTest(kw=kw), self.assertRaises(heatloss.HeatLossError):
                calc(**kw)

    def test_batch_gives_a_curve_the_plant_configuration_accepts(self):
        rows = []
        for i in range(120):
            load = 0.3 + 0.6 * (i % 12) / 11
            for boiler, offset in (('b1', 0), ('b2', 15)):
                rows.append({'boiler': boiler, 'load_ratio': load, 'flue_temp_c': 130 + 60 * load + offset + (i % 5),
                             'o2_dry_pct': 5.5 - 2.5 * load, 'air_temp_c': 20})
        rows.append({'boiler': 'b1', 'load_ratio': 0.5, 'flue_temp_c': 900, 'o2_dry_pct': 3})
        out = heatloss.batch(rows, 'natural_gas', q5_rated_pct=0.8)
        self.assertEqual(out['rejected_count'], 1)
        b1, b2 = out['boilers']['b1'], out['boilers']['b2']
        self.assertIn('config_curve', b1)
        self.assertEqual(b1['config_curve']['source'], 'fitted_from_data')
        self.assertGreater(b1['efficiency_lhv_pct_median'], b2['efficiency_lhv_pct_median'])     # b2 runs 15 K hotter
        config = copy.deepcopy(plantconfig.preset('teaching-3'))
        config['key'] = 'plant-heatloss'
        config['boilers'][0]['efficiency'] = b1['config_curve']
        plantconfig.validate(config)
        few = heatloss.batch(rows[:6], 'natural_gas', q5_rated_pct=0.8)
        self.assertIn('fit_error', few['boilers']['b1'])


class HeatLossApiTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.operator = get_user_model().objects.create_user('heatloss-operator', is_staff=True)

    def test_single_point_is_public(self):
        body = self.client.get('/api/optimization/heatloss/?fuel=natural_gas&flue_temp_c=150&o2_dry_pct=3&q5_rated_pct=1').json()
        self.assertEqual(body['method'], 'indirect_heat_loss')
        self.assertTrue(85 < body['result']['efficiency_lhv_pct'] < 95)
        coal = self.client.get('/api/optimization/heatloss/', {'fuel_json': json.dumps(COAL), 'flue_temp_c': 160, 'o2_dry_pct': 6,
                                                               'q5_rated_pct': 1.5, 'q4_pct': 4})
        self.assertEqual(coal.status_code, 200)
        self.assertEqual(self.client.get('/api/optimization/heatloss/?flue_temp_c=150&o2_dry_pct=3').status_code, 400)   # no q5
        self.assertEqual(self.client.get('/api/optimization/heatloss/?flue_temp_c=x&o2_dry_pct=3&q5_rated_pct=1').status_code, 400)

    def post(self, data):
        token = self.client.get('/api/ops/session/').json()['csrf_token']
        return self.client.post('/api/optimization/heatloss/batch/', json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def test_batch_needs_an_operator(self):
        rows = [{'boiler': 'b1', 'load_ratio': 0.3 + 0.05 * (i % 12), 'flue_temp_c': 140 + i % 12, 'o2_dry_pct': 4} for i in range(120)]
        data = {'fuel': 'natural_gas', 'q5_rated_pct': 0.8, 'rows': rows}
        self.assertEqual(self.post(data).status_code, 401)
        self.client.force_login(self.operator)
        body = self.post(data).json()
        self.assertIn('config_curve', body['boilers']['b1'])
        self.assertEqual(self.post({**data, 'rows': []}).status_code, 400)
