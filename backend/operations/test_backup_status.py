import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from . import backup
from .models import AuditEvent


def source_database(folder):
    path = Path(folder) / "fixture.sqlite3"
    with closing(sqlite3.connect(path)) as database:
        database.execute("CREATE TABLE fixture (id INTEGER PRIMARY KEY, value TEXT)")
        database.execute("INSERT INTO fixture(value) VALUES ('preserved')")
        database.commit()
    return path


class BackupStatusTests(SimpleTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        self.settings_override = override_settings(OPERATIONS_BACKUP_DIR=self.folder,
            DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':str(self.folder/'fixture.sqlite3')}})
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.manifest = backup.create_backup(source_database(self.folder), self.folder)
        self.snapshot = self.folder / self.manifest["filename"]

    def test_health_uses_recorded_check_and_never_hashes_or_opens_sqlite(self):
        with patch.object(backup, "digest", side_effect=AssertionError("health must not hash")), patch.object(backup, "inspect_database", side_effect=AssertionError("health must not inspect SQLite")):
            for _ in range(3):
                value = backup.last_backup_status()
                self.assertEqual(value["status"], "verified")
                self.assertEqual(value["verification"], "cached_metadata")
                self.assertEqual(value["checked_at"], self.manifest["checked_at"])
                self.assertEqual(value["fingerprint"], self.manifest["fingerprint"])

    def test_legacy_backup_is_unverified_until_explicit_deep_check(self):
        self.snapshot.with_suffix(".verification.json").unlink()
        self.assertEqual(backup.last_backup_status()["status"], "unverified")
        value = backup.verify_selected_backup()
        self.assertEqual(value["status"], "verified")
        self.assertEqual(value["verification"], "deep")
        self.assertEqual(backup.last_backup_status()["checked_at"], value["checked_at"])

    def test_changed_database_never_reuses_verified_status(self):
        self.snapshot.write_bytes(self.snapshot.read_bytes()+b"changed")
        self.assertEqual(backup.last_backup_status()["status"], "stale")
        with self.assertRaises(ValueError):
            backup.verify_selected_backup(self.snapshot.name)
        self.assertEqual(backup.last_backup_status()["status"], "invalid")

    def test_changed_manifest_requires_fresh_verification(self):
        path = self.snapshot.with_suffix(".manifest.json")
        path.write_text(path.read_text()+"\n", encoding="utf-8")
        self.assertEqual(backup.last_backup_status()["status"], "stale")
        backup.verify_selected_backup(self.snapshot.name)
        self.assertEqual(backup.last_backup_status()["status"], "verified")

    def test_missing_and_malformed_artifacts_are_not_verified(self):
        self.snapshot.with_suffix(".verification.json").write_text("[]", encoding="utf-8")
        self.assertNotEqual(backup.last_backup_status()["status"], "verified")
        self.snapshot.unlink()
        self.assertEqual(backup.last_backup_status()["status"], "invalid")

    def test_file_change_during_deep_check_is_rejected(self):
        original = backup.inspect_database
        def changing(path):
            counts = original(path)
            stat = Path(path).stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns+10_000_000))
            return counts
        with patch.object(backup, "inspect_database", side_effect=changing):
            with self.assertRaisesRegex(ValueError, "backup_changed_during_verification"):
                backup.verify_selected_backup(self.snapshot.name)
        self.assertNotEqual(backup.last_backup_status()["status"], "verified")

    def test_backup_selector_cannot_escape_configured_directory(self):
        for filename in ("../fixture.sqlite3", "..\\fixture.sqlite3", str(self.snapshot), "not-a-database.txt", ""):
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                backup.verify_selected_backup(filename)

    def test_nested_new_backup_is_selected_by_creation_time_not_copied_file_mtime(self):
        nested=self.folder/'migration'/'database'
        new=backup.create_backup(self.folder/'fixture.sqlite3',nested)
        manifest=self.snapshot.with_suffix('.manifest.json')
        old=manifest.stat()
        os.utime(manifest,ns=(old.st_atime_ns,old.st_mtime_ns+10_000_000_000))
        value=backup.last_backup_status()
        self.assertEqual(value['filename'],'migration/database/'+new['filename'])
        self.assertEqual(value['status'],'verified')
        self.assertEqual(value['latest_by'],'backup_creation_time')
        self.assertEqual(backup.verify_selected_backup()['sha256'],new['sha256'])
        self.assertEqual(backup.verify_selected_backup(value['filename'])['sha256'],new['sha256'])

    def test_mismatched_database_and_old_sqlite_are_not_a_mysql_backups_status(self):
        configuration={'ENGINE':'django.db.backends.mysql','NAME':'owned_database'}
        for name,database,date in [('owned','owned_database','2026-10-23T00:00:00+00:00'),('other','other_database','2026-10-24T00:00:00+00:00')]:
            folder=self.folder/name;folder.mkdir()
            dump=folder/(name+'.sql');dump.write_text('-- fixture only')
            dump.with_suffix('.manifest.json').write_text(json.dumps({'schema':backup.MYSQL_SCHEMA,'database':database,
                'created_at':date,'filename':dump.name,'size_bytes':dump.stat().st_size,'sha256':backup.digest(dump),'scope':'fixture'}))
        with override_settings(DATABASES={'default':configuration}):
            value=backup.last_backup_status()
        self.assertEqual(value['filename'],'owned/owned.sql')
        self.assertEqual(value['status'],'unverified')

    def test_malformed_creation_time_is_controlled_invalid_status(self):
        manifest=self.snapshot.with_suffix('.manifest.json')
        value=json.loads(manifest.read_text());value['created_at']=None
        manifest.write_text(json.dumps(value))
        self.assertEqual(backup.last_backup_status()['status'],'invalid')

    def test_nested_manifest_cannot_redirect_outside_its_directory(self):
        nested=self.folder/'nested';nested.mkdir()
        original=json.loads(self.snapshot.with_suffix('.manifest.json').read_text())
        original.update(filename='../'+self.snapshot.name,created_at='2099-01-01T00:00:00+00:00')
        (nested/'redirect.manifest.json').write_text(json.dumps(original))
        self.assertEqual(backup.last_backup_status()['status'],'invalid')
        with self.assertRaises(ValueError):backup.verify_selected_backup()


