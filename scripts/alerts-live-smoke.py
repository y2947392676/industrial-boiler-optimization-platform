"""Reproducible monitor-process smoke test with synthetic input and isolated SQLite.

No web listener, production credentials, MySQL database or real device is used.
The child is the actual run_alert_monitor management command. Requests use the
Django test client through production middleware, CSRF and HTTP view functions.
"""
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "research" / "2026-10-09" / "alerts" / "live-smoke.json"


def require(condition, name):
    if not condition:
        raise AssertionError(name)


def run():
    started = time.monotonic()
    evidence = {"checked_at": datetime.now(timezone.utc).isoformat(), "status": "running",
                "database": "isolated temporary SQLite", "data_nature": "synthetic integration test",
                "http_transport": "Django test Client; production middleware and views; no TCP listener",
                "monitor": "independent run_alert_monitor process", "production_modified": False, "checks": {}}
    process = None
    with tempfile.TemporaryDirectory(prefix="boiler-alert-monitor-smoke-") as directory:
        folder = Path(directory)
        os.environ.update({"BOILER_DATABASE_PATH": str(folder / "smoke.sqlite3"),
                           "BOILER_RUNTIME_DIR": str(folder / "runtime"),
                           "BOILER_JOB_RUNTIME_DIR": str(folder / "jobs"),
                           "BOILER_BACKUP_DIR": str(folder / "backups"),
                           "BOILER_SECRET_KEY": secrets.token_urlsafe(64),
                           "DJANGO_SETTINGS_MODULE": "config.settings"})
        sys.path.insert(0, str(ROOT / "backend"))
        import django
        django.setup()
        from django.core.management import call_command
        from django.db import connections
        from django.test import Client
        from alerts.models import AlertAction, AlertEpisode, WarningRule
        from alerts.runtime import monitor_snapshot
        from industrial.models import Asset, DataSource, MeasurementPoint, Observation

        require(connections["default"].vendor == "sqlite", "isolated_database_required")
        require(Path(connections["default"].settings_dict["NAME"]).resolve().parent == folder.resolve(), "database_path_isolation")
        call_command("migrate", interactive=False, verbosity=0, stdout=io.StringIO())
        authenticated = Client(enforce_csrf_checks=True)
        anonymous = Client(enforce_csrf_checks=True)

        def post(client, path, payload):
            csrf = client.get("/api/ops/session/").json()["csrf_token"]
            return client.post(path, json.dumps(payload), content_type="application/json", HTTP_X_CSRFTOKEN=csrf, REMOTE_ADDR="127.0.0.1")

        def poll(condition, label, timeout=20):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if process is not None and process.poll() is not None:
                    raise AssertionError("independent_monitor_exited")
                if condition():
                    return
                time.sleep(0.15)
            raise AssertionError("timeout_" + label)

        try:
            require(authenticated.get("/api/ops/session/").json()["setup_required"], "empty_bootstrap")
            bootstrap = post(authenticated, "/api/ops/setup/", {"username": "isolated_smoke_admin", "password": secrets.token_urlsafe(32)})
            require(bootstrap.status_code == 201, "bootstrap_http_created")
            require(bootstrap.json()["user"]["role"] == "admin", "bootstrap_session_role")
            evidence["checks"]["bootstrap_session_csrf"] = True

            token = secrets.token_urlsafe(48)
            source = DataSource.objects.create(key="isolated-live-smoke", name="Synthetic live API test", nature="live", token_hash=hashlib.sha256(token.encode()).hexdigest())
            asset = Asset.objects.create(source=source, key="test-equipment", name="Synthetic test equipment")
            point = MeasurementPoint.objects.create(source=source, asset=asset, key="test-signal", name="Synthetic signal", unit="test-unit")
            creation = post(authenticated, "/api/alerts/rules/", {"source_key": source.key, "point_key": point.key,
                "name": "Synthetic consecutive upper threshold", "kind": "above", "threshold": 10,
                "clear_threshold": 9, "min_consecutive": 3, "severity": "warning"})
            require(creation.status_code == 201, "rule_http_create")
            rule_id = creation.json()["id"]

            def ingest(key, rows):
                response = anonymous.post(f"/api/industrial/ingest/{source.key}/", json.dumps({"records": rows}), content_type="application/json",
                                          HTTP_AUTHORIZATION="Bearer " + token, HTTP_IDEMPOTENCY_KEY=key)
                require(response.status_code == 201, "ingest_http_created")
                require(response.json()["rows_created"] == len(rows), "ingest_rows_created")

            def record(value, at):
                return {"point_key": point.key, "value": value, "quality": "good", "observed_at": at.isoformat()}

            base = datetime.now(timezone.utc) - timedelta(seconds=10)
            ingest("smoke-first-two", [record(11, base), record(12, base + timedelta(seconds=1))])
            require(not AlertEpisode.objects.exists(), "ingest_does_not_require_synchronous_scan")
            with (folder / "monitor-output.log").open("w", encoding="utf-8") as log:
                process = subprocess.Popen([sys.executable, str(ROOT / "backend" / "manage.py"), "run_alert_monitor", "--interval", "0.5"],
                                           cwd=str(ROOT), env=os.environ.copy(), stdout=log, stderr=log,
                                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                poll(lambda: monitor_snapshot()["status"] == "ready", "monitor_ready")
                poll(lambda: WarningRule.objects.get(pk=rule_id).candidate_count == 2, "two_samples_processed")
                require(not AlertEpisode.objects.exists(), "consecutive_debounce")
                evidence["checks"]["independent_monitor_heartbeat"] = True
                evidence["checks"]["two_samples_do_not_trigger_three_sample_rule"] = True

                ingest("smoke-third", [record(13, base + timedelta(seconds=2))])
                poll(lambda: AlertEpisode.objects.filter(rule_id=rule_id, condition_active=True).exists(), "threshold_episode_created")
                episode = AlertEpisode.objects.get(rule_id=rule_id)
                require(episode.source_id == source.pk and episode.asset_id == asset.pk and episode.point_id == point.pk, "source_asset_point_location")
                require(episode.scope == "live", "episode_live_scope")
                require(episode.evidence["confirmed_equipment_fault"] is False, "no_claim_of_confirmed_fault")
                evidence["checks"]["ingest_to_background_threshold_episode"] = True
                evidence["checks"]["source_asset_point_evidence"] = True

                guest_summary = anonymous.get("/api/alerts/summary/").json()
                require(guest_summary["counts"]["total"] == 0 and guest_summary["scopes"]["live"] is None, "guest_summary_private")
                require(anonymous.get("/api/alerts/episodes/").json()["total"] == 0, "guest_list_private")
                require(anonymous.get(f"/api/alerts/episodes/{episode.pk}/").status_code == 404, "guest_detail_private")
                require(source.key not in json.dumps(guest_summary), "guest_catalog_private")
                evidence["checks"]["anonymous_live_isolation"] = True

                action_path = f"/api/alerts/episodes/{episode.pk}/actions/"
                require(authenticated.post(action_path, json.dumps({"action": "acknowledge", "expected_revision": episode.revision}), content_type="application/json").status_code == 403,
                        "ack_without_csrf_rejected")
                acknowledged = post(authenticated, action_path, {"action": "acknowledge", "note": "Synthetic integration check", "expected_revision": episode.revision})
                require(acknowledged.status_code == 200, "ack_http_succeeds")
                require(acknowledged.json()["condition_active"] and acknowledged.json()["acknowledged"], "ack_is_not_recovery")
                evidence["checks"]["acknowledgement_keeps_condition_active"] = True
                evidence["checks"]["csrf_enforced"] = True

                ingest("smoke-hysteresis", [record(9.5, base + timedelta(seconds=3))])
                hysteresis_id = Observation.objects.order_by("-id").values_list("id", flat=True).first()
                poll(lambda: WarningRule.objects.get(pk=rule_id).last_processed_id >= hysteresis_id, "hysteresis_sample_processed")
                require(AlertEpisode.objects.get(pk=episode.pk).condition_active, "hysteresis_holds_active")
                evidence["checks"]["recovery_hysteresis"] = True

                ingest("smoke-recovery", [record(8.5, datetime.now(timezone.utc))])
                poll(lambda: not AlertEpisode.objects.get(pk=episode.pk).condition_active, "threshold_recovery")
                episode.refresh_from_db()
                require(episode.acknowledged and episode.recovered_position["value"] == 8.5, "recovery_keeps_ack_and_observation")
                require(AlertAction.objects.filter(episode=episode, action="recovered").count() == 1, "one_recovery_action")
                evidence["checks"]["fresh_observation_clears_in_background"] = True

                stale_creation = post(authenticated, "/api/alerts/rules/", {"source_key": source.key, "point_key": point.key,
                    "name": "Synthetic one second timeout", "kind": "stale", "threshold": 1, "min_consecutive": 1})
                require(stale_creation.status_code == 201, "stale_rule_created")
                stale_id = stale_creation.json()["id"]
                poll(lambda: AlertEpisode.objects.filter(rule_id=stale_id, condition_active=True).exists(), "freshness_timeout")
                evidence["checks"]["live_freshness_timeout_without_open_page"] = True
                stale_episode = AlertEpisode.objects.get(rule_id=stale_id)
                ingest("smoke-freshness-recovery", [record(8, datetime.now(timezone.utc))])
                poll(lambda: not AlertEpisode.objects.get(pk=stale_episode.pk).condition_active, "freshness_recovery")
                evidence["checks"]["fresh_timestamp_clears_timeout"] = True

                evidence["observations_created"] = Observation.objects.count()
                evidence["threshold_episode_count"] = AlertEpisode.objects.filter(rule_id=rule_id).count()
                evidence["checks"]["single_threshold_episode_without_duplicates"] = evidence["threshold_episode_count"] == 1
                require(evidence["checks"]["single_threshold_episode_without_duplicates"], "episode_deduplication")
                evidence["status"] = "passed"
                evidence["elapsed_seconds"] = round(time.monotonic() - started, 3)
                # On Windows terminate is required to stop the hidden child;
                # no other process or project service is targeted.
                process.terminate()
                process.wait(timeout=8)
                evidence["checks"]["monitor_child_stopped"] = process.poll() is not None
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=8)
            connections.close_all()
            # Django's rotating file handler otherwise keeps the temporary
            # directory open on Windows after DB and child cleanup.
            logging.shutdown()
    evidence["checks"]["temporary_database_removed"] = not folder.exists()
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": evidence["status"], "checks": len(evidence["checks"]),
                      "elapsed_seconds": evidence["elapsed_seconds"], "evidence": str(EVIDENCE)}, ensure_ascii=False))


if __name__ == "__main__":
    run()
