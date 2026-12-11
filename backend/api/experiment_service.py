"""Explicit experiment modes; the original default engine remains unchanged."""
from . import engine
from .engineering_reports import engineering_report

CONTROLLER_MODES = ("standard", "estimated_sequence")
SENSOR_PROFILES = ("nominal", "degraded")


def run_experiment(configuration):
    if not isinstance(configuration, dict):
        raise ValueError("configuration must be an object")
    mode = configuration.get("controller_mode", "standard")
    sensor = configuration.get("sensor_profile", "nominal")
    if mode not in CONTROLLER_MODES:
        raise ValueError("controller_mode must be standard or estimated_sequence")
    if sensor not in SENSOR_PROFILES:
        raise ValueError("sensor_profile must be nominal or degraded")
    if mode == "standard":
        if sensor != "nominal":
            raise ValueError("degraded measurements require estimated_sequence mode")
        result = engine.simulate(configuration)
        result["configuration"].update(controller_mode=mode, sensor_profile=sensor)
        return result
    if configuration.get("predictor", "auto") not in ("auto", "physics"):
        raise ValueError("estimated_sequence currently supports the physics predictor only")
    from . import advanced_control
    result = advanced_control.simulate(configuration)
    result["configuration"].update(controller_mode=mode, sensor_profile=sensor)
    report = engineering_report()
    verified = report["components"]["control"]
    result["metadata"]["engineering_validation"] = {
        "schema_version": report["schema_version"],
        "control_report_sha256": verified["sha256"] if verified["status"] == "ready" else None,
        "status_at_run": verified["status"],
        "scope": "Synthetic benchmark of this control module; independent thermal-header research is not this experiment's process model.",
    }
    return result
