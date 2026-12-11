import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase
from config.database import database_settings


class DatabaseConfigurationTests(SimpleTestCase):
    def test_explicit_sqlite_test_override_ignores_private_mysql(self):
        with patch.dict(os.environ, {"BOILER_DATABASE_PATH": "isolated.sqlite3", "BOILER_DB_CONFIG": "missing"}, clear=True):
            result = database_settings(Path("unused"))
        self.assertEqual(result["ENGINE"], "django.db.backends.sqlite3")
        self.assertEqual(result["NAME"], "isolated.sqlite3")

    def test_missing_explicit_mysql_config_does_not_fall_back(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"BOILER_DB_CONFIG": str(Path(folder) / "missing.json")}, clear=True):
            with self.assertRaises(ImproperlyConfigured):
                database_settings(Path(folder))

    def test_mysql_configuration_uses_private_settings_and_strict_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mysql.json"
            path.write_text(json.dumps({"engine": "mysql", "name": "test", "host": "127.0.0.1", "port": 43006, "user": "app", "password": "test-placeholder", "test_name": "isolated_test"}))
            with patch.dict(os.environ, {"BOILER_DB_CONFIG": str(path)}, clear=True):
                config = database_settings(Path(folder))
            self.assertEqual(config["ENGINE"], "django.db.backends.mysql")
            self.assertEqual(config["TEST"]["NAME"], "isolated_test")
            self.assertIn("STRICT_TRANS_TABLES", config["OPTIONS"]["init_command"])
            self.assertNotIn("transaction_mode", config["OPTIONS"])

    def test_invalid_config_error_does_not_contain_secret(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.json"
            path.write_text('{"password":"sensitive-fixture", "port": "invalid"}')
            with patch.dict(os.environ, {"BOILER_DB_CONFIG": str(path)}, clear=True):
                with self.assertRaises(ImproperlyConfigured) as error:
                    database_settings(Path(folder))
            self.assertNotIn("sensitive-fixture", str(error.exception))
