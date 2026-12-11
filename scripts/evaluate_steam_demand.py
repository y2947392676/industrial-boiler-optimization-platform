"""Offline evaluation of the steam demand forecast under the frozen protocol (no database writes, no network).

    .venv\\Scripts\\python.exe -X utf8 scripts\\evaluate_steam_demand.py --output docs\\research\\2026-11-11\\steam-demand\\evaluation

Protocol: docs/research/2026-11-11/steam-demand/评估协议v2.md (v1 run used code-v1/). The series are read from the same files the
platform imports (data/processed and data/public_ingestion) and pass through the product code in
backend/optimization/demand.py, so the numbers match what the platform computes from its database.
The output directory must not exist.
"""
import argparse
import csv
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
# Django is only needed for imports (forecasting.training); point it at a throwaway SQLite path that is never opened.
scratch = Path(tempfile.mkdtemp(prefix='steam-demand-'))
os.environ.update(BOILER_DATABASE_PATH=str(scratch / 'unused.sqlite3'), BOILER_RUNTIME_DIR=str(scratch / 'run'),
                  BOILER_BACKUP_DIR=str(scratch / 'backups'), BOILER_JOB_RUNTIME_DIR=str(scratch / 'jobs'),
                  DJANGO_SETTINGS_MODULE='config.settings')
import django  # noqa: E402
django.setup()
import numpy as np  # noqa: E402
from optimization import commitment, demand, plantconfig  # noqa: E402

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--config', default='teaching-3')
parser.add_argument('--no-planning', action='store_true', help='skip the unit-commitment part (section 9)')
args = parser.parse_args()
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)


def csv_series(name, keys):
    path = ROOT / 'data' / 'public_ingestion' / name / 'observations.csv'
    manifest = json.loads((path.parent / 'manifest.json').read_text(encoding='utf-8'))
    rows = []
    with open(path, encoding='utf-8') as handle:
        for row in csv.DictReader(handle):
            if row['point_key'] in keys and row['quality'] == 'good' and row['value'] not in ('', None):
                rows.append((row['point_key'], row['raw_time'] or row['observed_at'], float(row['value'])))
    return demand.grid(demand.hourly(demand.summed(rows, keys), manifest['source']['metadata']['sampling_interval_s']))


def series(key):
    spec = demand.SERIES[key]
    if spec['loader'] == 'file':
        return demand.load(key)
    return csv_series(spec['source'], spec['points'])


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


config = plantconfig.preset(args.config)
capacity = sum(b['capacity_tph'] for b in config['boilers'])
summary = {'protocol': 'docs/research/2026-11-11/steam-demand/评估协议v2.md', 'protocol_sha256': sha(ROOT / 'docs/research/2026-11-11/steam-demand/评估协议v2.md'),
           'code_sha256': {name: sha(ROOT / 'backend' / 'optimization' / name) for name in ('demand.py', 'commitment.py')},
           'config': args.config, 'capacity_tph': capacity, 'series': {}}
for key in demand.SERIES:
    started = time.time()
    times, y = series(key)
    fitted = demand.Model(times, y)
    card = fitted.card()
    result = {'unit': demand.SERIES[key]['unit'], 'kind': demand.SERIES[key]['kind'], 'nature': demand.SERIES[key]['nature'],
              'hours': len(y), 'present_hours': int(np.isfinite(y).sum()), 'first': times[0].isoformat(), 'last': times[-1].isoformat(),
              'card': card, 'fit_seconds': round(time.time() - started, 2)}
    if not args.no_planning:
        days = []
        for o in fitted.day_ahead_origins():
            rows = fitted.forecast(o)
            if any(r['actual'] is None for r in rows):
                continue
            factor, point = demand.scale([r['value'] for r in rows], fitted, capacity)
            _, upper = demand.scale([r['high'] for r in rows], fitted, capacity)
            _, actual = demand.scale([r['actual'] for r in rows], fitted, capacity)
            day = {'origin': times[o].strftime('%Y-%m-%dT%H:00'), 'factor': factor}
            for name, values in (('A_point', point), ('B_upper', upper), ('C_actual', actual)):
                plan = commitment.solve(config, values, 1.0, 20.0)
                if plan.get('status') == 'no_solution':
                    day[name] = {'status': 'no_solution'}
                    continue
                day[name] = {'status': plan['status'], 'starts': int(plan['starts']), 'fuel_total': plan['fuel_total'],
                             'on_hours': int(np.asarray(plan['schedule']['on']).sum()),
                             'shortfall_vs_actual': demand.capacity_shortfall(config, plan['schedule'], actual)}
            days.append(day)
        solved = [d for d in days if all(d[k].get('status') != 'no_solution' for k in ('A_point', 'B_upper', 'C_actual'))]

        def total(name, field):
            return sum(d[name]['shortfall_vs_actual'][field] for d in solved)

        result['planning'] = {
            'days': len(days), 'solved_days': len(solved),
            'A_point': {'short_hours': total('A_point', 'hours'), 'short_tonnes': round(total('A_point', 'tonnes'), 3),
                        'days_with_shortfall': sum(1 for d in solved if d['A_point']['shortfall_vs_actual']['hours']),
                        'on_hours': sum(d['A_point']['on_hours'] for d in solved), 'starts': sum(d['A_point']['starts'] for d in solved)},
            'B_upper': {'short_hours': total('B_upper', 'hours'), 'short_tonnes': round(total('B_upper', 'tonnes'), 3),
                        'days_with_shortfall': sum(1 for d in solved if d['B_upper']['shortfall_vs_actual']['hours']),
                        'on_hours': sum(d['B_upper']['on_hours'] for d in solved), 'starts': sum(d['B_upper']['starts'] for d in solved)},
            'C_actual': {'on_hours': sum(d['C_actual']['on_hours'] for d in solved), 'starts': sum(d['C_actual']['starts'] for d in solved),
                         'fuel_total': round(sum(d['C_actual']['fuel_total'] for d in solved), 1)},
        }
        (out / f'{key}-days.json').write_text(json.dumps(days, ensure_ascii=False, indent=1), encoding='utf-8')
    result['seconds'] = round(time.time() - started, 1)
    summary['series'][key] = result
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(key, json.dumps({'choice_counts': card['choice_counts'], 'combined_test_mae': round(card['test_mae'], 3),
                           'test_mae': {n: round(v['test_mae'], 3) for n, v in card['candidates'].items()},
                           'coverage': card['coverage'], 'planning': result.get('planning')}, ensure_ascii=False), flush=True)
print('written', out)
