"""Identify dynamic models on the DaISy SteamGen benchmark and test them inside MPC (phase 4).

Protocol, fixed before the run (the SHA-256 of this file is stored in the output):
- Variables: U = fuel, air (manipulated), level_ref (setpoint of the benchmark's own level loop);
  D = load (measured disturbance); Y = drum pressure, excess O2, drum level, steam flow. 3 s sampling.
- Split: chronological 70 / 15 / 15. Models are fitted on the first 70 % only; orders and the
  per-output model choice use the validation block; the last 15 % is opened once for the test table.
- Score: free-running 20-step (60 s) RMSE, mean over lead times, normalized per output by the
  training standard deviation. Persistence is the floor.
- Closed loop: controllers are tuned on the tuning scenario using only plants built from the
  controller's own model (nominal and two stated perturbations), then judged once on the test
  scenario against three plants they were not tuned on, with three noise seeds. The surrogate
  plants are other identified models of the benchmark, not the original benchmark simulator,
  which this project does not have.
Usage: .venv/Scripts/python.exe -X utf8 scripts/identify_steamgen.py
Writes data/models/steamgen_mpc_v3.json only; earlier SteamGen artifacts are not touched.
"""
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from optimization import mpc, sysid  # noqa: E402

OUTPUT = ROOT / 'data' / 'models' / 'steamgen_mpc_v3.json'
HORIZON = 20
LEADS = (1, 5, 10, 20)
ARX_ORDERS = [(na, nb) for na in (1, 2, 3, 4, 6) for nb in (2, 4, 6, 8)]
NARX = {'na': 3, 'nb': 6, 'hidden': (32, 16), 'seed': 0}
SEEDS = (7, 8, 9)
EXPECTED_SIGNS = {'fuel': {'pressure_psi': 1, 'oxygen_pct': -1, 'steam_kg_s': 1}, 'air': {'oxygen_pct': 1}}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def score(model, y, u, lo, hi, std):
    errors, origins = sysid.multistep_rmse(model, y, u, lo, hi, HORIZON)
    return errors, float(np.mean(errors.mean(axis=0) / std)), origins


def r(values, digits=4):
    return [round(float(v), digits) for v in values]


