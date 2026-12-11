"""End-to-end worker death/cancel/restart proof against a throwaway SQLite DB.

Run: .venv/Scripts/python.exe backend/jobs/process_probe.py --output tmp/jobs-process-proof.json
Never uses the application's configured database or existing worker/server.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def alive(pid):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, pid)
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 258
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def wait_for(predicate, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = predicate()
        if result:
            return result
        time.sleep(.05)
    raise AssertionError("process probe timed out waiting for its condition")


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--output", required=True)
    output = Path(args.parse_args().output).resolve()
    checks = []
    processes = []
    with tempfile.TemporaryDirectory(prefix="steamlab-jobs-test-") as raw:
        directory = Path(raw).resolve()
        database = directory / "isolated.sqlite3"
        assert database.parent == directory and directory.name.startswith("steamlab-jobs-test-")
        os.environ["BOILER_DATABASE_PATH"] = str(database)
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
        import django
        django.setup()
        from django.conf import settings
        from django.core.management import call_command
        from django.contrib.auth import get_user_model
        from django.db import connections
        from api.models import Experiment
        from jobs.models import Job
        from jobs import service
        assert Path(settings.DATABASES["default"]["NAME"]).resolve() == database
        call_command("migrate", verbosity=0, interactive=False)
        owner = get_user_model().objects.create_user("isolated-worker-probe", is_staff=True)

        def launch():
            proc = subprocess.Popen([sys.executable, str(BACKEND / "manage.py"), "runworker", "--once"], cwd=BACKEND,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=os.environ.copy(),
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            processes.append(proc)
            return proc

        def running(job):
            job.refresh_from_db()
            return job.child_pid if job.status == "running" and job.child_pid else None

        def completed(proc):
            _, stderr = proc.communicate(timeout=60)
            assert proc.returncode == 0, stderr.decode(errors="replace")[-2000:]

        try:
            first, _ = service.submit(owner, "simulation", {"horizon": 120, "controller_mode": "estimated_sequence", "predictor": "physics"}, "kill-parent")
            second, _ = service.submit(owner, "optimization", {"demand": 44}, "after-restart")
            worker = launch()
            child = wait_for(lambda: running(first))
            competitor = launch()
            _, error = competitor.communicate(timeout=10)
            assert competitor.returncode != 0 and b"already owns" in error
            checks.append("second worker cannot claim the same database")
            worker.kill()
            worker.wait(timeout=10)
            wait_for(lambda: not alive(child), 10)
            checks.append("killing worker terminates its actual calculation child")
            completed(launch())
            first.refresh_from_db()
            second.refresh_from_db()
            assert first.status == "interrupted" and second.status == "succeeded"
            assert Experiment.objects.count() == 0
            checks.append("restart marks uncommitted run interrupted and processes the next queued job")

            cancelling, _ = service.submit(owner, "simulation", {"horizon": 120, "controller_mode": "estimated_sequence", "predictor": "physics"}, "cancel-running")
            worker = launch()
            child = wait_for(lambda: running(cancelling))
            service.cancel(owner, cancelling.pk)
            completed(worker)
            cancelling.refresh_from_db()
            assert cancelling.status == "cancelled" and not alive(child) and not Experiment.objects.exists()
            checks.append("cancelling running calculation kills child and stores no experiment")

            timeout, _ = service.submit(owner, "simulation", {"horizon": 120, "controller_mode": "estimated_sequence", "predictor": "physics"}, "timeout-real")
            timeout.timeout_seconds = 1
            timeout.save(update_fields=["timeout_seconds"])
            completed(launch())
            timeout.refresh_from_db()
            assert timeout.status == "timed_out" and not Experiment.objects.exists()
            checks.append("hard timeout terminates actual calculation with durable timed_out status")

            success, _ = service.submit(owner, "simulation", {"horizon": 30, "scenario": "steady", "predictor": "physics"}, "successful-experiment")
            completed(launch())
            success.refresh_from_db()
            assert success.status == "succeeded", success.error
            assert success.experiment_id and Experiment.objects.count() == 1
            assert success.result == success.experiment.result
            repeated, created = service.submit(owner, "simulation", {"horizon": 30, "scenario": "steady", "predictor": "physics"}, "successful-experiment")
            assert repeated.pk == success.pk and not created
            completed(launch())
            assert Experiment.objects.count() == 1
            checks.append("success atomically persists one experiment and idempotent replay never reruns it")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps({"status": "passed", "isolated_database": True, "checks": checks, "experimental_records": 1}, indent=2), encoding="utf-8")
            print(json.dumps({"status": "passed", "checks": len(checks), "report": str(output)}))
        finally:
            for proc in processes:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)
                if proc.stderr:
                    proc.stderr.close()
            connections.close_all()


if __name__ == "__main__":
    main()
