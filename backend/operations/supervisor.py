"""Small loopback-only supervisor. Child process death triggers bounded backoff."""
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import threading
from datetime import datetime, timezone
from .logging import JsonFormatter
from .runtime_lock import exclusive_lock
from .state_file import write_json_atomic
from jobs.processes import spawn_owned, terminate


def capture_output(process, path):
    """Drain child output continuously into bounded rotating structured logs."""
    sink = RotatingFileHandler(path, maxBytes=3*1024*1024, backupCount=4, encoding="utf-8")
    sink.setFormatter(JsonFormatter())
    logger = logging.Logger("operations.child", logging.INFO)
    logger.addHandler(sink)
    try:
        for line in iter(lambda: process.stdout.readline(65536), ""):
            logger.info(line.rstrip())
    finally:
        process.stdout.close()
        sink.close()


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    from django.conf import settings
    from .database_identity import database_label
    root = Path(__file__).resolve().parents[2]
    runtime = Path(os.environ.get("BOILER_RUNTIME_DIR", str(root/"tmp"/"run"))).resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(runtime/"supervisor.jsonl", maxBytes=3*1024*1024, backupCount=4, encoding="utf-8")
    handler.setFormatter(JsonFormatter())
    log = logging.getLogger("operations.supervisor")
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    stopping = False
    services = {name: {"command": command, "process": None, "protection": None, "capture": None, "restarts": 0, "next_start": 0., "started": None} for name, command in (("web", "serve_local"), ("worker", "runworker"), ("alerts", "run_alert_monitor"), ("trainer", "run_forecast_trainer"), ("assistant", "run_assistant"))}
    def stop_signal(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, stop_signal)
    signal.signal(signal.SIGINT, stop_signal)
    def state(status):
        value = {"project": str(root), "database": database_label(settings.DATABASES["default"]), "port": int(os.environ.get("BOILER_PORT", "8000")), "pid": os.getpid(), "status": status, "updated_at": datetime.now(timezone.utc).isoformat(),
                 "services": {name: {"pid": item["process"].pid if item["process"] else None, "status": "running" if item["process"] and item["process"].poll() is None else "stopped", "restart_count": item["restarts"], "started_at": item["started"]} for name, item in services.items()}}
        write_json_atomic(runtime/"supervisor.json", value)
    with exclusive_lock(runtime/"supervisor.lock"):
        (runtime/"stop.request").unlink(missing_ok=True)
        try:
            while not stopping and not (runtime/"stop.request").exists():
                for name, item in services.items():
                    process = item["process"]
                    if process and process.poll() is not None:
                        item["restarts"] += 1
                        item["next_start"] = time.monotonic()+min(30, 2**min(item["restarts"], 5))
                        log.warning("child_exited", extra={"service": name, "pid": process.pid, "exit_code": process.returncode, "restart_count": item["restarts"]})
                        if item["protection"]:
                            item["protection"].close()
                            item["protection"] = None
                        if item["capture"]:
                            item["capture"].join(timeout=2)
                            item["capture"] = None
                        item["process"] = None
                    if item["process"] is None and time.monotonic() >= item["next_start"]:
                        environment = os.environ.copy()
                        environment["PYTHONUNBUFFERED"] = "1"
                        environment["BOILER_SERVICE_NAME"] = name
                        item["process"], item["protection"] = spawn_owned([sys.executable, str(root/"backend"/"manage.py"), item["command"]], cwd=root, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
                        item["capture"] = threading.Thread(target=capture_output, args=(item["process"], runtime/(name+".stderr.log")), daemon=True)
                        item["capture"].start()
                        item["started"] = datetime.now(timezone.utc).isoformat()
                        log.info("child_started", extra={"service": name, "pid": item["process"].pid, "restart_count": item["restarts"]})
                state("running")
                time.sleep(1)
        finally:
            for name, item in services.items():
                process = item["process"]
                if process and process.poll() is None:
                    terminate(process, item["protection"])
                log.info("child_stopped", extra={"service": name, "pid": process.pid if process else None})
                if item["protection"]:
                    item["protection"].close()
                if item["capture"]:
                    item["capture"].join(timeout=2)
            state("stopped")
            (runtime/"stop.request").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
