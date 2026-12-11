"""Owned-process fault injection on port 8013 and an isolated database only."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/"tmp"/"reliability-2026-10-04"/"operations"/("supervisor-"+uuid.uuid4().hex[:8])
OUT.mkdir(parents=True)
PORT = 8013
with socket.socket() as probe:
    probe.bind(("127.0.0.1", PORT))
environment = os.environ.copy()
environment.update(BOILER_DATABASE_PATH=str(OUT/"isolated.sqlite3"), BOILER_RUNTIME_DIR=str(OUT/"run"), BOILER_BACKUP_DIR=str(OUT/"backups"), BOILER_JOB_RUNTIME_DIR=str(OUT/"jobs"), BOILER_PORT=str(PORT))
flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
subprocess.run([sys.executable, str(ROOT/"backend"/"manage.py"), "migrate", "--noinput"], env=environment, cwd=ROOT, stdout=subprocess.DEVNULL, check=True, creationflags=flags)
sys.path.insert(0, str(ROOT/"backend"))
from jobs.processes import spawn_owned


def state():
    return json.loads((OUT/"run"/"supervisor.json").read_text(encoding="utf-8"))


def health():
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/ops/health/", timeout=2) as reply:
        return json.load(reply)


def wait_for(condition, timeout=35):
    until = time.monotonic()+timeout
    while time.monotonic() < until:
        try:
            result = condition()
            if result:
                return result
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.25)
    raise AssertionError("Timed out waiting for isolated supervisor condition")


def children(pid):
    command = f'Get-CimInstance Win32_Process -Filter "ParentProcessId = {int(pid)}" | Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress'
    value = subprocess.check_output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command], creationflags=flags, encoding="utf-8", errors="replace").strip()
    if not value:
        return []
    rows = json.loads(value)
    return rows if isinstance(rows, list) else [rows]


def tree(pid):
    result, queue = [pid], [pid]
    while queue:
        for child in children(queue.pop()):
            identity = child["ProcessId"]
            result.append(identity)
            queue.append(identity)
    return result


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def alive(pid):
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
    finally:
        kernel.CloseHandle(handle)


def kill_owned(pid):
    handle = kernel.OpenProcess(0x0001, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.TerminateProcess(handle, 99):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(handle)


proof = {"port": PORT, "database": str((OUT/"isolated.sqlite3").relative_to(ROOT)), "checks": {}}
process = protection = None
log = (OUT/"probe-supervisor.log").open("wb")
try:
    process, protection = spawn_owned([sys.executable, "-m", "operations.supervisor"], cwd=ROOT/"backend", env=environment, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
    wait_for(lambda: health().get("status") == "ready")
    assert state()["database"] == str((OUT/"isolated.sqlite3").resolve())
    for service in ("web", "worker"):
        previous = state()["services"][service]["pid"]
        owned = tree(previous)
        actual = owned[-1]
        assert actual != state()["pid"]
        kill_owned(actual)
        wait_for(lambda: state()["services"][service]["pid"] not in (None, previous) and health().get("status") == "ready")
        proof["checks"][service+"_actual_interpreter_restart"] = {"killed_pid": actual, "previous_wrapper": previous, "new_wrapper": state()["services"][service]["pid"], "restart_count": state()["services"][service]["restart_count"]}
        print(service+" actual interpreter restarted and health ready", flush=True)
    before_stop = tree(process.pid)
    (OUT/"run"/"stop.request").write_text("stop", encoding="utf-8")
    process.wait(timeout=25)
    wait_for(lambda: all(not alive(pid) for pid in before_stop), timeout=10)
    protection.close()
    protection = None
    proof["checks"]["graceful_stop_all_owned_pids"] = before_stop
    process, protection = spawn_owned([sys.executable, "-m", "operations.supervisor"], cwd=ROOT/"backend", env=environment, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
    wait_for(lambda: health().get("status") == "ready")
    before_kill = tree(process.pid)
    supervisor_actual = state()["pid"]
    kill_owned(supervisor_actual)
    process.wait(timeout=15)
    wait_for(lambda: all(not alive(pid) for pid in before_kill), timeout=10)
    proof["checks"]["killed_supervisor_closes_all_owned_pids"] = before_kill
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", PORT)) != 0
    proof["checks"]["isolated_port_closed"] = True
finally:
    if protection:
        protection.close()
    if process:
        process.wait(timeout=15)
    log.close()
(OUT/"proof.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
print(json.dumps({"proof": str((OUT/"proof.json").relative_to(ROOT)), **proof}, ensure_ascii=False), flush=True)
