"""Read-only, source-checked research evidence, separate from deployed models.

Loading this module never imports CoolProp, runs a solver or changes a report.
Reports are optional. Missing or stale evidence must not become a green badge.
"""
import hashlib
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = {
    "thermal": ROOT / "docs/research/2026-10-04/thermal-header.json",
    # Rerun 2026-11-23 against the current engine.py (changed since 2026-11-13); control results identical to the
    # 2026-10-23 report, only computation timings differ (docs/research/2026-11-23/system-check/说明.md).
    "control": ROOT / "docs/research/2026-11-23/system-check/control-revalidation/control-validation.json",
}
SCHEMA = "engineering-validation-v1"


def finite(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def finite_json_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Nonfinite report number")
    return number


def read_verified_report(path, root=ROOT):
    """A report must identify every source file it claims to validate."""
    if not path.is_file():
        return {"status": "missing", "reason": "missing_report", "data": None, "sha256": None}
    try:
        raw = path.read_bytes()
        report = json.loads(raw, parse_float=finite_json_float, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
        if not isinstance(report, dict):
            raise ValueError("Report is not an object")
        provenance = report.get("provenance", {})
        sources = provenance.get("source_sha256", {})
        if not isinstance(sources, dict) or not sources:
            raise ValueError("Missing source fingerprints")
        resolved_root = root.resolve()
        mismatches = []
        for relative, expected in sources.items():
            if not isinstance(relative, str) or not isinstance(expected, str) or re.fullmatch(r"[a-f0-9]{64}", expected) is None:
                raise ValueError("Invalid source fingerprint")
            source = (resolved_root / relative).resolve()
            if not source.is_relative_to(resolved_root):
                raise ValueError("Source outside project")
            if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                mismatches.append(relative)
        sha = hashlib.sha256(raw).hexdigest()
        if mismatches:
            return {"status": "stale", "reason": "source_mismatch", "sources": mismatches, "data": None, "sha256": sha}
        if report.get("status") not in ("completed", "passed", "ready", "validated_synthetic_benchmark"):
            return {"status": "failed", "reason": "report_not_completed", "data": None, "sha256": sha}
        return {"status": "ready", "reason": None, "data": report, "sha256": sha}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return {"status": "failed", "reason": "invalid_report", "data": None, "sha256": None}


def control_comparisons(report):
    """Keep each frozen case separate; do not rank fuel without service/inventory."""
    controllers = {"blocked_mpc": "mpc_three", "single_mpc": "mpc_single", "pi": "pi"}
    rows = []
    for row in report.get("rows", []):
        if not isinstance(row, dict) or row.get("controller") not in controllers or row.get("measurement_mode") not in ("ideal", "estimated"):
            continue
        k = row.get("kpis", {}) if row.get("status") == "completed" else {}
        storage_errors = k.get("observer_storage_mae_mj", [])
        metrics = {name: finite(k.get(name)) for name in ("fuel_kg", "delivered_t", "unserved_t", "final_stored_energy_mj", "stored_energy_change_mj", "computation_ms")}
        metrics.update({
            "pressure_min_bar": finite(k.get("pressure_min")), "pressure_max_bar": finite(k.get("pressure_max")),
            "pressure_violations": finite(k.get("constraint_violations")),
            "final_header_mass_kg": finite(k.get("final_state", {}).get("header_mass_kg")),
            "pressure_estimate_mae_bar": finite(k.get("observer_pressure_mae_bar")),
            "solve_p95_ms": finite(k.get("action_computation_p95_ms")),
            "solver_failure_steps": finite(k.get("solver_fallbacks")),
            "sensor_stale_steps": finite(k.get("measurement_fallback_steps")),
            "fallback_steps": finite(k.get("solver_fallbacks", 0) + k.get("measurement_fallback_steps", 0)) if k else None,
        })
        for index in range(3):
            metrics[f"boiler_{index+1}_energy_mae_mj"] = finite(storage_errors[index]) if isinstance(storage_errors, list) and len(storage_errors) > index else None
        rows.append({
            **{key: row.get(key) for key in ("case_id", "scenario", "demand_scale", "sensor_profile", "seed", "horizon")},
            "state_mode": "truth" if row["measurement_mode"] == "ideal" else "estimated",
            "controller": controllers[row["controller"]], "status": "completed" if row.get("status") == "completed" else "failed",
            "metrics": metrics,
        })
    return rows


def engineering_report():
    sources = {key: read_verified_report(path) for key, path in REPORTS.items()}
    states = [entry["status"] for entry in sources.values()]
    status = "stale" if "stale" in states else "ready" if all(s == "ready" for s in states) else "partial" if "ready" in states else "missing" if all(s == "missing" for s in states) else "failed"
    valid = status in ("ready", "partial")
    thermal = sources["thermal"]["data"] if valid else None
    control = sources["control"]["data"] if valid else None
    # The two experiments validate different objects. Do not join their states.
    payload = {
        "schema_version": SCHEMA, "status": status, "source_hashes_valid": valid,
        "generated_at": (thermal or {}).get("generated_at_utc") or (control or {}).get("generated_at") or (control or {}).get("date"),
        "default_unchanged": True,
        "boundary": {"current_model": "conservative-teaching-2.0", "experimental_model": "measured-sequence-control",
                     "thermal_model": "nonisothermal-single-phase-header", "data_kind": "synthetic", "field_validation": False},
        "checks": [], "comparisons": [],
        "components": {key: {field: value for field, value in entry.items() if field != "data"} for key, entry in sources.items()},
        "limitations": [],
        "provenance": {"report_sha256": {key: entry["sha256"] for key, entry in sources.items()}, "source_files": {}, "model_version": "engineering-research-2026-10-04"},
    }
    for name, report in (("thermal", thermal), ("control", control)):
        if report:
            payload["provenance"]["source_files"].update(report.get("provenance", {}).get("source_sha256", {}))
            payload["limitations"].extend(report.get("limitations", []))
    if thermal:
        payload["checks"] = thermal.get("checks", [])
        payload["boundary"]["thermal_model"] = thermal.get("model_version") or payload["boundary"]["thermal_model"]
    if control:
        payload["comparisons"] = control_comparisons(control)
        payload["boundary"]["experimental_model"] = control.get("engine_version") or payload["boundary"]["experimental_model"]
        payload["limitations"].extend(control.get("protocol", {}).get("settings", {}).get("limitations", []))
        uncertainty = control.get("protocol", {}).get("uncertainty")
        if uncertainty:
            payload["limitations"].append(uncertainty)
    return payload
