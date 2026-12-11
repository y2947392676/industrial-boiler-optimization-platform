"""Online SQLite/MySQL backups and explicit, stopped-service restore.

MySQL dump checks verify file hashes/completion, not restore readiness. An
isolated restore rehearsal is separate evidence and is never implied here.
"""
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import uuid
from contextlib import closing, contextmanager, ExitStack
from datetime import datetime, timezone
from pathlib import Path
from django.conf import settings

VERIFICATION_SCHEMA = "boiler-backup-verification-v1"
SQLITE_SCHEMA = "boiler-sqlite-backup-v1"
MYSQL_SCHEMA = "boiler-mysql-backup-v1"


def _mysql_configured():
    return settings.DATABASES["default"]["ENGINE"].endswith(".mysql")


def _read_json(path):
    path = Path(path)
    if path.stat().st_size > 256 * 1024:
        raise ValueError("backup_metadata_too_large")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("invalid_backup_metadata")
    return value


def _write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".partial")
    try:
        temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _file_fingerprint(path):
    stat = Path(path).stat()
    # Nanosecond times/inodes remain strings to avoid JavaScript integer rounding.
    return {"size_bytes": stat.st_size, "mtime_ns": str(stat.st_mtime_ns), "ctime_ns": str(stat.st_ctime_ns),
            "device": str(stat.st_dev), "inode": str(stat.st_ino)}


def _backup_fingerprint(path):
    return {"database": _file_fingerprint(path), "manifest": _file_fingerprint(Path(path).with_suffix(".manifest.json"))}


def _snapshot_path(folder, filename):
    if (not isinstance(filename, str) or not filename or len(filename) > 512
            or "\\" in filename or ":" in filename or filename.startswith("/")
            or any(part in ("", ".", "..") for part in filename.split("/"))
            or not filename.endswith((".sqlite3", ".sql"))):
        raise ValueError("invalid_backup_filename")
    folder = Path(folder).resolve()
    current = folder
    for part in filename.split("/"):
        current = current / part
        if current.is_symlink() or current.is_junction():
            raise ValueError("invalid_backup_filename")
    result = (folder / filename).resolve()
    if not result.is_relative_to(folder):
        raise ValueError("invalid_backup_filename")
    return result


def _latest_manifest(folder):
    folder = Path(folder).resolve()
    if not folder.exists():
        return None
    candidates = []
    visited = 0
    mysql = _mysql_configured()
    def unreadable(error):
        raise error
    for directory, children, names in os.walk(folder, followlinks=False, onerror=unreadable):
        visited += 1
        if visited > 10000:
            raise ValueError("backup_catalog_limit")
        children[:] = [name for name in children if not (Path(directory)/name).is_symlink() and not (Path(directory)/name).is_junction()]
        for name in names:
            if not name.endswith('.manifest.json'):
                continue
            path = Path(directory) / name
            if path.is_symlink():
                continue
            manifest = _read_json(path)
            if manifest.get('schema') != (MYSQL_SCHEMA if mysql else SQLITE_SCHEMA):
                continue
            if mysql and manifest.get('database') != str(settings.DATABASES['default']['NAME']):
                continue
            timestamp = manifest.get('created_at')
            if not isinstance(timestamp, str):
                raise ValueError('invalid_backup_timestamp')
            created = datetime.fromisoformat(timestamp)
            if created.tzinfo is None:
                raise ValueError('invalid_backup_timestamp')
            candidates.append((created, path.relative_to(folder).as_posix(), path))
            if len(candidates) > 2000:
                raise ValueError('backup_catalog_limit')
    return max(candidates, default=(None, '', None), key=lambda item: (item[0], item[1]))[2]


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_database(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True, timeout=30)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("backup_integrity_failed")
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        counts = {name: db.execute('SELECT COUNT(*) FROM "'+name.replace('"', '""')+'"').fetchone()[0] for name in tables}
        return counts


