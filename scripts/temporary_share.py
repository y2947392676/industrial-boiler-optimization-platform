"""On-demand, anonymous, read-only gateway and owned TunnelHunt tunnel.

The application continues to bind to loopback with its existing local settings.
No incoming credentials or writes ever reach it through this gateway.
"""

import argparse
import base64
import gzip
import hashlib
from contextlib import contextmanager
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.request import ProxyHandler, build_opener
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tmp" / "share"
STATE = RUNTIME / "session.json"
STOP = RUNTIME / "stop.request"
# Per-session secret the gateway sends upstream; Django signs such visitors in as the share operator
# (backend/operations/share_login.py, user request 2026-11-26). Removed when the share stops.
TOKEN = RUNTIME / "share-token"
# Writes relayed on the temporary link: the assistant only (asking, confirming, cancelling, feedback).
WRITE_PATH = re.compile(r"/api/assistant/[A-Za-z0-9_./-]*")
SIGNED_IN_PATH = re.compile(r"/api/(?:assistant/[A-Za-z0-9_./-]*|ops/logout/)")
GATEWAY_PORT = 8010
UPSTREAM_PORT = 8000
TUNNEL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh.exe"
OPENER = build_opener(ProxyHandler({}))
PUBLIC_PATH = re.compile(
    # "/" and /v2/ open the new interface; /legacy/ is the original one (switched 2026-11-08).
    r"/(?:|v2/|legacy/|favicon\.svg|assets/[A-Za-z0-9_./-]+|api/(?:"
    r"bootstrap/|history/|engineering/|optimize/(?:reference/)?|"
    r"experiments/(?:[0-9]+/)?|reviews/|jobs/(?:[a-fA-F0-9-]+/)?|"
    r"ops/(?:session|health|settings)/|"
    r"industrial/(?:sources|points|observations)/|"
    r"alerts/(?:summary/|rules/|unified/|kpi/|shift-summary/|episodes/(?:[0-9]+/(?:root-cause/)?)?)|"
    r"forecasting/(?:summary/|tasks/(?:[0-9]+/)?|runs/|episodes/(?:[0-9]+/)?|screen/|readings/)|"
    r"industrial/indicators/|"
    # Read-only pages of the new interface (/v2/, 2026-11-04). Advice records, the assistant and every
    # write stay unavailable: the gateway only relays GET/HEAD and never a login.
    r"optimization/(?:configs/(?:[a-z0-9_-]+/)?|commitment/example/|steamgen/|demand/(?:[a-z0-9_-]+/)?)|"
    # Knowledge graph page (2026-11-26): the learned graph and one simulated fault on public data, read-only.
    r"kgraph/(?:simulate/)?"
    r"))"
)
RESPONSE_HEADERS = {"content-type", "content-length", "content-encoding",
                    "content-security-policy", "x-content-type-options",
                    "x-frame-options", "referrer-policy", "set-cookie"}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def save_state(value):
    value["updated_at"] = utc_now()
    temp = STATE.with_suffix(".new")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    for attempt in range(8):
        try:
            temp.replace(STATE)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.05)


def local_health():
    try:
        reply = OPENER.open(f"http://127.0.0.1:{UPSTREAM_PORT}/api/ops/health/", timeout=3)
    except HTTPError as error:
        if error.code != 503:
            raise
        reply = error
    with reply:
        value = json.load(reply)
    if value.get("application") != "boiler-intelligence":
        raise RuntimeError("Port 8000 is not this platform.")
    return value


def readonly_ready(health):
    """Read-only viewing needs the web app and database, not a training worker."""
    return (health.get("application") == "boiler-intelligence"
            and health.get("web", {}).get("status") == "ready"
            and health.get("database", {}).get("status") == "ready")


