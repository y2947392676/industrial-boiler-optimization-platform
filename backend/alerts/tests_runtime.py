import json
from pathlib import Path
import tempfile
from unittest.mock import patch
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from django.test import SimpleTestCase, override_settings
from . import runtime


class MonitorRuntimeTests(SimpleTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.override = override_settings(OPERATIONS_RUNTIME_DIR=self.folder)
        self.override.enable()
        self.addCleanup(self.override.disable)
        forecast_check = patch("forecasting.monitor.evaluate_due", return_value={})
        forecast_check.start()
        self.addCleanup(forecast_check.stop)

    def test_missing_stale_or_other_database_status_is_not_ready(self):
        self.assertEqual(runtime.monitor_snapshot()["status"], "unavailable")
        runtime.write_state("ready")
        self.assertEqual(runtime.monitor_snapshot()["status"], "ready")
        value = json.loads(runtime.state_path().read_text())
        value["heartbeat_at"] = (datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()
        runtime.state_path().write_text(json.dumps(value))
        self.assertEqual(runtime.monitor_snapshot()["status"], "unavailable")
        runtime.write_state("ready")
        value = json.loads(runtime.state_path().read_text())
        value["database_identity"] = "other"
        runtime.state_path().write_text(json.dumps(value))
        self.assertEqual(runtime.monitor_snapshot()["status"], "unavailable")

    def test_engine_failure_visible_and_following_success_recovers(self):
        with patch("alerts.engine.evaluate_pending", side_effect=RuntimeError("private diagnostic")), patch("alerts.engine.evaluate_stale"):
            self.assertFalse(runtime.evaluate_once())
        state = runtime.monitor_snapshot()
        self.assertEqual(state["status"], "degraded")
        self.assertNotIn("private diagnostic", json.dumps(state))
        with patch("alerts.engine.evaluate_pending", return_value={}), patch("alerts.engine.evaluate_stale", return_value={}):
            self.assertTrue(runtime.evaluate_once())
        self.assertEqual(runtime.monitor_snapshot()["status"], "ready")

    def test_only_one_monitor_can_own_local_runtime(self):
        with runtime.monitor_lock():
            with self.assertRaisesRegex(ValueError, "service_lock_active"):
                with runtime.monitor_lock():
                    self.fail("A second monitor acquired the same lock")

    def test_distinct_database_monitors_keep_separate_heartbeats(self):
        runtime.write_state("ready")
        main_path = runtime.state_path()
        with patch("alerts.runtime.identity", return_value="another-database"):
            self.assertNotEqual(runtime.state_path(), main_path)
            self.assertEqual(runtime.monitor_snapshot()["status"], "unavailable")
            runtime.write_state("degraded", "evaluation_failed")
        self.assertEqual(runtime.monitor_snapshot()["status"], "ready")

    def test_restore_rejects_an_independently_running_monitor(self):
        from operations.backup import _assert_stopped
        with runtime.monitor_lock(), patch("operations.backup.socket.socket") as probe, patch("jobs.runtime.WorkerLock", return_value=nullcontext()):
            probe.return_value.__enter__.return_value.connect_ex.return_value = 1
            with self.assertRaisesRegex(ValueError, "service_lock_active"):
                with _assert_stopped(None):
                    self.fail("Restore was allowed while the warning monitor held its lock")

    def test_restore_rejects_an_independently_running_trainer(self):
        from operations.backup import _assert_stopped
        from forecasting.runtime import trainer_lock
        with trainer_lock(), patch("operations.backup.socket.socket") as probe, patch("jobs.runtime.WorkerLock", return_value=nullcontext()):
            probe.return_value.__enter__.return_value.connect_ex.return_value = 1
            with self.assertRaisesRegex(ValueError, "service_lock_active"):
                with _assert_stopped(None):
                    self.fail("Restore was allowed while a model trainer held its lock")
