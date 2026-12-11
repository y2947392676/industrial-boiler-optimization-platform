"""Offline benchmark of the data-quality detectors on the public datasets (no database, no network).

    .venv\\Scripts\\python.exe -X utf8 scripts\\evaluate_detectors.py --output docs\\research\\<date>\\phase1\\benchmark

Writes one JSON file per source plus summary.json. Fault plans are seeded; rerunning with the
same seed and data reproduces the numbers. The output directory must not exist.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from alerts.benchmark import evaluate  # noqa: E402

SOURCES = ('zhejiang_boiler_2025', 'tupras_boiler_2013', 'hydronic_dryad_2024_b305')

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--instances', type=int, default=10)
parser.add_argument('--seed', type=int, default=20261101)
parser.add_argument('--sources', default=','.join(SOURCES))
args = parser.parse_args()
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)
code = {name: hashlib.sha256((ROOT / 'backend' / 'alerts' / name).read_bytes()).hexdigest()
        for name in ('detectors.py', 'benchmark.py')}
summary = {'scope': 'Public historical datasets with seeded synthetic faults; not target-plant performance',
           'seed': args.seed, 'instances_per_fault_type': args.instances, 'code_sha256': code, 'sources': {}}
for key in args.sources.split(','):
    started = time.perf_counter()
    manifest = ROOT / 'data' / 'public_ingestion' / key / 'manifest.json'
    result = evaluate(manifest, instances=args.instances, seed=args.seed)
    result['manifest_sha256'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    result['seconds'] = round(time.perf_counter() - started, 1)
    (out / (key + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    summary['sources'][key] = {
        'faults': {kind: {name: value[name] for name in ('instances', 'detected', 'alarm_only_after_end', 'legacy_detected',
                                                         'clean_hits_same_window', 'median_delay_samples', 'first_detector')}
                   for kind, value in result['faults'].items()},
        'clean': result['clean'], 'detectors': result['detectors'], 'unsuitable': result['unsuitable'],
        'pairs': result['pairs'], 'bias': result['bias'], 'evaluation_hours': result['evaluation_hours']}
    print(key, json.dumps({kind: f"{v['detected']}/{v['instances']} (legacy {v['legacy_detected']})" for kind, v in result['faults'].items()}),
          json.dumps(result['clean']), flush=True)
(out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
