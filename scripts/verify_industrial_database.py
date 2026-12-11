"""Read-only verification of every imported observation against its source CSV."""
import csv
from datetime import datetime, timezone
import hashlib
from itertools import zip_longest
import json
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")


def main():
    import django
    django.setup()
    from django.db import connection
    from django.db.models import Count
    from industrial.models import DataSource, Observation
    from api.models import Experiment
    manifest_path = ROOT / "data/public_ingestion/zhejiang_boiler_2025/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    csv_path = manifest_path.parent / manifest["observations"]["path"]
    source = DataSource.objects.get(key=manifest["source"]["key"])
    assert source.nature == "public_measured"
    assert hashlib.sha256(csv_path.read_bytes()).hexdigest() == manifest["observations"]["sha256"]
    for point in source.points.select_related("asset"):
        definition = next(item for item in manifest["points"] if item["key"] == point.key)
        assert point.unit == definition["unit"] and point.asset.key == definition["asset_key"]
    query = Observation.objects.filter(point__source=source).order_by("id")
    values = query.values_list("point__key", "sample_index", "raw_time", "observed_at", "quality", "value").iterator(chunk_size=5000)
    count = 0
    max_ulps = 0
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        for original, stored in zip_longest(csv.DictReader(stream), values):
            assert original is not None and stored is not None, "Row counts differ"
            key, index, raw_time, observed_at, quality, value = stored
            assert key == original["point_key"] and index == int(original["sample_index"])
            assert raw_time == original["raw_time"] and observed_at is None
            assert quality == original["quality"]
            if original["value"] == "":
                assert value is None
            else:
                expected = float(original["value"])
                assert value is not None and math.isfinite(value)
                ulps = abs(value-expected) / max(math.ulp(value), math.ulp(expected))
                max_ulps = max(max_ulps, ulps)
                assert ulps <= 2, "Stored numerical value differs from source"
            count += 1
    assert count == manifest["observations"]["rows"]
    result = {"status": "verified", "checked_at": datetime.now(timezone.utc).isoformat(),
              "engine": connection.vendor, "source": source.key, "observation_count": count,
              "point_count": source.points.count(), "batch_count": source.batches.count(),
              "quality_counts": dict(query.order_by().values("quality").annotate(n=Count("id")).values_list("quality", "n")),
              "max_numerical_ulps": max_ulps, "experiment_count": Experiment.objects.count(),
              "scope": "Every imported record checked against the SHA256-verified CSV, including keys, original times, sample indices, quality, nulls and numerical values. Read-only."}
    output = ROOT / "docs/research/2026-10-09/database/industrial-import-verification.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
