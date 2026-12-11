"""Small optional residual predictors for the same teaching process.

Historical SteamGen/Cogen artifacts are intentionally never loaded here.
Learned models estimate boiler stored-energy residuals. Header pressure and
delivery always follow the conservative process relations.
"""
import json
import hashlib
import io
from functools import lru_cache
from pathlib import Path
import joblib
import numpy as np
from . import plant

DIRECTORY = Path(__file__).resolve().parents[2] / "data" / "models"
ARTIFACT = DIRECTORY / "teaching_predictors_v2.joblib"
REPORT = DIRECTORY / "teaching_control_report_v2.json"
CHOICES = ("auto", "physics", "linear", "ann")


@lru_cache(maxsize=4)
def _report(path, modified):
    raw = Path(path).read_bytes()
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("Control report must be an object")
    result["report_sha256"] = hashlib.sha256(raw).hexdigest()
    return result


def control_model_report():
    if not REPORT.exists():
        return {"status": "physics_only", "engine_version": plant.ENGINE_VERSION,
                "selected_for_control": "physics", "note": "Run scripts/train_control_models.py to create the separate synthetic-process benchmark."}
    try:
        return _report(str(REPORT), REPORT.stat().st_mtime_ns)
    except (OSError, ValueError, TypeError):
        return {"status": "physics_only", "engine_version": plant.ENGINE_VERSION, "selected_for_control": "physics",
                "note": "Control-model report cannot be validated; physical fallback is active.", "fallback_reason": "invalid_report"}


def predictor_info():
    report = control_model_report()
    compatible = report.get("engine_version") == plant.ENGINE_VERSION and ARTIFACT.exists()
    reason = report.get("fallback_reason")
    if not compatible and report.get("selected_for_control", "physics") != "physics":
        reason = "artifact_missing_or_engine_version_mismatch"
    if compatible:
        try:
            packet = bundle()
            if packet["loaded_sha256"] != report.get("provenance", {}).get("artifact_sha256"):
                raise ValueError("Artifact/report fingerprint mismatch")
        except Exception:
            compatible, reason = False, "artifact_missing_invalid_or_report_mismatch"
    available = ["physics"]
    if compatible:
        available += [name for name in ("linear", "ann") if report.get("eligibility", {}).get(name, {}).get("passed", False)]
    default = report.get("selected_for_control", "physics")
    if default not in available:
        default = "physics"
    return {"available": available, "default": default, "requested_choices": list(CHOICES), "fallback_reason": reason,
            "artifact_sha256": report.get("provenance", {}).get("artifact_sha256") if compatible else None,
            "report_sha256": report.get("report_sha256"),
            "summary": {"status": report.get("status"), "data_kind": "synthetic_same_process",
                        "selection_rule": report.get("selection_rule"), "validation": report.get("validation"),
                        "test": report.get("test"), "training_warnings": report.get("training", {}).get("warnings", [])}}


def resolve(requested="auto"):
    if requested not in CHOICES:
        raise ValueError("predictor must be auto, physics, linear or ann")
    info = predictor_info()
    desired = info["default"] if requested == "auto" else requested
    actual = desired if desired in info["available"] else "physics"
    degraded = bool(actual != desired or (requested == "auto" and info.get("fallback_reason")))
    return {"requested": requested, "actual": actual, "fallback": degraded,
            "fallback_reason": (info.get("fallback_reason") or "requested_model_unavailable_or_not_validated") if degraded else None,
            "artifact_sha256": info.get("artifact_sha256") if actual != "physics" else None,
            "report_sha256": info.get("report_sha256"),
            "data_kind": "synthetic_same_process", "ann_in_control": actual == "ann"}


@lru_cache(maxsize=2)
def _artifact(path, modified):
    raw = Path(path).read_bytes()
    packet = joblib.load(io.BytesIO(raw))
    if packet.get("engine_version") != plant.ENGINE_VERSION:
        raise ValueError("Predictor artifact engine version mismatch")
    packet["loaded_sha256"] = hashlib.sha256(raw).hexdigest()
    return packet


def bundle():
    return _artifact(str(ARTIFACT), ARTIFACT.stat().st_mtime_ns)


def step(state, action, availability, demand, mode="physics", packet=None):
    """A causal predictor step with physical projection and explicit fallback."""
    nominal_state, nominal = plant.step(state, action, availability, demand, plant.PREDICTOR_PARAMETERS, detailed=False)
    info = {"fallback": False, "guard": False, "reason": None}
    if mode == "physics":
        return nominal_state, nominal, info
    try:
        packet = bundle() if packet is None else packet
        x = plant.features(state, action, availability, demand)
        lower, upper = np.asarray(packet["feature_min"]), np.asarray(packet["feature_max"])
        # A modest predeclared padding permits nearby states, not arbitrary OOD.
        padding = np.maximum((upper-lower)*.25, .05)
        if np.any(x < lower-padding) or np.any(x > upper+padding):
            info.update(fallback=True, reason="outside_training_envelope")
            return nominal_state, nominal, info
        scaled = (x - packet["x_scaler"].mean_) / packet["x_scaler"].scale_
        model = packet["models"][mode]
        if mode == "linear":
            correction = model.coef_ @ scaled + model.intercept_
        else:
            correction = scaled
            for weights, bias in zip(model.coefs_[:-1], model.intercepts_[:-1]):
                correction = np.tanh(correction @ weights + bias)
            correction = correction @ model.coefs_[-1] + model.intercepts_[-1]
        correction = correction * packet["y_scaler"].scale_ + packet["y_scaler"].mean_
        if not np.all(np.isfinite(correction)):
            raise ValueError("nonfinite residual")
        bounded = np.clip(correction, -.12, .12)
        next_energy = nominal_state["boiler_energy_j"] + bounded * plant.energy_scale()
        next_state, output = plant.step(state, action, availability, demand, plant.PREDICTOR_PARAMETERS, energy_override=next_energy, detailed=False)
        info["guard"] = bool(output["guard_applied"] or np.any(abs(bounded-correction) > 1e-10))
        return next_state, output, info
    except (OSError, ValueError, KeyError, TypeError, FloatingPointError):
        info.update(fallback=True, reason="prediction_error")
        return nominal_state, nominal, info


def rollout(state, action, availability, demands, mode="physics", packet=None):
    current = plant.copy_state(state)
    outputs = []
    counts = {"fallbacks": 0, "guards": 0}
    # A (steps, 3) array gives one action per step (blocked MPC); a (3,) vector is held constant.
    actions = np.asarray(action, dtype=float)
    for index, demand in enumerate(demands):
        current_action = actions[index] if actions.ndim == 2 else actions
        current, output, info = step(current, current_action, availability, float(demand), mode, packet)
        counts["fallbacks"] += int(info["fallback"])
        counts["guards"] += int(info["guard"])
        outputs.append(output)
    return outputs, counts
