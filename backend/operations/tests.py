import json
import sqlite3
import tempfile
from pathlib import Path
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, SimpleTestCase, override_settings
from .audit import record_event
from .backup import create_backup, restore_backup, validate_backup
from .models import AuditEvent
from .views import set_role


class AccessTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)

    def token(self):
        return self.client.get("/api/ops/session/").json()["csrf_token"]

    def post(self, path, data, token=None, **extra):
        return self.client.post(path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=token or self.token(), **extra)

    def admin(self):
        user = get_user_model().objects.create_user(username="admin", password="NoReusedSecret2026!", is_staff=True, is_superuser=True)
        self.client.force_login(user)
        return user

    def test_initial_setup_requires_csrf_and_loopback_and_is_single_use(self):
        data = {"username": "site_owner", "password": "Strong-Diverse-42!"}
        self.assertTrue(self.client.get("/api/ops/session/").json()["setup_required"])
        self.assertEqual(self.client.post("/api/ops/setup/", json.dumps(data), content_type="application/json").status_code, 403)
        self.assertEqual(self.post("/api/ops/setup/", data, REMOTE_ADDR="192.0.2.10").status_code, 403)
        response = self.post("/api/ops/setup/", data, REMOTE_ADDR="127.0.0.1")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["user"]["role"], "admin")
        self.assertEqual(self.post("/api/ops/setup/", data, REMOTE_ADDR="127.0.0.1").status_code, 409)
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(AuditEvent.objects.get().action, "account.bootstrap")

    def test_anonymous_read_write_denied_and_viewer_cannot_run(self):
        self.assertEqual(self.client.get("/api/experiments/").status_code, 200)
        self.assertEqual(self.post("/api/simulate/", {}).status_code, 401)
        user = get_user_model().objects.create_user("reader", password="Meaningful-Pass!13")
        self.client.force_login(user)
        self.assertEqual(self.post("/api/jobs/", {"kind": "simulation"}).status_code, 403)
        self.assertEqual(self.client.get("/api/ops/audit/").status_code, 403)

    def test_login_logout_rotation_and_csrf_origin(self):
        get_user_model().objects.create_user("engineer", password="Meaningful-Pass!13", is_staff=True)
        old = self.token()
        response = self.post("/api/ops/login/", {"username": "engineer", "password": "Meaningful-Pass!13"}, token=old)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["role"], "operator")
        self.assertEqual(self.post("/api/ops/logout/", {}, token=old).status_code, 403)
        self.assertEqual(self.post("/api/ops/logout/", {}, HTTP_ORIGIN="http://evil.invalid").status_code, 403)
        self.assertIsNone(self.post("/api/ops/logout/", {}).json()["user"])

    def test_last_admin_cannot_be_disabled_or_demoted(self):
        user = self.admin()
        self.assertEqual(self.post(f"/api/ops/users/{user.pk}/", {"is_active": False}).status_code, 409)
        self.assertEqual(self.post(f"/api/ops/users/{user.pk}/", {"role": "viewer"}).status_code, 409)

    def test_role_changes_take_effect_and_disabled_sessions_revoked(self):
        self.admin()
        result = self.post("/api/ops/users/", {"username": "operator2", "password": "Meaningful-Pass!13", "role": "operator"})
        self.assertEqual(result.status_code, 201)
        identity = result.json()["id"]
        other = Client()
        other.force_login(get_user_model().objects.get(pk=identity))
        self.assertEqual(other.get("/api/ops/session/").json()["user"]["role"], "operator")
        self.assertEqual(self.post(f"/api/ops/users/{identity}/", {"is_active": False}).status_code, 200)
        self.assertIsNone(other.get("/api/ops/session/").json()["user"])

    def test_audit_is_admin_read_only_and_secrets_redacted(self):
        user = self.admin()
        record_event(user, "test", "record", {"password": "do-not-save", "nested": {"csrf_token": "hidden", "safe": 5}})
        row = self.client.get("/api/ops/audit/").json()["events"][0]
        self.assertEqual(row["actor"], "admin")
        self.assertEqual(row["details"]["password"], "[redacted]")
        self.assertEqual(row["details"]["nested"]["safe"], 5)
        self.assertEqual(self.post("/api/ops/audit/", {"action": "forged"}).status_code, 405)

    def test_login_rate_limit_and_no_password_logging(self):
        for _ in range(10):
            self.assertEqual(self.post("/api/ops/login/", {"username": "nobody", "password": "not_a_real_password"}).status_code, 401)
        self.assertEqual(self.post("/api/ops/login/", {"username": "nobody", "password": "not_a_real_password"}).status_code, 429)
        self.assertNotIn("not_a_real_password", json.dumps(list(AuditEvent.objects.values("details"))))

    def test_security_headers_and_exact_local_cors(self):
        response = self.client.get("/api/ops/session/", HTTP_ORIGIN="http://127.0.0.1:5173")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["Access-Control-Allow-Credentials"], "true")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertIn("script-src 'self'", response["Content-Security-Policy"])
        self.assertNotIn("Access-Control-Allow-Origin", self.client.get("/api/ops/session/", HTTP_ORIGIN="http://127.0.0.1:4444"))


class BackupTests(SimpleTestCase):
    def test_online_snapshot_restore_and_retained_previous(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source, target = folder/"source.sqlite3", folder/"restore.sqlite3"
            db = sqlite3.connect(source)
            db.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, value TEXT)")
            db.execute("INSERT INTO sample(value) VALUES ('persisted')")
            db.commit()
            manifest = create_backup(source, folder/"snapshots")
            self.assertEqual(manifest["table_counts"]["sample"], 1)
            db.execute("INSERT INTO sample(value) VALUES ('later')")
            db.commit()
            db.close()
            snapshot = folder/"snapshots"/manifest["filename"]
            first = restore_backup(snapshot, target)
            self.assertEqual(first["sha256"], manifest["sha256"])
            restored = sqlite3.connect(target)
            restored.execute("INSERT INTO sample(value) VALUES ('new')")
            restored.commit()
            restored.close()
            again = restore_backup(snapshot, target)
            self.assertEqual(again["retained_previous"]["table_counts"]["sample"], 2)
            self.assertEqual(validate_backup(snapshot)["table_counts"]["sample"], 1)

    def test_corrupt_backup_rejected_before_target_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source, target = folder/"source.sqlite3", folder/"target.sqlite3"
            db = sqlite3.connect(source)
            db.execute("CREATE TABLE original (x INTEGER)")
            db.commit()
            db.close()
            manifest = create_backup(source, folder)
            snapshot = folder/manifest["filename"]
            snapshot.write_bytes(snapshot.read_bytes()+b"tampered")
            target.write_bytes(b"must-be-preserved")
            with self.assertRaises(ValueError):
                restore_backup(snapshot, target)
            self.assertEqual(target.read_bytes(), b"must-be-preserved")