def public_key_fingerprint(path):
    fields = path.read_text(encoding="utf-8-sig").split()
    if len(fields) < 2 or fields[0] != "ssh-ed25519":
        raise ValueError("The project public key must be an ed25519 key.")
    blob = base64.b64decode(fields[1], validate=True)
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def share_plan(config_path=None, public_key_path=None):
    """Describe the configured account; the provider, not this file, grants access."""
    config_path = config_path or ROOT / ".local" / "share_account.json"
    public_key_path = public_key_path or ROOT / ".local" / "share_guest_ed25519.pub"
    fingerprint = public_key_fingerprint(public_key_path)
    if not config_path.exists():
        return {"account_plan": "guest", "public_key_fingerprint": fingerprint,
                "session_limit_seconds": 900, "session_traffic_bytes": 100_000_000,
                "limit_source": "published_guest_plan"}
    account = json.loads(config_path.read_text(encoding="utf-8-sig"))
    if account.get("provider") != "tunnelhunt.ru" or account.get("plan") != "free":
        raise ValueError("Only the authorized TunnelHunt free account is supported here.")
    if account.get("public_key_fingerprint") != fingerprint or not account.get("key_registered"):
        raise ValueError("The account binding is not confirmed for this project public key.")
    return {"account_plan": "free", "public_key_fingerprint": fingerprint,
            "session_limit_seconds": 14_400, "monthly_traffic_bytes": 1_000_000_000,
            "limit_source": "published_free_plan", "binding_confirmed_at": account.get("confirmed_at")}


def tunnel_url(line):
    """Only a registered tunnel event can announce a URL, never the welcome links."""
    plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line)
    announcement = re.fullmatch(r"\s*(https://[a-z0-9-]+\.tunnelhunt\.ru)\s*", plain)
    if announcement:
        return announcement.group(1)
    try:
        event = json.loads(line)
    except ValueError:
        return None
    if event.get("type") != "v1.tcpip_forward.register.accepted":
        return None
    match = re.search(r"https://[a-z0-9-]+\.lhr\.life(?=[\\\s/\"]|$)", event.get("data", ""))
    return match.group() if match else None


def path_allowed(path):
    return (len(path) <= 1024 and "//" not in path and "\\" not in path
            and not any(part in (".", "..") for part in path.split("/"))
            and (PUBLIC_PATH.fullmatch(path) is not None or SIGNED_IN_PATH.fullmatch(path) is not None))


