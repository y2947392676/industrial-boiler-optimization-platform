"""Evaluate the isolated M/U steam-header experiment; never starts a service.

Run with the existing project Python. CoolProp is loaded ONLY from the optional
tmp/research-coolprop-8.0.0 target. Missing dependency produces an explicit
unavailable JSON report and exit code 2, with no silent approximation fallback.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import sys
import time


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TARGET = ROOT / "tmp/research-coolprop-8.0.0"
DEFAULT_OUTPUT = ROOT / "docs/research/2026-10-04/thermal-header.json"
SOURCE_FILES = ["backend/api/research/thermal_header.py", "scripts/research/evaluate_thermal_header.py",
                "backend/api/test_thermal_header.py"]
LIMITATIONS = [
    "Synthetic single-phase rigid well-mixed header experiment; no target-plant data or calibration.",
    "1200 m3 is an assumed effective storage volume, not verified pipe or 3D geometry.",
    "Inlet mass and enthalpy are imposed boundaries, not a boiler/firing model or upstream hydraulic solution.",
    "Valve flow square-root curves and UA are explicit uncalibrated hypotheses, not industrial valve sizing.",
    "No drum level, two-phase condensation, wall thermal storage, pipe momentum, delays, or safety system.",
    "Phase/domain failures stop the experiment; finite relief does not guarantee a pressure cap.",
    "No controller runs here and no energy-saving or industrial-readiness claim follows from these checks.",
    "Conservation checks test implementation bookkeeping; step refinement and thermodynamic invariants are additional numerical checks, not empirical model validation.",
    "The operational simulator and its predictors remain unchanged by this independent experiment.",
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_report(report, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dependency-path", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    target, output = args.dependency_path.resolve(), args.output.resolve()
    report = {
        "schema_version": "thermal-header-evaluation-v1", "research_date": "2026-10-04",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "isolated_nonisothermal_single_phase_header", "data_kind": "synthetic_assumed_parameters",
        "status": "unavailable", "production_model_replaced": False,
        "provenance": {"source_sha256": {path: digest(ROOT / path) for path in SOURCE_FILES},
                       "produced_by": "scripts/research/evaluate_thermal_header.py",
                       "parameter_origin": "Uncalibrated experiment assumptions; not target-plant data."},
        "environment": {"python": sys.version, "platform": platform.platform(), "dependency_path": str(target)},
        "checks": [], "scenarios": [], "limitations": LIMITATIONS,
        "summary": {"checks_passed": 0, "checks_total": 0, "scenario_count": 0},
    }
    start = time.perf_counter()
    try:
        if not target.is_dir():
            raise ImportError(f"Optional research dependency directory does not exist: {target}")
        sys.path[:0] = [str(target), str(ROOT / "backend")]
        import CoolProp
        from CoolProp.CoolProp import PropsSI
        if CoolProp.__version__ != "8.0.0" or not Path(CoolProp.__file__).resolve().is_relative_to(target):
            raise ImportError("Pinned CoolProp 8.0.0 was not loaded from the explicit research target")
        from api.research.thermal_header import (
            Boundary, FluxLedger, HeaderParameters, HeaderState, MODEL_VERSION, ThermalDomainError, ThermalHeader,
        )
    except (ImportError, OSError) as exc:
        report["unavailable_reason"] = f"{type(exc).__name__}: {exc}"
        report["checks"] = [{"id": "research_dependency", "status": "not_run", "observed": report["unavailable_reason"],
                             "limit": "CoolProp 8.0.0 from explicit target", "unit": "", "note": "No fallback calculation performed."}]
        report["summary"]["checks_total"] = 1
        write_report(report, output)
        print(json.dumps({"status": report["status"], "output": str(output), "reason": report["unavailable_reason"]}))
        return 2

    report["model_version"] = MODEL_VERSION
    report["environment"].update({"coolprop_version": CoolProp.__version__, "coolprop_git_revision": CoolProp.__gitrevision__,
                                   "module_path": str(Path(CoolProp.__file__).resolve()),
                                   "native_module_sha256": {str(p.relative_to(target)): digest(p) for p in (target / "CoolProp").glob("*.pyd")}})
    report["assumptions"] = {
        "parameters": asdict(HeaderParameters()), "parameter_provenance": "Explicit uncalibrated research assumptions.",
        "initial_pressure_pa_absolute": 1e6, "initial_temperature_k": 493.15,
        "inlet_kg_s": 12, "duration_seconds": 600, "event_times_seconds": [120, 360],
        "integrator": "fixed-step classical RK4 with matching flux quadrature; every stage phase/domain validated",
        "tested_step_seconds": [1, 5], "reported_sample_interval_seconds": 5,
        "property_backend": "HEOS::Water, DmassUmass_INPUTS, no imposed phase",
        "valid_phase": "gas", "time_axis": "simulation elapsed seconds; no wall-clock sensor timestamps",
        "energy_equation": "dU/dt = m_in*h_in - (m_delivery+m_relief)*h_header + UA*(T_ambient-T_header)",
        "mass_equation": "dM/dt = m_in - m_delivery - m_relief",
        "inlet_enthalpy_rule": "h_initial + UA*(T_initial-T_ambient)/12, fixed for each complete scenario; balances nominal initial heat loss only",
        "boundary_rule": "piecewise constant, changes applied exactly at 120 s and 360 s; no unmodelled interpolation",
    }

    def check(id, observed, limit, unit, note, passed=None):
        if passed is None:
            passed = observed <= limit
        report["checks"].append({"id": id, "status": "passed" if passed else "failed", "observed": observed,
                                 "limit": limit, "unit": unit, "note": note})

    known_t = float(PropsSI("T", "P", 101325, "Q", 0, "Water"))
    check("official_saturation_temperature", abs(known_t - 373.12429584766636), 1e-6, "K",
          "Absolute error against published CoolProp high-level example, outside the dynamic gas-only state API.")
    report["official_property_reference"] = {"url": "https://coolprop.org/coolprop/HighLevelAPI.html", "actual_k": known_t,
                                             "reference_k": 373.12429584766636, "pressure_pa": 101325, "quality": 0}
    model = ThermalHeader()
    round_trips = []
    for p in [2.1e5, 8.5e5, 1e6, 1.4e6, 1.9e6]:
        for t in [493.15, 553.15, 613.15]:
            prop = model.properties(model.initial_state(p, t))
            round_trips.append({"input_pressure_pa": p, "input_temperature_k": t, "recovered": asdict(prop),
                                "max_relative_error": max(abs(prop.pressure_pa / p - 1), abs(prop.temperature_k / t - 1))})
    report["property_round_trips"] = round_trips
    check("property_round_trip", max(x["max_relative_error"] for x in round_trips), 1e-8, "relative",
          "15 superheated states, P/T to M/U and back to P/T; round-trip consistency is not external EOS validation.")

    def closed_case(ua, demand, duration):
        current_model = ThermalHeader(HeaderParameters(heat_transfer_ua_w_k=ua))
        initial = state = current_model.initial_state()
        ledger = FluxLedger()
        for _ in range(duration // 5):
            row = current_model.step(state, Boundary(0, 2.9e6, demand), 5)
            state, ledger = row.state, ledger + row.ledger
        return initial, state, ledger, current_model

    initial, state, ledger, current_model = closed_case(0, 0, 600)
    check("closed_adiabatic", max(abs(state.mass_kg / initial.mass_kg - 1), abs(state.internal_energy_j / initial.internal_energy_j - 1)),
          1e-12, "relative", "Rigid closed adiabatic vessel: exact dM=dU=0 over 600 s.")
    initial, state, ledger, current_model = closed_case(750, 0, 300)
    cooling = {"initial": asdict(current_model.properties(initial)), "final": asdict(current_model.properties(state)),
               "ledger": asdict(ledger), "residuals": ledger.residuals(initial, state)}
    report["closed_cooling"] = cooling
    check("closed_heat_balance", abs(cooling["residuals"]["energy_j"]), 1e-3, "J",
          "Closed cooling: mass unchanged, internal energy loss equals integrated negative heat flux.",
          abs(cooling["residuals"]["energy_j"]) <= 1e-3 and state.mass_kg == initial.mass_kg
          and cooling["final"]["temperature_k"] < cooling["initial"]["temperature_k"])
    initial, state, ledger, current_model = closed_case(0, 8, 60)
    initial_s = current_model.properties(initial).specific_entropy_j_kg_k
    final_s = current_model.properties(state).specific_entropy_j_kg_k
    check("adiabatic_blowdown_entropy", abs(final_s / initial_s - 1), 1e-8, "relative",
          "Independent thermodynamic invariant: well-mixed, adiabatic, rigid pure-outflow vessel keeps specific entropy constant.")

    def integrate(name, middle_demand, dt):
        current_model = ThermalHeader()
        initial = state = current_model.initial_state()
        first = current_model.properties(initial)
        inlet_h = first.specific_enthalpy_j_kg + 750 * (first.temperature_k - 298.15) / 12
        ledger, samples = FluxLedger(), []
        pressures = [first.pressure_pa / 1e5]
        temperatures = [first.temperature_k - 273.15]
        residuals = {"mass_kg": 0.0, "energy_j": 0.0}

        def sample(elapsed, prop, interval=None):
            data = {"time_seconds": elapsed, "pressure_bar_absolute": prop.pressure_pa / 1e5,
                    "temperature_c": prop.temperature_k - 273.15, "mass_kg": state.mass_kg,
                    "internal_energy_j": state.internal_energy_j, "cumulative": asdict(ledger)}
            if interval:
                data["last_step_averages"] = {"duration_seconds": dt,
                    "delivered_kg_s": interval.delivered_mass_kg / dt,
                    "vented_kg_s": interval.vented_mass_kg / dt,
                    "requested_kg_s": interval.requested_mass_kg / dt}
            samples.append(data)

        sample(0, first)
        for t in range(0, 600, dt):
            demand = middle_demand if 120 <= t < 360 else 12
            row = current_model.step(state, Boundary(12, inlet_h, demand), dt)
            state, ledger = row.state, ledger + row.ledger
            pressures.append(row.properties.pressure_pa / 1e5)
            temperatures.append(row.properties.temperature_k - 273.15)
            cumulative_residual = ledger.residuals(initial, state)
            residuals = {k: max(v, abs(cumulative_residual[k])) for k, v in residuals.items()}
            if (t + dt) % 5 == 0:
                sample(t + dt, row.properties, row.ledger)
        return {"id": name, "step_seconds": dt, "middle_demand_kg_s": middle_demand, "inlet_enthalpy_j_kg": inlet_h,
                "timesteps": samples, "summary": {
                    "initial_mass_kg": initial.mass_kg, "final_mass_kg": state.mass_kg,
                    "initial_internal_energy_j": initial.internal_energy_j, "final_internal_energy_j": state.internal_energy_j,
                    "min_pressure_bar_absolute": min(pressures),
                    "max_pressure_bar_absolute": max(pressures),
                    "min_temperature_c": min(temperatures),
                    "max_temperature_c": max(temperatures),
                    "delivered_kg": ledger.delivered_mass_kg, "requested_kg": ledger.requested_mass_kg,
                    "unserved_kg": ledger.requested_mass_kg - ledger.delivered_mass_kg, "vented_kg": ledger.vented_mass_kg,
                    "heat_to_fluid_j": ledger.heat_to_fluid_j, "max_cumulative_mass_residual_kg": residuals["mass_kg"],
                    "max_cumulative_energy_residual_j": residuals["energy_j"], "final_ledger": asdict(ledger)}}

    convergence = []
    for name, demand in [("steady", 12), ("demand_step", 14), ("delivery_limited", 25), ("limited_demand_relief", 4)]:
        fine, coarse = integrate(name, demand, 1), integrate(name, demand, 5)
        p_difference = max(abs(b["pressure_bar_absolute"] / a["pressure_bar_absolute"] - 1) * 100
                           for a, b in zip(fine["timesteps"], coarse["timesteps"]))
        d_difference = max(abs(b["cumulative"]["delivered_mass_kg"] / a["cumulative"]["delivered_mass_kg"] - 1) * 100
                           for a, b in zip(fine["timesteps"][1:], coarse["timesteps"][1:]))
        comparison = {"id": name, "max_pressure_difference_percent": p_difference,
                      "max_cumulative_delivery_difference_percent": d_difference,
                      "final_vented_mass_difference_kg": abs(fine["summary"]["vented_kg"] - coarse["summary"]["vented_kg"]),
                      "reference_step_seconds": 1, "candidate_step_seconds": 5}
        convergence.append(comparison)
        coarse["reference_1s_summary"] = fine["summary"]
        coarse["step_convergence"] = comparison
        report["scenarios"].append(coarse)
    mass_error = max(max(s["summary"]["max_cumulative_mass_residual_kg"], s["reference_1s_summary"]["max_cumulative_mass_residual_kg"])
                     for s in report["scenarios"])
    energy_error = max(max(s["summary"]["max_cumulative_energy_residual_j"], s["reference_1s_summary"]["max_cumulative_energy_residual_j"])
                       for s in report["scenarios"])
    p_error = max(c["max_pressure_difference_percent"] for c in convergence)
    d_error = max(c["max_cumulative_delivery_difference_percent"] for c in convergence)
    check("flow_mass_balance", mass_error, 1e-7, "kg", "Maximum absolute cumulative M balance residual, all 4 scenarios and both step sizes.")
    check("flow_energy_balance", energy_error, 1e-2, "J", "Maximum absolute cumulative U balance residual; compares all enthalpy flows and heat transfer.")
    check("step_convergence_pressure", p_error, 1.0, "percent", "Maximum |P_5s/P_1s-1| at shared 5 s timestamps across four scenarios; discontinuity times aligned.")
    check("step_convergence_delivery", d_error, 1.0, "percent", "Maximum |cumulative_delivery_5s/cumulative_delivery_1s-1| at shared nonzero timestamps.")
    check("finite_flow_constraints", max(s["timesteps"][i]["last_step_averages"]["vented_kg_s"] for s in report["scenarios"] for i in range(1, len(s["timesteps"]))),
          8.0, "kg/s", "Relief never exceeds the assumed 8 kg/s flow capacity; pressure is allowed above its opening threshold.",
          all(x["last_step_averages"]["vented_kg_s"] <= 8 + 1e-12
              and x["last_step_averages"]["delivered_kg_s"] <= 20 + 1e-12
              and x["last_step_averages"]["delivered_kg_s"] <= x["last_step_averages"]["requested_kg_s"] + 1e-12
              for s in report["scenarios"] for x in s["timesteps"][1:]))

    fluid = CoolProp.AbstractState("HEOS", "Water")
    fluid.update(CoolProp.PQ_INPUTS, 1e6, .5)
    mass = fluid.rhomass() * model.parameters.effective_volume_m3
    invalid_cases = [
        ("negative_mass", lambda: model.properties(HeaderState(-1, 1e9))),
        ("nonfinite_energy", lambda: model.properties(HeaderState(100, float("nan")))),
        ("two_phase", lambda: model.properties(HeaderState(mass, mass * fluid.umass()))),
        ("liquid", lambda: model.initial_state(1e6, 300)),
        ("experiment_pressure_domain", lambda: model.initial_state(2.1e6, 553.15)),
        ("negative_flow", lambda: model.step(model.initial_state(), Boundary(-1, 2.9e6, 0), 5)),
        ("step_too_large", lambda: model.step(model.initial_state(), Boundary(0, 2.9e6, 0), 60)),
        ("invalid_intermediate_state", lambda: model.step(model.initial_state(), Boundary(100_000, 2.9e6, 0), 5)),
    ]
    rejections = []
    for name, operation in invalid_cases:
        try:
            operation()
            rejections.append({"id": name, "status": "unexpected_success"})
        except ThermalDomainError as exc:
            rejections.append({"id": name, "status": "rejected", "error_type": type(exc).__name__, "reason": str(exc)})
    report["invalid_cases"] = rejections
    rejected = sum(x["status"] == "rejected" for x in rejections)
    check("invalid_states_rejected", rejected, len(rejections), "count", "All declared invalid cases must fail explicitly, without clipping or forced phase.", rejected == len(rejections))
    report["status"] = "passed" if all(x["status"] == "passed" for x in report["checks"]) else "failed"
    report["summary"] = {"checks_passed": sum(x["status"] == "passed" for x in report["checks"]), "checks_total": len(report["checks"]),
                         "scenario_count": len(report["scenarios"]), "scenario_runs_including_step_comparison": len(report["scenarios"]) * 2,
                         "max_mass_residual_kg": mass_error, "max_energy_residual_j": energy_error,
                         "max_step_pressure_difference_percent": p_error, "max_step_delivery_difference_percent": d_error}
    report["runtime_seconds"] = time.perf_counter() - start
    write_report(report, output)
    print(json.dumps({"status": report["status"], "output": str(output), "summary": report["summary"]}, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
