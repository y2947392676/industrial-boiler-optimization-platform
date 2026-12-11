"""Train small chronological residual MLP baselines; no random holdout split.

Usage: .venv/Scripts/python.exe scripts/train_models.py
Public histories remain separate from the educational control simulator.
"""
import hashlib
import json
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
import joblib
import numpy as np
import sklearn
from sklearn.exceptions import ConvergenceWarning
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "models"


def metric(actual, predicted):
    error = np.asarray(predicted) - np.asarray(actual)
    return {"mae": float(np.mean(abs(error))), "rmse": float(np.sqrt(np.mean(error**2)))}


def steamgen_examples(rows):
    fields = ["fuel", "air", "level_ref", "load", "pressure_psi", "oxygen_pct", "level", "steam_kg_s"]
    a = np.array([[r[f] for f in fields] for r in rows], dtype=float)
    target_cols = [4, 7]
    x, y, baseline, labels, origins, targets = [], [], [], [], [], []
    for i in range(5, len(a)-1):
        # Six observed time steps. All target observations are strictly future.
        window = a[i-5:i+1]
        x.append(np.r_[window.ravel(), (window[-1]-window[-2])])
        baseline.append(a[i, target_cols])
        y.append(a[i+1, target_cols])
        labels.append(rows[i+1]["time_s"])
        origins.append(i)
        targets.append(i+1)
    return np.array(x), np.array(y), np.array(baseline), labels, np.array(origins), np.array(targets), {
        "inputs": fields, "lookback_steps": 6, "lookback_seconds": 18, "forecast_steps": 1,
        "forecast_seconds": 3, "targets": ["pressure_psi", "steam_kg_s"], "units": ["psi", "kg/s"],
        "scope": "One-step teacher-forced dynamic benchmark, not a free-running multistep or closed-loop ANN validation.",
    }


def demand_examples(rows):
    a = np.array([r["steam_klb_h"] for r in rows], dtype=float)
    x, y, baseline, labels, origins, targets = [], [], [], [], [], []
    for i in range(15, len(rows)-4):
        target = i+4
        if rows[i-15]["segment_id"] != rows[target]["segment_id"]:
            continue
        dt = datetime.fromisoformat(rows[target]["time"])
        hour = dt.hour + dt.minute/60
        calendar = [np.sin(2*np.pi*hour/24), np.cos(2*np.pi*hour/24), np.sin(2*np.pi*dt.weekday()/7), np.cos(2*np.pi*dt.weekday()/7)]
        window = a[i-15:i+1]
        x.append(np.r_[window, np.diff(window)[-4:], calendar])
        baseline.append([a[i]])
        y.append([a[target]])
        labels.append(rows[target]["time"])
        origins.append(i)
        targets.append(target)
    return np.array(x), np.array(y), np.array(baseline), labels, np.array(origins), np.array(targets), {
        "inputs": ["past_16_steam_targets", "past_4_differences", "known_target_calendar"], "lookback_steps": 16,
        "lookback_seconds": 14400, "forecast_steps": 4, "forecast_seconds": 3600,
        "targets": ["steam_klb_h"], "units": ["klb/h"],
        "scope": "One-hour-ahead forecast of historical process-steam operating targets; not verified end-user metered consumption.",
    }


