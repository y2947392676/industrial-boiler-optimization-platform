"""Versioned local software bundle: allowlisted assets, hashes, clean-directory rehearsal."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import secrets
import shutil
import subprocess
import sys
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "steamlab-software-bundle-v1"
MANIFEST = "delivery-manifest.json"
FORBIDDEN_PARTS = {".local", ".secret", ".secrets", ".venv", "node_modules", "__pycache__", "backups", "pre-restore", "tmp", ".git"}
FORBIDDEN_SUFFIXES = {".sqlite3", ".db", ".key", ".pem", ".pfx", ".secret", ".log", ".pyc"}


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_name(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name or not path.parts:
        raise ValueError("Unsafe archive path")
    if any(part in FORBIDDEN_PARTS or part.startswith(".env") for part in path.parts) or path.suffix.lower() in FORBIDDEN_SUFFIXES:
        raise ValueError("Private/runtime asset is forbidden in a software bundle: "+name)
    return path


def assets(root):
    files = set()
    for directory in ("backend", "scripts"):
        files.update(path for path in (root/directory).rglob("*") if path.is_file() and path.suffix in (".py", ".cjs", ".mjs"))
    for directory in ("frontend/src", "frontend/public", "frontend/dist", "data/raw", "data/processed", "data/models"):
        files.update(path for path in (root/directory).rglob("*") if path.is_file())
    for name in ("README.md", "requirements.txt", "requirements.lock.txt", "Start-Demo.ps1", "Stop-Demo.ps1", "启动演示.cmd", "frontend/package.json", "frontend/pnpm-lock.yaml", "frontend/pnpm-workspace.yaml", "frontend/tsconfig.json", "frontend/tsconfig.contracts.json", "frontend/vite.config.ts", "frontend/index.html", "data/README.md", "sources/public_data_manifest.json"):
        if (root/name).is_file():
            files.add(root/name)
    # Reproducibility evidence is data, not a new claim of physical validation.
    for name in ("control-validation.json", "control-validation-protocol.json", "thermal-header.json", "sources-index-thermal.json"):
        files.add(root/"docs/research/2026-10-04"/name)
    for name in ("本地运行与恢复手册_2026-10-04.md", "软件交付与统一验证_2026-10-04.md", "系统整理与交付验证_2026-10-04.md", "建模与控制升级_2026-10-04.md", "模型与数据说明.md", "公开模型基线复核_2026-10-03.md"):
        if (root/"docs"/name).is_file():
            files.add(root/"docs"/name)
    result = []
    for path in sorted(files):
        relative = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts:
            continue
        safe_name(relative)
        if path.is_symlink() or not path.is_file():
            raise ValueError("Missing or linked software asset: "+relative)
        result.append((relative, path))
    return result


def dependencies(root):
    result = []
    for line in (root/"requirements.lock.txt").read_text(encoding="utf-8-sig").splitlines():
        if "==" not in line or line.startswith("#"):
            continue
        name, expected = line.strip().split("==", 1)
        try:
            installed = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            installed = None
        result.append({"package": name, "expected": expected, "installed": installed, "matches": installed == expected})
    return result


def build(root, output, version):
    output.mkdir(parents=True, exist_ok=True)
    files = [{"path": relative, "bytes": path.stat().st_size, "sha256": sha(path)} for relative, path in assets(root)]
    if "frontend/dist/index.html" not in {entry["path"] for entry in files}:
        raise ValueError("Build frontend/dist before creating a delivery bundle")
    identifier = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:12]
    public = json.loads((root/"sources/public_data_manifest.json").read_text(encoding="utf-8-sig"))
    manifest = {"schema": SCHEMA, "version": version, "content_id": identifier, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Software, public research data, trained local model artifacts and frontend build; not a machine image or user database backup",
        "excluded": ["user databases and database snapshots", "accounts/sessions", "local signing keys and environment credentials", "logs and temporary files", "Python/Node runtimes and installed dependencies"],
        "build_environment": {"python": platform.python_version(), "platform": platform.platform()},
        "python_dependencies": dependencies(root), "frontend_lock": "frontend/pnpm-lock.yaml",
        "database": {"migrations": [row["path"] for row in files if "/migrations/" in row["path"]], "user_database_included": False, "restore_policy": "Restore a separate private SQLite backup only after validating hashes/schema and stopping its services; retain the old database"},
        "data_licenses": [{key: source.get(key) for key in ("source_id", "license", "license_url", "attribution")} for source in public["sources"]],
        "distribution_note": "Local handoff only. Included sources retain their own licenses, including Cogen noncommercial/share-alike terms and SteamGen's non-standard license status; this manifest grants no additional rights.",
        "verification_entry": "python scripts/verify_system.py", "files": files}
    target = output/("steamlab-"+version+"-"+identifier+".zip")
    if target.exists():
        raise ValueError("This exact content bundle already exists; do not overwrite archived evidence")
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        for entry in files:
            archive.write(root/entry["path"], entry["path"])
    manifest_path = target.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    result = verify_archive(target)
    result.update(archive=str(target), archive_sha256=sha(target), manifest=str(manifest_path))
    return result


def verify_archive(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(name.casefold() for name in names)):
            raise ValueError("Duplicate archive path")
        for info in archive.infolist():
            safe_name(info.filename)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Symlink in software bundle")
        manifest = json.loads(archive.read(MANIFEST))
        if manifest.get("schema") != SCHEMA:
            raise ValueError("Unknown bundle schema")
        entries = manifest.get("files", [])
        if {row["path"] for row in entries}|{MANIFEST} != set(names) or len(entries)+1 != len(names):
            raise ValueError("Archive contents differ from manifest")
        for row in entries:
            with archive.open(row["path"]) as stream:
                digest = hashlib.sha256()
                size = 0
                for chunk in iter(lambda: stream.read(1024*1024), b""):
                    size += len(chunk)
                    digest.update(chunk)
            if size != row["bytes"] or digest.hexdigest() != row["sha256"]:
                raise ValueError("Asset checksum mismatch: "+row["path"])
    return {"status": "verified", "version": manifest["version"], "content_id": manifest["content_id"], "files_verified": len(entries), "private_runtime_assets_excluded": True}


def extract(path, destination):
    result = verify_archive(path)
    destination = destination.resolve()
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Extraction destination must be empty; existing directories are never overwritten")
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            safe_name(name)
            target = (destination/name).resolve()
            if not target.is_relative_to(destination):
                raise ValueError("Extraction path escaped destination")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, target.open("xb") as sink:
                shutil.copyfileobj(source, sink)
    return result


def preflight(root):
    manifest = json.loads((root/MANIFEST).read_text(encoding="utf-8"))
    if manifest.get("schema") != SCHEMA:
        raise ValueError("Unknown bundle schema")
    for row in manifest["files"]:
        safe_name(row["path"])
        path = root/row["path"]
        if not path.is_file() or path.stat().st_size != row["bytes"] or sha(path) != row["sha256"]:
            raise ValueError("Installed asset changed or missing: "+row["path"])
    packages = dependencies(root)
    if not all(row["matches"] for row in packages):
        raise ValueError("Python dependency versions do not match requirements.lock.txt: "+json.dumps([row for row in packages if not row["matches"]]))
    return {"status": "passed", "version": manifest["version"], "files_verified": len(manifest["files"]), "python_dependencies": packages, "python": platform.python_version(), "manifest_build_python": manifest["build_environment"]["python"], "scope": "Hash and dependency preflight; runtime/migration/model use is checked separately by verify_system.py"}


def rehearse(path, output):
    output.mkdir(parents=True, exist_ok=False)
    restored = output/"clean-software"
    verified = extract(path, restored)
    checked = preflight(restored)
    environment = os.environ.copy()
    environment["BOILER_SECRET_KEY"] = secrets.token_urlsafe(64)
    sys.path.insert(0, str(ROOT/"backend"))
    from jobs.processes import spawn_owned, terminate
    with (output/"startup.log").open("wb") as log:
        process, lifetime = spawn_owned([sys.executable, str(restored/"scripts/verify_system.py"), "--skip-build", "--skip-backend-tests", "--smoke-only", "--output", str(output/"startup")], cwd=restored, env=environment, stdout=log, stderr=subprocess.STDOUT)
        try:
            result = process.wait(timeout=180)
        finally:
            terminate(process, lifetime)
    if result:
        raise RuntimeError("Clean-directory startup failed; see "+str(output/"startup.log"))
    runtime = json.loads((output/"startup/verification.json").read_text(encoding="utf-8"))
    result = {"status": "passed", "archive": str(path), "archive_sha256": sha(path), "archive_verification": verified, "preflight": checked, "startup_verification": runtime,
              "boundary": "Verified extracted software in a fresh directory and newly migrated database, using the existing machine's Python runtime and pinned dependencies. No old user database, Node dependencies, signing key or OS installation was restored. This is not complete-machine recovery."}
    (output/"rehearsal.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": "passed", "report": str(output/"rehearsal.json"), "files_verified": checked["files_verified"], "isolated_port_closed": runtime["isolated_port_closed"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("build")
    create.add_argument("--version", default="2026.10.04")
    create.add_argument("--output", type=Path, default=ROOT/"tmp/refinement-2026-10-04/delivery/packages")
    verify = sub.add_parser("verify")
    verify.add_argument("archive", type=Path)
    unpack = sub.add_parser("extract")
    unpack.add_argument("archive", type=Path)
    unpack.add_argument("--destination", type=Path, required=True)
    check = sub.add_parser("preflight")
    check.add_argument("--root", type=Path, default=ROOT)
    practice = sub.add_parser("rehearse")
    practice.add_argument("archive", type=Path)
    practice.add_argument("--output", type=Path, default=ROOT/"tmp/refinement-2026-10-04/delivery"/("rehearsal-"+uuid.uuid4().hex[:8]))
    options = parser.parse_args()
    if options.action == "build":
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,60}", options.version):
            raise ValueError("Invalid release version")
        result = build(ROOT, options.output, options.version)
    elif options.action == "verify":
        result = verify_archive(options.archive)
    elif options.action == "extract":
        result = extract(options.archive, options.destination)
    elif options.action == "preflight":
        result = preflight(options.root.resolve())
    else:
        result = rehearse(options.archive.resolve(), options.output.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
