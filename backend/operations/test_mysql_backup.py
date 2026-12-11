import json
from pathlib import Path
import socket
import tempfile
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from . import backup, mysql_tools
from .database_identity import database_identity, database_label


MYSQL = {"ENGINE": "django.db.backends.mysql", "NAME": "test_boiler_platform", "HOST": "127.0.0.1",
         "PORT": 3306, "USER": "test_app", "PASSWORD": "unit-test-secret\\with\"quotes"}
DUMP = (b"-- MySQL dump 10.13\n-- fixture for unit tests, not industrial data\n"
        b"CREATE TABLE `fixture` (id int NOT NULL);\n"
        b"INSERT INTO `fixture` VALUES (1);\n-- Dump completed on 2026-10-09 12:00:00\n")


class MySQLClientSecurityTests(SimpleTestCase):
    def test_credentials_are_private_temporary_options_not_argv_environment_or_errors(self):
        captured = {}
        def execute(command, **kwargs):
            self.assertNotIn(MYSQL["PASSWORD"], json.dumps(command))
            self.assertNotIn("MYSQL_PWD", kwargs["env"])
            path = Path(command[1].split("=", 1)[1])
            captured["path"] = path
            content = path.read_text(encoding="utf-8")
            self.assertIn("password=", content)
            self.assertIn('unit-test-secret\\\\with\\"quotes', content)
            self.assertIn("--no-login-paths", command)
            return type("Completed", (), {"returncode": 1, "stderr": MYSQL["PASSWORD"].encode()})()
        with patch.object(mysql_tools, "find_mysql_tool", return_value="mysql"), patch.object(mysql_tools.subprocess, "run", side_effect=execute):
            with self.assertRaisesRegex(ValueError, "mysql_client_failed_mysql_exit_1") as failure:
                mysql_tools.run_mysql_tool("mysql", MYSQL, ["--version"])
        self.assertNotIn(MYSQL["PASSWORD"], str(failure.exception))
        self.assertFalse(captured["path"].exists())
        self.assertFalse(captured["path"].parent.exists())

    def test_timeout_removes_credential_file(self):
        captured = {}
        def timeout(command, **kwargs):
            captured["path"] = Path(command[1].split("=", 1)[1])
            raise mysql_tools.subprocess.TimeoutExpired(command, 1)
        with patch.object(mysql_tools, "find_mysql_tool", return_value="mysql"), patch.object(mysql_tools.subprocess, "run", side_effect=timeout):
            with self.assertRaisesRegex(ValueError, "mysql_client_timeout"):
                mysql_tools.run_mysql_tool("mysql", MYSQL, [])
        self.assertFalse(captured["path"].exists())

    def test_lock_identity_distinguishes_servers_without_credentials_and_preserves_sqlite(self):
        identity = database_identity(MYSQL)
        self.assertNotEqual(identity, database_identity({**MYSQL, "PORT": 3307}))
        self.assertEqual(identity, database_identity({**MYSQL, "PASSWORD": "different", "USER": "other"}))
        self.assertEqual(database_identity({"ENGINE": "django.db.backends.sqlite3", "NAME": "relative.sqlite3"}), "relative.sqlite3")
        self.assertNotIn(MYSQL["PASSWORD"], database_label(MYSQL))


