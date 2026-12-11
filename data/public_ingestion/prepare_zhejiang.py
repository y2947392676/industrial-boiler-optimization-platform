"""Build an auditable industrial import package from the immutable public archive.

Run from the project root: .venv/Scripts/python.exe data/public_ingestion/prepare_zhejiang.py
No network, imputation, resampling, timezone inference, or source modification.
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import hashlib
import io
import json
import math
from pathlib import Path
import statistics
import zipfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = HERE / "zhejiang_boiler_2025"
SOURCE_ID = "zhejiang_boiler_2025"
ASSET_KEY = "zhejiang_coal_boiler_01"
FIELDS = [
    ("steam_temperature_c", "TE_8332A.AV_0#", "出口蒸汽温度", "degC"),
    ("steam_pressure", "PTCA_8324.AV_0#", "出口蒸汽压力", "unknown"),
    ("drum_pressure", "PTCA_8322A.AV_0#", "左侧汽包压力", "unknown"),
    ("steam_flow", "ZZQBCHLL.AV_0#", "补偿后的主蒸汽流量", "unknown"),
    ("primary_air_flow", "FT_8301.AV_0#", "一次风机出口流量", "unknown"),
    ("secondary_air_flow", "FT_8302.AV_0#", "二次风机出口流量", "unknown"),
    ("oxygen_left", "AIR_8301A.AV_0#", "省煤器入口左侧烟气氧量", "unknown"),
    ("oxygen_right", "AIR_8301B.AV_0#", "省煤器入口右侧烟气氧量", "unknown"),
    ("desuperheater_valve", "TV_8329ZC.AV_0#", "一级减温器调节阀信号", "unknown"),
    ("desuperheating_water_flow", "YJJWSLL.AV_0#", "一级减温水流量", "unknown"),
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def quantile(sorted_values: list[float], q: float) -> float:
    pos = (len(sorted_values) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def main() -> None:
    existing = json.loads((ROOT / "sources/public_data_manifest.json").read_text(encoding="utf-8"))
    source = next(item for item in existing["sources"] if item["source_id"] == SOURCE_ID)
    raw_info = source["files"][0]
    raw_path = ROOT / raw_info["path"]
    if sha256(raw_path) != raw_info["sha256"]:
        raise ValueError("Raw archive SHA256 mismatch; refusing to import changed input")
    evidence = HERE / "evidence/figshare_28868849_2026-10-09.json"
    publisher = json.loads(evidence.read_text(encoding="utf-8"))
    publisher_file = next(item for item in publisher["files"] if item["name"] == raw_path.name)
    if publisher["license"]["name"] != "CC0":
        raise ValueError("Publisher license changed; manual source review required")
    if hashlib.md5(raw_path.read_bytes()).hexdigest() != publisher_file["computed_md5"]:
        raise ValueError("Publisher MD5 does not match local original archive")
    processed_info = next(item for item in existing["processed_files"] if item["source_id"] == SOURCE_ID)
    processed_path = ROOT / processed_info["path"]
    if sha256(processed_path) != processed_info["sha256"]:
        raise ValueError("Existing history file SHA256 mismatch")
    history = json.loads(processed_path.read_text(encoding="utf-8"))["rows"]
    with zipfile.ZipFile(raw_path) as archive:
        raw_csv = archive.read("xinan_uncompleted_data.csv").decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw_csv))
    if not {"date", *(entry[1] for entry in FIELDS)}.issubset(reader.fieldnames or []):
        raise ValueError("Raw source schema mismatch")
    OUT.mkdir(parents=True, exist_ok=True)
    csv_path = OUT / "observations.csv"
    values = {key: [] for key, *_ in FIELDS}
    missing = collections.Counter()
    missing_indices = collections.defaultdict(list)
    day_counts = collections.Counter()
    times: list[dt.datetime] = []
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["point_key", "sample_index", "observed_at", "value", "quality", "raw_time"], lineterminator="\n")
        writer.writeheader()
        for index, record in enumerate(reader):
            timestamp = dt.datetime.fromisoformat(record["date"])
            if timestamp.tzinfo is not None:
                raise ValueError("Original source unexpectedly provides a timezone")
            if history[index]["time"] != timestamp.isoformat():
                raise ValueError("Original and archived processed time mismatch")
            times.append(timestamp)
            day_counts[timestamp.date().isoformat()] += 1
            for key, tag, _, _ in FIELDS:
                raw_value = record[tag].strip()
                value = float(raw_value) if raw_value else None
                if value is not None and not math.isfinite(value):
                    value = None
                if value != history[index][key]:
                    raise ValueError(f"Original/processed value mismatch at {index}, {key}")
                if value is None:
                    missing[key] += 1
                    missing_indices[key].append(index)
                else:
                    values[key].append(value)
                writer.writerow({"point_key": key, "sample_index": index,
                    "observed_at": "", "value": "" if value is None else repr(value),
                    "quality": "missing" if value is None else "good", "raw_time": record["date"]})
    if len(times) != 86400 or len(history) != len(times):
        raise ValueError("Unexpected source row count")
    deltas = collections.Counter(int((b - a).total_seconds()) for a, b in zip(times, times[1:]))
    if len(set(times)) != len(times) or deltas != {5: 86399}:
        raise ValueError("Duplicate or changed source time grid")
    fields_profile = []
    for key, tag, label, unit in FIELDS:
        ordered = sorted(values[key])
        fields_profile.append({"key": key, "source_tag": tag, "name": label, "unit": unit,
            "present": len(ordered), "missing": missing[key], "missing_rate": missing[key] / len(times),
            "min": ordered[0], "p01": quantile(ordered, .01), "median": statistics.median(ordered),
            "p99": quantile(ordered, .99), "max": ordered[-1], "mean": statistics.fmean(ordered),
            "zero_count": ordered.count(0.0), "negative_count": sum(x < 0 for x in ordered)})
    # Independently validate the actual exported CSV and its composite identity.
    verified_rows = 0
    with csv_path.open(newline="", encoding="utf-8") as handle:
        for position, record in enumerate(csv.DictReader(handle)):
            expected_index, field_index = divmod(position, len(FIELDS))
            assert record["point_key"] == FIELDS[field_index][0]
            assert int(record["sample_index"]) == expected_index
            assert record["observed_at"] == "" and record["raw_time"]
            assert (record["value"] == "") == (record["quality"] == "missing")
            verified_rows += 1
    assert verified_rows == 864000
    report = {"schema_version": 1, "source_key": SOURCE_ID, "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "raw_row_count": len(times), "source_variable_count": len(reader.fieldnames) - 1,
        "selected_point_count": len(FIELDS), "observation_count": verified_rows,
        "quality_counts": {"good": verified_rows - sum(missing.values()), "missing": sum(missing.values())},
        "time": {"start_raw": times[0].isoformat(), "end_raw": times[-1].isoformat(), "timezone": None,
            "observed_at_populated": 0, "interval_seconds": dict(deltas), "duplicate_timestamps": 0,
            "backward_steps": 0, "daily_samples": dict(day_counts)},
        "duplicate_export_identities": 0, "full_raw_processed_value_comparison": "passed",
        "missing_indices_by_point": dict(missing_indices), "points": fields_profile,
        "checks": ["Immutable raw and processed SHA256 checks", "Publisher license and MD5 check",
            "All selected raw/processed values compared", "All source timestamps unique and spaced 5 seconds",
            "Every exported identity/order/null/timestamp checked", "No imputation, scaling or timezone inference"],
        "limitations": ["Public historical measurements, not live target-factory telemetry",
            "One coal-fired boiler; not the Russian DKVR 3D model or a multi-boiler site",
            "Timezone unknown: observed_at is NULL; raw_time and sample_index retain source position",
            "Nine selected units are unknown: no engineering conversion or shared threshold applied",
            "good denotes present numeric source data, not sensor calibration or safe operating conditions",
            "No validated fault/maintenance labels or evidence for real-world closed-loop control"]}
    write_json(OUT / "quality_report.json", report)
    manifest = {"schema_version": 1,
        "source": {"key": SOURCE_ID, "name": "浙江化工厂燃煤锅炉公开历史实测", "nature": "public_measured",
            "origin_url": source["landing_url"], "license": "CC0-1.0",
            "description": "作者公开的单台燃煤锅炉历史测量，保留原始缺失；用于开发与历史数据验证，不是目标工厂实时接入。",
            "metadata": {"paper_url": source["paper_url"], "doi": source["doi"], "license_url": source["license_url"],
                "attribution": source["attribution"], "public_historical": True, "target_factory": False,
                "sampling_interval_s": 5, "sample_count": len(times), "source_variable_count": 30,
                "selected_point_count": len(FIELDS), "timezone": None, "time_semantics": "source_local_unknown_timezone",
                "time_start_raw": times[0].isoformat(), "time_end_raw": times[-1].isoformat(),
                "raw_archive": raw_info, "reused_existing_archive": True, "publisher_verified_on": "2026-10-09",
                "publisher_metadata_sha256": sha256(evidence),
                "quality_counts": report["quality_counts"], "limitations": report["limitations"],
                "field_mapping": {key: {"source_tag": tag, "unit": unit} for key, tag, _, unit in FIELDS}}},
        "assets": [{"key": ASSET_KEY, "name": "浙江公开数据单台燃煤锅炉", "kind": "coal_fired_boiler"}],
        "points": [{"key": key, "asset_key": ASSET_KEY, "name": label, "unit": unit,
            "description": f"原始测点 {tag}；" + ("单位由论文确认。" if unit != "unknown" else "单位未确认，保留源数值，不进行换算。")}
            for key, tag, label, unit in FIELDS],
        "observations": {"path": "observations.csv", "format": "csv", "sha256": sha256(csv_path),
            "rows": verified_rows, "sample_index_base": 0},
        "quality_report": {"path": "quality_report.json", "sha256": sha256(OUT / "quality_report.json")}}
    write_json(OUT / "manifest.json", manifest)
    evidence_index = {"schema_version": 1, "verified_on": "2026-10-09", "selection": [SOURCE_ID],
        "decision": "Reuse unchanged archived CC0 industrial measurements; online publisher metadata and original paper rechecked.",
        "not_imported": [{"source": "daisy_steamgen_98_003", "reason": "Simulation benchmark, not factory measurements"},
            {"source": "sustaingym_cogen", "reason": "Operating targets, not confirmed measured consumption; Cogen-specific noncommercial share-alike license"}],
        "files": [{"path": path.relative_to(ROOT).as_posix(), "bytes": path.stat().st_size, "sha256": sha256(path)}
            for path in [raw_path, evidence, OUT / "manifest.json", csv_path, OUT / "quality_report.json", Path(__file__)]],
        "source_urls": {"paper": source["paper_url"], "publisher_api": "https://api.figshare.com/v2/articles/28868849",
            "download": raw_info["url"], "license": source["license_url"]}}
    write_json(ROOT / "sources/industrial_data_manifest_2026-10-09.json", evidence_index)
    print(json.dumps({"manifest": str(OUT / "manifest.json"), "samples": len(times), "points": len(FIELDS),
        "observations": verified_rows, "quality": report["quality_counts"], "bytes": csv_path.stat().st_size,
        "csv_sha256": manifest["observations"]["sha256"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
