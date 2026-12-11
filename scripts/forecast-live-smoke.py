"""Exercise automatic training and prediction monitoring in an isolated database.

Uses synthetic measurements, actual ingestion views and independent supervised
processes. Never connects a device, changes the main database or sends messages.
"""
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/research/2026-10-10/forecasting/live-smoke.json"


def run():
    proof = {"scope": "Synthetic inputs and isolated temporary SQLite; real supervised trainer and monitor", "checks": {}, "production_modified": False}
    started = time.monotonic()
    (ROOT / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="forecast-smoke-", dir=ROOT / "tmp") as directory:
        folder = Path(directory).resolve()
        assert folder.parent == (ROOT / "tmp").resolve()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        os.environ.update(BOILER_DATABASE_PATH=str(folder / "isolated.sqlite3"), BOILER_RUNTIME_DIR=str(folder / "run"),
                          BOILER_JOB_RUNTIME_DIR=str(folder / "jobs"), BOILER_BACKUP_DIR=str(folder / "backups"),
                          BOILER_PORT=str(port), BOILER_SECRET_KEY=secrets.token_urlsafe(64), DJANGO_SETTINGS_MODULE="config.settings")
        sys.path.insert(0, str(ROOT / "backend"))
        import django
        django.setup()
        from django.core.management import call_command
        from django.db import connections
        from django.test import Client
        from forecasting.models import ForecastTask, ForecastRun, ModelVersion, ForecastEpisode
        from industrial.models import DataSource, Asset, MeasurementPoint
        from jobs.processes import spawn_owned, terminate
        from forecasting.runtime import trainer_snapshot
        from alerts.runtime import monitor_snapshot
        assert connections["default"].vendor == "sqlite"
        call_command("migrate", interactive=False, verbosity=0, stdout=io.StringIO())
        admin, guest = Client(enforce_csrf_checks=True), Client(enforce_csrf_checks=True)
        def post(path, payload):
            token = admin.get("/api/ops/session/").json()["csrf_token"]
            response = admin.post(path, json.dumps(payload), content_type="application/json", HTTP_X_CSRFTOKEN=token)
            assert response.status_code in (200, 201, 202), (path, response.status_code, response.content[:300])
            return response.json()
        post("/api/ops/setup/", {"username": "forecast_smoke_owner", "password": secrets.token_urlsafe(32)})
        secret = secrets.token_urlsafe(32)
        source = DataSource.objects.create(key="forecast-smoke", name="Synthetic integration source", nature="live", token_hash=hashlib.sha256(secret.encode()).hexdigest())
        asset = Asset.objects.create(source=source, key="synthetic-unit", name="Synthetic equipment")
        point = MeasurementPoint.objects.create(source=source, asset=asset, key="synthetic-signal", name="Synthetic signal", unit="test-unit")
        base = datetime.now(timezone.utc) - timedelta(seconds=500)
        def ingest(key, values, start):
            records = [{"point_key": point.key, "quality": "good", "value": value,
                        "observed_at": (base + timedelta(seconds=start + index)).isoformat()} for index, value in enumerate(values)]
            response = guest.post(f"/api/industrial/ingest/{source.key}/", json.dumps({"records": records}), content_type="application/json",
                                  HTTP_AUTHORIZATION="Bearer " + secret, HTTP_IDEMPOTENCY_KEY=key)
            assert response.status_code == 201, (response.status_code, response.content[:200])
        ingest("training-input", [20 + 0.05 * math.sin(index / 25) for index in range(480)], 0)
        task_data = post("/api/forecasting/tasks/", {"source_key": source.key, "point_key": point.key,
                         "name": "Synthetic automatic forecast", "horizon_samples": 12, "window_samples": 480,
                         "check_interval_seconds": 5, "min_consecutive": 1, "anomaly_quantile": 0.99})
        task_id = task_data["id"]
        process = protection = None
        with (folder / "services.log").open("w", encoding="utf-8") as stream:
            process, protection = spawn_owned([sys.executable, "-m", "operations.supervisor"], cwd=ROOT / "backend", env=os.environ.copy(),
                                               stdin=subprocess.DEVNULL, stdout=stream, stderr=stream, text=True)
            def wait(predicate, label, timeout=90):
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    assert process.poll() is None, "isolated_supervisor_exited"
                    if predicate():
                        proof["checks"][label] = True
                        return
                    time.sleep(0.2)
                raise AssertionError("timeout_" + label)
            try:
                wait(lambda: trainer_snapshot()["status"] in ("ready", "running") and monitor_snapshot()["status"] == "ready", "independent_services_ready")
                wait(lambda: ModelVersion.objects.filter(task_id=task_id).exists(), "automatic_training_completed")
                wait(lambda: any(len(values) == 12 for values in ForecastRun.objects.filter(task_id=task_id, model__isnull=False).values_list('forecast', flat=True)), "automatic_future_prediction_saved")
                before = ForecastRun.objects.filter(task_id=task_id).count()
                trained_models = ModelVersion.objects.filter(task_id=task_id).count()
                screen = admin.get(f"/api/forecasting/screen/?source={source.key}&point={point.key}")
                assert screen.status_code == 200
                assert source.key not in json.dumps(guest.get("/api/forecasting/summary/").json())
                assert guest.get(f"/api/forecasting/tasks/{task_id}/").status_code == 404
                proof["checks"]["anonymous_live_data_isolated"] = True
                ingest("new-deviation", [80.0], 480)
                wait(lambda: ForecastEpisode.objects.filter(task_id=task_id, condition_active=True).exists(), "new_ingested_value_triggers_prediction_anomaly")
                episode = ForecastEpisode.objects.filter(task_id=task_id, condition_active=True).first()
                assert episode.point_id == point.pk and episode.source_id == source.pk and episode.asset_id == asset.pk
                proof["checks"]["anomaly_has_source_equipment_point"] = True
                ingest("normal-return", [20 + 0.05 * math.sin(index / 25) for index in range(481, 501)], 481)
                wait(lambda: not ForecastEpisode.objects.filter(pk=episode.pk, condition_active=True).exists(), "new_data_records_anomaly_recovery")
                assert ModelVersion.objects.filter(task_id=task_id).count() == trained_models
                assert ForecastRun.objects.filter(task_id=task_id).count() > before
                assert all(run.model_id for run in ForecastRun.objects.filter(task_id=task_id, status__in=("normal", "anomaly")))
                proof["checks"]["monitor_predicts_without_retraining"] = True
                proof["checks"]["checks_retain_model_version"] = True
                proof["model_algorithms"] = list(ModelVersion.objects.filter(task_id=task_id).values_list("algorithm", flat=True))
                proof["runs"] = ForecastRun.objects.filter(task_id=task_id).count()
                proof["status"] = "passed"
            finally:
                (folder / "run/stop.request").write_text("stop", encoding="utf-8")
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    terminate(process, protection)
                if protection:
                    protection.close()
                connections.close_all()
                logging.shutdown()
        proof["checks"]["owned_processes_stopped"] = process.poll() is not None
    proof["checks"]["isolated_database_cleaned"] = not folder.exists()
    proof["elapsed_seconds"] = round(time.monotonic() - started, 3)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    run()
