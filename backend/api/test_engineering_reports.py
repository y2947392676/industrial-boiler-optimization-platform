import hashlib
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from django.test import SimpleTestCase, TestCase
from . import engineering_reports, experiment_service
from .models import Experiment


class ReportTrustTests(SimpleTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.source = self.root / "model.py"
        self.source.write_text("version = 1", encoding="utf-8")
        self.path = self.root / "report.json"

    def tearDown(self):
        self.directory.cleanup()

    def write_report(self, **changes):
        report = {"status": "completed", "provenance": {"source_sha256": {"model.py": hashlib.sha256(self.source.read_bytes()).hexdigest()}}, "checks": [{"id": "balance", "status": "passed", "observed": 0}]}
        report.update(changes)
        self.path.write_text(json.dumps(report), encoding="utf-8")

    def test_report_becomes_stale_when_model_changes(self):
        self.write_report()
        self.assertEqual(engineering_reports.read_verified_report(self.path, self.root)["status"], "ready")
        self.source.write_text("version = 2", encoding="utf-8")
        result = engineering_reports.read_verified_report(self.path, self.root)
        self.assertEqual(result["status"], "stale")
        self.assertIsNone(result["data"])

    def test_missing_unfingerprinted_and_nonfinite_evidence_fail_closed(self):
        self.assertEqual(engineering_reports.read_verified_report(self.path, self.root)["status"], "missing")
        for payload in ("[]", "{broken", '{"value":NaN}', '{"value":1e999}', '{"status":"completed"}', '{"provenance":null}'):
            self.path.write_text(payload, encoding="utf-8")
            self.assertEqual(engineering_reports.read_verified_report(self.path, self.root)["status"], "failed")

    def test_report_cannot_reference_an_outside_project_file(self):
        self.write_report(provenance={"source_sha256": {"../outside.py": "0" * 64}})
        result = engineering_reports.read_verified_report(self.path, self.root)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["reason"], "invalid_report")

    def test_stale_component_does_not_keep_old_comparison_numbers(self):
        ready = {"status": "ready", "data": {"status": "completed", "comparisons": [{"metric": 123}], "checks": []}, "sha256": "a" * 64}
        stale = {"status": "stale", "data": None, "reason": "source_mismatch", "sha256": "b" * 64}
        with patch.object(engineering_reports, "read_verified_report", side_effect=[ready, stale]):
            payload = engineering_reports.engineering_report()
        self.assertEqual(payload["status"], "stale")
        self.assertFalse(payload["source_hashes_valid"])
        self.assertEqual(payload["comparisons"], [])
        self.assertEqual(payload["checks"], [])

    def test_adapter_keeps_distinct_cases_and_per_boiler_estimation_errors(self):
        rows = [{"case_id": case, "scenario": "surge", "sensor_profile": profile, "measurement_mode": "estimated", "controller": "blocked_mpc", "status": "completed", "kpis": {"fuel_kg": 123, "observer_storage_mae_mj": [11, 22, 33], "pressure_min": 8.4, "constraint_violations": 2, "final_state": {"header_mass_kg": 5432}, "solver_fallbacks": 1, "measurement_fallback_steps": 4}}
                for case, profile in (("surge_nominal", "nominal"), ("surge_degraded", "degraded"))]
        rows.append({**rows[0], "status": "failed"})
        actual = engineering_reports.control_comparisons({"rows": rows})
        self.assertEqual([r["case_id"] for r in actual[:2]], ["surge_nominal", "surge_degraded"])
        self.assertEqual(actual[0]["metrics"]["boiler_2_energy_mae_mj"], 22)
        self.assertNotIn("energy_estimate_mae_mj", actual[0]["metrics"])
        self.assertEqual(actual[0]["metrics"]["fallback_steps"], 5)
        self.assertEqual(actual[0]["metrics"]["final_header_mass_kg"], 5432)
        self.assertIsNone(actual[2]["metrics"]["fuel_kg"])


class EngineeringApiTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user("engineering-test-operator", is_staff=True))

    def test_read_only_evidence_endpoint_does_not_create_experiments(self):
        with patch.object(engineering_reports, "REPORTS", {"thermal": Path("__missing_thermal__"), "control": Path("__missing_control__")}):
            result = self.client.get("/api/engineering/")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["status"], "missing")
        self.assertEqual(Experiment.objects.count(), 0)
        self.assertEqual(self.client.post("/api/engineering/", data="{}", content_type="application/json").status_code, 405)

    def test_invalid_modes_do_not_fall_back_silently(self):
        for payload in ({"controller_mode": "unknown"}, {"sensor_profile": "degraded"}, {"controller_mode": "estimated_sequence", "predictor": "ann"}, {"controller_mode": "estimated_sequence", "sensor_profile": "unknown"}):
            payload["idempotency_key"] = "invalid-mode-test"
            result = self.client.post("/api/simulate/", data=json.dumps(payload), content_type="application/json")
            self.assertEqual(result.status_code, 400)
        self.assertEqual(Experiment.objects.count(), 0)

    def test_standard_mode_routes_to_existing_engine_without_algorithm_changes(self):
        result = {"configuration": {"predictor": "ann"}, "sentinel": [1, 2, 3]}
        config = {"predictor": "ann", "controller_mode": "standard"}
        with patch.object(experiment_service.engine, "simulate", return_value=result) as simulate:
            actual = experiment_service.run_experiment(config)
        simulate.assert_called_once_with(config)
        self.assertEqual(actual["sentinel"], [1, 2, 3])
        self.assertEqual(actual["configuration"]["predictor"], "ann")
        self.assertEqual(actual["configuration"]["controller_mode"], "standard")

    def test_measured_run_persists_and_replays_original_evidence(self):
        from jobs import runtime, service
        config = {"controller_mode": "estimated_sequence", "sensor_profile": "degraded", "predictor": "physics", "scenario": "surge", "horizon": 30, "seed": 42, "selected_loads": [.7, .65, .6]}
        result = self.client.post("/api/simulate/", data=json.dumps({**config, "idempotency_key": "measured-replay-test"}), content_type="application/json")
        self.assertEqual(result.status_code, 202)
        job = runtime.claim("measured-test-lease")
        self.assertEqual(str(job.pk), result.json()["id"])
        service.finish(job.pk, "measured-test-lease", "succeeded", experiment_service.run_experiment(job.configuration))
        result = self.client.get(f"/api/jobs/{job.pk}/").json()["result"]
        self.assertEqual(result["configuration"]["sensor_profile"], "degraded")
        self.assertEqual(result["metadata"]["predictor"]["actual"], "physics")
        self.assertFalse(result["metadata"]["ann_in_control"])
        self.assertIsNone(result["metadata"]["predictor"]["report_sha256"])
        self.assertEqual(result["kpis"]["initial_state"], result["baseline"]["kpis"]["initial_state"])
        self.assertGreater(result["kpis"]["measurement_fallback_steps"], 0)
        for current, baseline in zip(result["timesteps"], result["baseline"]["timesteps"]):
            self.assertEqual(current["measurement"]["control_state_step"], current["minute"] - 1)
            self.assertEqual([p["quality"] for p in current["measurement"]["received_packets"]], [p["quality"] for p in baseline["measurement"]["received_packets"]])
        replay = self.client.get(f'/api/experiments/{result["experiment_id"]}/').json()
        self.assertIn("created_at", replay)
        replay.pop("created_at")
        self.assertEqual(replay, result)
        self.assertEqual(Experiment.objects.count(), 1)
