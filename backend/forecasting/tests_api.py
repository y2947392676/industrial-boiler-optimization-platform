"""Permission, configuration and source-position checks on isolated fixtures."""
import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from industrial.models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation
from operations.models import AuditEvent
from .models import ForecastTask, ForecastRun, ModelVersion, TrainingJob, ForecastEpisode


class ForecastApiTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = get_user_model().objects.create_user("forecast-admin", is_superuser=True)
        self.operator = get_user_model().objects.create_user("forecast-operator", is_staff=True)
        self.viewer = get_user_model().objects.create_user("forecast-viewer")
        self.source = DataSource.objects.create(key="public-history", name="Public historical record", nature="public_measured", metadata={"sampling_interval_s": 5})
        self.live = DataSource.objects.create(key="private-factory", name="Private factory", nature="live", token_hash="SECRET-SHOULD-NEVER-BE-PUBLIC")
        self.asset = Asset.objects.create(source=self.source, key="boiler", name="Historical boiler")
        self.live_asset = Asset.objects.create(source=self.live, key="boiler", name="Live boiler")
        self.point = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key="feed", name="Feed water", unit="unknown")
        self.live_point = MeasurementPoint.objects.create(source=self.live, asset=self.live_asset, key="pressure", name="Pressure", unit="bar")
        self.task = ForecastTask.objects.create(point=self.point, name="Predict feed water")
        self.live_task = ForecastTask.objects.create(point=self.live_point, name="Predict private pressure")
        self.batch = ImportBatch.objects.create(source=self.source, idempotency_key="fixture", payload_sha256="0" * 64, method="fixture")
        self.live_batch = ImportBatch.objects.create(source=self.live, idempotency_key="fixture", payload_sha256="1" * 64, method="fixture")
        self.patch_monitor = patch("alerts.runtime.monitor_snapshot", return_value={"status": "ready", "heartbeat_at": None, "error_code": None})
        self.patch_monitor.start()
        self.addCleanup(self.patch_monitor.stop)

    def test_saved_episode_detail_has_same_source_permissions_as_list(self):
        def event(task):
            run = ForecastRun.objects.create(task=task, status="anomalous", scope="live" if task == self.live_task else "historical", data_position={"sample_index": 125}, actual=11.25, predicted=10, residual=1.25, threshold=.5, anomalous=True)
            return ForecastEpisode.objects.create(task=task, source=task.point.source, asset=task.point.asset, point=task.point, trigger_run=run, last_run=run)
        public, private = event(self.task), event(self.live_task)
        url = lambda row: f"/api/forecasting/episodes/{row.pk}/"
        response = self.client.get(url(public))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["trigger_run"]["actual"], 11.25)
        self.assertEqual(response.json()["trigger_position"]["sample_index"], 125)
        denied = self.client.get(url(private))
        self.assertEqual(denied.status_code, 404)
        self.assertNotIn(self.live.name, denied.content.decode())
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(url(private)).status_code, 200)
        self.viewer.is_active = False
        self.viewer.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(url(private)).status_code, 404)
        self.assertEqual(self.client.get("/api/forecasting/episodes/999999/").status_code, 404)

    def post(self, path, payload, csrf=True):
        headers = {}
        if csrf:
            headers["HTTP_X_CSRFTOKEN"] = self.client.get("/api/ops/session/").json()["csrf_token"]
        return self.client.post(path, json.dumps(payload), content_type="application/json", **headers)

    def observation(self, point=None, **values):
        point = point or self.point
        arguments = {"point": point, "batch": self.live_batch if point == self.live_point else self.batch,
                     "identity": "s:1", "sample_index": 1, "raw_time": "2022-01-01 00:00:00", "value": 2, "quality": "good"}
        arguments.update(values)
        return Observation.objects.create(**arguments)

    def create_payload(self, **overrides):
        values = {"name": "New task", "source_key": self.source.key, "point_key": self.point.key,
                  "window_samples": 1000, "horizon_samples": 12, "check_interval_seconds": 30}
        values.update(overrides)
        return values

    def test_guest_lists_and_direct_ids_do_not_disclose_live_source(self):
        for path in ("summary/", "tasks/", "runs/", "episodes/", "screen/"):
            response = self.client.get("/api/forecasting/" + path)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertNotIn(self.live.key, response.content.decode())
            self.assertNotIn(self.live.name, response.content.decode())
            self.assertNotIn("SECRET-SHOULD-NEVER-BE-PUBLIC", response.content.decode())
        self.assertEqual(self.client.get(f"/api/forecasting/tasks/{self.live_task.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/forecasting/screen/?source={self.live.key}").status_code, 404)

    def test_active_viewer_can_read_live_but_cannot_configure(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(f"/api/forecasting/tasks/{self.live_task.pk}/").status_code, 200)
        self.assertEqual(self.client.get(f"/api/forecasting/screen/?source={self.live.key}").status_code, 200)
        self.assertEqual(self.post("/api/forecasting/tasks/", self.create_payload()).status_code, 403)

    def test_inactive_user_does_not_gain_live_access(self):
        self.viewer.is_active = False
        self.viewer.save(update_fields=["is_active"])
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(f"/api/forecasting/tasks/{self.live_task.pk}/").status_code, 404)

    def test_mutations_require_admin_and_csrf(self):
        self.assertEqual(self.post("/api/forecasting/tasks/", self.create_payload()).status_code, 401)
        self.client.force_login(self.operator)
        self.assertEqual(self.post("/api/forecasting/tasks/", self.create_payload()).status_code, 403)
        self.assertEqual(self.post(f"/api/forecasting/tasks/{self.task.pk}/train/", {"expected_revision": 1}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.post("/api/forecasting/tasks/", self.create_payload(), csrf=False).status_code, 403)

    def test_admin_can_create_task_for_existing_point_and_audit_is_recorded(self):
        self.client.force_login(self.admin)
        response = self.post("/api/forecasting/tasks/", self.create_payload())
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["point_key"], self.point.key)
        self.assertEqual(response.json()["horizon_samples"], 12)
        self.assertTrue(AuditEvent.objects.filter(action="forecast.task.create").exists())

    def test_cross_source_and_unknown_points_are_rejected(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.post("/api/forecasting/tasks/", self.create_payload(point_key=self.live_point.key)).status_code, 400)
        invalid = MeasurementPoint.objects.create(source=self.source, asset=self.live_asset, key="wrong", name="Wrong", unit="unknown")
        self.assertEqual(self.post("/api/forecasting/tasks/", self.create_payload(point_key=invalid.key)).status_code, 400)

    def test_configuration_is_bounded_and_strict(self):
        self.client.force_login(self.admin)
        for values in ({"window_samples": True}, {"window_samples": -1}, {"horizon_samples": 0}, {"horizon_samples": 10**10},
                       {"check_interval_seconds": 0}, {"enabled": 1}, {"name": ""}, {"name": "x" * 201},
                       {"unexpected": 1}, {"source_key": []}, {"expected_revision": 1},
                       {"anomaly_quantile": True}, {"anomaly_quantile": float("nan")}, {"anomaly_quantile": float("inf")}, {"anomaly_quantile": 10**400}):
            with self.subTest(values=values):
                self.assertEqual(self.post("/api/forecasting/tasks/", self.create_payload(**values)).status_code, 400)
        self.assertEqual(self.post("/api/forecasting/tasks/", []).status_code, 400)
        self.assertEqual(self.post("/api/forecasting/tasks/", self.create_payload(name="x" * 33000)).status_code, 413)

    def test_revision_conflict_prevents_overwriting_newer_configuration(self):
        self.client.force_login(self.admin)
        path = f"/api/forecasting/tasks/{self.task.pk}/"
        response = self.post(path, {"enabled": False, "expected_revision": 1})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["revision"], 2)
        self.assertEqual(self.post(path, {"name": "Stale overwrite", "expected_revision": 1}).status_code, 409)
        self.task.refresh_from_db()
        self.assertFalse(self.task.enabled)
        self.assertNotEqual(self.task.name, "Stale overwrite")

    def make_model_and_run(self, task=None):
        task = task or self.task
        model = ModelVersion.objects.create(task=task, revision=task.revision, algorithm="persistence", threshold=1,
                                           configuration={"horizon_samples": task.horizon_samples}, report={"time_ordered": True},
                                           interval_widths=[1] * task.horizon_samples)
        task.current_model = model
        task.last_observation_id = 123
        task.save(update_fields=["current_model", "last_observation_id"])
        run = ForecastRun.objects.create(task=task, model=model, status="normal", scope="historical" if task == self.task else "live",
                                         forecast=[{"step": 1, "predicted": 2, "lower": 1, "upper": 3}], data_position={"sample_index": 9})
        return model, run

    def test_model_configuration_change_invalidates_prediction_but_preserves_history_and_cursor(self):
        model, run = self.make_model_and_run()
        TrainingJob.objects.create(task=self.task, revision=1, status="queued")
        self.client.force_login(self.admin)
        response = self.post(f"/api/forecasting/tasks/{self.task.pk}/", {"horizon_samples": 6, "expected_revision": 1})
        self.assertEqual(response.status_code, 200, response.content)
        self.task.refresh_from_db()
        self.assertIsNone(self.task.current_model_id)
        self.assertEqual(self.task.last_observation_id, 123)
        self.assertEqual(self.task.revision, 2)
        self.assertEqual(TrainingJob.objects.filter(task=self.task, revision=1).get().status, "superseded")
        self.assertTrue(TrainingJob.objects.filter(task=self.task, revision=2, status="queued").exists())
        self.assertTrue(ModelVersion.objects.filter(pk=model.pk).exists())
        self.assertTrue(ForecastRun.objects.filter(pk=run.pk).exists())
        self.assertFalse(response.json()["latest_run"]["is_current_model"])
        self.assertIsNone(self.client.get(f"/api/forecasting/screen/?source={self.source.key}").json()["forecast"])

    def test_task_point_is_immutable_and_cannot_reuse_model_for_another_source(self):
        self.client.force_login(self.admin)
        response = self.post(f"/api/forecasting/tasks/{self.task.pk}/", {"source_key": self.live.key, "point_key": self.live_point.key, "expected_revision": 1})
        self.assertEqual(response.status_code, 409)
        self.task.refresh_from_db()
        self.assertEqual(self.task.point_id, self.point.pk)

    def test_saved_prediction_remains_separate_from_latest_empty_check(self):
        model, saved = self.make_model_and_run()
        empty = ForecastRun.objects.create(task=self.task, model=model, status="data_gap", scope="historical", data_position={"sample_index": 10})
        detail = self.client.get(f"/api/forecasting/tasks/{self.task.pk}/").json()
        self.assertEqual(detail["latest_run"]["id"], empty.pk)
        self.assertEqual(detail["latest_run"]["forecast"], [])
        self.assertEqual(detail["latest_forecast_run"]["id"], saved.pk)
        screen = self.client.get(f"/api/forecasting/screen/?source={self.source.key}").json()
        self.assertEqual(screen["forecast"]["id"], saved.pk)
        self.assertEqual(screen["tasks"][0]["latest_run"]["id"], empty.pk)

    def test_saved_prediction_is_absent_after_configuration_change_even_if_old_forecast_exists(self):
        self.make_model_and_run()
        self.task.current_model = None
        self.task.revision = 2
        self.task.save(update_fields=["current_model", "revision"])
        detail = self.client.get(f"/api/forecasting/tasks/{self.task.pk}/").json()
        self.assertIsNone(detail["latest_forecast_run"])
        self.assertFalse(detail["latest_run"]["is_current_model"])

    def test_live_forecast_history_and_episodes_are_hidden_by_task_and_source(self):
        _, run = self.make_model_and_run(self.live_task)
        ForecastEpisode.objects.create(task=self.live_task, source=self.live, asset=self.live_asset, point=self.live_point,
                                       trigger_run=run, last_run=run, evidence={"private": "PRIVATE-LIVE-EVIDENCE"})
        for path in (f"runs/?task={self.live_task.pk}", f"episodes/?task={self.live_task.pk}"):
            response = self.client.get("/api/forecasting/" + path)
            self.assertEqual(response.json()["total"], 0)
            self.assertNotIn("PRIVATE-LIVE-EVIDENCE", response.content.decode())

    def test_source_scoped_counts_do_not_include_other_sources(self):
        _, run = self.make_model_and_run(self.live_task)
        ForecastEpisode.objects.create(task=self.live_task, source=self.live, asset=self.live_asset, point=self.live_point,
                                       trigger_run=run, last_run=run)
        self.client.force_login(self.viewer)
        data = self.client.get(f"/api/forecasting/screen/?source={self.source.key}").json()
        self.assertEqual(data["counts"]["tasks"], 1)
        self.assertEqual(data["counts"]["forecast_alerts"]["total"], 0)

    def test_episode_recovery_evidence_preserves_different_model_and_threshold(self):
        first_model, trigger = self.make_model_and_run()
        trigger.actual, trigger.predicted, trigger.residual, trigger.threshold, trigger.status = 5, 2, 3, 1, "anomaly"
        trigger.save()
        second_model = ModelVersion.objects.create(task=self.task, revision=2, algorithm="ridge", threshold=4)
        recovery = ForecastRun.objects.create(task=self.task, model=second_model, status="normal", scope="historical", actual=5,
                                             predicted=4, residual=1, threshold=4, data_position={"sample_index": 10})
        episode = ForecastEpisode.objects.create(task=self.task, source=self.source, asset=self.asset, point=self.point,
                                                trigger_run=trigger, last_run=recovery, recovered_run=recovery, condition_active=False)
        data = self.client.get(f"/api/forecasting/episodes/?task={self.task.pk}").json()["episodes"][0]
        self.assertEqual(data["id"], episode.pk)
        self.assertEqual(data["trigger_run"]["model_id"], first_model.pk)
        self.assertEqual(data["trigger_run"]["residual"], 3)
        self.assertEqual(data["trigger_run"]["threshold"], 1)
        self.assertEqual(data["recovered_run"]["model_id"], second_model.pk)
        self.assertEqual(data["recovered_run"]["model_revision"], 2)
        self.assertEqual(data["recovered_run"]["threshold"], 4)
        self.assertFalse(data["diagnosis_confirmed"])
        self.assertEqual(data["recovery_semantics"], "prediction_residual_within_model_threshold")

    def test_paused_source_training_returns_explicit_conflict_without_queueing(self):
        self.source.enabled = False
        self.source.save(update_fields=["enabled"])
        self.client.force_login(self.admin)
        response = self.post(f"/api/forecasting/tasks/{self.task.pk}/train/", {"expected_revision": 1})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "source_paused")
        self.assertFalse(TrainingJob.objects.filter(task=self.task).exists())

    def test_training_request_queues_instead_of_training_in_http(self):
        self.client.force_login(self.admin)
        path = f"/api/forecasting/tasks/{self.task.pk}/train/"
        response = self.post(path, {"expected_revision": 1})
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.json()["train_status"], "queued")
        response = self.post(path, {"expected_revision": response.json()["revision"]})
        self.assertEqual(response.status_code, 409, response.content)

    def test_screen_historical_position_is_not_live_health(self):
        self.observation(identity="s:8", sample_index=8, raw_time="2022-01-01 00:00:40", value=8)
        self.observation(identity="s:4", sample_index=4, raw_time="2022-01-01 00:00:20", value=4)
        data = self.client.get(f"/api/forecasting/screen/?source={self.source.key}&point={self.point.key}").json()
        self.assertEqual(data["source"]["nature"], "public_measured")
        self.assertEqual(data["source"]["sample_interval_seconds"], 5)
        self.assertEqual(data["freshness"]["status"], "historical")
        self.assertIsNone(data["freshness"]["age_seconds"])
        self.assertEqual(data["points"][0]["latest_observation"]["sample_index"], 8)
        self.assertEqual([item["sample_index"] for item in data["series"]], [4, 8])
        self.assertNotIn("healthy", json.dumps(data))

    def test_live_freshness_uses_source_timestamp_and_late_receipt_does_not_make_it_online(self):
        self.client.force_login(self.viewer)
        now = timezone.now()
        self.observation(self.live_point, identity="t:newer", sample_index=8, observed_at=now - timedelta(minutes=5), value=8)
        self.observation(self.live_point, identity="t:late", sample_index=2, observed_at=now - timedelta(days=1), value=2)
        data = self.client.get(f"/api/forecasting/screen/?source={self.live.key}").json()
        self.assertEqual(data["freshness"]["status"], "stale")
        self.assertEqual(data["points"][0]["latest_observation"]["value"], 8)
        self.assertGreater(data["freshness"]["age_seconds"], 290)

    def test_no_data_and_paused_sources_have_explicit_states(self):
        data = self.client.get(f"/api/forecasting/screen/?source={self.source.key}").json()
        self.assertEqual(data["freshness"]["status"], "no_data")
        self.source.enabled = False
        self.source.save(update_fields=["enabled"])
        self.observation()
        data = self.client.get(f"/api/forecasting/screen/?source={self.source.key}").json()
        self.assertEqual(data["freshness"]["status"], "paused")

    def test_future_live_source_time_is_clock_skew_not_fresh(self):
        self.client.force_login(self.viewer)
        self.observation(self.live_point, observed_at=timezone.now() + timedelta(minutes=2))
        data = self.client.get(f"/api/forecasting/screen/?source={self.live.key}").json()
        self.assertEqual(data["freshness"]["status"], "clock_skew")
        self.assertLess(data["freshness"]["age_seconds"], -100)

    def test_chart_and_card_counts_are_bounded(self):
        Observation.objects.bulk_create([Observation(point=self.point, batch=self.batch, identity=f"s:{i}", sample_index=i, value=i, quality="good") for i in range(240)])
        data = self.client.get(f"/api/forecasting/screen/?source={self.source.key}").json()
        self.assertEqual(len(data["series"]), 200)
        self.assertEqual(data["series"][0]["sample_index"], 40)
        self.assertEqual(data["series"][-1]["sample_index"], 239)

    def test_invalid_queries_are_rejected(self):
        for query in ("limit=0", "limit=201", "offset=-1", "limit=bad", "offset=1000001"):
            self.assertEqual(self.client.get("/api/forecasting/tasks/?" + query).status_code, 400)
        self.assertEqual(self.client.get("/api/forecasting/screen/?source=missing").status_code, 404)
        self.assertEqual(self.client.get("/api/forecasting/screen/?source=").status_code, 400)
        self.assertEqual(self.client.get(f"/api/forecasting/screen/?source={self.source.key}&point=unknown").status_code, 404)

    def test_database_failure_is_fixed_error_code_not_raw_driver_message(self):
        from django.db import OperationalError
        with patch("forecasting.views._visible_sources", side_effect=OperationalError("private-db-password")):
            response = self.client.get("/api/forecasting/screen/")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private-db-password", response.content.decode())

