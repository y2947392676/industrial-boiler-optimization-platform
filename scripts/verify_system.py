"""One local verification entry: isolated DB, worker/web, actual browser, cleanup."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_health(port, process, seconds=90):
    deadline = time.monotonic()+seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Isolated supervisor exited before becoming ready")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ops/health/", timeout=2) as response:
                data = json.load(response)
                if data.get("status") == "ready":
                    return data
        except (OSError, ValueError):
            pass
        time.sleep(.25)
    raise RuntimeError("Isolated web/database/worker did not become ready")


def run(args=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--node", default=os.environ.get("STEAMLAB_NODE") or shutil.which("node"))
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--skip-backend-tests", action="store_true")
    parser.add_argument("--backend-evidence", type=Path, help="Attach an existing successful backend-test log when those tests are skipped")
    parser.add_argument("--smoke-only", action="store_true", help="Read-only startup/assets/model smoke; skip browser writes")
    options = parser.parse_args(args)
    output = (options.output or ROOT/"tmp"/"auth-2026-10-04"/("verify-"+uuid.uuid4().hex[:8])).resolve()
    output.mkdir(parents=True, exist_ok=False)
    port = free_port()
    environment = os.environ.copy()
    environment.update(DJANGO_SETTINGS_MODULE="config.settings", BOILER_DATABASE_PATH=str(output/"isolated.sqlite3"), BOILER_RUNTIME_DIR=str(output/"run"), BOILER_BACKUP_DIR=str(output/"backups"), BOILER_JOB_RUNTIME_DIR=str(output/"jobs"), BOILER_PORT=str(port), BOILER_SECRET_KEY=secrets.token_urlsafe(64), STEAMLAB_TEST_URL=f"http://127.0.0.1:{port}", STEAMLAB_TEST_OUTPUT=str(output/"browser"), STEAMLAB_TEST_ISOLATED="1", STEAMLAB_TEST_DATABASE=str(output/"isolated.sqlite3"), STEAMLAB_TEST_PYTHON=sys.executable)
    proof = {"status": "running", "root": str(ROOT), "scope": "New isolated database and local services; primary user database and port 8000 are never used", "port": port, "stages": [], "options": {"skip_build": options.skip_build, "skip_backend_tests": options.skip_backend_tests, "smoke_only": options.smoke_only}}
    sys.path.insert(0, str(ROOT/"backend"))
    from jobs.processes import spawn_owned, terminate
    def stage(name, command, cwd=ROOT, timeout=300, extra_environment=None):
        started = time.monotonic()
        print(name, flush=True)
        with (output/(name+".log")).open("wb") as log:
            child, lifetime = spawn_owned(command, cwd=cwd, env={**environment, **(extra_environment or {})}, stdout=log, stderr=subprocess.STDOUT)
            try:
                code = child.wait(timeout=timeout)
            finally:
                terminate(child, lifetime)
        proof["stages"].append({"name": name, "exit_code": code, "seconds": round(time.monotonic()-started, 3)})
        if code:
            raise RuntimeError(f"{name} failed; see {output/name}.log")
    process = protection = stream = None
    try:
        if options.backend_evidence:
            raw = options.backend_evidence.read_bytes()
            log_text = raw.decode("utf-8-sig")
            count = re.search(r"Ran (\d+) tests?", log_text)
            if not count or not re.search(r"(?m)^OK(?: \(skipped=\d+\))?\s*$", log_text):
                raise RuntimeError("Provided backend evidence is not a successful Django test log")
            shutil.copyfile(options.backend_evidence, output/"existing-backend-tests.log")
            proof["existing_backend_evidence"] = {"source": str(options.backend_evidence), "sha256": hashlib.sha256(raw).hexdigest(), "test_count": int(count.group(1)), "scope": "Previously run test log, attached without claiming this runner reran it"}
        if not options.smoke_only:
            if not options.node:
                raise RuntimeError("Node is missing; install Node or pass --node / set STEAMLAB_NODE")
            stage("browser-preflight", [options.node, "scripts/browser-runtime.cjs"])
        if not options.skip_build:
            if not options.node:
                raise RuntimeError("Node is required to build")
            stage("contract-typecheck", [options.node, "node_modules/typescript/bin/tsc", "--noEmit", "-p", "tsconfig.contracts.json"], ROOT/"frontend")
            stage("typecheck", [options.node, "node_modules/vue-tsc/bin/vue-tsc.js", "--noEmit"], ROOT/"frontend")
            stage("frontend-build", [options.node, "node_modules/vite/bin/vite.js", "build"], ROOT/"frontend")
        if not (ROOT/"frontend/dist/index.html").is_file():
            raise RuntimeError("frontend/dist is missing; build the frontend first")
        stage("migration-drift", [sys.executable, "backend/manage.py", "makemigrations", "--check", "--dry-run"])
        if not options.skip_backend_tests:
            stage("backend-tests", [sys.executable, "backend/manage.py", "test", "api", "jobs", "operations", "reviews", "industrial", "alerts", "forecasting", "replay", "assistant", "optimization", "--noinput"], timeout=600)
        if not options.smoke_only:
            stage("delivery-tests", [sys.executable, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_delivery.py"])
        if not options.smoke_only:
            for name in ("frontend-contract-check", "task-queue-race-check", "auth-navigation-check"):
                stage(name, [options.node, "scripts/"+name+".cjs"])
            stage("demo-chart-check", [options.node, "scripts/demo-chart-check.cjs"])
            stage("review-display-policy-check", [options.node, "scripts/review-display-policy-check.cjs"], extra_environment={"STEAMLAB_TEST_OUTPUT": str(output/"browser/operator")})
            stage("factory-fleet-check", [options.node, "scripts/factory-fleet-check.cjs"], extra_environment={"STEAMLAB_TEST_OUTPUT": str(output/"browser/factory-semantics")})
        stage("isolated-migrate", [sys.executable, "backend/manage.py", "migrate", "--noinput"])
        stage("migration-check", [sys.executable, "backend/manage.py", "migrate", "--check"])
        stage("django-check", [sys.executable, "backend/manage.py", "check"])
        stream = (output/"supervisor.log").open("wb")
        process, protection = spawn_owned([sys.executable, "-m", "operations.supervisor"], cwd=ROOT/"backend", env=environment, stdin=subprocess.DEVNULL, stdout=stream, stderr=stream)
        proof["health"] = wait_health(port, process)
        state = json.loads((output/"run/supervisor.json").read_text(encoding="utf-8"))
        assert Path(state["database"]).resolve() == (output/"isolated.sqlite3").resolve(), "Wrong service database identity"
        assert state["port"] == port, "Wrong service port identity"
        identity_db = sqlite3.connect((output/"isolated.sqlite3").as_uri()+"?mode=ro", uri=True)
        try:
            worker_pid = identity_db.execute("SELECT pid FROM jobs_workerstate WHERE id=1").fetchone()[0]
        finally:
            identity_db.close()
        assert worker_pid == proof["health"]["worker"]["worker_pid"], "HTTP worker identity does not belong to the isolated database"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as response:
            index = response.read().decode("utf-8")
        asset_paths = re.findall(r'(?:src|href)="(/assets/[^"?#]+)"', index)
        assert asset_paths, "The served frontend does not reference built assets"
        for asset in asset_paths:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}"+asset, timeout=15) as response:
                body = response.read()
            expected = ROOT/"frontend/dist"/asset.lstrip("/")
            assert hashlib.sha256(body).hexdigest() == hashlib.sha256(expected.read_bytes()).hexdigest(), "Served frontend asset does not match the build"
        proof["served_frontend_assets"] = asset_paths
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/bootstrap/", timeout=60) as response:
            boot = json.load(response)
        assert len(boot["sources"]) == 3 and boot["simulation"]["timesteps"]
        assert all(source.get("rows", 0)>0 for source in boot["sources"]), "Public assets are missing"
        assert {"linear", "ann"}.issubset(set(boot["predictors"]["available"])), "Bundled control predictor artifacts could not be loaded"
        proof["startup"] = {"datasets": [{"id": source["id"], "rows": source["rows"]} for source in boot["sources"]], "default_steps": len(boot["simulation"]["timesteps"]), "predictor": boot["simulation"]["metadata"].get("predictor", {}).get("actual")}
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/engineering/", timeout=15) as response:
            evidence = json.load(response)
        assert evidence.get("source_hashes_valid") is True, "Bundled engineering evidence does not match its sources"
        proof["engineering_evidence"] = {"status": evidence["status"], "source_hashes_valid": True}
        if not options.smoke_only:
            stage("browser-auth", [options.node, "scripts/auth-browser.cjs"], timeout=240, extra_environment={"STEAMLAB_TEST_OUTPUT": str(output/"browser/auth")})
            stage("browser-account", [options.node, "scripts/account-browser.cjs"], timeout=240, extra_environment={"STEAMLAB_TEST_OUTPUT": str(output/"browser/account")})
            stage("browser-workflow", [options.node, "scripts/reliability-browser.cjs"], timeout=240)
            stage("browser-task-actions", [options.node, "scripts/task-actions-browser.cjs"], timeout=240)
            stage("browser-history", [options.node, "scripts/history-browser.cjs"], timeout=240)
            stage("browser-operator", [options.node, "scripts/operator-reliability-check.cjs"], timeout=240, extra_environment={"STEAMLAB_TEST_OUTPUT": str(output/"browser/operator")})
            stage("browser-enterprise-ui", [options.node, "scripts/enterprise-ui-browser.cjs"], timeout=360, extra_environment={"STEAMLAB_TEST_OUTPUT": str(output/"browser/enterprise-ui")})
            stage("browser-factory", [options.node, "scripts/factory-overview-browser.cjs"], timeout=240, extra_environment={"STEAMLAB_TEST_OUTPUT": str(output/"browser/factory")})
        proof["status"] = "passed"
    except BaseException as exc:
        proof["status"], proof["error"] = "failed", str(exc)
        raise
    finally:
        if process:
            try:
                (output/"run/stop.request").write_text("stop", encoding="utf-8")
                process.wait(timeout=25)
            except (OSError, subprocess.TimeoutExpired):
                terminate(process, protection)
            finally:
                if protection:
                    protection.close()
        if stream:
            stream.close()
        with socket.socket() as sock:
            proof["isolated_port_closed"] = sock.connect_ex(("127.0.0.1", port)) != 0
        if not proof["isolated_port_closed"]:
            proof["status"] = "failed"
        (output/"verification.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": proof["status"], "report": str(output/"verification.json"), "isolated_port_closed": proof["isolated_port_closed"]}, ensure_ascii=False), flush=True)
    if proof["status"] != "passed":
        raise RuntimeError("Verification cleanup failed")
    return proof


if __name__ == "__main__":
    run()
