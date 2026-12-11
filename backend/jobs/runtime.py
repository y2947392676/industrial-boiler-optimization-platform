import hashlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone
from .models import Job, WorkerState
from .service import audit, finish, queue_lock
from .processes import spawn_owned, terminate
from operations.database_identity import database_identity

logger = logging.getLogger(__name__)


class AlreadyRunning(RuntimeError):
    pass


class WorkerLock:
    def __enter__(self):
        db_name = database_identity(settings.DATABASES["default"])
        digest = hashlib.sha256(db_name.encode()).hexdigest()[:20]
        directory = Path(getattr(settings, "JOB_RUNTIME_DIR", Path(settings.BASE_DIR).parent / "tmp" / "jobs"))
        directory.mkdir(parents=True, exist_ok=True)
        self.file = (directory / ("worker-" + digest + ".lock")).open("a+b")
        self.file.seek(0)
        self.file.write(b"0")
        self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise AlreadyRunning("a worker already owns this database")
        return self

    def __exit__(self, *_):
        self.file.close()


def heartbeat(token, status="running"):
    WorkerState.objects.filter(pk=1, token=token).update(heartbeat_at=timezone.now(), status=status)


def health_snapshot():
    state = WorkerState.objects.filter(pk=1).first()
    age = (timezone.now() - state.heartbeat_at).total_seconds() if state and state.heartbeat_at else None
    status = "ready" if state and state.status == "running" and age is not None and age < 10 else "unavailable"
    return {"status": status, "heartbeat_at": state.heartbeat_at.isoformat() if state and state.heartbeat_at else None,
            "worker_pid": state.pid if state else None,
            "queue": {key: Job.objects.filter(status=key).count() for key in ("queued", "running", "failed")}}


def recover(token):
    """Call only while holding the OS lock. Never silently re-run unknown work."""
    with transaction.atomic():
        queue_lock()
        for job in Job.objects.filter(status="running").select_related("owner"):
            job.status = "cancelled" if job.cancel_requested else "interrupted"
            job.error = None if job.cancel_requested else {"code": "worker_restarted", "message": "The worker stopped before this calculation was committed. Retry explicitly."}
            job.finished_at, job.child_pid = timezone.now(), None
            job.save(update_fields=["status", "error", "finished_at", "child_pid"])
            audit(job.owner, "job." + job.status, job, {"reason": "worker_recovery"})
        WorkerState.objects.filter(pk=1).update(token=token, pid=os.getpid(), status="running", heartbeat_at=timezone.now())


def claim(token):
    with transaction.atomic():
        queue_lock()
        job = Job.objects.filter(status="queued", cancel_requested=False).select_related("owner").first()
        if job:
            job.status, job.started_at, job.worker_token = "running", timezone.now(), token
            job.save(update_fields=["status", "started_at", "worker_token"])
            audit(job.owner, "job.started", job)
        return job


def execute(job, token, command_factory=None):
    process = protection = None
    try:
        with tempfile.TemporaryDirectory(prefix="steamlab-job-") as directory:
            directory = Path(directory)
            request_path, result_path = directory / "request.json", directory / "result.json"
            request_path.write_text(json.dumps({"kind": job.kind, "configuration": job.configuration}, allow_nan=False), encoding="utf-8")
            command = command_factory(request_path, result_path) if command_factory else [sys.executable, "-m", "jobs.compute", str(request_path), str(result_path)]
            environment = os.environ.copy()
            environment.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
            environment.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
            with (directory / "stderr.log").open("wb") as stderr:
                process, protection = spawn_owned(command, cwd=settings.BASE_DIR, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr)
                Job.objects.filter(pk=job.pk, status="running", worker_token=token).update(child_pid=process.pid)
                request_path.with_suffix(".ready").touch()
                deadline = time.monotonic() + job.timeout_seconds
                while process.poll() is None:
                    close_old_connections()
                    heartbeat(token)
                    current = Job.objects.only("status", "cancel_requested", "worker_token").get(pk=job.pk)
                    if current.cancel_requested or current.status != "running" or current.worker_token != token:
                        terminate(process, protection)
                        finish(job.pk, token, "cancelled")
                        return
                    if time.monotonic() >= deadline:
                        terminate(process, protection)
                        finish(job.pk, token, "timed_out", error={"code": "hard_timeout", "message": f"Calculation exceeded {job.timeout_seconds} seconds and its process was terminated."})
                        return
                    time.sleep(.2)
                if process.returncode != 0:
                    stderr.flush()
                    diagnostic = (directory / "stderr.log").read_bytes()[-8000:].decode("utf-8", errors="replace")
                    logger.error("Calculation %s exited %s: %s", job.pk, process.returncode, diagnostic)
                    # Detailed failure is recorded in the worker log, never exposed as an API traceback.
                    finish(job.pk, token, "failed", error={"code": "calculation_failed", "message": f"Calculation process exited with code {process.returncode}."})
                    return
            if not result_path.is_file() or result_path.stat().st_size > 32 * 1024 * 1024:
                raise ValueError("missing or oversized calculation result")
            result = json.loads(result_path.read_text(encoding="utf-8"), parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite calculation result")))
            finish(job.pk, token, "succeeded", result=result)
    except (KeyboardInterrupt, SystemExit):
        if process:
            terminate(process, protection)
        finish(job.pk, token, "interrupted", error={"code": "worker_stopped", "message": "Worker stopped; retry this calculation explicitly."})
        raise
    except Exception as exc:
        logger.exception("Calculation worker failed for job %s", job.pk)
        if process:
            terminate(process, protection)
        finish(job.pk, token, "failed", error={"code": "worker_error", "message": "Calculation could not be committed: " + type(exc).__name__})
    finally:
        if protection:
            protection.close()


def run_worker(*, once=False, idle_seconds=.5):
    token = str(uuid.uuid4())
    with WorkerLock():
        recover(token)
        try:
            while True:
                close_old_connections()
                heartbeat(token)
                job = claim(token)
                if job:
                    execute(job, token)
                if once:
                    return
                if job is None:
                    time.sleep(idle_seconds)
        finally:
            heartbeat(token, "stopped")
