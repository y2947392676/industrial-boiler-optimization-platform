import json
import os
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, patch
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase
from config.database import database_settings
from .test_runner import assert_temporary_mysql


class MySQLIsolationTests(SimpleTestCase):
    def test_legacy_verification_config_on_primary_port_is_rejected_before_connection(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'verification.json'
            path.write_text(json.dumps({'engine':'mysql','name':'boiler_platform_verify','host':'127.0.0.1',
                'port':3306,'user':'fixture','password':'never-connect','test_name':'test_boiler_platform'}))
            with patch.dict(os.environ,{'BOILER_DB_CONFIG':str(path)},clear=True):
                with self.assertRaisesRegex(ImproperlyConfigured,'disposable'):
                    database_settings(Path(folder))

    def test_test_runner_rejects_primary_before_opening_a_cursor(self):
        connection=MagicMock(settings_dict={'ENGINE':'django.db.backends.mysql','HOST':'127.0.0.1','PORT':3306})
        with self.assertRaises(ImproperlyConfigured):assert_temporary_mysql(connection)
        connection.cursor.assert_not_called()

    def test_actual_datadir_and_uuid_must_match_temporary_instance_proof(self):
        with tempfile.TemporaryDirectory(prefix='boiler-mysql-guard-') as folder:
            root=Path(folder).resolve();data=root/'data';data.mkdir()
            (root/'instance.json').write_text(json.dumps({'port':43006,'datadir':str(data),'server_uuid':'owned-instance'}))
            connection=MagicMock(settings_dict={'ENGINE':'django.db.backends.mysql','HOST':'127.0.0.1','PORT':43006})
            cursor=connection.cursor.return_value.__enter__.return_value
            with patch.dict(os.environ,{'BOILER_TEST_MYSQL_ROOT':str(root)}):
                cursor.fetchone.return_value=(43006,str(data),'owned-instance')
                assert_temporary_mysql(connection)
                for wrong in [(3306,str(data),'owned-instance'),(43006,str(root.parent/'primary-data'),'owned-instance'),(43006,str(data),'other-instance')]:
                    cursor.fetchone.return_value=wrong
                    with self.assertRaises(ImproperlyConfigured):assert_temporary_mysql(connection)
