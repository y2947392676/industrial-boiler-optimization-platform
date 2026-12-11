"""Ingestion and query load test on an attested disposable MySQL instance (never the primary database).

    .venv\\Scripts\\python.exe -X utf8 scripts\\load_test_ingest.py --output <new dir> [--points 300] [--interval 5] [--hours 2]

Creates a live source with N synthetic points, ingests readings through the same service as the
HTTP API in batches of 1000, then times typical reads and measures table size. Values are synthetic.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--points', type=int, default=300)
parser.add_argument('--interval', type=float, default=5)
parser.add_argument('--hours', type=float, default=2)
parser.add_argument('--child', action='store_true')
args = parser.parse_args()

if not args.child:
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_mysql import temporary_mysql
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with temporary_mysql(out / 'instance') as instance:
        with (out / 'child.log').open('wb') as log:
            done = subprocess.run([sys.executable, '-X', 'utf8', __file__, '--child', '--output', str(out), '--points', str(args.points),
                                   '--interval', str(args.interval), '--hours', str(args.hours)], cwd=ROOT, env=instance['environment'],
                                  stdout=log, stderr=log, timeout=7200)
    print((out / 'load-test.json').read_text(encoding='utf-8') if done.returncode == 0 else 'failed; see child.log', flush=True)
    sys.exit(done.returncode)

sys.path.insert(0, str(ROOT / 'backend'))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django  # noqa: E402
django.setup()
from datetime import timedelta  # noqa: E402
import math  # noqa: E402
import random  # noqa: E402
import statistics  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402
from operations.test_runner import assert_temporary_mysql  # noqa: E402

assert_temporary_mysql(connection)
call_command('migrate', interactive=False, verbosity=0)
from django.contrib.auth import get_user_model  # noqa: E402
from industrial.configuration import configure_source  # noqa: E402
from industrial.models import DataSource, Observation  # noqa: E402
from industrial.service import ingest_payload  # noqa: E402

points = ['p%03d' % i for i in range(args.points)]
roles = {'p000': 'o2', 'p001': 'o2', 'p002': 'steam_flow', 'p003': 'feedwater_flow'}
source, _ = configure_source({'source': {'key': 'load-test', 'name': 'Load test (synthetic)', 'nature': 'live',
                                         'metadata': {'sampling_interval_s': args.interval, 'point_roles': roles}},
                              'assets': [{'key': 'boiler', 'name': 'Boiler', 'kind': 'steam_boiler'}],
                              'points': [{'key': key, 'asset_key': 'boiler', 'name': key, 'unit': 'unknown'} for key in points]})
cycles = int(args.hours * 3600 / args.interval)
start = timezone.now() - timedelta(seconds=cycles * args.interval + 60)
rng, values = random.Random(1), {key: 50.0 for key in points}
pending, latencies, batch_number = [], [], 0
began = time.perf_counter()
for cycle in range(cycles):
    stamp = (start + timedelta(seconds=cycle * args.interval)).isoformat()
    for key in points:
        values[key] += rng.gauss(0, .1)
        pending.append({'point_key': key, 'value': round(values[key], 4), 'quality': 'good', 'observed_at': stamp})
    while len(pending) >= 1000 or (cycle == cycles - 1 and pending):
        batch, pending = pending[:1000], pending[1000:]
        t0 = time.perf_counter()
        ingest_payload(source, 'load-%d' % batch_number, {'records': batch})
        latencies.append(time.perf_counter() - t0)
        batch_number += 1
elapsed = time.perf_counter() - began
rows = Observation.objects.filter(point__source=source).count()


def timed(path, params, repeat=5, user=None):
    client = Client()
    if user:
        client.force_login(user)
    spent = []
    for _ in range(repeat):
        t0 = time.perf_counter()
        status = client.get(path, params).status_code
        spent.append(time.perf_counter() - t0)
    return {'status': status, 'median_ms': round(statistics.median(spent) * 1000, 1), 'max_ms': round(max(spent) * 1000, 1)}


admin = get_user_model().objects.create_user('load-admin', password='x' * 16, is_superuser=True, is_staff=True)
reads = {'latest_200_of_one_point': timed('/api/industrial/observations/', {'source': 'load-test', 'point': 'p150', 'limit': 200}, user=admin),
         'screen_snapshot': timed('/api/forecasting/screen/', {'source': 'load-test'}, user=admin),
         'indicators_1h': timed('/api/industrial/indicators/', {'source': 'load-test', 'hours': 1}, repeat=3, user=admin)}
with connection.cursor() as cursor:
    cursor.execute("SELECT data_length + index_length FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'industrial_observation'")
    table_bytes = cursor.fetchone()[0]
per_day = args.points * 86400 / args.interval
result = {'scope': 'attested disposable MySQL, synthetic live source; ingestion through the HTTP API service function (no HTTP transport)',
          'points': args.points, 'interval_s': args.interval, 'hours': args.hours, 'rows': rows, 'batches': batch_number,
          'ingest_seconds': round(elapsed, 1), 'rows_per_second': round(rows / elapsed),
          'needed_rows_per_second': round(args.points / args.interval, 1),
          'batch_latency_ms': {'median': round(statistics.median(latencies) * 1000, 1), 'p95': round(sorted(latencies)[int(.95 * (len(latencies) - 1))] * 1000, 1)},
          'reads': reads, 'table_bytes': table_bytes, 'bytes_per_row': round(table_bytes / rows, 1),
          'extrapolated': {'rows_per_day': per_day, 'gb_per_day': round(per_day * table_bytes / rows / 1e9, 2),
                           'gb_per_year': round(365 * per_day * table_bytes / rows / 1e9, 1)}}
(Path(args.output) / 'load-test.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
