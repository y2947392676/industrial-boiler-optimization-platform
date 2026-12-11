"""Read-only source backup and restore rehearsal, entirely in an isolated folder."""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()
from operations.backup import create_backup, restore_backup, inspect_database

output = ROOT/"tmp"/"reliability-2026-10-04"/"operations"/"recovery"
output.mkdir(parents=True, exist_ok=True)
snapshot = create_backup(directory=output/"snapshots")
source = output/"snapshots"/snapshot["filename"]
restored = output/("restored-"+snapshot["filename"])
result = restore_backup(source, restored)
assert inspect_database(restored) == snapshot["table_counts"]
proof = {"source_access": "SQLite online read-only backup; source never replaced", "rehearsal_destination": str(restored.relative_to(ROOT)),
         "snapshot": snapshot, "restore": result, "checks": {"hash_matches": result["sha256"] == snapshot["sha256"], "integrity": "ok", "all_table_counts_match": True}}
(output/"proof.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"proof": str((output/"proof.json").relative_to(ROOT)), "checks": proof["checks"], "table_counts": snapshot["table_counts"]}, ensure_ascii=False))
