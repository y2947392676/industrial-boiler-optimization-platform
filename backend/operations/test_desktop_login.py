import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import Client, TestCase, override_settings

from .desktop_login import issue_ticket, desktop_user, ticket_directory
from .models import AuditEvent


class DesktopLoginTests(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.override = override_settings(OPERATIONS_RUNTIME_DIR=Path(self.folder.name), FACTORY_MODE=False, LOCAL_BIND="127.0.0.1")
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.user = get_user_model().objects.create_superuser("desktop-owner", password="Desktop-test-2026!")
        self.client = Client(enforce_csrf_checks=True)
        self.csrf = self.client.get("/api/ops/session/").json()["csrf_token"]

    def redeem(self, token, client=None, **extra):
        extra.setdefault("HTTP_HOST", "127.0.0.1:8000")
        return (client or self.client).post("/api/ops/desktop-login/", json.dumps({"ticket": token}),
            content_type="application/json", HTTP_X_CSRFTOKEN=self.csrf, **extra)

    def test_ticket_signs_in_rotates_session_is_single_use_and_logs_no_secret(self):
        token = issue_ticket(self.user)
        self.assertEqual(self.redeem(token).json()["user"]["username"], self.user.username)
        self.csrf = self.client.cookies["csrftoken"].value
        self.assertEqual(self.client.get("/api/ops/session/").json()["user"]["role"], "admin")
        self.assertEqual(self.redeem(token).status_code, 401)
        event = AuditEvent.objects.get(action="auth.desktop_login")
        self.assertEqual(event.user, self.user)
        self.assertNotIn(token, json.dumps(event.details))
        self.assertEqual(list(ticket_directory().glob("*.ticket")), [])
        self.assertEqual(self.client.post("/api/ops/logout/", HTTP_X_CSRFTOKEN=self.client.cookies['csrftoken'].value).status_code, 200)
        self.assertIsNone(self.client.get("/api/ops/session/").json()["user"])

    def test_missing_or_malformed_ticket_never_authenticates(self):
        for token in (None, "", "../account", [], "x" * 44):
            self.assertEqual(self.redeem(token).status_code, 401)
        self.assertIsNone(self.client.get("/api/ops/session/").json()["user"])

    def test_expired_disabled_and_password_changed_accounts_are_rejected(self):
        with patch("operations.desktop_login.time.time", return_value=1):
            expired = issue_ticket(self.user)
        self.assertEqual(self.redeem(expired).status_code, 401)
        token = issue_ticket(self.user)
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.redeem(token).status_code, 401)
        self.user.is_active = True
        self.user.save()
        token = issue_ticket(self.user)
        self.user.set_password("Changed-desktop-2026!")
        self.user.save()
        self.assertEqual(self.redeem(token).status_code, 401)

    def test_remote_hosts_addresses_and_forwarded_requests_do_not_consume_ticket(self):
        token = issue_ticket(self.user)
        for extra in ({"REMOTE_ADDR": "192.0.2.4"}, {"HTTP_HOST": "localhost.evil.test"},
                      {"HTTP_X_FORWARDED_FOR": "127.0.0.1"}, {"HTTP_FORWARDED": "for=127.0.0.1"}):
            with self.subTest(extra=extra), override_settings(ALLOWED_HOSTS=["*"]):
                self.assertEqual(self.redeem(token, **extra).status_code, 403)
        self.assertEqual(self.redeem(token).status_code, 200)

    def test_csrf_and_post_are_required(self):
        token = issue_ticket(self.user)
        self.assertEqual(self.client.get("/api/ops/desktop-login/").status_code, 405)
        response = self.client.post("/api/ops/desktop-login/", json.dumps({"ticket": token}), content_type="application/json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.redeem(token).status_code, 200)

    def test_factory_mode_refuses_issuance_and_redemption(self):
        token = issue_ticket(self.user)
        with override_settings(FACTORY_MODE=True):
            with self.assertRaises(ValueError):
                desktop_user()
            self.assertEqual(self.redeem(token).status_code, 403)

    def test_command_outputs_fragment_and_binds_account_without_password(self):
        output = io.StringIO()
        call_command("desktop_login_url", stdout=output)
        url = json.loads(output.getvalue())["url"]
        parsed = urlsplit(url)
        self.assertEqual(parsed.query, "")
        token = parse_qs(parsed.fragment.split("?", 1)[1])["ticket"][0]
        self.assertEqual(self.redeem(token).status_code, 200)
        self.assertEqual(json.loads((ticket_directory() / "account.json").read_text()), {"user_id": self.user.pk})

    def test_multiple_admins_require_binding_and_never_escalate_a_viewer(self):
        get_user_model().objects.create_superuser("other-owner", password="Desktop-test-2026!")
        with self.assertRaises(CommandError):
            call_command("desktop_login_url", stdout=io.StringIO())
        viewer = get_user_model().objects.create_user("desktop-viewer", password="Desktop-test-2026!")
        self.assertEqual(desktop_user(viewer.username), viewer)
        self.assertEqual(desktop_user(), viewer)
        self.assertEqual(self.redeem(issue_ticket(viewer)).json()["user"]["role"], "viewer")

    def test_empty_database_opens_setup_without_creating_an_account(self):
        self.user.delete()
        output = io.StringIO()
        call_command("desktop_login_url", stdout=output)
        self.assertTrue(json.loads(output.getvalue())["url"].endswith("#/setup"))
        self.assertFalse(get_user_model().objects.exists())
