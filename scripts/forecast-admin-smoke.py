"""Run administrator UI checks with an isolated synthetic industrial source."""
import io
import json
import logging
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def run():
    node = os.environ.get('STEAMLAB_NODE')
    if not node:
        raise RuntimeError('STEAMLAB_NODE is required')
    output = ROOT / 'docs/research/2026-10-10/forecasting/admin-browser'
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='forecast-ui-', dir=ROOT / 'tmp') as raw:
        folder = Path(raw).resolve()
        assert folder.parent == (ROOT / 'tmp').resolve()
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        os.environ.update(BOILER_DATABASE_PATH=str(folder / 'isolated.sqlite3'), BOILER_RUNTIME_DIR=str(folder / 'run'),
                          BOILER_JOB_RUNTIME_DIR=str(folder / 'jobs'), BOILER_BACKUP_DIR=str(folder / 'backups'),
                          BOILER_PORT=str(port), BOILER_SECRET_KEY=secrets.token_urlsafe(64), DJANGO_SETTINGS_MODULE='config.settings',
                          STEAMLAB_TEST_URL=f'http://127.0.0.1:{port}', STEAMLAB_TEST_OUTPUT=str(output), STEAMLAB_TEST_ISOLATED='1')
        sys.path.insert(0, str(ROOT / 'backend'))
        import django
        django.setup()
        from django.core.management import call_command
        from django.db import connections
        from industrial.models import DataSource, Asset, MeasurementPoint, Observation, ImportBatch
        from jobs.processes import spawn_owned, terminate
        assert connections['default'].vendor == 'sqlite'
        call_command('migrate', interactive=False, verbosity=0, stdout=io.StringIO())
        source = DataSource.objects.create(key='browser-synthetic', name='Synthetic browser fixture', nature='public_measured', metadata={'sampling_interval_s': 5})
        asset = Asset.objects.create(source=source, key='browser-unit', name='Synthetic equipment')
        point = MeasurementPoint.objects.create(source=source, asset=asset, key='browser-flow', name='Synthetic flow', unit='test-unit')
        batch = ImportBatch.objects.create(source=source, idempotency_key='browser', payload_sha256='a'*64, method='test')
        Observation.objects.bulk_create([Observation(point=point, batch=batch, identity=f'sample:{i}', sample_index=i,
                                       value=20+math.sin(i/25)*.05, quality='good', raw_time=f'sample-{i}') for i in range(480)])
        with (folder / 'services.log').open('w', encoding='utf-8') as log:
            process, protection = spawn_owned([sys.executable, '-m', 'operations.supervisor'], cwd=ROOT / 'backend', env=os.environ.copy(),
                                               stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            try:
                deadline = time.monotonic()+60
                while time.monotonic() < deadline:
                    try:
                        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/ops/health/', timeout=2) as response:
                            if json.load(response)['status'] == 'ready':
                                break
                    except (OSError, ValueError):
                        pass
                    time.sleep(.2)
                else:
                    raise RuntimeError('isolated startup timeout')
                subprocess.run([node, 'scripts/forecast-admin-browser.cjs'], cwd=ROOT, env=os.environ.copy(), check=True, timeout=160)
            finally:
                (folder / 'run/stop.request').write_text('stop', encoding='utf-8')
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    terminate(process, protection)
                if protection:
                    protection.close()
                connections.close_all()
                logging.shutdown()
    print('Isolated administrator browser checks passed; owned services stopped.')


if __name__ == '__main__':
    run()
