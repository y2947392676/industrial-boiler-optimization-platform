"""Restore one managed MySQL dump into a new disposable MySQL instance and check it.

The primary instance is never contacted. Checks: dump checksum and table list,
CHECK TABLE on every restored table, row counts, and optional expected totals
(for example a snapshot taken when the backup was made).
"""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path
import secrets
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'backend')]

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--backup', type=Path, required=True, help='Managed .sql dump with its .manifest.json')
parser.add_argument('--output', type=Path, required=True, help='New evidence directory; must not exist')
parser.add_argument('--expect', type=Path, help='Optional JSON with "totals" and/or "sources" batch counts')
args = parser.parse_args()
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)
backup = args.backup.resolve()

# Django is configured only to reuse the dump validator; it points at a throwaway SQLite file.
os.environ.update(BOILER_DATABASE_PATH=str(out / 'validation-only.sqlite3'), BOILER_RUNTIME_DIR=str(out / 'runtime'),
                  BOILER_SECRET_KEY=secrets.token_urlsafe(48), DJANGO_SETTINGS_MODULE='config.settings')
os.environ.pop('BOILER_DB_CONFIG', None)
import django
django.setup()
import MySQLdb
from isolated_mysql import temporary_mysql
from operations.backup import validate_backup
from operations.mysql_tools import run_mysql_tool

manifest = validate_backup(backup)
expected = json.loads(args.expect.read_text(encoding='utf-8-sig')) if args.expect else None
result = {'scope': 'managed dump restored into a new disposable MySQL instance; primary never contacted',
          'backup': str(backup.relative_to(ROOT)) if backup.is_relative_to(ROOT) else str(backup),
          'sha256': manifest['sha256'], 'backup_created_at': manifest.get('created_at'),
          'started_at': datetime.now().astimezone().isoformat(), 'checks': {}}
print('Dump checksum and table list verified; starting a disposable MySQL instance.', flush=True)
with temporary_mysql(out / 'instance') as instance:
    config = instance['configuration']
    connection = MySQLdb.connect(host=config['host'], port=config['port'], user=config['user'],
                                 passwd=config['password'], charset='utf8mb4')
    with connection.cursor() as cursor:
        cursor.execute('SELECT @@port, @@datadir')
        port, datadir = cursor.fetchone()
        if port != instance['proof']['port'] or Path(datadir).resolve() != Path(instance['proof']['datadir']).resolve():
            raise RuntimeError('Connected server is not the disposable instance; refusing to restore')
        cursor.execute('CREATE DATABASE restored CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin')
    connection.close()
    client = {'HOST': config['host'], 'PORT': config['port'], 'USER': config['user'], 'PASSWORD': config['password']}
    started = datetime.now()
    with backup.open('rb') as stream:
        run_mysql_tool('mysql', client, ['--binary-mode=1', '--database=restored'], stdin=stream, timeout=1800)
    result['import_seconds'] = round((datetime.now() - started).total_seconds(), 1)
    print('Import finished in %.0f s; checking tables.' % result['import_seconds'], flush=True)
    connection = MySQLdb.connect(host=config['host'], port=config['port'], user=config['user'],
                                 passwd=config['password'], db='restored', charset='utf8mb4')
    with connection.cursor() as cursor:
        cursor.execute('SHOW TABLES')
        tables = sorted(row[0] for row in cursor.fetchall())
        result['checks']['tables_match_manifest'] = tables == sorted(manifest['tables'])
        counts, table_checks = {}, {}
        for table in tables:
            cursor.execute('SELECT COUNT(*) FROM `%s`' % table)
            counts[table] = cursor.fetchone()[0]
            cursor.execute('CHECK TABLE `%s` QUICK' % table)
            table_checks[table] = any(row[2] == 'status' and row[3] == 'OK' for row in cursor.fetchall())
        result['table_counts'] = counts
        result['checks']['check_table_ok'] = sum(table_checks.values())
        result['checks']['check_table_total'] = len(table_checks)
        result['checks']['check_table_failed'] = sorted(name for name, ok in table_checks.items() if not ok)
        cursor.execute('SELECT s.`key`, COUNT(b.id) FROM industrial_datasource s '
                       'LEFT JOIN industrial_importbatch b ON b.source_id = s.id GROUP BY s.`key` ORDER BY s.`key`')
        source_batches = {key: count for key, count in cursor.fetchall()}
        totals = {'observations': counts.get('industrial_observation'), 'batches': counts.get('industrial_importbatch'),
                  'rules': counts.get('alerts_warningrule'), 'alert_episodes': counts.get('alerts_alertepisode')}
        result['totals'], result['source_batches'] = totals, source_batches
    connection.close()
    temporary_root = instance['root']
# The instance has stopped; its data directory belongs to this drill only. Logs stay in the output folder.
try:
    shutil.rmtree(temporary_root)
except OSError:
    pass
result['temporary_data_removed'] = not temporary_root.exists()
if expected:
    mismatches = {}
    for key, value in (expected.get('totals') or {}).items():
        if totals.get(key) != value:
            mismatches['totals.' + key] = {'expected': value, 'restored': totals.get(key)}
    for row in expected.get('sources') or []:
        if 'batches' in row and source_batches.get(row['key']) != row['batches']:
            mismatches['sources.' + row['key']] = {'expected': row['batches'], 'restored': source_batches.get(row['key'])}
    result['expected_file'] = str(args.expect)
    result['checks']['expected_mismatches'] = mismatches
passed = (result['checks']['tables_match_manifest'] and not result['checks']['check_table_failed']
          and not result['checks'].get('expected_mismatches'))
result['status'] = 'passed' if passed else 'failed'
result['finished_at'] = datetime.now().astimezone().isoformat()
(out / 'restore-drill.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'status': result['status'], 'tables': len(tables), 'totals': totals}), flush=True)
sys.exit(0 if passed else 1)