class BackupVerificationApiTests(TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        self.override = override_settings(OPERATIONS_BACKUP_DIR=self.folder)
        self.override.enable()
        self.addCleanup(self.override.disable)
        if backup._mysql_configured():
            from django.conf import settings
            from datetime import datetime, timezone
            dump=self.folder/'fixture.sql'
            dump.write_text('-- MySQL dump 10.13\n-- Synthetic contract fixture, never a real industrial backup.\nCREATE TABLE `fixture` (id int);\n-- Dump completed on 2026-10-24\n')
            self.manifest={'schema':backup.MYSQL_SCHEMA,'engine':'mysql','database':settings.DATABASES['default']['NAME'],
                'created_at':datetime.now(timezone.utc).isoformat(),'filename':dump.name,'sha256':backup.digest(dump),
                'size_bytes':dump.stat().st_size,'tables':['fixture'],'scope':'synthetic backup verification fixture'}
            backup._write_json(dump.with_suffix('.manifest.json'),self.manifest)
            self.manifest.update(backup.verify_backup(dump))
        else:
            self.manifest = backup.create_backup(source_database(self.folder), self.folder)
        self.admin = get_user_model().objects.create_user("backup-admin", is_staff=True, is_superuser=True)
        self.operator = get_user_model().objects.create_user("backup-operator", is_staff=True)

    def post(self, data=None):
        return self.client.post("/api/ops/backup/verify/", json.dumps(data or {}), content_type="application/json")

    def test_explicit_verification_requires_admin_and_is_audited(self):
        self.assertEqual(self.post().status_code, 401)
        self.client.force_login(self.operator)
        self.assertEqual(self.post().status_code, 403)
        self.client.force_login(self.admin)
        result = self.post({"filename": self.manifest["filename"]})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["status"], "verified")
        self.assertIn("checked_at", result.json())
        self.assertEqual(AuditEvent.objects.get().action, "backup.verify")

    def test_verification_rejects_invalid_selection_and_missing_csrf(self):
        self.client.force_login(self.admin)
        for value in ({"filename": "../fixture.sqlite3"}, {"extra": True}, {"filename": "missing.sqlite3"}):
            self.assertEqual(self.post(value).status_code, 400)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.admin)
        self.assertEqual(strict.post("/api/ops/backup/verify/", "{}", content_type="application/json").status_code, 403)

    def test_health_endpoint_does_not_trigger_deep_verification(self):
        with patch.object(backup, "validate_backup", side_effect=AssertionError("unexpected expensive validation")), patch.object(backup, "digest", side_effect=AssertionError("unexpected backup hash")):
            result = self.client.get("/api/ops/health/")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["last_backup"]["status"], "verified")