class MySQLBackupContractTests(SimpleTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        self.override = override_settings(DATABASES={"default": MYSQL}, OPERATIONS_BACKUP_DIR=self.folder)
        self.override.enable()
        self.addCleanup(self.override.disable)

    def create(self):
        def dump(name, configuration, arguments, **kwargs):
            self.assertEqual(name, "mysqldump")
            self.assertIn("--single-transaction", arguments)
            self.assertIn("--skip-lock-tables", arguments)
            kwargs["stdout"].write(DUMP)
        with patch.object(mysql_tools, "run_mysql_tool", side_effect=dump):
            return backup.create_backup()

    def test_mysql_backup_checks_checksum_without_claiming_restoration_or_sqlite_integrity(self):
        with patch.object(backup, "inspect_database", side_effect=AssertionError("not SQLite")):
            manifest = self.create()
            self.assertEqual(manifest["tables"], ["fixture"])
            self.assertEqual(manifest["verification"], "checksum")
            self.assertFalse(manifest["restore_tested"])
            self.assertEqual(backup.verify_selected_backup()["verification"], "checksum")
        with patch.object(backup, "digest", side_effect=AssertionError("health must not read dump")):
            state = backup.last_backup_status()
            self.assertEqual(state["status"], "verified")
            self.assertEqual(state["content_verification"], "checksum")
            self.assertFalse(state["restore_tested"])
        path = self.folder / manifest["filename"]
        path.write_bytes(path.read_bytes() + b"tampered")
        self.assertEqual(backup.last_backup_status()["status"], "stale")
        with self.assertRaisesRegex(ValueError, "backup_hash_mismatch"):
            backup.verify_selected_backup(path.name)

    def test_failed_dump_never_becomes_a_backup(self):
        def failure(*args, **kwargs):
            kwargs["stdout"].write(b"partial dump")
            raise ValueError("mysql_client_timeout")
        with patch.object(mysql_tools, "run_mysql_tool", side_effect=failure):
            with self.assertRaisesRegex(ValueError, "mysql_client_timeout"):
                backup.create_backup()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_restore_refuses_another_database_and_external_sql_before_running_client(self):
        manifest = self.create()
        path = self.folder / manifest["filename"]
        with patch.object(mysql_tools, "run_mysql_tool", side_effect=AssertionError("must not execute")):
            with self.assertRaisesRegex(ValueError, "configured_project_database"):
                backup.restore_backup(path, "unrelated_database")
            with override_settings(OPERATIONS_BACKUP_DIR=self.folder / "different"):
                with self.assertRaisesRegex(ValueError, "project_backup_directory"):
                    backup.restore_backup(path, MYSQL["NAME"])

    def test_restore_requires_stopped_web_service(self):
        manifest = self.create()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            with override_settings(LOCAL_HTTP_PORT=listener.getsockname()[1]):
                with self.assertRaisesRegex(ValueError, "stop_services_before_restore"):
                    with backup._assert_stopped(None):
                        self.fail("active web listener must prevent restore")


@skipUnless(connection.vendor == "mysql", "real round-trip requires the isolated MySQL verification database")
class MySQLBackupRoundTripTests(TransactionTestCase):
    def test_real_mysql_unicode_json_dump_restore_and_retained_previous(self):
        from api.models import Experiment
        # Only a Django test database is permitted; never rehearse on the live
        # installation even if this test is accidentally called interactively.
        self.assertTrue(connection.settings_dict["NAME"].startswith("test_"))
        configuration = {"origin": "isolated backup verification", "label": "锅炉 / Котёл", "nested": [1, None, True]}
        record = Experiment.objects.create(configuration=configuration, kpis={"fuel": 12.5}, metadata={"synthetic": True}, result={"series": [1, 2, 3]})
        with tempfile.TemporaryDirectory() as directory, socket.socket() as probe:
            folder = Path(directory)
            probe.bind(("127.0.0.1", 0))
            unused_port = probe.getsockname()[1]
            probe.close()
            with override_settings(OPERATIONS_BACKUP_DIR=folder, OPERATIONS_RUNTIME_DIR=folder / "run",
                                   JOB_RUNTIME_DIR=folder / "jobs", LOCAL_HTTP_PORT=unused_port):
                manifest = backup.create_backup()
                Experiment.objects.filter(pk=record.pk).update(configuration={"changed_after_backup": True})
                result = backup.restore_backup(folder / manifest["filename"], settings.DATABASES["default"]["NAME"])
                self.assertEqual(Experiment.objects.get(pk=record.pk).configuration, configuration)
                self.assertEqual(result["status"], "restored")
                self.assertIsNotNone(result["retained_previous"])
                self.assertEqual(result["table_counts"]["api_experiment"], 1)
                self.assertEqual(backup.validate_backup(folder / "pre-restore" / result["retained_previous"]["filename"])["engine"], "mysql")
