"""Build an auditable industrial import package from the public TUPRAS boiler archive (OpenML 41170).

Run from the project root: .venv/Scripts/python.exe -I data/public_ingestion/prepare_tupras.py
No network, imputation, resampling, timezone inference, unit conversion or source modification.
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = HERE / "tupras_boiler_2013"
SOURCE_ID = "tupras_boiler_2013"
ASSET_KEY = "tupras_boiler_01"
RAW = ROOT / "data/raw/tupras_openml_41170/TUPRASBoilerData.arff"
RAW_SHA256 = "76b91a1ca72045178c8e3619dd68b4296708d205dec773776e451b56792ca835"
EVIDENCE = HERE / "evidence/openml_41170_2026-10-25.json"
# (point key, ARFF attribute, name, unit). kg/cm2 is kept as published (kgf/cm2); gauge or absolute is not stated.
FIELDS = [
    ("feedwater_flow", "wf.rate.ton.h.", "给水流量", "t/h"),
    ("feedwater_temperature_c", "wtempreture..C.", "给水温度", "degC"),
    ("feedwater_pressure", "wpressure.kg.cm2.", "给水压力", "kgf/cm2"),
    ("steam_flow", "sf.rate.ton.h.", "出口蒸汽流量", "t/h"),
    ("steam_temperature_c", "stempreture..C.", "出口蒸汽温度", "degC"),
    ("steam_pressure", "spressure.kg.cm2.", "出口蒸汽压力", "kgf/cm2"),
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


def read_arff(path: Path) -> tuple[list[str], list[list[str]]]:
    attributes, rows, in_data = [], [], False
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text or text.startswith("%"):
                continue
            if text.lower().startswith("@attribute"):
                attributes.append(text.split()[1].strip("'"))
            elif text.lower().startswith("@data"):
                in_data = True
            elif in_data:
                rows.append(next(csv.reader([text], quotechar="'")))
    return attributes, rows


def main() -> None:
    if sha256(RAW) != RAW_SHA256:
        raise ValueError("Raw archive SHA256 mismatch; refusing to import changed input")
    publisher = json.loads(EVIDENCE.read_text(encoding="utf-8"))["data_set_description"]
    if publisher["licence"] != "CC0":
        raise ValueError("Publisher license changed; manual source review required")
    if hashlib.md5(RAW.read_bytes()).hexdigest() != publisher["md5_checksum"]:
        raise ValueError("Publisher MD5 does not match local archive")
    attributes, records = read_arff(RAW)
    if attributes[0] != "date_time" or not {tag for _, tag, _, _ in FIELDS} <= set(attributes):
        raise ValueError("Raw source schema mismatch")
    column = {name: position for position, name in enumerate(attributes)}
    if any(record[column["X"]] != "?" for record in records):
        raise ValueError("Unexpected values in the empty trailing column X")
    # Day/month/year: the first field reaches 31 while the second is only 1 or 2.
    rows = sorted(((dt.datetime.strptime(record[0], "%d/%m/%Y %H:%M"), record) for record in records), key=lambda item: item[0])
    times = [time for time, _ in rows]
    deltas = collections.Counter(int((b - a).total_seconds()) for a, b in zip(times, times[1:]))
    if len(set(times)) != len(times) or deltas != {60: len(times) - 1}:
        raise ValueError("Duplicate or irregular source time grid")
    OUT.mkdir(parents=True, exist_ok=True)
    csv_path = OUT / "observations.csv"
    values = {key: [] for key, *_ in FIELDS}
    missing = collections.Counter()
    day_counts = collections.Counter()
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["point_key", "sample_index", "observed_at", "value", "quality", "raw_time"], lineterminator="\n")
        writer.writeheader()
        for index, (time, record) in enumerate(rows):
            day_counts[time.date().isoformat()] += 1
            for key, tag, _, _ in FIELDS:
                raw_value = record[column[tag]].strip()
                value = None if raw_value in ("", "?") else float(raw_value)
                if value is not None and not math.isfinite(value):
                    value = None
                if value is None:
                    missing[key] += 1
                else:
                    values[key].append(value)
                writer.writerow({"point_key": key, "sample_index": index, "observed_at": "",
                                 "value": "" if value is None else repr(value),
                                 "quality": "missing" if value is None else "good", "raw_time": time.isoformat()})
    verified_rows = 0
    with csv_path.open(newline="", encoding="utf-8") as handle:
        for position, record in enumerate(csv.DictReader(handle)):
            expected_index, field_index = divmod(position, len(FIELDS))
            assert record["point_key"] == FIELDS[field_index][0]
            assert int(record["sample_index"]) == expected_index
            assert record["observed_at"] == "" and record["raw_time"]
            assert (record["value"] == "") == (record["quality"] == "missing")
            verified_rows += 1
    assert verified_rows == len(times) * len(FIELDS)
    fields_profile = []
    for key, tag, label, unit in FIELDS:
        ordered = sorted(values[key])
        fields_profile.append({"key": key, "source_tag": tag, "name": label, "unit": unit,
            "present": len(ordered), "missing": missing[key], "missing_rate": missing[key] / len(times),
            "min": ordered[0], "p01": quantile(ordered, .01), "median": statistics.median(ordered),
            "p99": quantile(ordered, .99), "max": ordered[-1], "mean": statistics.fmean(ordered),
            "zero_count": ordered.count(0.0), "negative_count": sum(x < 0 for x in ordered)})
    limitations = ["Public historical measurements, not live target-factory telemetry",
        "One refinery steam boiler (TUPRAS); boiler type, capacity and site details are not published",
        "Timezone unknown: observed_at is NULL; raw_time and sample_index retain source position",
        "Source timestamps are day/month/year; the archive is sorted by time on export",
        "Pressure in kg/cm2 as published; gauge or absolute not stated, no conversion applied",
        "good denotes present numeric source data, not sensor calibration or safe operating conditions",
        "No fault or maintenance labels"]
    report = {"schema_version": 1, "source_key": SOURCE_ID, "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "raw_row_count": len(times), "source_variable_count": len(attributes) - 2,
        "selected_point_count": len(FIELDS), "observation_count": verified_rows,
        "quality_counts": {"good": verified_rows - sum(missing.values()), "missing": sum(missing.values())},
        "time": {"start_raw": times[0].isoformat(), "end_raw": times[-1].isoformat(), "timezone": None,
            "source_format": "D/M/YYYY H:MM", "observed_at_populated": 0, "interval_seconds": dict(deltas),
            "duplicate_timestamps": 0, "daily_samples": dict(day_counts)},
        "dropped_columns": {"X": "all values missing ('?')"},
        "points": fields_profile,
        "checks": ["Raw SHA256 and publisher MD5", "Publisher license CC0", "Schema and empty trailing column",
            "All timestamps unique and spaced 60 seconds after sorting", "Every exported identity/order/null/timestamp checked",
            "No imputation, scaling, unit conversion or timezone inference"],
        "limitations": limitations}
    write_json(OUT / "quality_report.json", report)
    manifest = {"schema_version": 1,
        "source": {"key": SOURCE_ID, "name": "TUPRAS 炼厂蒸汽锅炉公开历史实测", "nature": "public_measured",
            "origin_url": "https://www.openml.org/search?type=data&id=41170", "license": "CC0-1.0",
            "description": "OpenML 41170：土耳其石油炼化公司 TUPRAS 一台锅炉一个月的分钟级给水与出口蒸汽测量；用于开发与历史数据验证，不是目标工厂实时接入。",
            "metadata": {"openml_id": 41170, "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "attribution": "TUPRAS, Turkish Petroleum Refineries Inc.; OpenML dataset 41170 (TUPRASBoilerData).",
                "public_historical": True, "target_factory": False, "sampling_interval_s": 60, "sample_count": len(times),
                "source_variable_count": len(attributes) - 2, "selected_point_count": len(FIELDS), "timezone": None,
                "time_semantics": "source_local_unknown_timezone", "time_start_raw": times[0].isoformat(), "time_end_raw": times[-1].isoformat(),
                "raw_archive": {"path": RAW.relative_to(ROOT).as_posix(), "url": publisher["url"], "bytes": RAW.stat().st_size,
                                "sha256": RAW_SHA256, "publisher_md5": publisher["md5_checksum"], "retrieved_at_utc": "2026-10-25T16:13:55+00:00"},
                "publisher_metadata_sha256": sha256(EVIDENCE), "quality_counts": report["quality_counts"], "limitations": limitations,
                "field_mapping": {key: {"source_tag": tag, "unit": unit} for key, tag, _, unit in FIELDS},
                "plant_binding": {"feedwater_flow": "FeedwaterInlet", "feedwater_temperature_c": "FeedwaterInlet",
                                  "feedwater_pressure": "FeedwaterInlet", "steam_flow": "SteamOutlet",
                                  "steam_temperature_c": "SteamOutlet", "steam_pressure": "SteamOutlet"}}},
        "assets": [{"key": ASSET_KEY, "name": "TUPRAS 公开数据锅炉", "kind": "steam_boiler"}],
        "points": [{"key": key, "asset_key": ASSET_KEY, "name": label, "unit": unit,
            "description": f"原始字段 {tag}；单位按发布者字段名（{unit}），未换算。"} for key, tag, label, unit in FIELDS],
        "observations": {"path": "observations.csv", "format": "csv", "sha256": sha256(csv_path),
            "rows": verified_rows, "sample_index_base": 0},
        "quality_report": {"path": "quality_report.json", "sha256": sha256(OUT / "quality_report.json")}}
    write_json(OUT / "manifest.json", manifest)
    print(json.dumps({"manifest": str(OUT / "manifest.json"), "samples": len(times), "points": len(FIELDS),
        "observations": verified_rows, "quality": report["quality_counts"], "bytes": csv_path.stat().st_size,
        "csv_sha256": manifest["observations"]["sha256"], "start": times[0].isoformat(), "end": times[-1].isoformat()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
