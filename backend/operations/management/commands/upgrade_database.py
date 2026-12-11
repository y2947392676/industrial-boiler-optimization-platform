"""Back up, then apply pending migrations; used by the desktop start button (2026-11-24, user decision).

Order is fixed: if nothing is pending, nothing happens (no backup). Otherwise a verified backup of the configured
database is written first (the same create_backup as `backup_database`); only after it succeeds are migrations
applied. A failed or skipped backup means no migration. The result, including the backup file name, is printed as
JSON and kept in tmp/run so a failed upgrade can be restored from the named backup.

Exit codes: 0 up to date or upgraded; 2 backup not made (nothing changed); 3 migration failed after the backup.
Run only while the platform is stopped (the start script calls it before starting any service).
"""
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import DEFAULT_DB_ALIAS, connections
from django.db.migrations.executor import MigrationExecutor

MIN_FREE_BYTES = 2 * 1024 ** 3


def pending_migrations():
    connection = connections[DEFAULT_DB_ALIAS]
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    return [f'{migration.app_label}.{migration.name}' for migration, backwards in plan if not backwards]


def free_space_needed(folder):
    """At least 2 GB, or 1.5 times the newest existing backup of the same kind."""
    newest = 0
    if folder.exists():
        for pattern in ('boiler-mysql-*.sql', 'boiler-*.sqlite3'):
            for path in folder.glob(pattern):
                newest = max(newest, path.stat().st_size)
    return max(MIN_FREE_BYTES, int(newest * 1.5))


class Command(BaseCommand):
    help = "Back up the configured database, then apply pending migrations. Use only while the platform is stopped."

    def add_arguments(self, parser):
        parser.add_argument('--directory', help='Backup directory (default: the configured backup directory).')

    def report(self, result, code):
        result['finished_at'] = datetime.now(timezone.utc).isoformat()
        text = json.dumps(result, ensure_ascii=False, indent=2)
        try:
            folder = Path(settings.OPERATIONS_RUNTIME_DIR)
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
            (folder / f'upgrade-{stamp}.json').write_text(text, encoding='utf-8')
        except OSError:
            pass
        (self.stdout if code == 0 else self.stderr).write(text)
        if code:
            raise SystemExit(code)

    def handle(self, *args, **options):
        from operations.backup import create_backup
        result = {'started_at': datetime.now(timezone.utc).isoformat(), 'engine': connections[DEFAULT_DB_ALIAS].vendor}
        pending = pending_migrations()
        result['pending'] = pending
        if not pending:
            result['status'] = 'up_to_date'
            return self.report(result, 0)
        folder = Path(options.get('directory') or settings.OPERATIONS_BACKUP_DIR).resolve()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            needed, free = free_space_needed(folder), shutil.disk_usage(folder).free
        except OSError:
            result.update(status='backup_not_made', reason='backup_directory_unavailable')
            return self.report(result, 2)
        if free < needed:
            result.update(status='backup_not_made', reason='not_enough_disk_space', free_bytes=free, needed_bytes=needed)
            return self.report(result, 2)
        try:
            backup = create_backup(directory=str(folder))
        except (ValueError, OSError) as exc:
            # create_backup raises controlled codes; no SQL, stderr or credentials are included.
            result.update(status='backup_not_made', reason=str(exc) if isinstance(exc, ValueError) else 'backup_io_failed')
            return self.report(result, 2)
        result['backup'] = {key: backup.get(key) for key in ('filename', 'sha256', 'size_bytes', 'created_at', 'verification')}
        result['backup']['directory'] = str(folder)
        try:
            call_command('migrate', interactive=False, verbosity=0)
        except Exception as exc:
            result.update(status='migration_failed', reason=type(exc).__name__, remaining=self._remaining())
            return self.report(result, 3)
        from operations.audit import record_event
        record_event(None, 'database.upgrade', ','.join(pending)[:200], {'backup': result['backup']['filename'], 'applied': pending})
        result.update(status='upgraded', applied=pending)
        return self.report(result, 0)

    @staticmethod
    def _remaining():
        try:
            connections[DEFAULT_DB_ALIAS].close()
            return pending_migrations()
        except Exception:
            return None
