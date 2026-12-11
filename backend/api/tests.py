import json
import tempfile
import hashlib
from unittest.mock import patch
from pathlib import Path
import numpy as np
from django.test import TestCase, SimpleTestCase
from .engine import simulate, optimize, validate_configuration, run_controller, cogen_boundary, scenario_profile
from .models import Experiment
from . import plant, predictors


class EngineTests(SimpleTestCase):
    def test_dispatch_meets_feasible_demand_and_respects_limits(self):
        result = optimize(46)
        self.assertAlmostEqual(sum(x["steam"] for x in result["allocations"]), 46, places=4)
        self.assertTrue(all(.12-1e-6 <= x["load"] <= 1+1e-6 for x in result["allocations"]))
        self.assertTrue(all(x["solver_success"] for x in result["pareto"]))
        self.assertTrue(all(a["fuel"] <= b["fuel"]+1e-4 for a,b in zip(result["pareto"],result["pareto"][1:])))

    def test_dispatch_algorithms_agree_on_global_optimum(self):
        from .engine import compare_dispatch, dp_dispatch, CAPACITY
        for target in (20, 30, 46):
            result = compare_dispatch(target)
            methods = {row["key"]: row for row in result["methods"]}
            for key in ("dp_slsqp", "differential_evolution"):
                self.assertTrue(methods[key]["feasible"])
                self.assertLess(methods[key]["gap_to_best"], 0.05)
            self.assertGreaterEqual(methods["proportional"]["fuel"], result["best_fuel"] - 1e-6)
            self.assertAlmostEqual(float(CAPACITY @ dp_dispatch(target)), target, places=6)
        self.assertTrue(compare_dispatch(46)["optimality"]["satisfied"])

    def test_frontier_uses_global_dispatch_at_default_demand(self):
        # A single SLSQP start stopped at a 2450.8 kg/h local optimum here.
        self.assertLess(optimize(46)["selected"]["fuel"], 2445.0)

    def test_tri_objective_frontier_is_feasible_and_nondominated(self):
        from .engine import tri_objective, fast_reserve, fuel_rate, CAPACITY, compare_dispatch
        for demand in (30, 46, 55):
            result = tri_objective(demand)
            points = result["points"]
            self.assertGreater(len(points), 10)
            for p in points:
                loads = np.array([a["load"] for a in p["allocations"]])
                self.assertTrue(np.all(loads >= .12 - 1e-6) and np.all(loads <= 1 + 1e-6))
                self.assertAlmostEqual(float(CAPACITY @ loads), p["steam"], places=4)
                self.assertAlmostEqual(fast_reserve(loads), p["fast_reserve"], places=6)
                self.assertAlmostEqual(float(fuel_rate(loads).sum()), p["fuel"], places=4)
                self.assertLessEqual(p["steam"], demand + 1e-4)
            for p in points:  # no point is beaten on all three objectives by another
                for q in points:
                    if q is not p:
                        self.assertFalse(q["fuel"] < p["fuel"] - 1e-3 and q["steam"] > p["steam"] + 1e-3 and q["fast_reserve"] > p["fast_reserve"] + 1e-3)
            full = result["full_demand"]
            # The cheapest full-demand point is the single-objective fuel optimum.
            self.assertLess(full["fuel_range"][0], compare_dispatch(demand)["best_fuel"] + 0.05)
            self.assertGreater(full["reserve_range"][1], full["reserve_range"][0])
            rec = points[full["recommended_id"]]
            self.assertLess(rec["unmet"], 1e-4)
            self.assertTrue(full["fuel_range"][0] - 1e-6 <= rec["fuel"] <= full["fuel_range"][1] + 1e-6)

    def test_tri_objective_reports_demand_below_minimum_and_shortfall(self):
        # Codex review 2026-11-18: optimize(1) and optimize(7.55) used to raise; 64 t/h was labelled as meeting demand.
        from .engine import optimize, tri_objective, CAPACITY
        for demand in (1, 7.55):
            result = optimize(demand)["tri_objective"]
            self.assertEqual(result["status"], "below_minimum")
            self.assertEqual(result["points"], [])
            self.assertAlmostEqual(result["minimum_output"], float(CAPACITY.sum() * 0.12))
        edge = tri_objective(7.56)
        self.assertEqual(edge["status"], "ok")
        for demand in (64, 110):
            result = tri_objective(demand)
            self.assertEqual(result["status"], "shortfall")
            self.assertFalse(result["full_demand"]["meets_demand"])
            self.assertAlmostEqual(result["full_demand"]["shortfall"], demand - float(CAPACITY.sum()), places=3)
            self.assertGreater(result["points"][result["full_demand"]["recommended_id"]]["unmet"], 0)
        ok = tri_objective(46)
        self.assertEqual(ok["status"], "ok")
        self.assertTrue(ok["full_demand"]["meets_demand"])
        self.assertIsNone(ok["full_demand"]["shortfall_cause"])
        self.assertEqual(tri_objective(64)["full_demand"]["shortfall_cause"], "capacity")
        self.assertIn("not a recommendation", tri_objective(64)["recommendation_rule"])

    def test_tri_objective_solver_miss_is_not_called_a_capacity_shortfall(self):
        # Codex re-review 2026-11-18: if the solver misses the full-demand level at 46 t/h (capacity 63 t/h),
        # the result must not claim that demand exceeds the rated output.
        from unittest.mock import patch
        from . import engine
        original = engine._tri_solve

        def miss_top(target, floor, starts):
            return None if abs(target - 46) < 1e-6 else original(target, floor, starts)
        with patch.object(engine, "_tri_solve", miss_top):
            result = engine.tri_objective(46)
        self.assertEqual(result["status"], "solver_incomplete")
        self.assertEqual(result["full_demand"]["shortfall_cause"], "solver")
        self.assertFalse(result["full_demand"]["meets_demand"])
        with patch.object(engine, "_tri_solve", lambda *a, **k: None):
            self.assertEqual(engine.tri_objective(46)["status"], "no_solution")

    def test_fast_reserve_prefers_unloading_the_fast_boiler(self):
        from .engine import fast_reserve, CAPACITY
        # Same total steam: shifting load from the fastest boiler (B1) to the slowest (B2) raises fast reserve.
        a = np.array([.8, .6, .6]); b = a.copy(); b[0] -= .05; b[1] += .05 * CAPACITY[0] / CAPACITY[1]
        self.assertAlmostEqual(float(CAPACITY @ a), float(CAPACITY @ b), places=9)
        self.assertGreater(fast_reserve(b), fast_reserve(a))

    def test_infeasible_demand_is_reported_not_hidden(self):
        result = optimize(90)
        self.assertAlmostEqual(result["selected"]["unmet"], 27, places=4)

    def test_static_strategy_scope_is_explicit(self):
        economy = optimize(46, "economy")
        tracking = optimize(46, "tracking")
        self.assertEqual(economy["strategy_scope"], "dynamic_control_only")
        self.assertEqual(economy["allocations"], tracking["allocations"])

    def test_public_boundary_scaling_and_interpolation(self):
        anchors, provenance = cogen_boundary()
        self.assertAlmostEqual(float(anchors.mean()), 43.0)
        self.assertEqual(provenance["source_samples"],17)
        self.assertEqual(provenance["source_kind"],"historical_operating_targets")
        self.assertEqual(len(provenance["sha256"]),64)
        config = validate_configuration({"scenario":"steady", "horizon":240})
        demand, _ = scenario_profile(config)
        np.testing.assert_allclose(demand[::15],anchors[:-1])
        self.assertAlmostEqual(demand[1],anchors[0]+(anchors[1]-anchors[0])/15)
        shorter, _ = scenario_profile({**config,"horizon":120,"seed":2})
        np.testing.assert_allclose(shorter,demand[:120])

    def test_dynamic_baseline_fairness_and_integrated_kpis(self):
        result = simulate({"horizon": 30, "scenario": "surge", "seed": 42})
        rows = result["timesteps"]
        self.assertEqual([r["demand"] for r in rows], [r["demand"] for r in result["baseline"]["timesteps"]])
        self.assertAlmostEqual(result["kpis"]["fuel_kg"], sum(r["fuel"] for r in rows)/60)
        self.assertGreater(np.std([r["pressure"] for r in rows]), .01)
        self.assertTrue(all(np.isfinite([r["supply"],r["pressure"],r["fuel"]]).all() for r in rows))
        for i in range(3):
            controls = [r["boilers"][i]["control"] for r in rows]
            self.assertLessEqual(max(abs(np.diff(controls))), .140001)
        self.assertFalse(result["metadata"]["ann_in_control"])

    def test_invalid_numbers_rejected(self):
        for value in [float("nan"), float("inf"), -1, 9]:
            with self.assertRaises(ValueError):
                validate_configuration({"demand_scale": value})

    def test_controller_has_no_access_to_future_demands(self):
        prefix = np.full(15, 43.)
        first = np.r_[prefix, np.full(15, 48.)]
        second = np.r_[prefix, np.full(15, 60.)]
        rows1, _ = run_controller(first, np.ones((30,3)), "balanced", True)
        rows2, _ = run_controller(second, np.ones((30,3)), "balanced", True)
        self.assertEqual(rows1[:15], rows2[:15])


