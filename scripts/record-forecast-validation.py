"""Record bounded, read-only main-service evidence after local validation."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
sys.path.insert(0, str(ROOT / 'backend'))
import django
django.setup()
from django.db import connections
from django.db.models import Count
from forecasting.models import ForecastTask, ModelVersion, ForecastRun, ForecastEpisode
from industrial.models import Observation

assert connections['default'].vendor == 'mysql'
log = (ROOT / 'tmp/forecast-mysql-tests.log').read_text(encoding='utf-8-sig')
count = re.search(r'Ran (\d+) tests', log)
assert count and re.search(r'(?m)^OK\s*$', log)
base = 'http://127.0.0.1:8000'
def get(route):
    with urllib.request.urlopen(base+route, timeout=30) as response:
        return response.read()
health = json.loads(get('/api/ops/health/'))
assert health['status'] == 'ready' and health['database']['engine'] == 'mysql'
index = get('/').decode('utf-8')
assets = re.findall(r'(?:src|href)="(/assets/[^"?#]+)"', index)
assert assets
asset_hashes = {}
for asset in assets:
    body = get(asset)
    local = ROOT / 'frontend/dist' / asset.lstrip('/')
    assert body == local.read_bytes()
    asset_hashes[asset] = hashlib.sha256(body).hexdigest()
tasks = list(ForecastTask.objects.filter(point__source__key='zhejiang_boiler_2025').values('id', 'name', 'current_model_id', 'last_observation_id'))
assert len(tasks) == 3 and all(task['current_model_id'] for task in tasks)
public = {'scope': 'Main local MySQL: Zhejiang public measured historical records; no target factory connection',
          'tasks': tasks,
          'models': list(ModelVersion.objects.filter(task_id__in=[task['id'] for task in tasks]).values('id', 'task_id', 'algorithm', 'threshold', 'cadence_seconds', 'report', 'training_position', 'data_position')),
          'run_status_counts': list(ForecastRun.objects.values('status').annotate(count=Count('id'))),
          'episodes': list(ForecastEpisode.objects.values('id', 'task_id', 'condition_active', 'evidence'))}
destination = ROOT / 'docs/research/2026-10-10/forecasting'
(destination / 'mysql-public-results.json').write_text(json.dumps(public, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
proof = {'scope': 'Local MySQL plus isolated synthetic integration tests; no connected target factory or real equipment control',
         'backend_mysql': {'tests': int(count.group(1)), 'status': 'passed', 'log': 'tmp/forecast-mysql-tests.log'},
         'main_health': health, 'served_asset_sha256': asset_hashes,
         'public_observations': Observation.objects.filter(point__source__key='zhejiang_boiler_2025').count(),
         'public_tasks': len(tasks),
         'live_synthetic': json.loads((destination / 'live-smoke.json').read_text(encoding='utf-8')),
         'administrator_browser': json.loads((destination / 'admin-browser/forecast-admin-browser.json').read_text(encoding='utf-8')),
         'supervisor_start_stop': json.loads((ROOT / 'tmp/forecast-supervisor-final/verification.json').read_text(encoding='utf-8')),
         'screen_browser': json.loads((ROOT / 'docs/research/2026-10-10/screen/ui-validation.json').read_text(encoding='utf-8'))}
assert proof['live_synthetic']['status'] == proof['administrator_browser']['status'] == proof['supervisor_start_stop']['status'] == 'passed'
assert proof['screen_browser']['status'] == 'passed'
(destination / 'validation-summary.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'mysql_tests': proof['backend_mysql']['tests'], 'public_observations': proof['public_observations'],
                  'tasks': len(tasks), 'browser_views': len(proof['screen_browser']['checks']), 'status': 'passed'}))
