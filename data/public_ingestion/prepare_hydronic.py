"""Build an import package for one building of the public Dryad hydronic heating dataset (two boilers).

Run from the project root with a separate tool environment that has pyreadr (the project venv is not changed):
    .venv/Scripts/python.exe -m venv tmp/venv-rds
    tmp/venv-rds/Scripts/python.exe -m pip install pyreadr pandas
    tmp/venv-rds/Scripts/python.exe -I data/public_ingestion/prepare_hydronic.py
No network, imputation, resampling, unit conversion or source modification. Timestamps are UTC as published.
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

import pyreadr

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RAW_DIR = ROOT / "data/raw/hydronic_dryad_2024"
TAG = 305
SOURCE_ID = "hydronic_dryad_2024_b305"
OUT = HERE / SOURCE_ID
STEP = dt.timedelta(minutes=15)
# Published SHA-256 from the Dryad API file listing (version 310238).
PUBLISHED = {"ancilliary_data.rds": "f5adb64f6a5754965b10a745df89699b76296f72d380ecafcfa5e0303cabcf32",
             "metadata.csv": "95349d6ddbda55566dc04b652be43fa7700743bef7ae9272de2aed0412013e04",
             "README.md": "5feb97cba613f081bc8848ad26f954cdf5a47e14995931c1d272f028dfd3e027",
             "vars_available_by_building.csv": "a9514f1ed0cbad27ec905a7cf9a6c750f91de70fbd427b199efa277fd0909a5a"}
# (point key, asset, source variable, name, unit, 3D part)
FIELDS = [
    ("b1_firing_rate", "b305_boiler_1", "fire1", "1 号锅炉燃烧率", "%", "Burner"),
    ("b1_outlet_water_temperature_c", "b305_boiler_1", "sup1", "1 号锅炉出水温度", "degC", "SteamOutlet"),
    ("b1_inlet_water_temperature_c", "b305_boiler_1", "ret1", "1 号锅炉进水温度", "degC", "FeedwaterInlet"),
    ("b2_firing_rate", "b305_boiler_2", "fire2", "2 号锅炉燃烧率", "%", "Burner"),
    ("b2_outlet_water_temperature_c", "b305_boiler_2", "sup2", "2 号锅炉出水温度", "degC", "SteamOutlet"),
    ("b2_inlet_water_temperature_c", "b305_boiler_2", "ret2", "2 号锅炉进水温度", "degC", "FeedwaterInlet"),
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
    for name, expected in PUBLISHED.items():
        if sha256(RAW_DIR / name) != expected:
            raise ValueError(f"{name}: SHA256 differs from the Dryad listing; refusing to import changed input")
    with (RAW_DIR / "metadata.csv").open(encoding="utf-8") as handle:
        meta = next(row for row in csv.DictReader(handle) if row["tag"] == str(TAG))
    if meta["b_number"] != "2" or meta["system"] != "Condensing":
        raise ValueError("Building metadata changed; manual review required")
    frame = next(iter(pyreadr.read_r(str(RAW_DIR / "ancilliary_data.rds")).values()))
    frame = frame[frame["tag"] == TAG]
    wanted = {variable for _, _, variable, *_ in FIELDS}
    available = set(frame["variable"].astype(str).unique())
    if available != wanted:
        raise ValueError(f"Unexpected variables for building {TAG}: {sorted(available)}")
    table = frame.pivot_table(index="datetime_UTC", columns="variable", values="value", aggfunc="first", observed=True)
    if frame.duplicated(["datetime_UTC", "variable"]).any():
        raise ValueError("Duplicate timestamp/variable pairs")
    times = [t.to_pydatetime() for t in table.index]
    start = times[0]
    offsets = [(t - start) / STEP for t in times]
    if any(o != int(o) for o in offsets) or len(set(times)) != len(times):
        raise ValueError("Timestamps are not on a unique 15-minute grid")
    gaps = collections.Counter(round((b - a) / STEP) for a, b in zip(times, times[1:]))
    OUT.mkdir(parents=True, exist_ok=True)
    csv_path = OUT / "observations.csv"
    values = {key: [] for key, *_ in FIELDS}
    missing = collections.Counter()
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["point_key", "sample_index", "observed_at", "value", "quality", "raw_time"], lineterminator="\n")
        writer.writeheader()
        for time, offset in zip(times, offsets):
            row = table.loc[time]
            stamp = time.replace(tzinfo=dt.timezone.utc).isoformat()
            for key, _, variable, *_ in FIELDS:
                value = row.get(variable)
                value = None if value is None or (isinstance(value, float) and math.isnan(value)) else float(value)
                if value is None:
                    missing[key] += 1
                else:
                    values[key].append(value)
                writer.writerow({"point_key": key, "sample_index": int(offset), "observed_at": stamp,
                                 "value": "" if value is None else repr(value),
                                 "quality": "missing" if value is None else "good", "raw_time": time.isoformat()})
    verified = 0
    with csv_path.open(newline="", encoding="utf-8") as handle:
        for position, record in enumerate(csv.DictReader(handle)):
            assert record["point_key"] == FIELDS[position % len(FIELDS)][0]
            assert record["observed_at"].endswith("+00:00") and record["raw_time"]
            assert (record["value"] == "") == (record["quality"] == "missing")
            verified += 1
    assert verified == len(times) * len(FIELDS)
    profile = []
    for key, asset, variable, name, unit, part in FIELDS:
        ordered = sorted(values[key])
        profile.append({"key": key, "asset": asset, "source_variable": variable, "name": name, "unit": unit,
            "present": len(ordered), "missing": missing[key], "min": ordered[0], "p01": quantile(ordered, .01),
            "median": statistics.median(ordered), "p99": quantile(ordered, .99), "max": ordered[-1],
            "mean": statistics.fmean(ordered), "zero_count": ordered.count(0.0)})
    limitations = ["Public historical building-automation data from a US medical office (anonymised), not live target-factory telemetry",
        "Hot-water condensing gas boilers for space heating, not industrial steam boilers; the 3D DKVR model is a reference arrangement",
        "Outlet water temperature is shown on the model's steam outlet and inlet water temperature on its feedwater inlet (nearest parts)",
        "Firing rate is in the source system's original units (0-100, treated as percent of the source scale)",
        "Only the per-boiler variables of ancilliary_data.rds are used; building flow, load and outdoor temperature are in files not downloaded",
        "good denotes present numeric source data, not sensor calibration or safe operating conditions",
        "No fault or maintenance labels"]
    report = {"schema_version": 1, "source_key": SOURCE_ID, "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "building_tag": TAG, "timestamps": len(times), "selected_point_count": len(FIELDS), "observation_count": verified,
        "quality_counts": {"good": verified - sum(missing.values()), "missing": sum(missing.values())},
        "time": {"start_utc": times[0].isoformat() + "Z", "end_utc": times[-1].isoformat() + "Z", "grid_minutes": 15,
                 "gap_steps": {str(k): v for k, v in sorted(gaps.items())}},
        "building_metadata": {k: meta[k] for k in ("org", "area", "year", "bldg_type", "climate", "system", "b_manufacturer",
                                                   "b_input", "b_output", "b_efficiency", "b_min_turndown", "b_number", "design_supply", "design_return")},
        "points": profile,
        "checks": ["SHA256 of all four files equals the Dryad listing", "Building metadata: 2 condensing boilers",
                   "Exactly the six expected variables", "Unique 15-minute UTC grid; gaps kept as missing sample indices",
                   "Every exported identity/null/timestamp checked", "No imputation, scaling or unit conversion"],
        "limitations": limitations}
    write_json(OUT / "quality_report.json", report)
    manifest = {"schema_version": 1,
        "source": {"key": SOURCE_ID, "name": "美国医疗办公楼两台燃气热水锅炉公开历史实测（Dryad 305 号楼）", "nature": "public_measured",
            "origin_url": "https://datadryad.org/dataset/doi:10.5061/dryad.t4b8gtj8n", "license": "CC0-1.0",
            "description": "Raftery 等公开的楼宇自控数据中 305 号楼：两台冷凝式燃气热水锅炉的燃烧率与进出水温度，15 分钟一个点，时间为 UTC；用于开发与历史数据验证，不是目标工厂实时接入。",
            "metadata": {"doi": "10.5061/dryad.t4b8gtj8n", "paper": "Raftery, Singla, Cheng, Paliaga (2024), Energy and Buildings 321, 114543",
                "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "attribution": "Raftery et al., Data from hydronic heating systems in 216 commercial buildings, Dryad, doi:10.5061/dryad.t4b8gtj8n",
                "public_historical": True, "target_factory": False, "building_tag": TAG, "sampling_interval_s": 900,
                "sample_count": len(times), "timezone": "UTC", "time_semantics": "utc_published",
                "raw_files": {name: {"path": f"data/raw/hydronic_dryad_2024/{name}", "sha256": digest} for name, digest in PUBLISHED.items()},
                "raw_obtained": "Dryad package doi_10_5061_dryad_t4b8gtj8n__v20240727.zip downloaded by the user in a browser; four files extracted unchanged",
                "quality_counts": report["quality_counts"], "limitations": limitations,
                "field_mapping": {key: {"source_variable": variable, "unit": unit} for key, _, variable, _, unit, _ in FIELDS},
                "plant_binding": {key: part for key, *_, part in FIELDS}}},
        "assets": [{"key": "b305_boiler_1", "name": "1 号燃气热水锅炉（Raypak）", "kind": "hot_water_boiler"},
                   {"key": "b305_boiler_2", "name": "2 号燃气热水锅炉（Raypak）", "kind": "hot_water_boiler"}],
        "points": [{"key": key, "asset_key": asset, "name": name, "unit": unit,
                    "description": f"原始变量 {variable}（305 号楼）；单位按数据说明，未换算。"} for key, asset, variable, name, unit, _ in FIELDS],
        "observations": {"path": "observations.csv", "format": "csv", "sha256": sha256(csv_path), "rows": verified, "sample_index_base": 0},
        "quality_report": {"path": "quality_report.json", "sha256": sha256(OUT / "quality_report.json")}}
    write_json(OUT / "manifest.json", manifest)
    print(json.dumps({"manifest": str(OUT / "manifest.json"), "timestamps": len(times), "observations": verified,
                      "quality": report["quality_counts"], "gaps": report["time"]["gap_steps"],
                      "bytes": csv_path.stat().st_size, "start": report["time"]["start_utc"], "end": report["time"]["end_utc"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
