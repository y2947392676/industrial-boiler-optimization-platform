"""Independent warning monitor; calculation jobs cannot block its polling loop."""
import hashlib
import json
import logging
import os
from pathlib import Path
import signal
import threading
from datetime import datetime, timezone
from django.conf import settings
from django.db import close_old_connections
from operations.database_identity import database_identity
from operations.runtime_lock import exclusive_lock
from operations.state_file import write_json_atomic

LOG = logging.getLogger("operations.alert_monitor")


def identity():
    return hashlib.sha256(database_identity(settings.DATABASES["default"]).encode()).hexdigest()


def monitor_lock():
    return exclusive_lock(Path(settings.OPERATIONS_RUNTIME_DIR) / ("alerts-"+identity()[:20]+".lock"))


def state_path():
    return Path(settings.OPERATIONS_RUNTIME_DIR) / ("alerts-status-"+identity()[:20]+".json")


def write_state(status, error_code=None):
    destination = state_path()
    value = {"status": status, "heartbeat_at": datetime.now(timezone.utc).isoformat(),
             "database_identity": identity(), "pid": os.getpid(), "error_code": error_code}
    return write_json_atomic(destination, value)


def monitor_snapshot():
    unavailable = {"status": "unavailable", "heartbeat_at": None}
    try:
        path = state_path()
        if path.stat().st_size > 8192:
            return unavailable
        value = json.loads(path.read_text(encoding="utf-8"))
        timestamp = datetime.fromisoformat(value["heartbeat_at"])
        age = (datetime.now(timezone.utc)-timestamp).total_seconds()
        if value.get("database_identity") != identity() or not 0 <= age < 15:
            return unavailable
        return {"status": value["status"] if value["status"] in ("ready", "degraded") else "unavailable",
                "heartbeat_at": value["heartbeat_at"], "error_code": value.get("error_code")}
    except (OSError, ValueError, TypeError, KeyError):
        return unavailable


def evaluate_once():
    from .engine import evaluate_pending, evaluate_stale
    from forecasting.monitor import evaluate_due
    close_old_connections()
    try:
        evaluate_pending(batch_size=2000)
        evaluate_stale()
        evaluate_due()
        write_state("ready")
        return True
    except Exception as error:
        # State and public health never contain submitted values or SQL errors.
        database_code = error.args[0] if error.args and isinstance(error.args[0], int) else None
        LOG.error("warning_monitor_cycle_failed type=%s database_code=%s", type(error).__name__, database_code)
        write_state("degraded", "evaluation_failed")
        return False
    finally:
        close_old_connections()


def run_monitor(*, once=False, interval_seconds=2):
    if not 0.5 <= interval_seconds <= 60:
        raise ValueError("monitor_interval_out_of_range")
    stopped = threading.Event()
    def stop(*_):
        stopped.set()
    previous = {name: signal.signal(name, stop) for name in (signal.SIGINT, signal.SIGTERM)}
    try:
        with monitor_lock():
            write_state("starting")
            try:
                while not stopped.is_set():
                    evaluate_once()
                    if once:
                        break
                    stopped.wait(interval_seconds)
            finally:
                write_state("stopped")
    finally:
        for name, handler in previous.items():
            signal.signal(name, handler)

