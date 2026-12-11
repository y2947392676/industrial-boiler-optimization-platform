"""Frozen small synthetic controller comparison; never modifies legacy artifacts."""
from pathlib import Path
import argparse
import hashlib
import json
import platform
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
import numpy as np
import scipy
from api import advanced_control as advanced, engine

DIRECTORY = ROOT / "docs" / "research" / "2026-10-04"
CASES = [
    {"case_id": "steady_nominal", "scenario": "steady", "demand_scale": 1., "sensor_profile": "nominal", "seed": 101},
    {"case_id": "surge_nominal", "scenario": "surge", "demand_scale": 1., "sensor_profile": "nominal", "seed": 202},
    {"case_id": "derating_nominal", "scenario": "derating", "demand_scale": 1., "sensor_profile": "nominal", "seed": 303},
    {"case_id": "surge_overcapacity", "scenario": "surge", "demand_scale": 1.4, "sensor_profile": "nominal", "seed": 404},
    {"case_id": "surge_degraded", "scenario": "surge", "demand_scale": 1., "sensor_profile": "degraded", "seed": 505},
    {"case_id": "derating_degraded", "scenario": "derating", "demand_scale": 1., "sensor_profile": "degraded", "seed": 606},
]


def hashes():
    paths = ["backend/api/advanced_control.py", "backend/api/engine.py", "backend/api/plant.py", "backend/api/predictors.py", "backend/api/data.py",
             "scripts/research/evaluate_advanced_control.py", "data/processed/demand_history.json"]
    return {p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths}


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--protocol-only", action="store_true")
    parser.add_argument("--output-directory",type=Path,default=DIRECTORY)
    parser.add_argument("--report-date",default="2026-10-04")
    args = parser.parse_args()
    directory=args.output_directory.resolve()
    if not directory.is_relative_to((ROOT/'docs/research').resolve()):
        parser.error('Report output must remain inside project docs/research')
    directory.mkdir(parents=True, exist_ok=True)
    protocol = {"date": args.report_date, "status": "frozen_before_validation", "horizon": 60, "strategy": "balanced",
                "cases": CASES, "measurement_modes": ["ideal", "estimated"], "controllers": list(advanced.CONTROLLERS),
                "settings": advanced.metadata(), "source_sha256": hashes(),
                "selection_policy": "All six predeclared cases, both information modes and all three controllers reported; no tuning or winner selection on these outcomes.",
                "uncertainty": "One fixed seed per scenario, not an independent multi-seed statistical estimate. Ideal mode is an information-rich reference, not a guaranteed optimal bound."}
    protocol_path = directory/"control-validation-protocol.json"
    encoded = json.dumps(protocol, ensure_ascii=False, indent=2, allow_nan=False)+"\n"
    if protocol_path.exists() and protocol_path.read_text(encoding="utf-8") != encoded:
        raise RuntimeError("Frozen protocol/source fingerprints changed; review and version the protocol explicitly before re-evaluation")
    protocol_path.write_text(encoded, encoding="utf-8")
    if args.protocol_only:
        print("Frozen protocol saved; no validation run yet.", flush=True)
        return
    started = time.perf_counter()
    report = {"date": args.report_date, "status": "running", "data_kind": "synthetic_same_process",
              "engine_version": advanced.ENGINE_VERSION, "protocol": protocol,
              "provenance": {"source_sha256": hashes(), "protocol_sha256": hashlib.sha256(protocol_path.read_bytes()).hexdigest(),
                             "python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__},
              "source_sha256": hashes(), "rows": []}
    for case in CASES:
        config = engine.validate_configuration({**case, "horizon": protocol["horizon"], "predictor": "physics"})
        demand, availability = engine.scenario_profile(config)
        for measurement_mode in protocol["measurement_modes"]:
            for controller in protocol["controllers"]:
                row = {**case, "horizon": protocol["horizon"], "measurement_mode": measurement_mode, "controller": controller}
                try:
                    _, kpis = advanced.run_controller(demand, availability, controller=controller,
                        measurement_mode=measurement_mode, sensor_profile=case["sensor_profile"], seed=case["seed"])
                    row.update(status="completed", kpis=kpis)
                    print(f"{case['case_id']} {measurement_mode} {controller}: fuel={kpis['fuel_kg']:.3f}, unserved={kpis['unserved_t']:.4f}, p=[{kpis['pressure_min']:.3f},{kpis['pressure_max']:.3f}], fallback={kpis['solver_fallbacks']}/{kpis['measurement_fallback_steps']}", flush=True)
                except Exception as exc:
                    row.update(status="failed", error=f"{type(exc).__name__}: {exc}")
                    print(f"FAILED {row['case_id']} {measurement_mode} {controller}: {row['error']}", flush=True)
                report["rows"].append(row)
                write_json(directory/"control-validation.partial.json", report)
    report.update(status="completed" if all(r["status"] == "completed" for r in report["rows"]) else "completed_with_failures",
                  elapsed_seconds=time.perf_counter()-started,
                  completed_runs=sum(r["status"] == "completed" for r in report["rows"]), total_runs=len(report["rows"]))
    write_json(directory/"control-validation.json", report)
    print(f"Saved {report['completed_runs']}/{report['total_runs']} runs in {report['elapsed_seconds']:.2f}s", flush=True)


if __name__ == "__main__":
    main()
