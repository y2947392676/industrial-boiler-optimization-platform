"""upgrade_database: nothing pending means no backup; a failed backup means no migration (2026-11-24).

The full path (roll a migration back, then back up and upgrade a real SQLite file and a temporary MySQL instance)
is exercised by docs/research/2026-11-25/start-upgrade/upgrade-check.py, outside the test database.
"""
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from operations.management.commands import upgrade_database


class UpgradeDatabaseTests(TestCase):
    def run_command(self, **options):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        try:
            call_command('upgrade_database', stdout=out, stderr=err, **options)
        except SystemExit as exc:
            code = exc.code
        return code, json.loads(out.getvalue() or err.getvalue())

    def test_up_to_date_database_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder, patch('operations.backup.create_backup') as backup:
            code, result = self.run_command(directory=folder)
        self.assertEqual((code, result['status'], result['pending']), (0, 'up_to_date', []))
        backup.assert_not_called()

    def test_failed_backup_prevents_migration(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(upgrade_database, 'pending_migrations', return_value=['optimization.0002_implementation_records']), \
                patch('operations.backup.create_backup', side_effect=ValueError('backup_mysql_tool_missing')), \
                patch.object(upgrade_database, 'call_command') as migrate:
            code, result = self.run_command(directory=folder)
        self.assertEqual(code, 2)
        self.assertEqual((result['status'], result['reason']), ('backup_not_made', 'backup_mysql_tool_missing'))
        migrate.assert_not_called()

    def test_low_disk_space_prevents_backup_and_migration(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(upgrade_database, 'pending_migrations', return_value=['x.0002']), \
                patch.object(upgrade_database.shutil, 'disk_usage', return_value=type('U', (), {'free': 10})()), \
                patch('operations.backup.create_backup') as backup, patch.object(upgrade_database, 'call_command') as migrate:
            code, result = self.run_command(directory=folder)
        self.assertEqual((code, result['reason']), (2, 'not_enough_disk_space'))
        backup.assert_not_called()
        migrate.assert_not_called()

    def test_migration_runs_only_after_a_backup_and_failure_names_the_backup(self):
        order = []
        backup = {'filename': 'boiler-test.sqlite3', 'sha256': 'a' * 64, 'size_bytes': 1, 'created_at': 'now', 'verification': 'deep'}
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(upgrade_database, 'pending_migrations', return_value=['x.0002']), \
                patch('operations.backup.create_backup', side_effect=lambda **kw: order.append('backup') or backup), \
                patch.object(upgrade_database, 'call_command', side_effect=lambda *a, **k: order.append('migrate') or (_ for _ in ()).throw(RuntimeError())):
            code, result = self.run_command(directory=folder)
        self.assertEqual(order, ['backup', 'migrate'])
        self.assertEqual((code, result['status'], result['backup']['filename']), (3, 'migration_failed', 'boiler-test.sqlite3'))

    def test_free_space_rule_uses_the_newest_backup_size(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'boiler-mysql-20261101.sql').write_bytes(b'x' * 10)
            self.assertEqual(upgrade_database.free_space_needed(Path(folder)), upgrade_database.MIN_FREE_BYTES)
