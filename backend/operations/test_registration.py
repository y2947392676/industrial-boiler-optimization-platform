import json
import os
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from .models import AuditEvent, LoginAttempt, RegistrationAttempt

PASSWORD = "Unique-Plant-Access-92!"


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RegistrationTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user("owner", password=PASSWORD, is_staff=True, is_superuser=True)
        self.client = Client(enforce_csrf_checks=True)

    def token(self):
        return self.client.get("/api/ops/session/").json()["csrf_token"]

    def post(self, path="/api/ops/register/", data=None, token=None, **extra):
        return self.client.post(path, json.dumps(data if data is not None else {"username": "new_reader", "password": PASSWORD}),
                                content_type="application/json", HTTP_X_CSRFTOKEN=token or self.token(), **extra)

    def test_registration_creates_viewer_session_and_atomic_audit(self):
        previous_token = self.token()
        response = self.post(token=previous_token)
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["user"]["role"], "viewer")
        self.assertFalse(body["setup_required"])
        user = get_user_model().objects.get(username="new_reader")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["viewer"])
        self.assertTrue(user.check_password(PASSWORD))
        self.assertEqual(AuditEvent.objects.get().action, "account.register")
        self.assertTrue(RegistrationAttempt.objects.get().success)
        self.assertNotIn(PASSWORD, response.content.decode())
        self.assertNotIn(PASSWORD, json.dumps(list(AuditEvent.objects.values("details"))))
        self.assertEqual(self.client.get("/api/ops/session/").json()["user"]["id"], user.pk)
        self.assertEqual(self.post("/api/ops/logout/", {}, token=previous_token).status_code, 403)
        self.assertEqual(self.post("/api/jobs/", {"kind": "simulation"}).status_code, 403)
        self.assertEqual(self.client.get("/api/ops/users/").status_code, 403)
        self.assertEqual(self.post("/api/ops/setup/", {}, REMOTE_ADDR="127.0.0.1").status_code, 409)

    def test_csrf_and_origin_are_required(self):
        self.assertEqual(self.client.post("/api/ops/register/", "{}", content_type="application/json").status_code, 403)
        self.assertEqual(self.post(HTTP_ORIGIN="http://untrusted.invalid").status_code, 403)
        self.assertFalse(RegistrationAttempt.objects.exists())

    def test_setup_must_be_completed_first(self):
        self.admin.delete()
        response = self.post()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "setup_required")
        self.assertFalse(get_user_model().objects.exists())
        self.assertFalse(RegistrationAttempt.objects.exists())

    def test_logged_in_account_is_not_switched(self):
        for user in (self.admin, get_user_model().objects.create_user("existing_reader")):
            self.client.force_login(user)
            self.assertEqual(self.post().json()["error"], "already_authenticated")
            self.assertEqual(self.post().status_code, 409)
            self.assertEqual(self.client.get("/api/ops/session/").json()["user"]["id"], user.pk)
        self.assertFalse(RegistrationAttempt.objects.exists())

    def test_privilege_and_unrecognized_fields_are_rejected(self):
        for field, value in (("role", "admin"), ("is_staff", True), ("is_superuser", True), ("groups", ["operator"]), ("password_confirm", PASSWORD)):
            with self.subTest(field=field):
                response = self.post(data={"username": "new_reader", "password": PASSWORD, field: value})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"], "unknown_fields")
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(RegistrationAttempt.objects.count(), 5)

    def test_field_errors_use_codes_and_do_not_echo_secrets(self):
        cases = [
            ({"username": "", "password": ""}, "username", "required"),
            ({"username": "has space", "password": PASSWORD}, "username", "invalid"),
            ({"username": "x" * 151, "password": PASSWORD}, "username", "max_length"),
            ({"username": 42, "password": PASSWORD}, "username", "invalid"),
            ({"username": "valid", "password": []}, "password", "invalid"),
            ({"username": "valid", "password": "x" * 513}, "password", "max_length"),
            ({"username": "valid", "password": "123"}, "password", "password_too_short"),
            ({"username": "valid", "password": "1234567890123"}, "password", "password_entirely_numeric"),
            ({"username": "valid", "password": "password123"}, "password", "password_too_common"),
            ({"username": "similarusername", "password": "similarusername"}, "password", "password_too_similar"),
        ]
        for index, (data, field, code) in enumerate(cases):
            with self.subTest(code=code):
                response = self.post(data=data, REMOTE_ADDR=f"192.0.2.{index + 1}")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"], "validation_error")
                self.assertIn(code, response.json()["field_errors"][field])
                self.assertNotIn(str(data["password"]), response.content.decode()) if data["password"] else None
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertFalse(AuditEvent.objects.exists())

    def test_unicode_usernames_are_valid_and_login_trims_and_normalizes(self):
        response = self.post(data={"username": "  Ｅngineer_锅炉  ", "password": PASSWORD})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["user"]["username"], "Engineer_锅炉")
        self.post("/api/ops/logout/", {})
        response = self.post("/api/ops/login/", {"username": "  Ｅngineer_锅炉  ", "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(LoginAttempt.objects.get().username, "Engineer_锅炉")

    def test_duplicate_username_is_case_insensitive_including_unicode(self):
        get_user_model().objects.create_user("ЁЖ")
        for username in ("owner", "  OWNER  ", "ＯＷＮＥＲ", "ёж"):
            with self.subTest(username=username):
                response = self.post(data={"username": username, "password": PASSWORD})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["field_errors"]["username"], ["username_exists"])
        self.assertEqual(list(get_user_model().objects.order_by("id").values_list("username", flat=True)), ["owner", "ЁЖ"])

    def test_registration_rate_limit_is_separate_and_expires(self):
        LoginAttempt.objects.bulk_create([LoginAttempt(address="127.0.0.1", username="missing") for _ in range(10)])
        self.assertEqual(self.post().status_code, 201)
        self.post("/api/ops/logout/", {})
        for _ in range(4):
            self.assertEqual(self.post(data={}).status_code, 400)
        response = self.post()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["error"], "registration_throttled")
        self.assertEqual(response["Retry-After"], str(response.json()["retry_after_seconds"]))
        self.assertGreater(response.json()["retry_after_seconds"], 0)
        self.assertLessEqual(response.json()["retry_after_seconds"], 900)
        self.assertEqual(RegistrationAttempt.objects.count(), 5)
        self.assertEqual(self.post(REMOTE_ADDR="192.0.2.55").status_code, 400)  # duplicate, not throttled
        RegistrationAttempt.objects.filter(address="127.0.0.1").update(created_at=timezone.now() - timedelta(minutes=16))
        self.assertEqual(self.post(data={"username": "after_wait", "password": PASSWORD}).status_code, 201)

    def test_registration_throttling_does_not_prevent_login(self):
        RegistrationAttempt.objects.bulk_create([RegistrationAttempt(address="127.0.0.1") for _ in range(5)])
        self.assertEqual(self.post().status_code, 429)
        self.assertEqual(self.post("/api/ops/login/", {"username": "owner", "password": PASSWORD}).status_code, 200)

    def test_invalid_json_has_stable_error_and_consumes_attempt(self):
        response = self.client.post("/api/ops/register/", "[]", content_type="application/json", HTTP_X_CSRFTOKEN=self.token())
        self.assertEqual(response.json(), {"error": "invalid_json"})
        self.assertEqual(RegistrationAttempt.objects.count(), 1)

    def test_audit_failure_rolls_back_registration(self):
        with patch("operations.views.record_event", side_effect=RuntimeError("audit unavailable")):
            with self.assertRaises(RuntimeError):
                self.post()
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertFalse(AuditEvent.objects.exists())
        self.assertIsNone(self.client.get("/api/ops/session/").json()["user"])

    def test_setup_and_administrator_creation_share_field_codes(self):
        self.client.force_login(self.admin)
        response = self.post("/api/ops/users/", {"username": "OWNER", "password": PASSWORD})
        self.assertEqual(response.json()["field_errors"]["username"], ["username_exists"])
        self.client.logout()
        self.admin.delete()
        response = self.post("/api/ops/setup/", {"username": "first", "password": "123"}, REMOTE_ADDR="127.0.0.1")
        self.assertIn("password_too_short", response.json()["field_errors"]["password"])


class RegistrationConcurrencyTests(SimpleTestCase):
    def test_competing_requests_serialize_name_and_rate_limit(self):
        """A real, isolated file database verifies SQLite's inter-thread lock."""
        with tempfile.TemporaryDirectory(prefix="boiler-registration-") as folder:
            env = {**os.environ, "BOILER_DATABASE_PATH": str(Path(folder) / "isolated.sqlite3"),
                   "BOILER_RUNTIME_DIR": str(Path(folder) / "run"), "DJANGO_SETTINGS_MODULE": "config.settings"}
            result = subprocess.run([sys.executable, "-m", "operations.registration_probe"], cwd=settings.BASE_DIR,
                                    env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            proof = json.loads(result.stdout)
            self.assertEqual(proof["duplicate_statuses"], [201, 400])
            self.assertEqual(proof["budget_statuses"], [201, 429])
            self.assertTrue(proof["viewer_only"])
            self.assertEqual(proof["successful_registrations"], 2)