class ConservativeProcessTests(SimpleTestCase):
    def test_high_demand_has_positive_pressure_and_explicit_delivery_shortfall(self):
        result = simulate({"scenario": "surge", "horizon": 120, "demand_scale": 1.4, "predictor": "physics"})
        rows, kpis = result["timesteps"], result["kpis"]
        self.assertTrue(all(r["pressure"] >= 2-1e-8 for r in rows))
        self.assertGreater(kpis["unserved_t"], 1)
        self.assertGreater(kpis["constraint_violations"], 0)
        self.assertTrue(any("demand_over_capacity" in r["events"] for r in rows))
        self.assertAlmostEqual(kpis["demand_t"], kpis["delivered_t"]+kpis["unserved_t"], places=9)
        self.assertEqual(result["metadata"]["pressure_basis"], "absolute")
        initial = kpis["initial_state"]["header_mass_kg"]
        final = kpis["final_state"]["header_mass_kg"]
        transport = sum(r["balance"]["generated_kg"]-r["balance"]["delivered_kg"]-r["balance"]["vented_kg"] for r in rows)
        self.assertAlmostEqual(final-initial, transport, places=7)
        self.assertLess(kpis["mass_balance_max_abs_kg"], 1e-7)
        self.assertLess(kpis["energy_balance_max_abs_mj"], 1e-6)

    def test_excess_steam_is_vented_and_accounted_for(self):
        rows, kpis = run_controller(np.ones(30), np.ones((30, 3)), "balanced", False, [.9, .9, .9])
        self.assertGreater(kpis["vented_kg"], 0)
        self.assertTrue(any("relief_venting" in r["events"] for r in rows))
        self.assertLessEqual(kpis["pressure_max"], 12+1e-8)
        self.assertLess(kpis["energy_balance_max_abs_mj"], 1e-6)
        net = sum(r["balance"]["generated_kg"]-r["balance"]["delivered_kg"]-r["balance"]["vented_kg"] for r in rows)
        self.assertAlmostEqual(kpis["final_state"]["header_mass_kg"]-kpis["initial_state"]["header_mass_kg"], net, places=7)

    def test_initial_allocation_is_identical_and_rate_limited_for_both_controllers(self):
        chosen = [.25, .75, .6]
        result = simulate({"horizon": 30, "predictor": "physics", "selected_loads": chosen,
                           "selection_context": {"point_id": 7, "scope": "initial_allocation"}})
        self.assertEqual(result["kpis"]["initial_state"], result["baseline"]["kpis"]["initial_state"])
        self.assertEqual(result["kpis"]["initial_state"]["loads"], chosen)
        self.assertEqual(result["configuration"]["selection_context"]["point_id"], 7)
        for group in (result, result["baseline"]):
            controls = np.array([chosen]+[[b["control"] for b in row["boilers"]] for row in group["timesteps"]])
            self.assertLessEqual(float(np.abs(np.diff(controls, axis=0)).max()), .14000001)
            self.assertTrue(np.all((controls >= .12-1e-8) & (controls <= 1+1e-8)))
        self.assertEqual(result["baseline"]["strategy"], "economic_dispatch_pi")

    def test_deterministic_process_and_controller(self):
        demand = np.r_[np.full(8, 41.), np.full(14, 56.), np.full(8, 41.)]
        availability = np.ones((30, 3))
        first, _ = run_controller(demand, availability, "balanced", True)
        second, _ = run_controller(demand, availability, "balanced", True)
        self.assertEqual(first, second)

    def test_bad_initial_allocation_is_rejected(self):
        for loads in ([.5, .5], [.1, .5, .5], [.5, 1.1, .5], [.5, float("nan"), .5]):
            with self.assertRaises(ValueError):
                validate_configuration({"selected_loads": loads})

    def test_invalid_model_domain_is_reported_even_when_relief_recovers_pressure(self):
        state = plant.initial_state([.5]*3)
        state["header_mass_kg"] *= 1.6
        _, output = plant.step(state, [.5]*3, [1.]*3, 30.)
        self.assertEqual(output["status"], "model_invalid")
        self.assertIn("model_out_of_domain", output["events"])
        self.assertGreater(output["balance"]["vented_kg"], 0)

    def test_corrupt_artifact_falls_back_before_control_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory)/"corrupt.joblib"
            report = Path(directory)/"report.json"
            artifact.write_bytes(b"invalid model bytes")
            report.write_text(json.dumps({"engine_version": plant.ENGINE_VERSION, "selected_for_control": "ann",
                                         "eligibility": {"ann": {"passed": True}},
                                         "provenance": {"artifact_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()}}), encoding="utf-8")
            with patch.object(predictors, "ARTIFACT", artifact), patch.object(predictors, "REPORT", report):
                selected = predictors.resolve("ann")
                self.assertEqual(selected["actual"], "physics")
                self.assertTrue(selected["fallback"])

    def test_out_of_distribution_predictor_has_explicit_physical_fallback(self):
        if not predictors.ARTIFACT.exists():
            self.skipTest("Separate teaching predictor artifact not generated")
        state = plant.initial_state([.5]*3)
        state["boiler_energy_j"] *= 20
        expected, _ = plant.step(state, [.5]*3, [1.]*3, 40., plant.PREDICTOR_PARAMETERS, detailed=False)
        actual, _, information = predictors.step(state, [.5]*3, [1.]*3, 40., "ann")
        self.assertTrue(information["fallback"])
        self.assertEqual(information["reason"], "outside_training_envelope")
        np.testing.assert_allclose(actual["boiler_energy_j"], expected["boiler_energy_j"])

    def test_learned_models_use_the_same_conservative_transition(self):
        if not predictors.ARTIFACT.exists():
            self.skipTest("Separate teaching predictor artifact not generated")
        packet = predictors.bundle()
        state = plant.initial_state([.5, .6, .7])
        action, available, demand = np.array([.54, .59, .69]), np.ones(3), 40.
        nominal, _ = plant.step(state, action, available, demand, plant.PREDICTOR_PARAMETERS, detailed=False)
        x = plant.features(state, action, available, demand).reshape(1, -1)
        for name in ("linear", "ann"):
            residual = packet["y_scaler"].inverse_transform(packet["models"][name].predict(packet["x_scaler"].transform(x)))[0]
            expected_energy = nominal["boiler_energy_j"]+np.clip(residual, -.12, .12)*plant.energy_scale()
            expected, expected_output = plant.step(state, action, available, demand, plant.PREDICTOR_PARAMETERS, energy_override=expected_energy)
            actual, output, info = predictors.step(state, action, available, demand, name, packet)
            self.assertFalse(info["fallback"])
            np.testing.assert_allclose(actual["boiler_energy_j"], expected["boiler_energy_j"], rtol=1e-12)
            self.assertAlmostEqual(output["supply"], expected_output["supply"], places=9)
            self.assertLess(abs(expected_output["balance"]["energy_residual_mj"]), 1e-6)


class ApiTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user("api-test-operator", is_staff=True))

    def test_classroom_static_routes_do_not_shadow_api_or_expose_files(self):
        with tempfile.TemporaryDirectory() as directory:
            dist = Path(directory)
            (dist/"assets").mkdir()
            (dist/"index.html").write_text("<html>classroom</html>",encoding="utf-8")
            (dist/"v2.html").write_text("<html>operator</html>",encoding="utf-8")
            (dist/"assets"/"app.js").write_text("console.log('classroom')",encoding="utf-8")
            (dist/"favicon.svg").write_text("<svg/>",encoding="utf-8")
            with self.settings(FRONTEND_DIST=dist):
                # Since 2026-11-08 "/" opens the new interface and the original one stays at /legacy/.
                for endpoint,marker in [("/",b"operator"),("/v2/",b"operator"),("/legacy/",b"classroom")]:
                    result = self.client.get(endpoint)
                    self.assertEqual(result.status_code,200)
                    self.assertIn(marker,b"".join(result.streaming_content))
                    self.assertTrue(result.closed)
                for endpoint in ["/","/assets/app.js","/favicon.svg"]:
                    result = self.client.get(endpoint)
                    self.assertEqual(result.status_code,200)
                    # Exhaust Django's test-client streaming wrapper: it closes
                    # the file while preserving the enclosing test transaction.
                    # Calling close() directly fires connection-cleanup signals
                    # and invalidates MySQL's active TestCase transaction.
                    self.assertTrue(b"".join(result.streaming_content))
                    self.assertTrue(result.closed)
                self.assertEqual(self.client.get("/api/not-found/").status_code,404)
                self.assertIn(self.client.get("/assets/../../manage.py").status_code,[400,404])

    def test_bad_request(self):
        self.assertEqual(self.client.post("/api/simulate/", data="[]", content_type="application/json").status_code,400)
        self.assertEqual(self.client.get("/api/history/?source=unknown").status_code,400)

    def test_experiment_is_saved_and_replayable(self):
        from jobs import runtime, service
        from .experiment_service import run_experiment
        result = self.client.post("/api/simulate/", data=json.dumps({"horizon":30,"scenario":"steady","idempotency_key":"replay-test"}), content_type="application/json")
        self.assertEqual(result.status_code,202)
        self.assertEqual(Experiment.objects.count(),0)
        job = runtime.claim("test-lease")
        self.assertEqual(str(job.pk), result.json()["id"])
        service.finish(job.pk, "test-lease", "succeeded", run_experiment(job.configuration))
        payload = self.client.get(f"/api/jobs/{job.pk}/").json()["result"]
        self.assertIsNotNone(payload["experiment_id"])
        self.assertEqual(Experiment.objects.count(),1)
        replay = self.client.get(f"/api/experiments/{payload['experiment_id']}/").json()
        self.assertEqual(replay["timesteps"],payload["timesteps"])

    def test_history_sampling_preserves_source_type(self):
        payload = self.client.get("/api/history/?source=steamgen&limit=50").json()
        self.assertLessEqual(len(payload["rows"]),50)
        self.assertEqual(payload["source"],"steamgen")
        if payload["rows"]:
            self.assertEqual(payload["metadata"]["kind"],"simulation_benchmark")
