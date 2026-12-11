"""Generate grouped synthetic process trajectories and validate small predictors.

Writes only the new teaching_*_v2 artifacts; never overwrites historical
SteamGen/Cogen models. Test trajectories are evaluated after model selection.
Usage: .venv/Scripts/python.exe scripts/train_control_models.py
"""
import hashlib
import json
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import joblib
import numpy as np
import sklearn
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import Ridge
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from api import plant, predictors

OUTPUT = ROOT / "data/models"
DATASET = OUTPUT / "teaching_trajectories_v2.npz"
STEPS = 80
SPLITS = {"train": (32, 1000, [.9, 1., 1.1]), "validation": (12, 2000, [.85, 1.15]), "test": (12, 3000, [.8, 1.2])}


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def trajectory(split, index, seed, tau_multiplier):
    rng = np.random.default_rng(seed)
    params = plant.parameters({
        "boiler_tau_s": (np.asarray(plant.DEFAULT_PARAMETERS["boiler_tau_s"])*tau_multiplier).tolist(),
        "tau_load_coefficient": .36 if split == "test" else .28,
        "efficiency_multiplier": [1., 1., 1.] if split == "train" else ([.98]*3 if index % 2 == 0 else [1.01]*3),
    })
    initial = rng.uniform(.25, .9, 3)
    state = plant.initial_state(initial, params)
    previous = initial.copy()
    target = initial.copy()
    states, actions, availability, demands, outputs = [], [], [], [], []
    for minute in range(STEPS):
        if minute % 8 == 0:
            target = rng.uniform(.18, .98, 3)
        action = np.clip(target, previous-.14, previous+.14)
        available = np.ones(3)
        if index % 3 == 1 and minute >= 38:
            available[2] = .5
        requested = 24 + 30*(.5+.5*np.sin(minute/17 + index*.9))
        if index % 3 == 2 and 28 <= minute < 55:
            requested += 20
        states.append(np.r_[state["boiler_energy_j"], state["header_mass_kg"]])
        actions.append(action.copy())
        availability.append(available)
        demands.append(requested)
        state, observed = plant.step(state, action, available, requested, params)
        outputs.append([observed["supply"], observed["pressure"], observed["delivered"]])
        previous = action
    states.append(np.r_[state["boiler_energy_j"], state["header_mass_kg"]])
    return {"id": f"{split}-{index:02}", "split": split, "seed": seed, "parameters": params,
            "states": np.asarray(states), "actions": np.asarray(actions), "availability": np.asarray(availability),
            "demand": np.asarray(demands), "outputs": np.asarray(outputs)}


def state_at(episode, minute):
    value = episode["states"][minute]
    return {"boiler_energy_j": value[:3].copy(), "header_mass_kg": float(value[3])}


def examples(episodes):
    features, residuals = [], []
    for episode in episodes:
        for minute in range(STEPS):
            state, action, avail, demand = state_at(episode, minute), episode["actions"][minute], episode["availability"][minute], episode["demand"][minute]
            nominal, _ = plant.step(state, action, avail, demand, plant.PREDICTOR_PARAMETERS, detailed=False)
            features.append(plant.features(state, action, avail, demand))
            residuals.append((episode["states"][minute+1, :3]-nominal["boiler_energy_j"])/plant.energy_scale())
    return np.asarray(features), np.asarray(residuals)


def evaluate(episodes, mode, packet, horizon):
    actual, predicted = [], []
    fallbacks = guards = invalid = 0
    for episode in episodes:
        # Nonoverlapping rollout windows avoid counting the same target 8 times.
        for start in range(0, STEPS-horizon+1, horizon):
            state = state_at(episode, start)
            for offset in range(horizon):
                minute = start+offset
                state, output, info = predictors.step(state, episode["actions"][minute], episode["availability"][minute], episode["demand"][minute], mode, packet)
                actual.append(episode["outputs"][minute])
                predicted.append([output["supply"], output["pressure"], output["delivered"]])
                fallbacks += int(info["fallback"])
                guards += int(info["guard"])
                invalid += int(not np.all(np.isfinite(predicted[-1])) or output["pressure"] <= 0 or output["supply"] < -1e-8 or output["delivered"] < -1e-8)
    error = np.asarray(predicted)-np.asarray(actual)
    mae = np.abs(error).mean(axis=0)
    return {"supply_mae_tph": float(mae[0]), "pressure_mae_bar": float(mae[1]), "delivered_mae_tph": float(mae[2]),
            "normalized_rmse": float(np.sqrt(np.mean((error/np.array([63., 10., 63.]))**2))),
            "samples": len(actual), "fallback_steps": fallbacks, "guard_steps": guards, "invalid_steps": invalid,
            "horizon_steps": horizon, "semantics": "All steps in disjoint free-running windows; future recorded actions/disturbances supplied for identification evaluation only."}


