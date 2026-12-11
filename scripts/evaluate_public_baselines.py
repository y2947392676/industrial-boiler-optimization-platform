"""Compare persistence, residual Ridge, and the saved public-data ANN models.

Run: .venv/Scripts/python.exe scripts/evaluate_public_baselines.py

Only public_baselines_report.json is written. Existing ANN artifacts, reports,
and datasets are verified and retained. This is an expanded post-hoc comparison
on an already inspected holdout, not a fresh confirmatory test or a controller.
"""
import hashlib
import json
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True

import joblib
import numpy as np
import sklearn
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from train_models import steamgen_examples, demand_examples, metric

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "models" / "public_baselines_report.json"
# Fixed before this script's test evaluation; no test-guided grid refinement.
ALPHAS = [.01, .1, 1.0, 10.0, 100.0, 1000.0, 10000.0]
MODEL_ORDER = ["persistence", "ridge", "residual_mlp"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metrics_by_target(actual, predicted, definition):
    return {
        target: {**metric(actual[:, index], predicted[:, index]), "unit": definition["units"][index]}
        for index, target in enumerate(definition["targets"])
    }


def evaluate(key, filename, make_examples):
    started = time.perf_counter()
    dataset_path = ROOT / "data" / "processed" / filename
    artifact_path = ROOT / "data" / "models" / f"{key}.joblib"
    original_report_path = ROOT / "data" / "models" / f"{key}_report.json"
    protected_paths = [dataset_path, artifact_path, original_report_path]
    before = {str(path.relative_to(ROOT)): digest(path) for path in protected_paths}
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    original_report = json.loads(original_report_path.read_text(encoding="utf-8"))
    # These are trusted artifacts trained locally by scripts/train_models.py.
    artifact = joblib.load(artifact_path)
    dataset_hash = before[str(dataset_path.relative_to(ROOT))]
    if artifact["dataset_sha256"] != dataset_hash or original_report["provenance"]["sha256"] != dataset_hash:
        raise RuntimeError(f"{key}: saved ANN/dataset provenance mismatch")

    rows = dataset["rows"]
    x, y, persistence, labels, origins, targets, definition = make_examples(rows)
    if definition != artifact["definition"] or definition != original_report["definition"]:
        raise RuntimeError(f"{key}: feature definition differs from saved ANN")
    train_end, validation_end = int(len(rows) * .7), int(len(rows) * .85)
    train_mask = targets < train_end
    val_mask = (targets >= train_end) & (targets < validation_end)
    test_mask = targets >= validation_end
    masks = {"train": train_mask, "validation": val_mask, "test": test_mask}
    for name, mask in masks.items():
        if int(mask.sum()) != original_report["split"][f"{name}_samples"]:
            raise RuntimeError(f"{key}: {name} sample count differs from original report")
    if np.any(origins >= targets) or not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise RuntimeError(f"{key}: invalid example timestamps or numeric values")

    scaler_x, scaler_delta = StandardScaler(), StandardScaler()
    train_x = scaler_x.fit_transform(x[train_mask])
    train_delta = scaler_delta.fit_transform(y[train_mask] - persistence[train_mask])
    # Check that the baseline and saved ANN used identical training normalization.
    for scaler, saved in [(scaler_x, artifact["x_scaler"]), (scaler_delta, artifact["delta_scaler"])]:
        np.testing.assert_allclose(scaler.mean_, saved.mean_, rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(scaler.scale_, saved.scale_, rtol=1e-12, atol=1e-12)

    primary = definition["targets"][0]
    validation_candidates = []
    best_score = float("inf")
    best_model = None
    best_alpha = None
    best_val_prediction = None
    val_x = scaler_x.transform(x[val_mask])
    captured_ridge_warnings = []
    with threadpool_limits(limits=1):
        for alpha in ALPHAS:
            # SVD is deterministic and handles collinear lag/difference features.
            estimator = Ridge(alpha=alpha, solver="svd", fit_intercept=True)
            with warnings.catch_warnings(record=True) as captured:
                warnings.simplefilter("always")
                estimator.fit(train_x, train_delta)
            captured_ridge_warnings.extend(str(w.message) for w in captured)
            residual = np.asarray(estimator.predict(val_x)).reshape(-1, y.shape[1])
            prediction = persistence[val_mask] + scaler_delta.inverse_transform(residual)
            scores = metrics_by_target(y[val_mask], prediction, definition)
            validation_candidates.append({"alpha": alpha, "validation": scores})
            if scores[primary]["mae"] < best_score:
                best_score = scores[primary]["mae"]
                best_model, best_alpha, best_val_prediction = estimator, alpha, prediction

        # Freeze alpha before any test predictions. Do not refit on validation.
        test_delta = np.asarray(best_model.predict(scaler_x.transform(x[test_mask]))).reshape(-1, y.shape[1])
        ridge_test = persistence[test_mask] + scaler_delta.inverse_transform(test_delta)
        predictions = {
            "persistence": {"validation": persistence[val_mask], "test": persistence[test_mask]},
            "ridge": {"validation": best_val_prediction, "test": ridge_test},
            "residual_mlp": {},
        }
        for split in ("validation", "test"):
            mask = masks[split]
            transformed = artifact["model"].predict(artifact["x_scaler"].transform(x[mask]))
            residual = artifact["delta_scaler"].inverse_transform(np.asarray(transformed).reshape(-1, y.shape[1]))
            predictions["residual_mlp"][split] = persistence[mask] + residual

    model_results = {
        name: {
            split: metrics_by_target(y[masks[split]], predictions[name][split], definition)
            for split in ("validation", "test")
        } for name in MODEL_ORDER
    }
    model_results["ridge"]["alpha"] = best_alpha
    model_results["ridge"]["warnings"] = sorted(set(captured_ridge_warnings))
    model_results["residual_mlp"]["training"] = original_report["training"]
    model_results["residual_mlp"]["retrained"] = False
    # The re-evaluation must reproduce the original ANN and persistence metrics.
    for target in definition["targets"]:
        original = original_report["metrics_by_target"][target]
        for score in ("mae", "rmse"):
            np.testing.assert_allclose(model_results["residual_mlp"]["test"][target][score], original[score], rtol=1e-10, atol=1e-10)
            np.testing.assert_allclose(model_results["persistence"]["test"][target][score], original[f"baseline_{score}"], rtol=1e-10, atol=1e-10)

    selected = min(MODEL_ORDER, key=lambda name: model_results[name]["validation"][primary]["mae"])
    by_target = {
        target: min(MODEL_ORDER, key=lambda name: model_results[name]["validation"][target]["mae"])
        for target in definition["targets"]
    }
    test_indices = np.flatnonzero(test_mask)
    preview_indices = np.linspace(0, len(test_indices)-1, min(220, len(test_indices))).astype(int)
    preview = [{
        "time": labels[test_indices[index]], "actual": float(y[test_indices[index], 0]),
        **{name: float(predictions[name]["test"][index, 0]) for name in MODEL_ORDER},
    } for index in preview_indices]
    after = {str(path.relative_to(ROOT)): digest(path) for path in protected_paths}
    if before != after:
        raise RuntimeError(f"{key}: original evidence changed during evaluation")

    return {
        "source_id": key, "source_kind": dataset["metadata"]["kind"],
        "primary_target": primary, "definition": definition, "split": original_report["split"],
        "models": model_results,
        "selection": {
            "selected_for_forecasting": selected,
            "rule": "Lowest primary-target validation MAE among persistence, validation-selected Ridge, and the saved ANN. No test score selects alpha or model. Ties follow model order.",
            "model_order": MODEL_ORDER, "selected_by_target_validation_mae": by_target,
            "per_target_note": "Per-target winners are diagnostics; no combined or per-target routed model is deployed.",
            "deployment_status": "Offline comparison only; no controller or saved model artifact changed.",
        },
        "ridge_selection": {
            "alpha_grid": ALPHAS, "selected_alpha": best_alpha,
            "primary_target": primary, "metric": "validation MAE",
            "tie_break": "First/smallest alpha in the fixed ascending grid",
            "definition": "Training-only StandardScaler on identical ANN features and residual targets; multi-output Ridge with intercept, SVD solver; add persistence after inverse transform.",
            "fit_scope": "Training rows only. No refit on train+validation.",
            "validation_candidates": validation_candidates,
        },
        "holdout_preview": preview,
        "verification": {
            "original_test_metrics_reproduced": True,
            "normalization_matches_saved_ann": True,
            "original_evidence_unchanged": before == after,
            "validation_origins_before_latest_training_target": int(np.sum(val_mask & (origins < targets[train_mask].max()))),
            "test_origins_before_latest_validation_target": int(np.sum(test_mask & (origins < targets[val_mask].max()))),
        },
        "provenance": {"file_sha256": before, "example_builder": f"scripts/train_models.py::{make_examples.__name__}"},
        "limitations": [
            definition["scope"],
            "The existing test split was previously inspected, including during the earlier exploratory Ridge review. This expanded comparison is post-hoc, not a new untouched confirmation dataset.",
            "Original target-time splits are preserved for comparability. Demand horizon boundary origins may precede the latest training/selection label; no boundary purging is claimed.",
            "No rolling-origin folds, uncertainty intervals, or cross-plant generalization are established by this report.",
            "Prediction improvements are not measured fuel savings or proof of closed-loop control stability.",
            "Original ANN convergence warnings remain applicable; no ANN retraining occurred.",
        ],
        "duration_s": time.perf_counter() - started,
    }


def main():
    report = {
        "schema_version": 1,
        "status": "completed",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Supplementary chronological public-data baseline comparison; no original artifact replacement and no controller integration.",
        "script": "scripts/evaluate_public_baselines.py",
        "script_sha256": digest(Path(__file__)),
        "feature_script_sha256": digest(ROOT / "scripts" / "train_models.py"),
        "versions": {"python": sys.version.split()[0], "numpy": np.__version__, "scikit_learn": sklearn.__version__, "joblib": joblib.__version__},
        "datasets": {},
    }
    for key, filename, builder in [("steamgen", "steamgen.json", steamgen_examples), ("demand", "demand_history.json", demand_examples)]:
        result = evaluate(key, filename, builder)
        report["datasets"][key] = result
        print(json.dumps({"source": key, "selected": result["selection"]["selected_for_forecasting"],
                          "ridge_alpha": result["ridge_selection"]["selected_alpha"],
                          "models": {name: result["models"][name]["test"] for name in MODEL_ORDER},
                          "duration_s": result["duration_s"]}, ensure_ascii=False))
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
