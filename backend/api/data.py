import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "processed"
ARTIFACT_DIR = ROOT / "data" / "models"
FILES = {"boiler": "boiler_history.json", "steamgen": "steamgen.json", "demand": "demand_history.json"}
TITLES = {"boiler": "Zhejiang industrial boiler measurements", "steamgen": "SteamGen dynamic simulation benchmark", "demand": "SustainGym Cogen historical operating targets"}


@lru_cache(maxsize=12)
def _load_file(path, mtime):
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def dataset(source):
    if source not in FILES:
        raise ValueError("source must be boiler, steamgen, or demand")
    path = DATA_DIR / FILES[source]
    if not path.exists():
        return {"metadata": {"source_id": source, "status": "not_available"}, "rows": []}
    return _load_file(str(path), path.stat().st_mtime_ns)


def sources():
    result = []
    for source in FILES:
        data = dataset(source)
        meta = dict(data.get("metadata", {}))
        meta.update(id=source, title=meta.get("title", TITLES[source]), rows=len(data.get("rows", [])), url=meta.get("landing_url", meta.get("url")))
        result.append(meta)
    return result


def model_reports():
    reports = {}
    for key in ("steamgen", "demand"):
        path = ARTIFACT_DIR / f"{key}_report.json"
        reports[key] = _load_file(str(path), path.stat().st_mtime_ns) if path.exists() else {
            "status": "not_trained", "model": None, "metrics": {}, "holdout_preview": [],
            "note": "Run scripts/train_models.py after acquiring the source datasets.",
        }
    return reports


def public_baseline_report():
    path = ARTIFACT_DIR / "public_baselines_report.json"
    return _load_file(str(path), path.stat().st_mtime_ns) if path.is_file() else {"status": "not_evaluated", "datasets": {}}