def create_backup(database=None, directory=None):
    # An explicit file source retains the SQLite export/rollback workflow even
    # after this installation's default backend has changed to MySQL.
    if database is None and _mysql_configured():
        return _create_mysql_backup(directory)
    source = Path(database or settings.DATABASES["default"]["NAME"]).resolve()
    folder = Path(directory or settings.OPERATIONS_BACKUP_DIR).resolve()
    if not source.is_file():
        raise ValueError("database_not_found")
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    name = "boiler-"+now.strftime("%Y%m%dT%H%M%S")+"-"+uuid.uuid4().hex[:8]+".sqlite3"
    destination = folder/name
    partial = destination.with_suffix(".partial")
    with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True, timeout=30)) as src, closing(sqlite3.connect(partial, timeout=30)) as dst:
        src.backup(dst, pages=256, sleep=.05)
    counts = inspect_database(partial)
    partial.replace(destination)
    manifest = {"schema": SQLITE_SCHEMA, "status": "verified", "created_at": now.isoformat(), "filename": name,
                "sha256": digest(destination), "size_bytes": destination.stat().st_size, "integrity": "ok", "table_counts": counts,
                "scope": "SQLite accounts, experiments, jobs, reviews and audit only; model/data assets and local signing key are not included"}
    _write_json(destination.with_suffix(".manifest.json"), manifest)
    # The durable verification record is written only after validating the final
    # snapshot and manifest, not merely after a successful copy operation.
    verified = verify_backup(destination)
    manifest.update(checked_at=verified["checked_at"], fingerprint=verified["fingerprint"], verification="deep")
    return manifest


def validate_backup(path):
    source = Path(path).resolve()
    try:
        before = _backup_fingerprint(source)
        manifest = _read_json(source.with_suffix(".manifest.json"))
        schema = manifest.get("schema")
        if schema not in (SQLITE_SCHEMA, MYSQL_SCHEMA) or manifest.get("filename") != source.name or manifest.get("sha256") != digest(source) or manifest.get("size_bytes") != source.stat().st_size:
            raise ValueError("backup_hash_mismatch")
        if schema == SQLITE_SCHEMA:
            counts = inspect_database(source)
            if counts != manifest.get("table_counts"):
                raise ValueError("backup_counts_mismatch")
        elif source.suffix != ".sql" or _inspect_mysql_dump(source) != manifest.get("tables"):
            raise ValueError("backup_mysql_dump_mismatch")
        if _backup_fingerprint(source) != before:
            raise ValueError("backup_changed_during_verification")
        return manifest
    except (OSError, json.JSONDecodeError, sqlite3.Error) as exc:
        raise ValueError("backup_invalid") from exc


def verify_backup(path):
    """Explicit deep check; cache its timestamp and exact file-metadata snapshot.

    The lightweight health path never calls this or reads SQLite data pages.
    A cached check is historical evidence, not a new content hash computation.
    """
    source = Path(path).resolve()
    before = _backup_fingerprint(source)
    try:
        manifest = validate_backup(source)
        if _backup_fingerprint(source) != before:
            raise ValueError("backup_changed_during_verification")
    except ValueError as exc:
        _write_json(source.with_suffix(".verification.json"), {"schema": VERIFICATION_SCHEMA, "status": "invalid",
                    "checked_at": datetime.now(timezone.utc).isoformat(), "fingerprint": before, "sha256": None, "reason": str(exc)})
        raise
    checked_at = datetime.now(timezone.utc).isoformat()
    record = {"schema": VERIFICATION_SCHEMA, "status": "verified", "checked_at": checked_at,
              "fingerprint": before, "sha256": manifest["sha256"]}
    _write_json(source.with_suffix(".verification.json"), record)
    return {**{key: manifest[key] for key in ("created_at", "filename", "sha256", "size_bytes", "scope")},
            **{key: record[key] for key in ("status", "checked_at", "fingerprint")},
            "verification": "checksum" if manifest["schema"] == MYSQL_SCHEMA else "deep",
            **({"engine": "mysql", "restore_tested": False} if manifest["schema"] == MYSQL_SCHEMA else {})}


def verify_selected_backup(filename=None, directory=None):
    folder = Path(directory or settings.OPERATIONS_BACKUP_DIR).resolve()
    if filename is None:
        latest = _latest_manifest(folder)
        if latest is None:
            raise ValueError("backup_not_found")
        filename = str(latest.parent.relative_to(folder) / _read_json(latest)['filename']).replace('\\', '/')
        if _snapshot_path(folder, filename).with_suffix('.manifest.json') != latest.resolve():
            raise ValueError('invalid_backup_manifest')
    return verify_backup(_snapshot_path(folder, filename))


