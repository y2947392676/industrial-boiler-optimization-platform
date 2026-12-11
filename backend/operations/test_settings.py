import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, TestCase

from .models import AuditEvent, PlatformSettings


class PlatformSettingsTests(TestCase):
    url = "/api/ops/settings/"
    defaults = {"site_name": "", "site_description": "", "refresh_interval_seconds": 5, "revision": 0}

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = get_user_model().objects.create_user("settings-admin", is_staff=True, is_superuser=True)

    def post(self, changes=None, *, client=None):
        client = client or self.client
        token = client.get("/api/ops/session/").json()["csrf_token"]
        return client.post(self.url, json.dumps(self.defaults | (changes or {})), content_type="application/json", HTTP_X_CSRFTOKEN=token)

    def sign_in(self):
        self.client.force_login(self.admin)

    def assert_no_change(self):
        self.assertEqual(PlatformSettings.objects.count(), 0)
        self.assertEqual(AuditEvent.objects.filter(action="settings.update").count(), 0)

    def test_public_defaults_do_not_write_and_are_not_cached(self):
        for _ in range(2):
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), self.defaults)
            self.assertEqual(response["Cache-Control"], "no-store")
        self.assert_no_change()

    def test_only_administrator_can_save(self):
        self.assertEqual(self.post().status_code, 401)
        for role, flags in (("viewer", {}), ("operator", {"is_staff": True})):
            with self.subTest(role=role):
                user = get_user_model().objects.create_user("settings-" + role, **flags)
                self.client.force_login(user)
                response = self.post()
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json(), {"error": "permission_denied"})
        self.assert_no_change()

    def test_admin_save_requires_csrf(self):
        self.sign_in()
        response = self.client.post(self.url, json.dumps(self.defaults), content_type="application/json")
        self.assertEqual(response.status_code, 403)
        self.assert_no_change()

    def test_saved_profile_is_public_and_audits_actor_before_and_after(self):
        self.sign_in()
        response = self.post({"site_name": "供汽站 · Север", "site_description": "三台锅炉 / Three boilers", "refresh_interval_seconds": 15})
        expected = {"site_name": "供汽站 · Север", "site_description": "三台锅炉 / Three boilers", "refresh_interval_seconds": 15, "revision": 1}
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        self.assertEqual(Client().get(self.url).json(), expected)
        audit = AuditEvent.objects.get(action="settings.update")
        self.assertEqual(audit.user, self.admin)
        self.assertEqual(audit.username, self.admin.username)
        self.assertEqual(audit.details, {"before": self.defaults, "after": expected})
        self.assertEqual(PlatformSettings.objects.count(), 1)

    def test_stale_revision_conflicts_without_overwriting_or_auditing(self):
        self.sign_in()
        original = self.post({"site_name": "First"}).json()
        response = self.post({"site_name": "Stale"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"error": "settings_conflict", "current": original})
        self.assertEqual(self.client.get(self.url).json(), original)
        self.assertEqual(AuditEvent.objects.filter(action="settings.update").count(), 1)
        saved = self.post({"site_name": "Second", "revision": 1})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["revision"], 2)
        self.assertEqual(PlatformSettings.objects.count(), 1)

    def test_nonzero_revision_cannot_create_profile(self):
        self.sign_in()
        response = self.post({"revision": 8})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"error": "settings_conflict", "current": self.defaults})
        self.assert_no_change()

    def test_exact_string_limits_and_empty_values_are_accepted(self):
        self.sign_in()
        response = self.post({"site_name": "锅" * 64, "site_description": "炉" * 160})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["site_name"], "锅" * 64)
        response = self.post({"revision": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["site_name"], "")

    def test_invalid_fields_are_rejected_without_coercion(self):
        self.sign_in()
        cases = [
            ("site_name", None, "invalid_type"), ("site_name", True, "invalid_type"),
            ("site_description", 4, "invalid_type"), ("site_description", [], "invalid_type"),
            ("site_name", "x" * 65, "max_length"), ("site_description", "x" * 161, "max_length"),
            ("refresh_interval_seconds", True, "invalid_type"), ("refresh_interval_seconds", 5.0, "invalid_type"),
            ("refresh_interval_seconds", "5", "invalid_type"), ("refresh_interval_seconds", 7, "invalid_choice"),
            ("revision", True, "invalid_revision"), ("revision", -1, "invalid_revision"),
            ("revision", 0.0, "invalid_revision"), ("revision", "0", "invalid_revision"),
            ("revision", 2**64, "invalid_revision"),
        ]
        for field, value, code in cases:
            with self.subTest(field=field, value=value):
                response = self.post({field: value})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {"error": "validation_error", "field_errors": {field: [code]}})
        self.assert_no_change()

    def test_all_refresh_intervals_are_accepted(self):
        self.sign_in()
        for revision, interval in enumerate((5, 10, 15, 30, 60)):
            response = self.post({"revision": revision, "refresh_interval_seconds": interval})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["refresh_interval_seconds"], interval)

    def test_unknown_and_forged_read_only_fields_are_rejected(self):
        self.sign_in()
        for field in ("id", "updated_by", "updated_at", "actor", "control_mode", "unexpected"):
            with self.subTest(field=field):
                response = self.post({field: "forged"})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {"error": "unknown_settings_fields"})
        self.assert_no_change()

    def test_missing_fields_and_malformed_payloads_are_rejected(self):
        self.sign_in()
        token = self.client.get("/api/ops/session/").json()["csrf_token"]
        for raw in ("[]", "null", "broken", '"text"'):
            response = self.client.post(self.url, raw, content_type="application/json", HTTP_X_CSRFTOKEN=token)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json(), {"error": "invalid_json"})
        response = self.client.post(self.url, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.json(), {"error": "validation_error", "field_errors": {key: ["required"] for key in self.defaults}})
        self.assert_no_change()

    def test_audit_failure_rolls_back_settings(self):
        self.sign_in()
        with patch("operations.settings_views.record_event", side_effect=RuntimeError("audit unavailable")):
            with self.assertRaisesRegex(RuntimeError, "audit unavailable"):
                self.post({"site_name": "Must not persist"})
        self.assert_no_change()

    def test_database_enforces_singleton_and_interval(self):
        for values in ({"pk": 2}, {"refresh_interval_seconds": 7}):
            with self.subTest(values=values), self.assertRaises(IntegrityError), transaction.atomic():
                PlatformSettings.objects.create(**values)
        self.assert_no_change()
