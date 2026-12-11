"""Behavioral checks for the isolated observer/sequence experiment."""
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np
from django.test import SimpleTestCase

from . import advanced_control as advanced, plant


class AdvancedControlTests(SimpleTestCase):
    def test_observer_reconstructs_end_interval_energy_from_nominal_flow(self):
        loads = np.array([.6, .7, .5])
        observer = advanced.MeasurementObserver(loads, np.ones(3))
        true = plant.initial_state(loads, plant.PREDICTOR_PARAMETERS)
        action = np.array([.7, .6, .6])
        observer.advance(action, np.ones(3), 43.)
        true, output = plant.step(true, action, np.ones(3), 43., plant.PREDICTOR_PARAMETERS)
        accepted = observer.update({"source_step": 1, "quality": "good", "pressure_bar_abs": output["pressure"],
                                    "steam_by_boiler_tph": output["steam_by_boiler"]})
        self.assertTrue(accepted)
        np.testing.assert_allclose(observer.state()["boiler_energy_j"], true["boiler_energy_j"], rtol=1e-10)
        self.assertAlmostEqual(observer.state()["header_mass_kg"], true["header_mass_kg"])

    def test_delayed_packet_corrects_its_timestamp_then_replays_known_inputs(self):
        loads = np.full(3, .65)
        immediate = advanced.MeasurementObserver(loads, np.ones(3))
        delayed = advanced.MeasurementObserver(loads, np.ones(3))
        action = np.array([.7, .6, .68])
        for observer in (immediate, delayed): observer.advance(action, np.ones(3), 43.)
        packet = {"source_step": 1, "quality": "good", "pressure_bar_abs": 9.8, "steam_by_boiler_tph": [16., 14., 12.]}
        immediate.update(packet)
        for observer in (immediate, delayed): observer.advance(loads, np.ones(3), 46.)
        delayed.update(packet)
        np.testing.assert_allclose(advanced._pack(immediate.state()), advanced._pack(delayed.state()), atol=1e-12)
        self.assertFalse(delayed.update(packet))
        self.assertFalse(delayed.update({**packet, "source_step": 3}))
        self.assertFalse(delayed.update({**packet, "source_step": 2, "quality": "missing"}))

    def test_sensor_schedule_has_identical_prefix_for_different_horizons(self):
        a, b = advanced.SyntheticSensors("degraded", 42, 10), advanced.SyntheticSensors("degraded", 42, 20)
        np.testing.assert_array_equal(a.noise, b.noise[:11])
        np.testing.assert_array_equal(a.missing, b.missing[:11])
        a.sample(1, 10., [14., 14., 14.])
        self.assertEqual(a.receive(1), [])
        self.assertEqual(a.receive(2)[0]["source_step"], 1)

    def test_blocked_moves_obey_every_actuator_bound_and_report_pressure_slack(self):
        previous = np.array([.6, .7, .8])
        state = plant.initial_state(previous)
        state["header_mass_kg"] *= .72
        action, info = advanced.blocked_mpc_action(state, previous, np.ones(3), np.full(8, 95.))
        self.assertTrue(info["solver_success"])
        plan = np.asarray(info["planned_loads"])
        self.assertEqual(plan.shape, (8, 3))
        self.assertTrue(np.all(plan >= .12-1e-6) and np.all(plan <= 1+1e-6))
        self.assertLessEqual(float(np.max(abs(np.diff(np.vstack([previous, plan]), axis=0)))), .140001)
        np.testing.assert_allclose(plan[0], plan[1])
        np.testing.assert_allclose(plan[2], plan[3])
        np.testing.assert_allclose(plan[4:], np.tile(plan[4], (4, 1)))
        np.testing.assert_allclose(action, plan[0], atol=1e-6)
        self.assertGreater(info["max_pressure_slack_bar"], 0.)
        self.assertTrue(np.isfinite(info["terminal_inventory_delta_mj"]))

    def test_solver_failure_uses_bounded_explicit_fallback(self):
        previous = np.full(3, .6)
        failure = SimpleNamespace(x=np.full(9, np.nan), success=False, status=9, nit=35)
        with patch.object(advanced, "minimize", return_value=failure):
            action, info = advanced.blocked_mpc_action(plant.initial_state(previous), previous, np.ones(3), np.full(8, 43.))
        self.assertEqual(info["fallback_reason"], "solver_failed")
        self.assertLessEqual(float(max(abs(action-previous))), .140001)
        self.assertTrue(np.all(np.isfinite(action)))

    def test_estimated_control_has_no_future_demand_or_outage_access(self):
        first = np.r_[np.full(4, 43.), np.full(3, 55.)]
        second = np.r_[np.full(4, 43.), np.full(3, 75.)]
        availability = np.ones((7, 3))
        changed = availability.copy()
        changed[4:, 2] = .5
        a, _ = advanced.run_controller(first, availability, seed=101)
        b, _ = advanced.run_controller(second, changed, seed=101)
        self.assertEqual(a[:4], b[:4])

    def test_estimated_controller_receives_only_observer_state(self):
        captured = []
        def action(state, previous, availability, forecast, strategy):
            captured.append(plant.copy_state(state))
            return previous, {"solver_success": True, "fallback_reason": None, "max_pressure_slack_bar": 0.}
        with patch.object(advanced, "blocked_mpc_action", side_effect=action):
            rows, kpis = advanced.run_controller(np.full(3, 43.), np.ones((3, 3)), seed=101)
        nominal = plant.initial_state(np.full(3, 43/63), plant.PREDICTOR_PARAMETERS)
        np.testing.assert_allclose(captured[0]["boiler_energy_j"], nominal["boiler_energy_j"])
        self.assertFalse(np.allclose(captured[0]["boiler_energy_j"], kpis["initial_state"]["boiler_energy_j"]))
        for i, row in enumerate(rows):
            self.assertEqual(row["measurement"]["control_state_step"], i)
            self.assertTrue(all(p["source_step"] <= i for p in row["measurement"]["received_packets"]))

    def test_stale_measurements_hold_previous_action_and_recover(self):
        rows, kpis = advanced.run_controller(np.full(24, 43.), np.ones((24, 3)), controller="pi", sensor_profile="degraded", seed=505)
        self.assertGreater(kpis["measurement_fallback_steps"], 0)
        for index, row in enumerate(rows):
            if "measurement_stale" in row["events"]:
                self.assertGreater(index, 0)
                self.assertEqual([b["load"] for b in row["boilers"]], [b["load"] for b in rows[index-1]["boilers"]])
        self.assertNotIn("measurement_stale", rows[-1]["events"])

    def test_comparators_start_from_identical_true_state_and_preserve_balances(self):
        demand, availability = np.full(3, 43.), np.ones((3, 3))
        results = [advanced.run_controller(demand, availability, controller=c, seed=7) for c in advanced.CONTROLLERS]
        self.assertEqual(results[0][1]["initial_state"], results[1][1]["initial_state"])
        self.assertEqual(results[1][1]["initial_state"], results[2][1]["initial_state"])
        for rows, kpis in results:
            self.assertAlmostEqual(kpis["fuel_kg"], sum(r["fuel"] for r in rows)/60)
            self.assertLess(kpis["mass_balance_max_abs_kg"], 1e-8)
            self.assertLess(kpis["energy_balance_max_abs_mj"], 1e-7)
            self.assertLessEqual(kpis["max_control_step"], .140001)

    def test_api_rejects_unsupported_predictor_and_horizon(self):
        for config in ({"predictor": "ann"}, {"horizon": 240}, {"sensor_profile": "live"}):
            with self.assertRaises(ValueError): advanced.simulate(config)