@contextmanager
def _assert_stopped(destination):
    production = None if _mysql_configured() else Path(settings.DATABASES["default"]["NAME"]).resolve()
    if destination is not None and destination != production:
        yield
        return
    with socket.socket() as probe:
        probe.settimeout(.3)
        if probe.connect_ex(("127.0.0.1", settings.LOCAL_HTTP_PORT)) == 0:
            raise ValueError("stop_services_before_restore")
    from .runtime_lock import exclusive_lock
    from jobs.runtime import WorkerLock, AlreadyRunning
    from alerts.runtime import monitor_lock
    from forecasting.runtime import trainer_lock
    with ExitStack() as stack:
        stack.enter_context(exclusive_lock(Path(settings.OPERATIONS_RUNTIME_DIR)/"supervisor.lock"))
        try:
            stack.enter_context(WorkerLock())
        except AlreadyRunning as exc:
            raise ValueError("stop_worker_before_restore") from exc
        stack.enter_context(monitor_lock())
        stack.enter_context(trainer_lock())
        yield


def restore_backup(path, destination):
    manifest = validate_backup(path)
    if manifest["schema"] == MYSQL_SCHEMA:
        return _restore_mysql_backup(path, destination, manifest)
    target = Path(destination).resolve()
    source = Path(path).resolve()
    if source == target:
        raise ValueError("restore_source_is_destination")
    with _assert_stopped(target):
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.with_name(target.name+"-wal").exists():
            raise ValueError("database_wal_present_close_connections_first")
        prior = None
        if target.exists():
            prior = create_backup(target, target.parent/"pre-restore")
        temporary = target.with_name(target.name+".restore-"+uuid.uuid4().hex)
        shutil.copyfile(source, temporary)
        inspect_database(temporary)
        os.replace(temporary, target)
    return {"status": "restored", "sha256": digest(target), "table_counts": manifest["table_counts"], "retained_previous": prior}


def last_backup_status():
    folder = Path(settings.OPERATIONS_BACKUP_DIR).resolve()
    latest = None
    try:
        latest = _latest_manifest(folder)
        if latest is None:
            return {"status": "none", "created_at": None, "filename": None, "checked_at": None, "fingerprint": None}
        manifest = _read_json(latest)
        if not isinstance(manifest.get('filename'), str):
            raise ValueError('invalid_backup_manifest')
        relative = (latest.parent.relative_to(folder) / manifest['filename']).as_posix()
        source = _snapshot_path(folder, relative)
        if source.with_suffix(".manifest.json") != latest.resolve() or manifest.get("schema") not in (SQLITE_SCHEMA, MYSQL_SCHEMA):
            raise ValueError("invalid_backup_manifest")
        fingerprint = _backup_fingerprint(source)
        summary = {key: manifest[key] for key in ("created_at", "filename", "sha256", "size_bytes", "scope")}
        summary.update(filename=relative, search_scope='configured_directory_recursive_same_database', latest_by='backup_creation_time')
        if manifest["schema"] == MYSQL_SCHEMA:
            summary.update(engine="mysql", content_verification="checksum", restore_tested=False)
        summary.update(status="unverified", checked_at=None, fingerprint=fingerprint, verification="cached_metadata")
        cache = source.with_suffix(".verification.json")
        if not cache.is_file():
            return summary
        record = _read_json(cache)
        if record.get("schema") != VERIFICATION_SCHEMA or not isinstance(record.get("checked_at"), str):
            return summary
        summary["checked_at"] = record["checked_at"]
        if record.get("fingerprint") != fingerprint:
            return {**summary, "status": "stale", "reason": "backup_files_changed_since_check"}
        if record.get("status") == "invalid":
            return {**summary, "status": "invalid", "reason": record.get("reason", "backup_invalid")}
        if record.get("status") != "verified" or record.get("sha256") != manifest.get("sha256"):
            return summary
        return {**summary, "status": "verified"}
    except (ValueError, KeyError, OSError):
        return {"status": "invalid", "created_at": None, "filename": latest.name if latest else None,
                "checked_at": None, "fingerprint": None, "verification": "cached_metadata"}