def main():
    started = time.perf_counter()
    d = sysid.load_steamgen()
    y, u, outputs = d['y'], d['u'], d['outputs']
    tr, va, n = d['split']['train_end'], d['split']['validation_end'], d['split']['rows']
    std = y[:tr].std(axis=0)

    grid = []
    for na, nb in ARX_ORDERS:
        _, value, _ = score(sysid.ARX(na, nb).fit(y, u, 0, tr), y, u, tr, va, std)
        grid.append({'na': na, 'nb': nb, 'validation_score': round(value, 5)})
    chosen = min(grid, key=lambda row: row['validation_score'])
    arx = sysid.ARX(chosen['na'], chosen['nb']).fit(y, u, 0, tr)
    narx = sysid.NARX(NARX['na'], NARX['nb'], NARX['hidden'], NARX['seed']).fit(y, u, 0, tr)
    grey = sysid.GreyBox().fit(y, u, 0, tr)
    classes = {'persistence': sysid.Persistence(), 'arx': arx, 'narx': narx, 'grey_box': grey}
    validation = {}
    for name, model in classes.items():
        errors, value, _ = score(model, y, u, tr, va, std)
        validation[name] = {'mean_rmse': r(errors.mean(axis=0)), 'score': round(value, 5)}
    members = ['arx', 'narx', 'grey_box']
    choice = [int(np.argmin([validation[m]['mean_rmse'][j] for m in members])) for j in range(len(outputs))]
    composite = sysid.Composite([classes[m] for m in members], choice)
    classes['composite'] = composite
    errors, value, _ = score(composite, y, u, tr, va, std)
    validation['composite'] = {'mean_rmse': r(errors.mean(axis=0)), 'score': round(value, 5)}

    test = {}
    for name, model in classes.items():
        errors, value, origins = score(model, y, u, va, n, std)
        entry = {'rmse_by_lead': {str(h): r(errors[h - 1]) for h in LEADS}, 'mean_rmse': r(errors.mean(axis=0)), 'score': round(value, 5),
                 'origins': int(origins)}
        if name != 'persistence':
            fit, _ = sysid.free_run_fit(model, y, u, va, n)
            entry['free_run_fit_pct'] = r(fit, 1)
        test[name] = entry

    gains = {}
    for name in members + ['composite']:
        y0, g = sysid.steady_gains(classes[name], [0.5, 0.62, 0.0, 0.005])
        checks = {}
        for k, label in ((0, 'fuel'), (1, 'air')):
            for out, sign in EXPECTED_SIGNS[label].items():
                checks[label + '->' + out] = bool(np.sign(g[k][outputs.index(out)]) == sign)
        gains[name] = {'steady_state': r(y0, 3), 'fuel': r(g[0], 3), 'air': r(g[1], 3), 'expected_signs': checks}

    # Closed loop. Surrogate plants are fitted on training + validation data (never the controller's own model).
    arx_plant = sysid.ARX(6, 8).fit(y, u, 0, va)
    narx_plant = sysid.NARX(NARX['na'], NARX['nb'], NARX['hidden'], seed=1).fit(y, u, 0, va)
    refit = sysid.Composite([arx_plant, narx_plant], [0, 1, 0, 0])
    nominal_u, _ = mpc.operating_point(refit)
    test_plants = {
        'refit': {'model': refit, 'description': 'ARX(6,8) for pressure, level and steam, NARX (seed 1) for O2; fitted on training + validation'},
        'slower_stronger': {'model': mpc.Perturbed(refit, nominal_u, fuel_gain=1.3, air_gain=1.15, delay=2),
                            'description': 'refit plant with fuel effect +30 %, air effect +15 % and 2 extra samples (6 s) of delay'},
        'weaker': {'model': mpc.Perturbed(refit, nominal_u, fuel_gain=0.75, air_gain=0.85, delay=1),
                   'description': 'refit plant with fuel effect -25 %, air effect -15 % and 1 extra sample of delay'},
    }
    ctrl_u, _ = mpc.operating_point(composite)
    tuning_plants = [composite, mpc.Perturbed(composite, ctrl_u, 1.2, 1.1, 1), mpc.Perturbed(composite, ctrl_u, 0.8, 0.9, 1)]
    tuning, testing = mpc.scenario('tuning'), mpc.scenario('test')
    pi_gains, pi_score = mpc.tune_pi(tuning_plants, tuning)
    mpc_settings, mpc_score = mpc.tune_mpc(composite, tuning_plants, tuning)
    grey_tuning = [grey, mpc.Perturbed(grey, mpc.operating_point(grey)[0], 1.2, 1.1, 1), mpc.Perturbed(grey, mpc.operating_point(grey)[0], 0.8, 0.9, 1)]
    grey_settings, grey_score = mpc.tune_mpc(grey, grey_tuning, tuning)
    controllers = {
        'pi': lambda: mpc.PI(**pi_gains),
        'mpc_data_driven': lambda: mpc.MPC(composite, mpc_settings),
        'mpc_grey_box': lambda: mpc.MPC(grey, grey_settings),
    }
    runs, trajectories = [], {}
    for plant_key, plant in test_plants.items():
        start = mpc.operating_point(plant['model'], testing['pressure_sp'][0], testing['o2_sp'][0], testing['load'][0])
        for ctrl_key, make in controllers.items():
            per_seed = []
            for seed in SEEDS:
                result = mpc.closed_loop(plant['model'], make(), testing, seed=seed, start=start)
                per_seed.append(result['kpis'])
                if plant_key == 'refit' and seed == SEEDS[0]:
                    trajectories[ctrl_key] = {'pressure': r(result['y'][::2, 0], 2), 'o2': r(result['y'][::2, 1], 3),
                                              'fuel': r(result['u'][::2, 0], 4), 'air': r(result['u'][::2, 1], 4)}
            mean = {key: round(float(np.mean([k[key] for k in per_seed])), 4) for key in per_seed[0]}
            mean['objective'] = round(float(np.mean([mpc.objective(k) for k in per_seed])), 4)
            runs.append({'plant': plant_key, 'controller': ctrl_key, 'mean': mean, 'seeds': list(SEEDS)})
    trajectories['time_s'] = r(np.arange(testing['steps'])[::2] * testing['dt_s'], 1)
    trajectories['pressure_sp'] = r(testing['pressure_sp'][::2], 2)
    trajectories['o2_sp'] = r(testing['o2_sp'][::2], 3)
    trajectories['load'] = r(testing['load'][::2], 4)

    report = {
        'schema': 'steamgen-mpc-v3', 'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'script': 'scripts/identify_steamgen.py', 'script_sha256': sha(__file__),
        'source': {'id': d['source_id'], 'title': d['title'], 'kind': d['kind'], 'file': 'data/processed/steamgen.json',
                   'sha256': sha(sysid.STEAMGEN), 'rows': n, 'sampling_s': d['dt_s'],
                   'nature': 'Simulation benchmark generated from a published power-plant steam-generator model; not field measurements.'},
        'variables': {'manipulated': ['fuel', 'air'], 'setpoint': ['level_ref'], 'disturbance': ['load'], 'outputs': outputs,
                      'units': {'fuel': '0-1 (normalized)', 'air': '0-1 (normalized)', 'level_ref': 'inch', 'load': 'benchmark load level',
                                'pressure_psi': 'psi', 'oxygen_pct': '% O2', 'level': 'benchmark units', 'steam_kg_s': 'kg/s'}},
        'split': {'train': [0, tr], 'validation': [tr, va], 'test': [va, n]},
        'protocol': {'horizon_steps': HORIZON, 'horizon_s': HORIZON * d['dt_s'], 'leads': list(LEADS), 'score': 'mean free-run RMSE / training std',
                     'arx_orders': ARX_ORDERS, 'narx': {**NARX, 'hidden': list(NARX['hidden'])}},
        'selection': {'arx_grid': grid, 'arx_chosen': chosen, 'per_output_choice': {out: members[k] for out, k in zip(outputs, choice)},
                      'grey_box_parameters': grey.params, 'narx_iterations': narx.iterations},
        'validation': validation, 'test': test, 'gains': gains,
        'controller_model': composite.to_json(),
        'closed_loop': {
            'settings': {'rate_limit_per_step': mpc.RATE, 'o2_min_pct': mpc.O2_MIN, 'noise_std': list(mpc.NOISE), 'blocks': list(mpc.SETTINGS['blocks']),
                         'horizon_s': float(sum(mpc.SETTINGS['blocks']) * 3.0), 'steps': testing['steps'], 'dt_s': testing['dt_s']},
            'tuning': {'scenario': 'tuning', 'plants': ['controller model', 'controller model, inputs +20 %/+10 %, +1 sample', 'controller model, inputs -20 %/-10 %, +1 sample'],
                       'pi': {'gains': pi_gains, 'score': round(pi_score, 5)}, 'mpc_data_driven': {'weights': mpc_settings, 'score': round(mpc_score, 5)},
                       'mpc_grey_box': {'weights': grey_settings, 'score': round(grey_score, 5)}},
            'test_plants': {key: value['description'] for key, value in test_plants.items()},
            'runs': runs, 'trajectories_refit_seed7': trajectories,
        },
        'limitations': [
            'SteamGen is a simulation benchmark of one power-plant steam generator; results are not plant results.',
            'Closed-loop tests use identified surrogate plants, not the benchmark simulator itself; real plant behaviour can differ more.',
            'Fuel and air are normalized benchmark inputs; there is no fuel mass, cost or efficiency in this benchmark.',
            'The drum-level loop is already closed inside the benchmark; MPC here manipulates fuel and air only.',
            'Nothing is written to a DCS or PLC; any use on a plant would be advisory and needs a site test plan.',
        ],
        'duration_s': None,
    }
    report['duration_s'] = round(time.perf_counter() - started, 1)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({'output': str(OUTPUT.relative_to(ROOT)), 'arx': chosen, 'choice': report['selection']['per_output_choice'],
                      'test_composite': test['composite']['mean_rmse'], 'test_persistence': test['persistence']['mean_rmse'],
                      'runs': [(row['plant'], row['controller'], row['mean']['objective']) for row in runs],
                      'duration_s': report['duration_s']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
