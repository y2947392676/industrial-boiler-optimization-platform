"""Add a synthetic 10-point boiler source with alarms on several parts to a running isolated preview.

    .venv\\Scripts\\python.exe -X utf8 scripts\\seed_plant_fixture.py tmp\\agent-preview\\preview-<stamp>

Only an isolated preview database under tmp/agent-preview is accepted (started by scripts/verify_agent.py --preview).
The point keys follow the public Zhejiang boiler; every value and alarm is generated here and labelled synthetic.
Used by the v2 overview 3D checks (docs/research/2026-10-24/redesign-p1/v2-browser.cjs).
"""
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    preview = Path(sys.argv[1]).resolve()
    database = preview / 'isolated.sqlite3'
    if preview.parent != (ROOT / 'tmp' / 'agent-preview').resolve() or not database.is_file():
        raise SystemExit('Refusing: not an isolated preview directory under tmp/agent-preview')
    os.environ.update(BOILER_DATABASE_PATH=str(database), BOILER_RUNTIME_DIR=str(preview / 'run'),
                      BOILER_BACKUP_DIR=str(preview / 'backups'), BOILER_JOB_RUNTIME_DIR=str(preview / 'jobs'),
                      DJANGO_SETTINGS_MODULE='config.settings')
    sys.path.insert(0, str(ROOT / 'backend'))
    import django
    django.setup()
    from django.db import connection
    if connection.vendor != 'sqlite' or Path(connection.settings_dict['NAME']).resolve() != database:
        raise SystemExit('Refusing: settings did not resolve to the preview SQLite file')
    from industrial.models import DataSource, Asset, MeasurementPoint, ImportBatch, Observation
    from alerts.models import WarningRule, AlertEpisode
    from forecasting.models import ForecastTask, ForecastRun, ForecastEpisode
    if DataSource.objects.filter(key='plant-fixture').exists():
        print('plant-fixture already present'); return
    source = DataSource.objects.create(key='plant-fixture', name='Synthetic boiler (10 points)', nature='simulated',
        metadata={'synthetic_faults': True, 'note': 'Point layout of the public Zhejiang boiler; values synthetic'})
    asset = Asset.objects.create(source=source, key='plant-boiler-01', name='Boiler 01', kind='coal_fired_boiler')
    batch = ImportBatch.objects.create(source=source, idempotency_key='plant-fixture', payload_sha256='1' * 64, method='test')
    layout = [('steam_temperature_c', 'Steam outlet temperature', 'degC', 540, 3), ('steam_pressure', 'Steam outlet pressure', 'unknown', 9.8, .1),
              ('drum_pressure', 'Left drum pressure', 'unknown', 11.2, .15), ('steam_flow', 'Main steam flow', 'unknown', 220, 6),
              ('primary_air_flow', 'Primary air flow', 'unknown', 105, 4), ('secondary_air_flow', 'Secondary air flow', 'unknown', 250, 8),
              ('oxygen_left', 'Flue gas O2 left (economizer inlet)', 'unknown', 3.6, .3), ('oxygen_right', 'Flue gas O2 right (economizer inlet)', 'unknown', 3.5, .3),
              ('desuperheater_valve', 'Desuperheater valve signal', 'unknown', 42, 5), ('desuperheating_water_flow', 'Desuperheating water flow', 'unknown', 8, 1)]
    points = {}
    for n, (key, name, unit, base, amp) in enumerate(layout):
        point = points[key] = MeasurementPoint.objects.create(source=source, asset=asset, key=key, name=name, unit=unit)
        Observation.objects.bulk_create([Observation(point=point, batch=batch, identity=f'{key}:{i}', sample_index=i,
            value=base + amp * math.sin(i / 9 + n), quality='good') for i in range(160)])

    def episode(key, name, kind, severity, value, threshold, acknowledged=False):
        rule = WarningRule.objects.create(point=points[key], name=name, kind=kind, severity=severity, threshold=threshold)
        AlertEpisode.objects.create(rule=rule, source=source, asset=asset, point=points[key], scope='replay', trigger_key=f'{key}:150',
            trigger_position={'sample_index': 150}, last_position={'sample_index': 158}, trigger_value=value, acknowledged=acknowledged,
            rule_snapshot={'kind': kind, 'severity': severity, 'name': name, 'threshold': threshold})
    episode('drum_pressure', 'Drum pressure high', 'above', 'critical', 11.9, 11.6)
    episode('oxygen_left', 'Flue O2 high', 'above', 'warning', 5.4, 5.0)
    episode('primary_air_flow', 'Primary air low', 'below', 'warning', 88, 92, acknowledged=True)
    task = ForecastTask.objects.create(point=points['steam_temperature_c'], name='Steam temperature forecast', enabled=False)
    run = ForecastRun.objects.create(task=task, status='anomalous', scope='replay', data_position={'sample_index': 155},
                                     actual=548.2, predicted=541, residual=7.2, threshold=5, anomalous=True)
    ForecastEpisode.objects.create(task=task, source=source, asset=asset, point=points['steam_temperature_c'], trigger_run=run, last_run=run)
    print('plant-fixture added to', database)


if __name__ == '__main__':
    main()