def _inspect_mysql_dump(path):
    """Check the completed dump format and table list without executing SQL."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size < 100:
        raise ValueError("backup_mysql_dump_incomplete")
    tables = []
    with path.open("rb") as stream:
        if not stream.readline().startswith(b"-- MySQL dump "):
            raise ValueError("backup_mysql_dump_invalid_header")
        stream.seek(max(0, path.stat().st_size - 4096))
        if b"-- Dump completed on " not in stream.read():
            raise ValueError("backup_mysql_dump_incomplete")
        stream.seek(0)
        for line in stream:
            match = re.match(rb"CREATE TABLE `((?:``|[^`])+)`", line)
            if match:
                tables.append(match[1].decode("utf-8").replace("``", "`"))
    if len(set(tables)) != len(tables) or not tables:
        raise ValueError("backup_mysql_dump_invalid_tables")
    return sorted(tables)


def _create_mysql_backup(directory=None):
    from .mysql_tools import run_mysql_tool
    configuration = settings.DATABASES["default"]
    folder = Path(directory or settings.OPERATIONS_BACKUP_DIR).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    name = "boiler-mysql-" + now.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8] + ".sql"
    destination = folder / name
    partial = destination.with_suffix(".partial")
    arguments = ["--single-transaction", "--quick", "--skip-lock-tables", "--no-tablespaces",
                 "--set-gtid-purged=OFF", "--hex-blob", "--skip-triggers", "--routines=false", "--events=false",
                 "--column-statistics=0", "--", str(configuration["NAME"])]
    try:
        with partial.open("wb") as stream:
            run_mysql_tool("mysqldump", configuration, arguments, stdout=stream)
        tables = _inspect_mysql_dump(partial)
        os.replace(partial, destination)
    finally:
        partial.unlink(missing_ok=True)
    manifest = {"schema": MYSQL_SCHEMA, "engine": "mysql", "status": "verified", "created_at": now.isoformat(),
                "filename": name, "database": str(configuration["NAME"]), "sha256": digest(destination),
                "size_bytes": destination.stat().st_size, "tables": tables,
                "integrity": "dump_completed", "restore_tested": False,
                "scope": "Configured MySQL application database tables and data only; single InnoDB snapshot, no concurrent DDL. File checksum verified; restore not rehearsed. Users/grants, routines/events/triggers, model/data files and local secrets are not included."}
    _write_json(destination.with_suffix(".manifest.json"), manifest)
    verified = verify_backup(destination)
    manifest.update(checked_at=verified["checked_at"], fingerprint=verified["fingerprint"], verification="checksum")
    return manifest


def _restore_mysql_backup(path, destination, manifest):
    from django.db import connection
    from .mysql_tools import run_mysql_tool
    configuration = settings.DATABASES["default"]
    if not _mysql_configured() or str(destination) != str(configuration["NAME"]) or manifest.get("database") != str(configuration["NAME"]):
        raise ValueError("mysql_restore_requires_configured_project_database")
    # SQL is an executable artifact. Only accept this project's managed backup
    # directory; never interpret an arbitrary download or another DB's dump.
    source = Path(path).resolve()
    folder = Path(settings.OPERATIONS_BACKUP_DIR).resolve()
    if source.parent not in (folder, folder / "pre-restore"):
        raise ValueError("mysql_restore_requires_project_backup_directory")
    with _assert_stopped(None):
        with connection.cursor() as cursor:
            existing = set(connection.introspection.table_names(cursor))
        if existing - set(manifest["tables"]):
            # Otherwise removed/new tables could silently remain after restore.
            raise ValueError("mysql_restore_schema_has_extra_tables")
        prior = create_backup(directory=folder / "pre-restore") if existing else None
        # MySQL DDL is not transactional. Keep the pre-restore dump even when
        # import fails; report a controlled error and require explicit recovery.
        connection.close()
        try:
            with source.open("rb") as stream:
                run_mysql_tool("mysql", configuration,
                               ["--binary-mode=1", "--database=" + str(configuration["NAME"])], stdin=stream)
            with connection.cursor() as cursor:
                restored = sorted(connection.introspection.table_names(cursor))
                if restored != manifest["tables"]:
                    raise ValueError("mysql_restore_table_verification_failed")
                counts = {}
                for table in restored:
                    cursor.execute("SELECT COUNT(*) FROM " + connection.ops.quote_name(table))
                    counts[table] = cursor.fetchone()[0]
        except Exception:
            raise ValueError("mysql_restore_failed_previous_backup_retained_services_must_stay_stopped") from None
        finally:
            connection.close()
    return {"status": "restored", "engine": "mysql", "sha256": manifest["sha256"], "table_counts": counts,
            "retained_previous": prior, "verification": "import_completed_and_tables_counted"}
