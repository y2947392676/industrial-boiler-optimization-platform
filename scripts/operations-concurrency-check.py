"""Real file-backed SQLite races, isolated from the user's application database."""
import json
import os
from pathlib import Path
import sys
import socket
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/"tmp"/"reliability-2026-10-04"/"operations"/("concurrency-"+uuid.uuid4().hex[:8])
OUT.mkdir(parents=True)
with socket.socket() as available:
    available.bind(("127.0.0.1", 0))
    unused_port = available.getsockname()[1]
os.environ.update(DJANGO_SETTINGS_MODULE="config.settings", BOILER_DATABASE_PATH=str(OUT/"isolated.sqlite3"), BOILER_RUNTIME_DIR=str(OUT/"run"), BOILER_BACKUP_DIR=str(OUT/"backup"), BOILER_PORT=str(unused_port))
sys.path.insert(0, str(ROOT/"backend"))
import django
django.setup()
from django.core.management import call_command
from django.test import Client
from django.contrib.auth import get_user_model
from django.db import close_old_connections
from operations.backup import create_backup, restore_backup
from operations.runtime_lock import exclusive_lock

call_command("migrate", verbosity=0, interactive=False)
barrier = threading.Barrier(2)


def bootstrap(index):
    client = Client(enforce_csrf_checks=True)
    token = client.get("/api/ops/session/").json()["csrf_token"]
    barrier.wait()
    response = client.post("/api/ops/setup/", json.dumps({"username": "owner_"+str(index), "password": "Fixture-Diverse!2026"}), content_type="application/json", HTTP_X_CSRFTOKEN=token, REMOTE_ADDR="127.0.0.1")
    result = response.status_code
    close_old_connections()
    return result


with ThreadPoolExecutor(max_workers=2) as pool:
    setup_results = sorted(pool.map(bootstrap, [1, 2]))
assert setup_results == [201, 409], setup_results
User = get_user_model()
assert User.objects.count() == 1
second = User.objects.create_user("second_admin", password="Fixture-Diverse!2026", is_staff=True, is_superuser=True)
identities = list(User.objects.values_list("id", flat=True))
barrier = threading.Barrier(2)


def demote(identity):
    client = Client(enforce_csrf_checks=True)
    client.force_login(User.objects.get(pk=identity))
    token = client.get("/api/ops/session/").json()["csrf_token"]
    barrier.wait()
    response = client.post(f"/api/ops/users/{identity}/", json.dumps({"role": "viewer"}), content_type="application/json", HTTP_X_CSRFTOKEN=token)
    result = response.status_code
    close_old_connections()
    return result


with ThreadPoolExecutor(max_workers=2) as pool:
    demote_results = sorted(pool.map(demote, identities))
assert demote_results == [200, 409], demote_results
assert User.objects.filter(is_active=True, is_superuser=True).count() == 1
manifest = create_backup()
locked_restore_rejected = False
with exclusive_lock(OUT/"run"/"supervisor.lock"):
    try:
        restore_backup(OUT/"backup"/manifest["filename"], OUT/"isolated.sqlite3")
    except ValueError as exc:
        locked_restore_rejected = str(exc) == "service_lock_active"
assert locked_restore_rejected
proof = {"database": str((OUT/"isolated.sqlite3").relative_to(ROOT)), "concurrent_setup_statuses": setup_results, "concurrent_admin_demotion_statuses": demote_results, "remaining_active_admins": 1, "running_service_restore_rejected": locked_restore_rejected}
(OUT/"proof.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
print(json.dumps(proof, ensure_ascii=False))
