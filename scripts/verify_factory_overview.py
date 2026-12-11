"""Targeted factory UI checks on a new isolated database, without backend-suite reruns."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys

from verify_system import free_port, wait_health

ROOT = Path(__file__).resolve().parents[1]


def run() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--factory-only", action="store_true", help="Skip the existing operator regression")
    options = parser.parse_args()
    output = (options.output or ROOT / "docs/research/2026-10-08/factory-overview/after" / ("verify-" + secrets.token_hex(4))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("Build the frontend before the factory UI check")
    node = os.environ.get("STEAMLAB_NODE") or shutil.which("node")
    if not node:
        raise RuntimeError("Node is required")
    port = free_port()
    environment = {
        **os.environ, "PYTHONDONTWRITEBYTECODE": "1", "DJANGO_SETTINGS_MODULE": "config.settings",
        "BOILER_DATABASE_PATH": str(output / "isolated.sqlite3"), "BOILER_RUNTIME_DIR": str(output / "run"),
        "BOILER_BACKUP_DIR": str(output / "backups"), "BOILER_JOB_RUNTIME_DIR": str(output / "jobs"),
        "BOILER_PORT": str(port), "BOILER_SECRET_KEY": secrets.token_urlsafe(64),
        "STEAMLAB_TEST_URL": f"http://127.0.0.1:{port}", "STEAMLAB_TEST_ISOLATED": "1",
    }
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "backend"))
    from jobs.processes import spawn_owned, terminate

    proof = {
        "status": "running", "scope": "Factory UI and existing operator browser checks; fresh isolated database; no backend suite or main-service writes",
        "port": port, "output": str(output), "stages": [],
        "build_index_sha256": hashlib.sha256((ROOT / "frontend/dist/index.html").read_bytes()).hexdigest(),
    }

    def stage(name: str, command: list[str], browser: bool = False) -> None:
        target = output / name
        if browser:
            target.mkdir()
        stage_env = {**environment, "STEAMLAB_TEST_OUTPUT": str(target)}
        with (output / (name + ".log")).open("wb") as log:
            child, lifetime = spawn_owned(command, cwd=ROOT, env=stage_env, stdout=log, stderr=subprocess.STDOUT)
            try:
                code = child.wait(timeout=240)
            finally:
                terminate(child, lifetime)
        proof["stages"].append({"name": name, "exit_code": code})
        print(json.dumps({"stage": name, "exit_code": code}), flush=True)
        if code:
            raise RuntimeError(f"{name} failed; inspect {output / (name + '.log')}")

    supervisor = lifetime = stream = None
    try:
        stage("isolated-migrate", [sys.executable, "backend/manage.py", "migrate", "--noinput"])
        stream = (output / "supervisor.log").open("wb")
        supervisor, lifetime = spawn_owned([sys.executable, "-m", "operations.supervisor"], cwd=ROOT / "backend",
                                          env=environment, stdin=subprocess.DEVNULL, stdout=stream, stderr=stream)
        proof["health"] = wait_health(port, supervisor)
        identity = json.loads((output / "run/supervisor.json").read_text(encoding="utf-8"))
        assert identity["port"] == port
        assert Path(identity["database"]).resolve() == (output / "isolated.sqlite3").resolve()
        print(json.dumps({"ready": environment["STEAMLAB_TEST_URL"]}), flush=True)
        failures = []
        browser_stages = [("factory-browser", "scripts/factory-overview-browser.cjs")]
        if not options.factory_only:
            browser_stages.append(("operator-browser", "scripts/operator-reliability-check.cjs"))
        for name, script in browser_stages:
            try:
                stage(name, [node, script], browser=True)
            except RuntimeError as error:
                failures.append(str(error))
        if failures:
            raise RuntimeError("; ".join(failures))
        proof["status"] = "passed"
    except BaseException as error:
        proof["status"], proof["error"] = "failed", str(error)
        raise
    finally:
        if supervisor is not None:
            try:
                (output / "run/stop.request").write_text("stop", encoding="utf-8")
                supervisor.wait(timeout=25)
            except (OSError, subprocess.TimeoutExpired):
                terminate(supervisor, lifetime)
            finally:
                if lifetime:
                    lifetime.close()
        if stream:
            stream.close()
        with socket.socket() as probe:
            proof["port_closed"] = probe.connect_ex(("127.0.0.1", port)) != 0
        if not proof["port_closed"]:
            proof["status"] = "failed"
        (output / "verification.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": proof["status"], "report": str(output / "verification.json"), "port_closed": proof["port_closed"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    run()
