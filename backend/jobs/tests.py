import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from unittest import skipUnless
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from api.models import Experiment
from .models import Job, WorkerState
from . import runtime, service
from . import processes


class QueueTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("job-operator", is_staff=True)
        self.other = get_user_model().objects.create_user("other-operator", is_staff=True)
        self.viewer = get_user_model().objects.create_user("job-viewer")
        self.admin = get_user_model().objects.create_superuser("job-admin", "admin@example.invalid", "test-only")

    def submit(self, key="one", kind="optimization", config=None):
        return service.submit(self.owner, kind, config or {"demand": 46}, key)[0]

    def test_same_owner_key_reuses_task_but_different_payload_conflicts(self):
        first = self.submit()
        second, created = service.submit(self.owner, "optimization", {"demand": 46.0, "strategy": "balanced"}, "one")
        self.assertEqual(first.pk, second.pk)
        self.assertFalse(created)
        with self.assertRaises(service.JobError) as caught:
            self.submit(config={"demand": 47})
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(Job.objects.count(), 1)
        different, _ = service.submit(self.other, "optimization", {"demand": 47}, "one")
        self.assertNotEqual(first.pk, different.pk)

    @override_settings(JOB_QUEUE_LIMIT=1)
    def test_bounded_queue_and_idempotent_response_when_full(self):
        original = self.submit()
        self.assertEqual(self.submit().pk, original.pk)
        with self.assertRaises(service.JobError) as caught:
            self.submit("two")
        self.assertEqual(caught.exception.status, 429)
        service.cancel(self.owner, original.pk)
        self.assertEqual(self.submit("two").status, "queued")

    def test_validation_precedes_queued_work(self):
        for config in ({"horizon": 30.5}, {"seed": True}, {"sensor_profile": "degraded"}, {"controller_mode": "estimated_sequence", "predictor": "ann"}, {"unknown": 1}, {"demand_scale": float("nan")}):
            with self.assertRaises(service.JobError):
                self.submit(kind="simulation", config=config)
        self.assertFalse(Job.objects.exists())

    def test_viewer_anonymous_and_non_owner_cannot_mutate_jobs(self):
        self.assertEqual(self.client.post("/api/jobs/", data=json.dumps({"kind": "optimization", "configuration": {}, "idempotency_key": "anon"}), content_type="application/json").status_code, 401)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post("/api/jobs/", data=json.dumps({"kind": "optimization", "configuration": {}, "idempotency_key": "viewer"}), content_type="application/json").status_code, 403)
        job = self.submit()
        with self.assertRaises(service.JobError):
            service.cancel(self.other, job.pk)
        self.assertEqual(service.cancel(self.admin, job.pk).status, "cancelled")

    def test_list_hides_other_users_unfinished_tasks_and_never_embeds_result(self):
        job = self.submit()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f"/api/jobs/{job.pk}/").status_code, 404)
        self.client.force_login(self.owner)
        self.assertNotIn("result", self.client.get("/api/jobs/").json()["jobs"][0])
        self.assertEqual(self.client.get(f"/api/jobs/{job.pk}/").json()["status"], "queued")

    def test_retry_preserves_original_and_uses_new_idempotent_task(self):
        job = self.submit()
        service.cancel(self.owner, job.pk)
        job.refresh_from_db()
        retried, created = service.retry(self.owner, job, "retry-one")
        repeated, again = service.retry(self.owner, job, "retry-one")
        self.assertTrue(created)
        self.assertFalse(again)
        self.assertNotEqual(job.pk, retried.pk)
        self.assertEqual(retried.pk, repeated.pk)
        self.assertEqual(retried.retry_of_id, job.pk)
        self.assertEqual(Job.objects.get(pk=job.pk).status, "cancelled")

    def test_timeout_replay_does_not_requeue_and_retry_is_idempotent(self):
        job = self.submit()
        job.status, job.worker_token = "running", "lease"
        job.save()
        service.finish(job.pk, "lease", "timed_out", error={"code": "hard_timeout"})
        original_again = self.submit()
        self.assertEqual(original_again.status, "timed_out")
        self.assertEqual(Job.objects.count(), 1)
        retried, created = service.retry(self.owner, original_again, "timeout-retry")
        same_retry, duplicate = service.retry(self.owner, original_again, "timeout-retry")
        self.assertTrue(created)
        self.assertFalse(duplicate)
        self.assertEqual(retried.pk, same_retry.pk)
        self.assertEqual(Job.objects.filter(status="queued").count(), 1)

    def test_job_submission_requires_csrf_even_for_authenticated_operator(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        response = client.post("/api/jobs/", data=json.dumps({"kind": "optimization", "configuration": {}, "idempotency_key": "csrf"}), content_type="application/json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Job.objects.exists())

    def test_success_and_experiment_commit_exactly_once_and_old_lease_cannot_finish(self):
        job = self.submit(kind="simulation", config={"horizon": 30})
        job.status, job.worker_token = "running", "lease"
        job.save()
        result = {"configuration": job.configuration, "kpis": {}, "metadata": {}, "timesteps": []}
        self.assertFalse(service.finish(job.pk, "wrong", "succeeded", result))
        self.assertTrue(service.finish(job.pk, "lease", "succeeded", result))
        self.assertFalse(service.finish(job.pk, "lease", "succeeded", result))
        self.assertEqual(Experiment.objects.count(), 1)
        job.refresh_from_db()
        self.assertEqual(job.result["experiment_id"], job.experiment_id)
        self.assertEqual(job.experiment.result, job.result)

    def test_cancellation_wins_race_with_success_without_saving_experiment(self):
        job = self.submit(kind="simulation", config={"horizon": 30})
        job.status, job.worker_token = "running", "lease"
        job.save()
        service.cancel(self.owner, job.pk)
        service.finish(job.pk, "lease", "succeeded", {"configuration": {}, "kpis": {}, "metadata": {}, "timesteps": []})
        job.refresh_from_db()
        self.assertEqual(job.status, "cancelled")
        self.assertFalse(Experiment.objects.exists())

    def test_audit_failure_rolls_back_both_experiment_and_success(self):
        job = self.submit(kind="simulation", config={"horizon": 30})
        job.status, job.worker_token = "running", "lease"
        job.save()
        with patch("jobs.service.audit", side_effect=RuntimeError("audit failed")):
            with self.assertRaises(RuntimeError):
                service.finish(job.pk, "lease", "succeeded", {"configuration": {}, "kpis": {}, "metadata": {}, "timesteps": []})
        job.refresh_from_db()
        self.assertEqual(job.status, "running")
        self.assertFalse(Experiment.objects.exists())

    def test_recovery_marks_uncertain_run_interrupted_without_automatic_reexecution(self):
        job = self.submit()
        job.status, job.worker_token = "running", "dead-worker"
        job.save()
        runtime.recover("new-worker")
        job.refresh_from_db()
        self.assertEqual(job.status, "interrupted")
        self.assertIsNotNone(job.finished_at)
        self.assertIsNone(runtime.claim("new-worker"))


class ProcessTests(TransactionTestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("process-operator", is_staff=True)
        WorkerState.objects.get_or_create(pk=1)

    def claimed(self):
        service.submit(self.owner, "optimization", {"demand": 46}, "process")
        runtime.recover("test-worker")
        return runtime.claim("test-worker")

    def test_real_calculation_child_completes_and_records_result(self):
        job = self.claimed()
        runtime.execute(job, "test-worker")
        job.refresh_from_db()
        self.assertEqual(job.status, "succeeded", job.error)
        self.assertEqual(len(job.result["pareto"]), 13)
        self.assertIsNone(job.experiment_id)

    def test_hard_timeout_kills_child_and_has_terminal_record(self):
        job = self.claimed()
        job.timeout_seconds = 1
        job.save(update_fields=["timeout_seconds"])
        before = time.monotonic()
        runtime.execute(job, "test-worker", command_factory=lambda *_: [sys.executable, "-c", "import time; time.sleep(30)"])
        job.refresh_from_db()
        self.assertEqual(job.status, "timed_out", job.error)
        self.assertLess(time.monotonic() - before, 10)
        self.assertIsNone(job.child_pid)

    def test_child_crash_has_failed_record(self):
        job = self.claimed()
        runtime.execute(job, "test-worker", command_factory=lambda *_: [sys.executable, "-c", "raise SystemExit(9)"])
        job.refresh_from_db()
        self.assertEqual(job.status, "failed")
        self.assertEqual(job.error["code"], "calculation_failed")

    def test_worker_lock_prevents_second_owner(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(JOB_RUNTIME_DIR=directory):
            with runtime.WorkerLock():
                with self.assertRaises(runtime.AlreadyRunning):
                    with runtime.WorkerLock():
                        pass


@skipUnless(os.name == "nt", "Windows process containment regression")
class WindowsOwnershipTests(SimpleTestCase):
    def test_virtualenv_actual_interpreter_is_contained_before_it_runs(self):
        import ctypes
        from ctypes import wintypes
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "actual-pid.txt"
            script = "import os,time; from pathlib import Path; Path(" + repr(str(marker)) + ").write_text(str(os.getpid())); time.sleep(30)"
            process, protection = processes.spawn_owned([sys.executable, "-c", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + 10
                while not marker.is_file() and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertTrue(marker.is_file(), "contained interpreter did not start")
                actual_pid = int(marker.read_text())
                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                kernel.OpenProcess.restype = wintypes.HANDLE
                kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
                kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                kernel.CloseHandle.argtypes = [wintypes.HANDLE]
                handle = kernel.OpenProcess(0x00101000, False, actual_pid)
                self.assertTrue(handle)
                try:
                    contained = wintypes.BOOL()
                    self.assertTrue(kernel.IsProcessInJob(handle, protection.handle, ctypes.byref(contained)))
                    self.assertTrue(contained.value, "actual interpreter escaped its owner's Job Object")
                    processes.terminate(process, protection)
                    self.assertEqual(kernel.WaitForSingleObject(handle, 5000), 0, "actual interpreter remained alive")
                finally:
                    kernel.CloseHandle(handle)
            finally:
                processes.terminate(process, protection)

    def assert_failed_start_reaped(self, failure_target):
        captured = []
        original = subprocess.Popen
        def capture(*args, **kwargs):
            process = original(*args, **kwargs)
            captured.append(process)
            return process
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "should-not-run.txt"
            script = "from pathlib import Path; Path(" + repr(str(marker)) + ").write_text('unexpected'); import time; time.sleep(30)"
            with patch("jobs.processes.subprocess.Popen", side_effect=capture), patch(failure_target, side_effect=RuntimeError("injected startup failure")):
                with self.assertRaisesRegex(RuntimeError, "injected startup failure"):
                    processes.spawn_owned([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(len(captured), 1)
            self.assertIsNotNone(captured[0].poll(), "failed startup left a suspended process")
            self.assertFalse(marker.exists(), "child executed before containment was established")

    def test_job_assignment_failure_kills_suspended_child(self):
        self.assert_failed_start_reaped("jobs.processes.ChildLifetime")

    def test_resume_failure_kills_suspended_child(self):
        self.assert_failed_start_reaped("jobs.processes.resume_owned_process")
