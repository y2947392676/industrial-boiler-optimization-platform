"""Verify the public gateway against a fake upstream; never write platform data."""
import io
import gzip
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from temporary_share import Gateway, path_allowed, tunnel_url, readonly_ready, share_plan, public_key_fingerprint


class Upstream(BaseHTTPRequestHandler):
    calls = []

    def do_GET(self):
        type(self).calls.append({"path": self.path, "headers": dict(self.headers)})
        payload = {"result": "viewable"}
        if self.path.endswith("?large=1"):
            payload = {"result": "x" * 9000}
        if self.path == "/api/ops/health/":
            payload = {"status": "ready", "web": {"status": "ready", "pid": 123},
                       "database": {"status": "ready", "path": "private"}, "last_backup": "private"}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Set-Cookie", "sessionid=must-not-escape")
        self.send_header("Cache-Control", "public, max-age=3600")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class GatewayChecks(unittest.TestCase):
    def test_no_registered_account_retains_guest_limits(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            public_key = folder / "project.pub"
            public_key.write_text("ssh-ed25519 AAAA ui-fixture", encoding="utf-8")
            result = share_plan(folder / "account.json", public_key)
            self.assertEqual(result["account_plan"], "guest")
            self.assertEqual(result["session_limit_seconds"], 900)

    def test_registered_free_account_uses_only_the_matching_project_key(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            public_key = folder / "project.pub"
            public_key.write_text("ssh-ed25519 AAAA ui-fixture", encoding="utf-8")
            config = folder / "account.json"
            account = {"provider": "tunnelhunt.ru", "plan": "free", "key_registered": True,
                       "public_key_fingerprint": public_key_fingerprint(public_key)}
            config.write_text(json.dumps(account), encoding="utf-8")
            result = share_plan(config, public_key)
            self.assertEqual(result["account_plan"], "free")
            self.assertEqual(result["session_limit_seconds"], 14400)
            self.assertEqual(result["monthly_traffic_bytes"], 1000000000)
            public_key.write_text("ssh-ed25519 AAAB different-project", encoding="utf-8")
            with self.assertRaises(ValueError):
                share_plan(config, public_key)

    def test_unconfirmed_registration_or_paid_plan_is_rejected(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            public_key = folder / "project.pub"
            public_key.write_text("ssh-ed25519 AAAA ui-fixture", encoding="utf-8")
            config = folder / "account.json"
            for account in ({"provider": "tunnelhunt.ru", "plan": "pro"},
                            {"provider": "tunnelhunt.ru", "plan": "free", "key_registered": False},
                            {"provider": "other.example", "plan": "free"}):
                with self.subTest(account=account):
                    config.write_text(json.dumps(account), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        share_plan(config, public_key)

    def test_readonly_readiness_does_not_require_background_training(self):
        value = {"application": "boiler-intelligence", "status": "degraded",
                 "web": {"status": "ready"}, "database": {"status": "ready"},
                 "trainer": {"status": "unavailable"}, "worker": {"status": "unavailable"}}
        self.assertTrue(readonly_ready(value))
        for key in ("web", "database"):
            with self.subTest(key=key):
                self.assertFalse(readonly_ready({**value, key: {"status": "unavailable"}}))
        self.assertFalse(readonly_ready({**value, "application": "another-app"}))
        self.assertFalse(readonly_ready({}))

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.app = Gateway("test-session", cls.server.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Upstream.calls.clear()

    def request(self, path, method="GET", query="", **extra):
        output = {}
        def start(status, headers):
            output.update(status=int(status.split()[0]), headers=dict(headers))
        output["body"] = b"".join(self.app({"PATH_INFO": path, "REQUEST_METHOD": method,
                                           "QUERY_STRING": query, "wsgi.input": io.BytesIO(), **extra}, start))
        return output

    def test_public_reads_and_query_reach_fixed_upstream(self):
        result = self.request("/api/history/", query="source=boiler&limit=2")
        self.assertEqual(result["status"], 200)
        self.assertEqual(Upstream.calls[0]["path"], "/api/history/?source=boiler&limit=2")
        self.assertEqual(json.loads(result["body"]), {"result": "viewable"})

    def test_every_write_method_is_blocked_before_upstream(self):
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"):
            for path in ("/api/ops/setup/", "/api/ops/login/", "/api/simulate/", "/api/industrial/ingest/example/", "/api/ops/settings/"):
                with self.subTest(method=method, path=path):
                    self.assertEqual(self.request(path, method)["status"], 403)
        self.assertEqual(Upstream.calls, [])

    def test_private_and_ambiguous_paths_never_reach_upstream(self):
        for path in ("/.local/database.json", "/api/ops/users/", "/api/ops/audit/", "/api/ops/backup/",
                     "/api/ops/setup/", "/api/ops/register/", "/api/forecasting/tasks/1/train/",
                     "/assets/../.local/database.json", "/assets/%2e%2e/private", "/api//history/",
                     "/api/ops/../ops/users/", "/api/history/;login", "http://example.com/api/history/"):
            with self.subTest(path=path):
                self.assertFalse(path_allowed(path))
                self.assertEqual(self.request(path)["status"], 404)
        self.assertEqual(Upstream.calls, [])

    def test_new_interface_reads_are_public_but_advice_is_not(self):
        for path in ("/", "/v2/", "/legacy/", "/api/alerts/unified/", "/api/alerts/kpi/", "/api/alerts/shift-summary/", "/api/alerts/episodes/7/root-cause/",
                     "/api/industrial/indicators/", "/api/forecasting/readings/", "/api/forecasting/episodes/3/",
                     "/api/optimization/configs/", "/api/optimization/configs/teaching-3/", "/api/optimization/commitment/example/",
                     "/api/optimization/steamgen/", "/api/optimization/demand/", "/api/optimization/demand/cogen_process_steam/"):
            with self.subTest(path=path):
                self.assertTrue(path_allowed(path))
        for path in ("/api/optimization/recommendations/", "/api/optimization/recommendations/1/decide/", "/api/optimization/commitment/",
                     "/api/optimization/curves/fit/", "/api/alerts/episodes/7/actions/", "/v2/admin/",
                     "/legacy/admin/", "/legacy/../.local/database.json"):
            with self.subTest(path=path):
                self.assertFalse(path_allowed(path))
                self.assertEqual(self.request(path)["status"], 404)
        self.assertEqual(Upstream.calls, [])

    def test_credentials_and_proxy_headers_are_not_forwarded(self):
        # Since 2026-11-26 the platform's own session/CSRF cookies are relayed (share operator sign-in); others are not.
        self.request("/api/bootstrap/", HTTP_COOKIE="sessionid=abc; other=x", HTTP_AUTHORIZATION="Bearer local-token",
                     HTTP_HOST="attacker.example", HTTP_X_FORWARDED_HOST="attacker.example",
                     HTTP_X_FORWARDED_PROTO="https", HTTP_X_HTTP_METHOD_OVERRIDE="POST")
        headers = {key.lower(): value for key, value in Upstream.calls[0]["headers"].items()}
        self.assertEqual(headers["host"], f"127.0.0.1:{self.server.server_port}")
        self.assertEqual(headers["cookie"], "sessionid=abc")
        self.assertEqual(len(headers["x-boiler-share"]), 64)
        for name in ("authorization", "x-forwarded-host", "x-forwarded-proto", "x-http-method-override"):
            self.assertNotIn(name, headers)

    def test_session_cookie_is_relayed_and_cache_disabled(self):
        result = self.request("/api/bootstrap/")
        lower = {key.lower(): value for key, value in result["headers"].items()}
        self.assertIn("set-cookie", lower)
        self.assertIn("no-store", lower["cache-control"])
        self.assertIn("noindex", lower["x-robots-tag"])

    def test_session_and_assistant_writes_reach_upstream_other_writes_do_not(self):
        self.request("/api/ops/session/")
        self.assertEqual(Upstream.calls[-1]["path"], "/api/ops/session/")
        self.assertTrue(path_allowed("/api/assistant/agent/runs/"))
        self.assertEqual(self.request("/api/ops/users/", "POST")["status"], 403)

    def test_health_retains_status_without_local_details(self):
        value = json.loads(self.request("/api/ops/health/")["body"])
        self.assertEqual(value["web"], {"status": "ready"})
        self.assertNotIn("private", json.dumps(value))
        self.assertNotIn("pid", value["web"])

    def test_head_has_no_body_and_query_is_bounded(self):
        result = self.request("/api/bootstrap/", "HEAD")
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["body"], b"")
        Upstream.calls.clear()
        self.assertEqual(self.request("/api/history/", query="x=" + "a" * 4096)["status"], 400)
        self.assertEqual(Upstream.calls, [])

    def test_url_comes_only_from_accepted_registration(self):
        self.assertIsNone(tunnel_url("Manage domains at https://admin.localhost.run/"))
        self.assertIsNone(tunnel_url(json.dumps({"type": "welcome", "data": "https://fake.lhr.life"})))
        self.assertIsNone(tunnel_url(json.dumps({"type": "v1.tcpip_forward.register.accepted", "data": "https://fake.lhr.life.attacker.example"})))
        line = json.dumps({"type": "v1.tcpip_forward.register.accepted", "data": "abc123.lhr.life tunneled with tls termination, https://abc123.lhr.life\r\n"})
        self.assertEqual(tunnel_url(line), "https://abc123.lhr.life")
        self.assertEqual(tunnel_url("\x1b[32m  https://bright-example.tunnelhunt.ru\x1b[0m\n"), "https://bright-example.tunnelhunt.ru")
        for invalid in ("Dashboard https://dashboard.tunnl.gg", "URL https://example.tunnl.gg.evil.test", "URL https://tunnl.gg/pricing"):
            self.assertIsNone(tunnel_url(invalid))

    def test_large_public_response_is_compressed_for_browser(self):
        result = self.request("/api/bootstrap/", query="large=1", HTTP_ACCEPT_ENCODING="gzip, deflate, br")
        self.assertEqual(result["headers"]["Content-Encoding"], "gzip")
        self.assertEqual(json.loads(gzip.decompress(result["body"])), {"result": "x" * 9000})
        self.assertLess(len(result["body"]), 150)
        plain = self.request("/api/bootstrap/", query="large=1", HTTP_ACCEPT_ENCODING="gzip;q=0")
        self.assertNotIn("Content-Encoding", plain["headers"])
        weighted = self.request("/api/bootstrap/", query="large=1", HTTP_ACCEPT_ENCODING="gzip;q=0.5")
        self.assertEqual(weighted["headers"]["Content-Encoding"], "gzip")


if __name__ == "__main__":
    unittest.main(verbosity=2)