class Gateway:
    def __init__(self, session_id, upstream_port=UPSTREAM_PORT):
        self.session_id = session_id
        self.upstream_port = upstream_port
        self.token = secrets.token_hex(32)
        RUNTIME.mkdir(parents=True, exist_ok=True)
        TOKEN.write_text(self.token, encoding="utf-8")

    def __call__(self, environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET")
        path = environ.get("PATH_INFO", "/")
        common = [("Cache-Control", "no-store, max-age=0"),
                  ("X-Robots-Tag", "noindex, nofollow, noarchive"),
                  ("X-Content-Type-Options", "nosniff")]

        def reply(payload, status="200 OK"):
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            start_response(status, common + [("Content-Type", "application/json; charset=utf-8"),
                                            ("Content-Length", str(len(data)))])
            return [] if method == "HEAD" else [data]

        if method not in ("GET", "HEAD") and not (method == "POST" and WRITE_PATH.fullmatch(path)):
            return reply({"error": "temporary_link_read_only"}, "403 Forbidden")
        if path == "/__share_health":
            return reply({"application": "boiler-readonly-share", "session_id": self.session_id})
        if not path_allowed(path):
            return reply({"error": "not_available_on_temporary_link"}, "404 Not Found")
        query = environ.get("QUERY_STRING", "")
        if len(query) > 4096 or any(c in query for c in "\r\n"):
            return reply({"error": "invalid_query"}, "400 Bad Request")
        body = None
        if method == "POST":
            try:
                length = int(environ.get("CONTENT_LENGTH") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= 262144:
                return reply({"error": "request_too_large"}, "413 Payload Too Large")
            body = environ["wsgi.input"].read(length) if length else b""
        # Only the platform's own session and CSRF cookies are relayed.
        cookies = "; ".join(item.strip() for item in environ.get("HTTP_COOKIE", "").split(";")
                            if item.strip().split("=", 1)[0] in ("sessionid", "csrftoken"))
        connection = http.client.HTTPConnection("127.0.0.1", self.upstream_port, timeout=60)
        try:
            # An explicit header allowlist prevents Bearer tokens, proxy headers or method overrides being relayed.
            headers = {"Host": f"127.0.0.1:{self.upstream_port}", "Accept": "*/*", "Accept-Encoding": "identity",
                       "X-Boiler-Share": self.token}
            if cookies:
                headers["Cookie"] = cookies
            if body is not None:
                headers["Content-Type"] = environ.get("CONTENT_TYPE", "application/json")[:100]
                if environ.get("HTTP_X_CSRFTOKEN"):
                    headers["X-CSRFToken"] = environ["HTTP_X_CSRFTOKEN"][:100]
            connection.request("GET" if method == "HEAD" else method, path + ("?" + query if query else ""), body=body, headers=headers)
            upstream = connection.getresponse()
            data = upstream.read(16 * 1024 * 1024 + 1)
            if len(data) > 16 * 1024 * 1024:
                raise ValueError("Response exceeds gateway limit.")
            if path == "/api/ops/health/":
                health = json.loads(data)
                # Keep the existing status display without publishing local
                # filesystem paths, process identifiers or backup locations.
                return reply({"application": "boiler-intelligence", "status": health.get("status"),
                              **{key: {"status": health.get(key, {}).get("status", "unknown")}
                                 for key in ("web", "database", "worker", "alerts", "trainer")}})
            headers = [(key, value) for key, value in upstream.getheaders()
                       if key.lower() in RESPONSE_HEADERS and key.lower() not in ("content-length", "x-content-type-options")]
            accepted = environ.get("HTTP_ACCEPT_ENCODING", "").lower().split(",")
            use_gzip = any(item.split(";", 1)[0].strip() == "gzip" and not re.search(r";\s*q\s*=\s*0(?:\.0*)?\s*(?:;|$)", item) for item in accepted)
            if use_gzip and len(data) > 1024 and not upstream.getheader("Content-Encoding"):
                data = gzip.compress(data, compresslevel=5)
                headers.extend([("Content-Encoding", "gzip"), ("Vary", "Accept-Encoding")])
            start_response(f"{upstream.status} {upstream.reason}", common + headers + [("Content-Length", str(len(data)))])
            return [] if method == "HEAD" else [data]
        except (OSError, http.client.HTTPException, ValueError):
            return reply({"error": "local_platform_unavailable"}, "502 Bad Gateway")
        finally:
            connection.close()


@contextmanager
def instance_lock():
    import msvcrt
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with (RUNTIME / "instance.lock").open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("A temporary share is already running.") from exc
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def stop_share():
    if not STATE.exists():
        print("Temporary share is already stopped.")
        return
    value = json.loads(STATE.read_text(encoding="utf-8"))
    if value.get("project") != str(ROOT):
        raise RuntimeError("Share record does not belong to this project.")
    if value.get("status") in ("stopped", "failed"):
        print("Temporary share is already stopped.")
        return
    STOP.write_text(value["session_id"], encoding="utf-8")
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        current = json.loads(STATE.read_text(encoding="utf-8"))
        if current.get("session_id") != value["session_id"]:
            raise RuntimeError("The share session changed; no other process was stopped.")
        if current.get("status") in ("stopped", "failed"):
            print("Temporary URL and tunnel stopped. Local platform is unchanged.")
            return
        # No PID-based termination: a stale state file must never kill another process.
        updated = datetime.fromisoformat(current["updated_at"])
        if (datetime.now(timezone.utc) - updated).total_seconds() > 20:
            # Check that the lock is released before declaring a crashed owner gone.
            with instance_lock():
                current.update(status="stopped", url=None, reason="owner_already_exited")
                save_state(current)
            print("The temporary share had already exited.")
            return
        time.sleep(0.3)
    raise RuntimeError("Share did not confirm shutdown. Inspect tmp/share logs.")


def run_share(session_id):
    from waitress import create_server
    with instance_lock():
        if not TUNNEL.is_file():
            raise RuntimeError("Windows OpenSSH client is missing.")
        identity = ROOT / ".local" / "share_guest_ed25519"
        if not identity.is_file():
            raise RuntimeError("Project-only anonymous tunnel identity is missing.")
        plan = share_plan()
        local_health()
        STOP.unlink(missing_ok=True)
        value = {"project": str(ROOT), "session_id": session_id, "process_id": os.getpid(),
                 "status": "starting", "url": None, "started_at": utc_now(), "read_only": True,
                 "provider": "tunnelhunt.ru", **plan}
        save_state(value)
        server = None
        tunnel = None
        tunnel_log = None
        reader = None
        failure = None
        try:
            server = create_server(Gateway(session_id), host="127.0.0.1", port=GATEWAY_PORT,
                                   threads=6, connection_limit=32, channel_timeout=20,
                                   max_request_body_size=1024, ident="")
            threading.Thread(target=server.run, daemon=True).start()
            config = RUNTIME / "ssh-empty.conf"
            config.write_text("# Project tunnel only; no personal SSH configuration.\n", encoding="utf-8")
            known_hosts = ROOT / ".local" / "share_known_hosts"
            known_hosts.parent.mkdir(parents=True, exist_ok=True)
            tunnel_log = (RUNTIME / "tunnel.log").open("w", encoding="utf-8")
            tunnel = subprocess.Popen([
                str(TUNNEL), "-F", str(config), "-T", "-p", "2222", "-o", "BatchMode=yes",
                "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={known_hosts}",
                "-o", "GlobalKnownHostsFile=NUL", "-o", "IdentityAgent=none",
                "-i", str(identity), "-o", "IdentitiesOnly=yes",
                "-o", "PubkeyAuthentication=yes", "-o", "PasswordAuthentication=no",
                "-o", "KbdInteractiveAuthentication=no", "-o", "PreferredAuthentications=publickey",
                "-o", "ForwardAgent=no", "-o", "ConnectTimeout=15",
                "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
                "-o", "ServerAliveCountMax=3", "-R", f"80:127.0.0.1:{GATEWAY_PORT}",
                "tunnelhunt.ru" if plan["account_plan"] == "free" else "guest@tunnelhunt.ru",
            ], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
               stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
               creationflags=subprocess.CREATE_NO_WINDOW)
            ready = threading.Event()
            announced = {}

            def read_tunnel():
                for line in tunnel.stdout:
                    tunnel_log.write(line)
                    tunnel_log.flush()
                    url = tunnel_url(line)
                    if url:
                        announced["url"] = url
                        ready.set()

            reader = threading.Thread(target=read_tunnel, daemon=True)
            reader.start()
            deadline = time.monotonic() + 40
            last_health = time.monotonic()
            missed = 0
            reason = "stopped_by_user"
            while True:
                if STOP.exists() and STOP.read_text(encoding="utf-8").strip() == session_id:
                    break
                if tunnel.poll() is not None:
                    raise RuntimeError(f"Temporary tunnel exited ({tunnel.returncode}); inspect tmp/share/tunnel.log.")
                if ready.is_set() and announced.get("url"):
                    if value["status"] != "ready" or value.get("url") != announced["url"]:
                        value.update(status="ready", url=announced["url"])
                        (RUNTIME / "当前临时网址.txt").write_text(announced["url"] + "/#/overview", encoding="utf-8-sig")
                elif time.monotonic() > deadline:
                    raise RuntimeError("Tunnel connection timed out; inspect tmp/share/tunnel.log.")
                if time.monotonic() - last_health >= 3:
                    try:
                        local_health()
                        missed = 0
                    except Exception:
                        missed += 1
                    last_health = time.monotonic()
                    if missed >= 3:
                        reason = "local_platform_stopped"
                        break
                save_state(value)
                time.sleep(0.5)
        except Exception as exc:
            failure = exc
            reason = str(exc)
        finally:
            if tunnel is not None:
                if tunnel.poll() is None:
                    tunnel.terminate()
                    try:
                        tunnel.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        tunnel.kill()
                        tunnel.wait(timeout=3)
                if reader is not None:
                    reader.join(timeout=3)
                if tunnel.stdout:
                    tunnel.stdout.close()
            if server is not None:
                server.close()
            if tunnel_log is not None:
                tunnel_log.close()
            TOKEN.unlink(missing_ok=True)
            value.update(status="failed" if failure else "stopped", url=None,
                         stopped_at=utc_now(), reason=reason)
            save_state(value)
            (RUNTIME / "当前临时网址.txt").write_text("临时网址已关闭。下次开启会生成新的网址。", encoding="utf-8-sig")
        if failure:
            raise failure


def factory_mode():
    """True when .local/site.json (or BOILER_SITE_CONFIG) turns factory mode on; the public link then refuses to start."""
    path = Path(os.environ.get("BOILER_SITE_CONFIG", str(ROOT / ".local" / "site.json")))
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")).get("factory_mode") is True
    except FileNotFoundError:
        return False
    except (OSError, ValueError, AttributeError):
        return True   # an unreadable site file must not open a public link


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--check-local", action="store_true",
                        help="Exit 0 if the local platform is ready for read-only viewing, else 1.")
    parser.add_argument("--show-plan", action="store_true",
                        help="Show the configured plan and public fingerprint, without credentials.")
    parser.add_argument("--session-id", default=None)
    args = parser.parse_args()
    if args.show_plan:
        print(json.dumps(share_plan()))
        return 0
    if args.check_local:
        try:
            return 0 if readonly_ready(local_health()) else 1
        except Exception:
            return 1
    if args.stop:
        stop_share()
    else:
        if factory_mode():
            raise SystemExit("Factory mode is on (.local/site.json): the temporary public link is disabled.")
        run_share(args.session_id or secrets.token_hex(16))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