def main():
    started = time.perf_counter()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    by_split = {}
    for split, (count, seed, multipliers) in SPLITS.items():
        by_split[split] = [trajectory(split, index, seed+index, multipliers[index % len(multipliers)]) for index in range(count)]
    all_episodes = sum(by_split.values(), [])
    np.savez_compressed(DATASET, states=np.stack([e["states"] for e in all_episodes]), actions=np.stack([e["actions"] for e in all_episodes]),
                        availability=np.stack([e["availability"] for e in all_episodes]), demand=np.stack([e["demand"] for e in all_episodes]),
                        outputs=np.stack([e["outputs"] for e in all_episodes]), split=np.array([e["split"] for e in all_episodes]),
                        seeds=np.array([e["seed"] for e in all_episodes]),
                        episode_parameters_json=np.array([json.dumps(e["parameters"], sort_keys=True) for e in all_episodes]))
    train_x, train_y = examples(by_split["train"])
    validation_x, validation_y = examples(by_split["validation"])
    x_scaler, y_scaler = StandardScaler(), StandardScaler()
    scaled_x, scaled_y = x_scaler.fit_transform(train_x), y_scaler.fit_transform(train_y)
    scores = []
    for alpha in [.01, .1, 1., 10., 100.]:
        model = Ridge(alpha=alpha).fit(scaled_x, scaled_y)
        prediction = y_scaler.inverse_transform(model.predict(x_scaler.transform(validation_x)))
        scores.append((float(np.mean(abs(prediction-validation_y))), alpha, model))
    _, alpha, linear = min(scores, key=lambda item: item[0])
    neural = MLPRegressor(hidden_layer_sizes=(24, 12), activation="tanh", solver="adam", alpha=.01,
                          batch_size=128, max_iter=400, learning_rate_init=.001, random_state=73,
                          early_stopping=False, tol=1e-5, n_iter_no_change=25)
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always", ConvergenceWarning)
        neural.fit(scaled_x, scaled_y)
    packet = {"engine_version": plant.ENGINE_VERSION, "kind": "synthetic_same_process_residual_energy",
              "models": {"linear": linear, "ann": neural}, "x_scaler": x_scaler, "y_scaler": y_scaler,
              "feature_min": train_x.min(axis=0).tolist(), "feature_max": train_x.max(axis=0).tolist(),
              "feature_definition": "boiler_energy/nominal_energy[3], candidate_load[3], availability[3], current_pressure/10, current_demand/63",
              "target_definition": "(true_next_boiler_energy - nominal_next_boiler_energy)/nominal_energy[3]",
              "dataset_sha256": hash_file(DATASET)}
    validation = {name: {"one_step": evaluate(by_split["validation"], name, packet, 1), "rollout_8": evaluate(by_split["validation"], name, packet, 8)} for name in ("physics", "linear", "ann")}
    eligibility = {}
    for name in ("physics", "linear", "ann"):
        metrics = validation[name]["rollout_8"]
        eligible = metrics["invalid_steps"] == 0 and metrics["guard_steps"] <= .01*metrics["samples"] and metrics["fallback_steps"] <= .1*metrics["samples"]
        eligibility[name] = {"passed": eligible, "rule": "No invalid rollout states; guard fraction <=1%; fallback fraction <=10% on validation. This is a numeric gate, not a real-plant safety guarantee."}
    eligible_models = [name for name in ("physics", "linear", "ann") if eligibility[name]["passed"]]
    selected = min(eligible_models, key=lambda name: validation[name]["rollout_8"]["normalized_rmse"])
    # Selection is now frozen; evaluate held-out trajectory and parameter group.
    test = {name: {"one_step": evaluate(by_split["test"], name, packet, 1), "rollout_8": evaluate(by_split["test"], name, packet, 8)} for name in ("physics", "linear", "ann")}
    joblib.dump(packet, predictors.ARTIFACT)
    report = {
        "status": "prediction_validated_control_pending", "engine_version": plant.ENGINE_VERSION, "data_kind": "synthetic_same_process",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(), "selected_for_control": selected,
        "selection_rule": "Among candidates passing the predeclared numeric validation gate, choose lowest 8-step validation normalized RMSE across production/63, absolute pressure/10 and delivered steam/63. Held-out test is not used for selection.",
        "eligibility": eligibility, "validation": validation, "test": test,
        "models": [{"id": name, "label": {"physics": "Nominal conservative predictor", "linear": "Ridge energy residual", "ann": "MLP (24, 12) energy residual"}[name],
                    "eligible": eligibility[name]["passed"], "validation": validation[name], "test": test[name]} for name in ("physics", "linear", "ann")],
        "training": {"sklearn_version": sklearn.__version__, "random_seed": 73, "scalers_fit_on": "training trajectories only",
                     "train_samples": len(train_x), "selected_ridge_alpha": alpha, "ridge_validation_candidates": [{"alpha": item[1], "energy_residual_mae": item[0]} for item in scores],
                     "ann_iterations": int(neural.n_iter_), "warnings": [str(w.message) for w in captured],
                     "split": {split: {"episodes": len(episodes), "steps_per_episode": STEPS, "seeds": [e["seed"] for e in episodes],
                                      "tau_multipliers": SPLITS[split][2]} for split, episodes in by_split.items()},
                     "held_out_conditions": "Validation/test time-constant multipliers absent from training; test also changes load-dependence coefficient 0.28->0.36. Efficiency changes .98/1.01 outside training's 1.00.",
                     "future_features": "Candidate actions are known inputs; no future state or measured output is provided to the predictor.",
                     "duration_s_before_control_suite": time.perf_counter()-started},
        "provenance": {"dataset": str(DATASET.relative_to(ROOT)), "dataset_sha256": hash_file(DATASET), "artifact_sha256": hash_file(predictors.ARTIFACT),
                       "code_sha256": {name: hash_file(ROOT / name) for name in ("scripts/train_control_models.py", "backend/api/plant.py", "backend/api/predictors.py", "backend/api/engine.py")}},
        "limitations": plant.assumptions()+[
            "Prediction/control models share a synthetic process family; parameter holdouts test only this family, not real-world transfer.",
            "No sensor noise, observer, communication delay, actuator failures, emissions model, or physical equipment has been validated.",
            "The controller observes all assumed state variables; real state estimation remains future work.",
            "Offline rollout uses recorded future actions/disturbances to evaluate identification; online MPC never reads future scenario demand.",
            "One-step delivery error may be zero because the valve uses currently observed pressure; production/next-pressure and free-running delivery errors are the informative prediction checks.",
            "Predictor eligibility is an offline numeric gate, not closed-loop safety certification; pressure violations and fallback counts are reported separately.",
            "Fuel differences are not savings claims: read them with delivery, unserved demand and final stored energy.",
        ],
        "control_benchmarks": [], "control_suite": {"expected": 4*len(eligible_models), "completed": 0, "status": "pending"},
    }
    predictors.REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    print(json.dumps({"selected": selected, "eligibility": eligibility, "validation": validation, "test": test}, ensure_ascii=False), flush=True)
    from api.engine import simulate
    scenarios = [("steady", 1.), ("surge", 1.), ("derating", 1.), ("surge", 1.4)]
    for scenario, scale in scenarios:
        for name in ("physics", "linear", "ann"):
            if name not in predictors.predictor_info()["available"]:
                continue
            result = simulate({"scenario": scenario, "demand_scale": scale, "horizon": 120, "predictor": name})
            entry = {"configuration": result["configuration"], "actual_predictor": result["metadata"]["predictor"],
                     "mpc": result["kpis"], "pi": result["baseline"]["kpis"], "comparison": result["comparison"]}
            report["control_benchmarks"].append(entry)
            report["control_suite"]["completed"] += 1
            print(json.dumps({"scenario": scenario, "scale": scale, "predictor": name, "pressure_min": result["kpis"]["pressure_min"],
                              "unserved_t": result["kpis"]["unserved_t"], "fuel_kg": result["kpis"]["fuel_kg"]}), flush=True)
    report["duration_s"] = time.perf_counter()-started
    report["status"] = "validated_synthetic_benchmark"
    report["control_suite"]["status"] = "complete"
    predictors.REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    print(predictors.REPORT, flush=True)


if __name__ == "__main__":
    with threadpool_limits(limits=1):
        main()
