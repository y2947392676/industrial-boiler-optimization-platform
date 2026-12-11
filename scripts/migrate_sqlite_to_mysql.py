"""Copy preserved application records into an empty MySQL application database.

Run after stopping the platform. Takes a consistent SQLite snapshot, keeps IDs,
compares semantic serialized records inside the target transaction, and NEVER
activates the new backend automatically. Credentials and rows are not logged.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import socket
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
LABELS = ("auth", "sessions", "api", "jobs", "operations", "reviews")
EXCLUDED = ("auth.permission",)


def canonical(raw):
    records = json.loads(raw)
    def normalize(value):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, dict):
            return {key: normalize(item) for key, item in value.items()}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        return value
    records = normalize(records)
    for item in records:
        for key in ("groups", "user_permissions", "permissions"):
            if key in item["fields"]:
                item["fields"][key] = sorted(item["fields"][key], key=lambda x: json.dumps(x, sort_keys=True))
    records.sort(key=lambda x: (x["model"], str(x.get("pk"))))
    return json.dumps(records, ensure_ascii=True, sort_keys=True, separators=(",", ":")), Counter(x["model"] for x in records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-config", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=ROOT / "backend" / "db.sqlite3")
    args = parser.parse_args()
    if os.environ.get("BOILER_DATABASE_PATH"):
        raise RuntimeError("Clear the SQLite override before migrating.")
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 8000)) == 0:
            raise RuntimeError("Stop the local platform before creating the migration snapshot.")
    os.environ["BOILER_DB_CONFIG"] = str(args.target_config.resolve())
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    import django
    django.setup()
    from django.apps import apps
    from django.core.management import call_command
    from django.db import connection, connections, transaction
    from config.database import sqlite_settings
    if connection.vendor != "mysql" or connection.settings_dict["NAME"] not in ("boiler_platform", "boiler_platform_verify"):
        raise RuntimeError("Only the dedicated project MySQL databases are supported.")
    # Stop-Demo verifies process ownership before stopping web/worker services.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = ROOT / ".local" / "migration" / stamp
    folder.mkdir(parents=True, exist_ok=False)
    source = args.source.resolve()
    if not source.is_file():
        raise RuntimeError("Source database does not exist.")
    snapshot = folder / "original.sqlite3"
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(snapshot) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("Source snapshot failed integrity verification.")
    legacy = dict(connection.settings_dict)
    legacy.update(sqlite_settings(snapshot))
    legacy.update(USER="", PASSWORD="", HOST="", PORT="", CONN_MAX_AGE=0)
    connections.databases["legacy"] = legacy
    call_command("migrate", interactive=False, verbosity=0)
    exempt_seed_models = {"jobs.workerstate", "operations.accountguard", "operations.platformsettings"}
    for label in LABELS:
        for model in apps.get_app_config(label).get_models():
            if model._meta.label_lower in EXCLUDED or model._meta.label_lower in exempt_seed_models:
                continue
            if model.objects.exists():
                raise RuntimeError("Target contains application data. No existing records were overwritten.")
    def export(alias):
        stream = io.StringIO()
        call_command("dumpdata", *LABELS, database=alias, exclude=list(EXCLUDED),
                     use_natural_foreign_keys=True, stdout=stream, verbosity=0)
        return stream.getvalue()
    before = export("legacy")
    reference, counts = canonical(before)
    fixture = folder / "original-records.json"
    fixture.write_text(before, encoding="utf-8")
    with transaction.atomic():
        call_command("loaddata", str(fixture), verbosity=0)
        after, target_counts = canonical(export("default"))
        numeric_deltas = []
        invalid_differences = []
        def compare(left, right, path="records"):
            if left == right:
                return
            if isinstance(left, float) and isinstance(right, (float, int)) and not isinstance(right, bool):
                delta = abs(left-right)
                numeric_deltas.append({"path": path, "absolute": delta, "ulps": delta/max(math.ulp(left), math.ulp(right))})
                return
            if isinstance(left, dict) and isinstance(right, dict) and left.keys() == right.keys():
                for key in left:
                    compare(left[key], right[key], path+"."+str(key))
            elif isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
                for index, (a,b) in enumerate(zip(left,right)):
                    compare(a,b,path+"["+str(index)+"]")
            else:
                invalid_differences.append(path)
        compare(json.loads(reference), json.loads(after))
        precision = {"changed_float_count": len(numeric_deltas),
                     "max_absolute_delta": max((item["absolute"] for item in numeric_deltas), default=0),
                     "max_ulps": max((item["ulps"] for item in numeric_deltas), default=0)}
        # MySQL's binary JSON double -> text conversion was observed to differ
        # by <= 2 IEEE-754 units in the last place. IDs, strings, integers,
        # structure and relationships must still match exactly.
        if invalid_differences or precision["max_ulps"] > 2 or counts != target_counts:
            # Log field names/counts only; never dump account values or records.
            old = {(item["model"], str(item.get("pk"))): item["fields"] for item in json.loads(reference)}
            new = {(item["model"], str(item.get("pk"))): item["fields"] for item in json.loads(after)}
            differing_fields = {}
            for identity in old.keys() | new.keys():
                fields = old.get(identity, {}); other = new.get(identity, {})
                changed = [key for key in fields.keys() | other.keys() if fields.get(key) != other.get(key)]
                if changed:
                    differing_fields.setdefault(identity[0], set()).update(changed)
            print(json.dumps({"source_counts": dict(counts), "target_counts": dict(target_counts), "differing_fields": {key: sorted(value) for key, value in differing_fields.items()}, "numeric_precision": precision, "invalid_difference_paths": invalid_differences[:8]}, indent=2))
            raise RuntimeError("Semantic verification failed; MySQL transaction was rolled back.")
        connection.check_constraints()
    proof = {"status": "verified", "created_at": datetime.now(timezone.utc).isoformat(),
             "target_database": connection.settings_dict["NAME"], "source_snapshot": str(snapshot.relative_to(ROOT)),
             "source_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
             "canonical_records_sha256": hashlib.sha256(reference.encode()).hexdigest(),
             "mysql_canonical_records_sha256": hashlib.sha256(after.encode()).hexdigest(),
             "numeric_precision": precision,
             "counts": dict(counts), "verification": "IDs, record structure, non-floating fields and natural-key relations match; JSON doubles differ by at most 2 IEEE-754 ULPs. Original SQLite and serialized records preserved. Foreign keys checked.",
             "activated": False}
    (folder / "verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    output = ROOT / "docs" / "research" / "2026-10-09" / "database"
    output.mkdir(parents=True, exist_ok=True)
    (output / "migration-verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
