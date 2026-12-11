"""Archive this local verification run; no model training or service mutation."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/research/2026-10-04/reliability"
OUT.mkdir(parents=True, exist_ok=True)
FILES = {
    "backend-tests.log": "tmp/reliability-2026-10-04/backend-tests.log",
    "jobs-process-proof.json": "tmp/reliability-2026-10-04/jobs/process-proof.json",
    "ui-race-proof.json": "tmp/reliability-2026-10-04/jobs/ui-race-probe.json",
    "supervisor-proof.json": "tmp/reliability-2026-10-04/operations/supervisor-99e9ad21/proof.json",
    "account-concurrency-proof.json": "tmp/reliability-2026-10-04/operations/concurrency-de6bde89/proof.json",
    "recovery-proof.json": "tmp/reliability-2026-10-04/operations/recovery/proof.json",
    "browser-real.json": "tmp/reliability-2026-10-04/e2e/browser-results.json",
    "browser-task-actions.json": "tmp/reliability-2026-10-04/e2e/task-actions.json",
    "browser-review-fixtures.json": "tmp/reliability-2026-10-04/operator/verification.json",
    "live-smoke.json": "tmp/reliability-2026-10-04/live/verification.json",
    "activation.json": "tmp/reliability-2026-10-04/activation.json",
}
for name, source in FILES.items():
    shutil.copy2(ROOT / source, OUT / name)
log = (OUT / "backend-tests.log").read_text(encoding="utf-8-sig")
assert "Ran 95 tests" in log and "\nOK" in log
paths = ["frontend/src/App.vue", "frontend/src/runtime.ts", "frontend/src/workbench.ts",
         "frontend/src/components/OperationsCenter.vue", "frontend/src/components/ReviewPanel.vue", "frontend/src/components/ModalFrame.vue",
         "backend/config/settings.py", "backend/api/views.py", "backend/jobs/runtime.py", "backend/jobs/processes.py", "backend/jobs/service.py",
         "backend/operations/views.py", "backend/operations/backup.py", "backend/operations/supervisor.py", "backend/reviews/views.py", "Start-Demo.ps1", "Stop-Demo.ps1"]
health = json.load(urllib.request.urlopen("http://127.0.0.1:8000/api/ops/health/", timeout=10))
manifest = {
    "date": "2026-10-04",
    "scope": "Local reliability and simulation review workflow. No factory acquisition, physical equipment command, target-plant calibration or energy-saving claim.",
    "backend_tests": {"passed": 95, "failed": 0},
    "real_browser_isolated_checks": 29, "review_browser_fixture_checks": 36,
    "user_service_read_only_checks": 10, "worker_process_fault_checks": 6, "delayed_response_race_checks": 6,
    "supervisor_checks": ["web_actual_interpreter_restart", "worker_actual_interpreter_restart", "graceful_stop_all_owned_pids", "killed_supervisor_closes_all_owned_pids"],
    "original_experiments_preserved": 21, "factory_validation": False, "main_accounts_created": 0,
    "current_service_health": health,
    "frontend_entry": re.search(r'/assets/index-[^\"]+\.js', (ROOT / "frontend/dist/index.html").read_text(encoding="utf-8")).group(),
    "checks_files": {name: hashlib.sha256((OUT / name).read_bytes()).hexdigest() for name in FILES},
    "implementation_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in paths},
    "limits": [
        "Loopback HTTP only. Deployment checks retain HTTPS/HSTS and secure-cookie warnings W004/W008/W012/W016; none silenced.",
        "Supervisor restarts children, not itself. No Windows boot/login service was installed.",
        "Database backup excludes model/data/frontend assets and local signing key.",
        "No long-duration soak or factory-network/control acceptance performed.",
        "Initial bootstrap retains synchronous cached default simulation; submitted calculations use persistent jobs.",
        "New operational contracts are typed; repository-wide strict migration is not complete.",
        "Vite retains the >500 kB chunk-size advisory; build and browser workflows pass.",
    ],
}
target = OUT / "validation.json"
target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
index = ROOT / "sources/来源清单.json"
data = json.loads(index.read_text(encoding="utf-8-sig"))
relative = target.relative_to(ROOT).as_posix()
data["related_manifests"] = [item for item in data.get("related_manifests", []) if item["project_relative_path"] != relative]
data["related_manifests"].append({
    "project_relative_path": relative, "kind": "local_runtime_and_review_workflow_validation",
    "bytes": target.stat().st_size, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "verified_on": "2026-10-04",
    "note": "95 backend tests, isolated UI/API checks, explicit browser fixtures, process and backup recovery proofs; original 21 experiments preserved. Not factory validation.",
})
index.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("Archived local verification and refreshed source manifest.")
