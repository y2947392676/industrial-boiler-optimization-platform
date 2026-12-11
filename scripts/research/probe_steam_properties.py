"""Isolated, reproducible steam-property sensitivity probe; no production writes.

Install only into the research target directory:
    python -m pip install --target tmp/research-coolprop-8.0.0 --no-deps CoolProp==8.0.0
Run from any working directory:
    python scripts/research/probe_steam_properties.py

The existing Python/NumPy environment is reused. This is not a full isolated
environment, a validated dynamic model, or evidence of industrial savings.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
from pathlib import Path
import platform
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TARGET = ROOT / "tmp/research-coolprop-8.0.0"
DEFAULT_OUTPUT = ROOT / "docs/research/2026-10-03/steam-property-probe.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dependency-path", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--repetitions", type=int, default=1000)
    args = parser.parse_args()
    if args.repetitions < 10:
        parser.error("repetitions must be >= 10")
    dependency_path = args.dependency_path.resolve()
    if not dependency_path.is_dir():
        parser.error(f"research dependency target does not exist: {dependency_path}")
    sys.path.insert(0, str(dependency_path))
    sys.path.insert(0, str(ROOT / "backend"))
    start = time.perf_counter()
    import CoolProp
    from CoolProp.CoolProp import PropsSI, PhaseSI
    from api import plant
    import_seconds = time.perf_counter() - start
    if CoolProp.__version__ != "8.0.0":
        raise RuntimeError(f"Expected pinned CoolProp 8.0.0, got {CoolProp.__version__}")
    if not Path(CoolProp.__file__).resolve().is_relative_to(dependency_path):
        raise RuntimeError("CoolProp was not imported from the isolated research target")

    params = plant.DEFAULT_PARAMETERS
    temperature_k = float(params["steam_temperature_k"])
    constant_r = float(params["steam_gas_constant_j_kg_k"])
    constant_h = float(params["steam_enthalpy_j_kg"])
    constant_u = constant_h - constant_r * temperature_k
    official_t_k = 373.12429584766636
    known_t_k = float(PropsSI("T", "P", 101325., "Q", 0., "Water"))
    known_pass = abs(known_t_k - official_t_k) <= 1e-6
    results = []
    for pressure_bar in [2., 8.5, 10., 11.5, 14.]:
        pressure_pa = pressure_bar * 1e5
        rho_ideal = pressure_pa / (constant_r * temperature_k)
        row = {"pressure_bar_absolute": pressure_bar, "pressure_pa": pressure_pa,
               "temperature_k": temperature_k, "temperature_c": temperature_k - 273.15,
               "simplified": {"density_kg_m3": rho_ideal,
                              "specific_enthalpy_j_kg": constant_h,
                              "specific_internal_energy_j_kg": constant_u}}
        try:
            # PhaseSI uses the HEOS Water backend independently; no imposed phase.
            phase = str(PhaseSI("P", pressure_pa, "T", temperature_k, "Water"))
            saturation_t = float(PropsSI("T", "P", pressure_pa, "Q", 1., "IF97::Water"))
            if phase != "gas" or temperature_k <= saturation_t:
                raise ValueError(f"Expected single-phase superheated steam; observed phase={phase}")
            rho = float(PropsSI("Dmass", "P", pressure_pa, "T", temperature_k, "IF97::Water"))
            enthalpy = float(PropsSI("Hmass", "P", pressure_pa, "T", temperature_k, "IF97::Water"))
            internal = float(PropsSI("Umass", "P", pressure_pa, "T", temperature_k, "IF97::Water"))
            density_heos = float(PropsSI("Dmass", "P", pressure_pa, "T", temperature_k, "Water"))
            # This makes the old constant-temperature header mass/pressure link explicit.
            equivalent_if97_mass = rho * float(params["header_effective_volume_m3"])
            row.update({"status": "valid_superheated_single_phase", "phase_heos": phase,
                        "saturation_temperature_k_if97": saturation_t,
                        "superheat_margin_k": temperature_k - saturation_t,
                        "if97": {"density_kg_m3": rho, "specific_enthalpy_j_kg": enthalpy,
                                 "specific_internal_energy_j_kg": internal,
                                 "mass_in_assumed_effective_volume_kg": equivalent_if97_mass},
                        "heos_density_kg_m3": density_heos,
                        "relative_difference_percent_simplified_minus_if97": {
                            "density": 100 * (rho_ideal / rho - 1),
                            "enthalpy": 100 * (constant_h / enthalpy - 1),
                            "internal_energy": 100 * (constant_u / internal - 1)},
                        "if97_minus_heos_density_percent": 100 * (rho / density_heos - 1)})
        except Exception as exc:
            row.update({"status": "property_or_phase_error", "error_type": type(exc).__name__, "error": str(exc)})
        results.append(row)

    # Explicit negative example: out of IF97 pressure range, never changed to a
    # different backend or clipped into the supported range.
    invalid_probe = {"pressure_pa": 200e6, "temperature_k": temperature_k, "backend": "IF97::Water"}
    try:
        invalid_probe.update({"status": "unexpected_success", "density_kg_m3": float(PropsSI("Dmass", "P", 200e6, "T", temperature_k, "IF97::Water"))})
    except Exception as exc:
        invalid_probe.update({"status": "expected_error", "error_type": type(exc).__name__, "error": str(exc)})

    durations = []
    checksum = 0.
    for _ in range(args.repetitions):
        begin = time.perf_counter_ns()
        for key in ["Dmass", "Hmass", "Umass"]:
            checksum += PropsSI(key, "P", 1e6, "T", temperature_k, "IF97::Water")
        durations.append((time.perf_counter_ns() - begin) / 1e6)
    sorted_ms = sorted(durations)
    native_files = list((dependency_path / "CoolProp").rglob("*.pyd"))
    passed = known_pass and all(r["status"] == "valid_superheated_single_phase" for r in results) and invalid_probe["status"] == "expected_error"
    report = {
        "status": "completed" if passed else "failed_check", "research_date": "2026-10-03",
        "purpose": "Property approximation sensitivity at existing teaching-model parameters; not a dynamic/industrial validation.",
        "environment": {"python": sys.version, "platform": platform.platform(), "coolprop_version": CoolProp.__version__,
                        "coolprop_git_revision": CoolProp.__gitrevision__, "dependency_path": str(dependency_path),
                        "module_path": str(Path(CoolProp.__file__).resolve()), "native_module_sha256": {str(p.relative_to(dependency_path)): digest(p) for p in native_files}},
        "source": {"plant_path": "backend/api/plant.py", "plant_sha256": digest(ROOT / "backend/api/plant.py"),
                   "engine_version": plant.ENGINE_VERSION, "parameters": params,
                   "script_sha256": digest(Path(__file__)),
                   "known_property_url": "https://coolprop.org/coolprop/HighLevelAPI.html",
                   "if97_reference_url": "https://coolprop.org/fluid_properties/IF97.html"},
        "known_property_check": {"inputs": {"P_pa": 101325., "Q": 0., "fluid": "Water"}, "output": "saturation_temperature_k",
                                 "official_example_value": official_t_k, "actual_value": known_t_k, "absolute_tolerance_k": 1e-6, "passed": known_pass},
        "rows": results, "out_of_domain_probe": invalid_probe,
        "runtime": {"cold_import_and_project_import_seconds": import_seconds,
                    "timed_operation": "three sequential IF97 PropsSI calls for density, enthalpy, internal energy at 10 bar(a), 220 C; warmed process",
                    "repetitions": args.repetitions, "median_ms": statistics.median(durations),
                    "p95_ms": sorted_ms[int(.95 * (len(sorted_ms)-1))], "max_ms": max(durations), "checksum": checksum},
        "limitations": ["Only five superheated-steam states; no transient or two-phase drum validation.",
                        "Property errors are recorded, never hidden by clipping or forcing a phase.",
                        "Absolute enthalpy/internal-energy comparisons require a consistent reference; the current model uses assumed constants.",
                        "Differences do not imply fuel savings; feedwater enthalpy and the full energy balance also matter.",
                        "Current 1200 m3 is an assumed effective compliance volume, not verified equipment geometry.",
                        "Timing is an exploratory single-machine microbenchmark, not MPC or industrial real-time certification.",
                        "Only CoolProp is installed in the research target; existing Python/NumPy are reused."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "output": str(args.output), "known_check": known_pass, "runtime": report["runtime"],
                      "density_difference_percent": [r.get("relative_difference_percent_simplified_minus_if97", {}).get("density") for r in results]}, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
