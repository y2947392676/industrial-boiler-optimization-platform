"""Refuse MySQL test DDL until the actual temporary server is attested."""
import json
import os
from pathlib import Path
import tempfile
from django.core.exceptions import ImproperlyConfigured
from django.db import connections
from django.test.runner import DiscoverRunner


def assert_temporary_mysql(connection):
    configuration = connection.settings_dict
    if 'mysql' not in configuration['ENGINE']:
        return
    if configuration.get('HOST') not in ('127.0.0.1', 'localhost') or int(configuration.get('PORT') or 3306) == 3306:
        raise ImproperlyConfigured('Refusing test database operations on the primary or a remote MySQL instance.')
    try:
        root = Path(os.environ['BOILER_TEST_MYSQL_ROOT']).resolve(strict=True)
        if root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith('boiler-mysql-'):
            raise ValueError()
        proof = json.loads((root / 'instance.json').read_text(encoding='utf-8'))
        if proof['port'] != int(configuration['PORT']) or Path(proof['datadir']).resolve() != root / 'data':
            raise ValueError()
        with connection.cursor() as cursor:
            cursor.execute('SELECT @@port, @@datadir, @@server_uuid')
            port, datadir, server_uuid = cursor.fetchone()
        if port != proof['port'] or Path(datadir).resolve() != root / 'data' or server_uuid != proof['server_uuid']:
            raise ValueError()
    except (OSError, ValueError, KeyError, TypeError):
        raise ImproperlyConfigured('MySQL test instance identity or temporary data directory is not verified; no test database will be created.') from None


class IsolatedDatabaseTestRunner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        for alias in connections:
            assert_temporary_mysql(connections[alias])
        return super().setup_databases(**kwargs)