def train(key, filename, make_examples):
    started = time.perf_counter()
    path = ROOT / "data" / "processed" / filename
    raw = path.read_bytes()
    data = json.loads(raw)
    rows = data["rows"]
    x, y, baseline, labels, origins, targets, definition = make_examples(rows)
    # Cut points are based on source time order; future labels determine splits.
    train_end, val_end = int(len(rows)*.7), int(len(rows)*.85)
    train_mask = targets < train_end
    val_mask = (targets >= train_end) & (targets < val_end)
    test_mask = targets >= val_end
    if min(train_mask.sum(), val_mask.sum(), test_mask.sum()) < 50:
        raise RuntimeError(f"{key}: too few chronological samples")
    scaler_x, scaler_y = StandardScaler(), StandardScaler()
    train_x = scaler_x.fit_transform(x[train_mask])
    train_y = scaler_y.fit_transform(y[train_mask] - baseline[train_mask])
    # One fixed compact network. Internal random early-stopping is disabled.
    model = MLPRegressor(hidden_layer_sizes=(32, 16), activation="tanh", solver="adam", alpha=.01,
                         batch_size=128, learning_rate_init=.001, max_iter=140, shuffle=True,
                         random_state=42, early_stopping=False, tol=1e-5, n_iter_no_change=18)
    with warnings.catch_warnings(record=True) as captured, threadpool_limits(limits=1):
        warnings.simplefilter("always", ConvergenceWarning)
        model.fit(train_x, train_y.ravel() if train_y.shape[1] == 1 else train_y)
        transformed = model.predict(scaler_x.transform(x))
    transformed = np.asarray(transformed).reshape(len(x), -1)
    predicted = baseline + scaler_y.inverse_transform(transformed)
    validation_mlp = metric(y[val_mask, 0], predicted[val_mask, 0])
    validation_baseline = metric(y[val_mask, 0], baseline[val_mask, 0])
    selected = "residual_mlp" if validation_mlp["mae"] < validation_baseline["mae"] else "persistence"
    summary = metric(y[test_mask, 0], predicted[test_mask, 0])
    base_metrics = metric(y[test_mask, 0], baseline[test_mask, 0])
    summary.update(baseline_mae=base_metrics["mae"], baseline_rmse=base_metrics["rmse"])
    metrics_by_target = {}
    for j, target in enumerate(definition["targets"]):
        stats = metric(y[test_mask, j], predicted[test_mask, j])
        bstats = metric(y[test_mask, j], baseline[test_mask, j])
        metrics_by_target[target] = {**stats, "baseline_mae": bstats["mae"], "baseline_rmse": bstats["rmse"], "unit": definition["units"][j]}
    test_indices = np.flatnonzero(test_mask)
    preview_indices = test_indices[np.linspace(0, len(test_indices)-1, min(220, len(test_indices))).astype(int)]
    preview = [{"time": labels[i], "actual": float(y[i, 0]), "predicted": float(predicted[i, 0]), "baseline": float(baseline[i, 0])} for i in preview_indices]
    warning_text = [str(w.message) for w in captured]
    report = {"status": "trained", "model": "Residual MLP (32, 16), tanh", "source_id": key,
              "source_kind": data["metadata"]["kind"], "unit": definition["units"][0], "target": definition["targets"][0],
              "metrics": summary, **summary, "metrics_by_target": metrics_by_target,
              "holdout_preview": preview, "selected_for_forecasting": selected,
              "selection_rule": "Lower primary-target validation MAE; test set was not used for selection. Preview always shows the trained MLP beside persistence.",
              "validation": {"mlp": validation_mlp, "persistence": validation_baseline},
              "split": {"method": "chronological 70/15/15 by source row timestamp", "train_samples": int(train_mask.sum()),
                        "validation_samples": int(val_mask.sum()), "test_samples": int(test_mask.sum()),
                        "train_target_last": labels[np.flatnonzero(train_mask)[-1]], "validation_target_first": labels[np.flatnonzero(val_mask)[0]],
                        "validation_target_last": labels[np.flatnonzero(val_mask)[-1]], "test_target_first": labels[test_indices[0]],
                        "test_target_last": labels[test_indices[-1]], "source_train_end_index": train_end,
                        "source_validation_end_index": val_end, "segment_windows_checked": key == "demand"},
              "definition": definition, "training": {"epochs": int(model.n_iter_), "seed": 42, "fit_scalers_on": "training only", "warnings": warning_text,
                                                      "duration_s": time.perf_counter()-started, "sklearn_version": sklearn.__version__},
              "provenance": {"dataset_path": str(path.relative_to(ROOT)), "sha256": hashlib.sha256(raw).hexdigest(),
                             "generated_at": datetime.now(timezone.utc).isoformat(), "script": "scripts/train_models.py"},
              "limitations": [definition["scope"], "Historical benchmark predictions are not evidence of real-plant control savings.",
                              "No model in this report is used by the current educational MPC controller.",
                              "A trained neural model may underperform persistence; both are reported without suppressing that result."]}
    OUT.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "x_scaler": scaler_x, "delta_scaler": scaler_y, "definition": definition,
                 "selected_for_forecasting": selected, "dataset_sha256": report["provenance"]["sha256"]}, OUT / f"{key}.joblib")
    (OUT / f"{key}_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"source": key, "metrics": summary, "selected": selected, "duration_s": report["training"]["duration_s"]}, ensure_ascii=False))
    return report


if __name__ == "__main__":
    train("steamgen", "steamgen.json", steamgen_examples)
    train("demand", "demand_history.json", demand_examples)
