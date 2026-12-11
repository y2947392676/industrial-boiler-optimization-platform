"""Download, preserve, validate and prepare the three public research datasets.

Uses only the Python standard library. Never executes downloaded code, pickle or
ONNX files. Existing raw files are immutable and checked against the manifest.
Run: python scripts/prepare_public_data.py [--offline | --restore | --verify-only]
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import urllib.request
import xml.etree.ElementTree as ET
import zipfile


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "sources" / "public_data_manifest.json"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
SOURCE_DEFINITIONS = [
    {
        "source_id": "zhejiang_boiler_2025",
        "title": "A long-tailed distribution time-series dataset in boiler equipment",
        "kind": "real_industrial_measurements",
        "landing_url": "https://springernature.figshare.com/articles/dataset/28868849",
        "paper_url": "https://www.nature.com/articles/s41597-025-05096-4",
        "doi": "10.6084/m9.figshare.28868849",
        "license": "CC0-1.0",
        "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "attribution": "Cao, Hu, Jiang, Chen, Zheng and Shang (2025), Figshare 28868849.",
        "files": [
            {"path": "data/raw/zhejiang/xinan_uncompleted_data.csv.zip",
             "url": "https://ndownloader.figshare.com/files/53975393",
             "expected_bytes": 5516334,
             "expected_md5": "98f4ef127b2d2aa181e115deb96a8073"},
            {"path": "data/raw/zhejiang/figshare_metadata.json",
             "url": "https://api.figshare.com/v2/articles/28868849"},
        ],
    },
    {
        "source_id": "daisy_steamgen_98_003",
        "title": "DaISy 98-003: model of an Abbott Power Plant steam generator",
        "kind": "simulation_benchmark",
        "landing_url": "https://homes.esat.kuleuven.be/~smc/daisy/daisydata.html",
        "license": "No standard license identified; source requests citation",
        "license_url": "https://homes.esat.kuleuven.be/~smc/daisy/daisydata.html",
        "attribution": "De Moor B.L.R. (ed.), DaISy, KU Leuven; Process Industry Systems, 98-003; contributed by Jairo Espinosa.",
        "files": [
            {"path": "data/raw/steamgen/steamgen.dat.gz",
             "url": "https://ftp.esat.kuleuven.be/pub/SISTA/data/process_industry/steamgen.dat.gz",
             "expected_bytes": 830913},
            {"path": "data/raw/steamgen/steamgen.txt",
             "url": "https://ftp.esat.kuleuven.be/pub/SISTA/data/process_industry/steamgen.txt"},
        ],
    },
    {
        "source_id": "sustaingym_cogen",
        "title": "SustainGym CogenEnv operating targets",
        "kind": "historical_operating_targets",
        "landing_url": "https://chrisyeh96.github.io/sustaingym/cogenenv.html",
        "repository_url": "https://github.com/chrisyeh96/sustaingym",
        "license": "CC-BY-NC-SA-4.0 (Cogen-specific license)",
        "license_url": "https://github.com/chrisyeh96/sustaingym/blob/main/sustaingym/envs/cogen/LICENSE",
        "attribution": "Yeh et al. (2023), SustainGym, NeurIPS Datasets and Benchmarks. Cogen model provided by Enexsa with Beyond Limits.",
        "files": [
            {"path": "data/raw/cogen/operating_data.xlsx",
             "url": "https://raw.githubusercontent.com/chrisyeh96/sustaingym/main/sustaingym/data/cogen/ambients_data/operating_data.xlsx",
             "expected_bytes": 6340290,
             "expected_sha256": "6d80c1b336a004bf23aa2e53d17446698370aa5e346c4b3d44ca448787dc5be3"},
            {"path": "data/raw/cogen/LICENSE",
             "url": "https://raw.githubusercontent.com/chrisyeh96/sustaingym/main/sustaingym/envs/cogen/LICENSE"},
            {"path": "data/raw/cogen/load_ambients.py.txt",
             "url": "https://raw.githubusercontent.com/chrisyeh96/sustaingym/main/sustaingym/data/cogen/load_ambients.py"},
        ],
    },
]

# Variable meanings: the Scientific Data paper, Table 1. Most engineering units
# are NOT provided in that table. Preserve them as unknown, not guessed MPa/t/h.
BOILER_FIELDS = {
    "steam_temperature_c": ("TE_8332A.AV_0#", "Boiler outlet steam temperature", "degC"),
    "steam_pressure": ("PTCA_8324.AV_0#", "Container outlet vapour pressure", None),
    "drum_pressure": ("PTCA_8322A.AV_0#", "Pot pressure (left)", None),
    "steam_flow": ("ZZQBCHLL.AV_0#", "Main steam flow rate after compensation", None),
    "primary_air_flow": ("FT_8301.AV_0#", "Primary fan outlet flow rate", None),
    "secondary_air_flow": ("FT_8302.AV_0#", "Secondary fan outlet flow", None),
    "oxygen_left": ("AIR_8301A.AV_0#", "Upper economiser inlet flue gas oxygen (left)", None),
    "oxygen_right": ("AIR_8301B.AV_0#", "Upper economiser inlet flue gas oxygen (right)", None),
    "desuperheater_valve": ("TV_8329ZC.AV_0#", "Primary desuperheater outlet steam temperature regulating valve", None),
    "desuperheating_water_flow": ("YJJWSLL.AV_0#", "Primary desuperheating water flow output", None),
}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict, pretty: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, allow_nan=False,
                      indent=2 if pretty else None,
                      separators=None if pretty else (",", ":")) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    temporary.replace(path)


def acquire_raw(offline: bool, previous: dict) -> list[dict]:
    old = {f["path"]: f for s in previous.get("sources", []) for f in s["files"]}
    sources = []
    for definition in SOURCE_DEFINITIONS:
        source = {k: v for k, v in definition.items() if k != "files"}
        source["files"] = []
        for specification in definition["files"]:
            path = ROOT / specification["path"]
            existed = path.exists()
            if existed:
                data = path.read_bytes()
            elif offline:
                raise FileNotFoundError(f"Offline mode: missing {specification['path']}")
            else:
                request = urllib.request.Request(specification["url"], headers={
                    "User-Agent": "IndustrialBoilerCourseProject/1.0 public-data-research"})
                with urllib.request.urlopen(request, timeout=45) as response:
                    data = response.read()
            digest = sha256(data)
            if "expected_bytes" in specification and len(data) != specification["expected_bytes"]:
                raise ValueError(f"Unexpected byte count for {path.name}; raw file not accepted")
            expected_sha = specification.get("expected_sha256") or old.get(specification["path"], {}).get("sha256")
            if expected_sha and digest != expected_sha:
                raise ValueError(f"SHA256 mismatch for {path.name}; original file is not overwritten")
            if specification.get("expected_md5") and hashlib.md5(data).hexdigest() != specification["expected_md5"]:
                raise ValueError(f"Publisher MD5 mismatch for {path.name}")
            if not existed:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as handle:
                    handle.write(data)
            source["files"].append({
                "path": specification["path"], "url": specification["url"],
                "bytes": len(data), "sha256": digest,
                "retrieved_at_utc": old.get(specification["path"], {}).get("retrieved_at_utc", utc_now()),
                "publisher_md5": specification.get("expected_md5"),
            })
            print(f"Verified raw: {specification['path']} ({len(data):,} bytes)")
        sources.append(source)
    return sources


def number(value: str | None) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def temporal_profile(times: list[dt.datetime], expected_seconds: int) -> dict:
    deltas = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
    return {
        "start": times[0].isoformat(), "end": times[-1].isoformat(),
        "duplicate_timestamps": len(times) - len(set(times)),
        "backward_steps": sum(x < 0 for x in deltas),
        "nonstandard_intervals": sum(x != expected_seconds for x in deltas),
        "interval_counts_seconds": dict(collections.Counter(str(int(x)) for x in deltas)),
    }


def base_metadata(source: dict) -> dict:
    return {k: source[k] for k in ("source_id", "title", "kind", "landing_url", "license", "license_url", "attribution")}


def prepare_boiler(source: dict) -> dict:
    archive_path = ROOT / source["files"][0]["path"]
    with zipfile.ZipFile(archive_path) as archive:
        # Select the actual CSV, never macOS metadata files or arbitrary code.
        raw = archive.read("xinan_uncompleted_data.csv").decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))
    required = {"date"} | {v[0] for v in BOILER_FIELDS.values()}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError("Zhejiang CSV schema changed")
    rows, times = [], []
    for record in reader:
        timestamp = dt.datetime.fromisoformat(record["date"])
        times.append(timestamp)
        rows.append({"time": timestamp.isoformat(),
                     **{key: number(record[tag]) for key, (tag, _, _) in BOILER_FIELDS.items()}})
    if len(rows) != 86400:
        raise ValueError(f"Unexpected Zhejiang sample count: {len(rows)}")
    profile = temporal_profile(times, 5)
    if profile["duplicate_timestamps"] or profile["nonstandard_intervals"]:
        raise ValueError("Zhejiang time axis differs from the inspected 5-second sequence")
    metadata = base_metadata(source)
    metadata.update({
        "row_count": len(rows), "source_variable_count": len(reader.fieldnames) - 1,
        "sampling_interval_s": 5, "timezone": None,
        "time_semantics": "Source local wall-clock time; timezone not supplied. No UTC conversion applied.",
        "units": {"time": "source-local ISO-8601", **{k: v[2] for k, v in BOILER_FIELDS.items()}},
        "field_mapping": {k: {"source_tag": v[0], "description": v[1]} for k, v in BOILER_FIELDS.items()},
        "quality": {**profile, "missing_by_field": {k: sum(r[k] is None for r in rows) for k in BOILER_FIELDS}},
        "processing": ["Read author's uncompleted CSV from its original ZIP", "Selected documented variables without rescaling", "Converted empty/nonfinite numbers to JSON null; no imputation", "Kept all samples, including unusual operating conditions"],
        "limitations": ["Single coal-fired boiler; about five days", "No confirmed feedwater-temperature field, fuel consumption, efficiency label or plant-demand label", "Only outlet steam temperature is given a confirmed engineering unit here; null units are unknown", "Historical observations cannot by themselves validate counterfactual control actions"],
    })
    return {"metadata": metadata, "rows": rows}


def prepare_steamgen(source: dict) -> dict:
    keys = ["time_s", "fuel", "air", "level_ref", "load", "pressure_psi", "oxygen_pct", "level", "steam_kg_s"]
    text = gzip.decompress((ROOT / source["files"][0]["path"]).read_bytes()).decode("ascii")
    rows = []
    for line in text.splitlines():
        values = [number(x) for x in line.split()]
        if len(values) != len(keys) or any(x is None for x in values):
            raise ValueError("Invalid SteamGen numeric record")
        rows.append(dict(zip(keys, values)))
    if len(rows) != 9600 or any(b["time_s"] - a["time_s"] != 3 for a, b in zip(rows, rows[1:])):
        raise ValueError("SteamGen count or 3-second time grid changed")
    metadata = base_metadata(source)
    metadata.update({
        "row_count": len(rows), "sampling_interval_s": 3,
        "units": {"time_s": "s", "fuel": "normalized 0-1", "air": "normalized 0-1", "level_ref": "inch", "load": None, "pressure_psi": "psi", "oxygen_pct": "%", "level": None, "steam_kg_s": "kg/s"},
        "time_semantics": "Elapsed simulation time, not a calendar timestamp",
        "inputs": ["fuel", "air", "level_ref", "load"],
        "outputs": ["pressure_psi", "oxygen_pct", "level", "steam_kg_s"],
        "quality": {"missing_values": 0, "start_s": rows[0]["time_s"], "end_s": rows[-1]["time_s"], "duplicate_timestamps": 0},
        "processing": ["Decompressed official numeric file", "Applied column names from original steamgen.txt", "No resampling, imputation or unit conversion"],
        "limitations": ["Simulation benchmark derived from a power-plant steam-generator model, not field measurements", "Single model, about eight hours", "Water-level feedback/feedforward regulation is already present in the source model", "Normalized fuel does not provide a physical fuel-mass or efficiency target", "Load disturbance is not an industrial steam-demand measurement", "Static samples alone are not an interactive plant simulator"],
    })
    return {"metadata": metadata, "rows": rows}


def read_cogen_cells(path: Path) -> list[dict]:
    with zipfile.ZipFile(path) as archive:
        strings = ["".join(element.itertext()) for element in ET.fromstring(archive.read("xl/sharedStrings.xml"))]
        root = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    result = []
    for row in root.findall("m:sheetData/m:row", NS):
        record = {}
        for cell in row:
            column = "".join(c for c in cell.attrib["r"] if c.isalpha())
            value_element = cell.find("m:v", NS)
            value = value_element.text if value_element is not None else "".join(cell.itertext())
            if cell.attrib.get("t") == "s":
                value = strings[int(value)]
            record[column] = value
        result.append(record)
    return result


def prepare_demand(source: dict) -> dict:
    source_rows = read_cogen_cells(ROOT / source["files"][0]["path"])
    if source_rows[3].get("A") != "Timestamp" or source_rows[3].get("C") != "Target Process Steam" or source_rows[2].get("C") != "klb/h":
        raise ValueError("Cogen sheet labels or steam unit changed")
    epoch = dt.datetime(1899, 12, 30)
    by_time, original_times = {}, []
    duplicate_count = conflicting_duplicates = invalid_rows = 0
    for record in source_rows[4:]:
        serial, steam = number(record.get("A")), number(record.get("C"))
        if serial is None or steam is None:
            invalid_rows += 1
            continue
        timestamp = epoch + dt.timedelta(seconds=round(serial * 86400))
        original_times.append(timestamp)
        if timestamp in by_time:
            duplicate_count += 1
            conflicting_duplicates += by_time[timestamp] != steam
            continue  # deterministic policy: retain the first source row
        by_time[timestamp] = steam
    rows, gaps = [], []
    segment = 0
    previous_time = None
    for timestamp, steam in sorted(by_time.items()):
        if previous_time is not None:
            interval = int((timestamp - previous_time).total_seconds())
            if interval != 900:
                segment += 1
                gaps.append({"after": previous_time.isoformat(), "before": timestamp.isoformat(), "seconds": interval})
        rows.append({"time": timestamp.isoformat(), "steam_klb_h": steam, "segment_id": segment})
        previous_time = timestamp
    if len(source_rows) - 4 != 25972 or not rows:
        raise ValueError("Unexpected Cogen sample count")
    days = collections.Counter(t.date() for t in original_times)
    day_keys = list(days)
    metadata = base_metadata(source)
    metadata.update({
        "row_count": len(rows), "raw_row_count": len(source_rows) - 4,
        "source_named_field_count": len(source_rows[3]),
        "sampling_interval_s": 900, "timezone": None,
        "time_semantics": "Source Excel local wall-clock timestamps; timezone unspecified, not relabeled UTC",
        "units": {"time": "source-local ISO-8601", "steam_klb_h": "klb/h", "segment_id": "identifier"},
        "field_mapping": {"time": {"source_tag": "Timestamp", "column": "A"}, "steam_klb_h": {"source_tag": "Target Process Steam", "column": "C", "description": "Target process-steam demand, not independently verified metered consumption"}},
        "quality": {"original_time_axis": temporal_profile(original_times, 900), "removed_duplicate_rows": duplicate_count, "conflicting_duplicate_targets": conflicting_duplicates, "dropped_invalid_rows": invalid_rows, "remaining_missing_values": 0, "remaining_duplicate_timestamps": 0, "segments": segment + 1, "gaps": gaps, "original_calendar_days": len(days), "original_96_record_days_excluding_edges": sum(days[k] == 96 for k in day_keys[1:-1]), "steam_min_klb_h": min(by_time.values()), "steam_max_klb_h": max(by_time.values())},
        "processing": ["Read only XLSX ZIP/XML; did not execute spreadsheet formulas or downloaded Python", "Converted numeric Excel dates with 1899-12-30 epoch, rounded to seconds", "Kept first source occurrence at duplicate timestamp", "Sorted chronologically", "Kept real gaps without interpolation; new segment_id after every non-900-second interval"],
        "limitations": ["Anonymous combined-cycle cogeneration plant; not the Zhejiang boiler or an ordinary industrial multi-boiler plant", "Target process steam is a target series, not demonstrated end-user metered consumption", "Other original workbook fields can be derived/calculated; only the documented target series is imported", "Forecast windows must not cross segment boundaries", "Cogen-specific noncommercial/share-alike license applies, rather than relying on the repository's broader license"],
    })
    return {"metadata": metadata, "rows": rows}


def verify_existing(manifest: dict) -> None:
    if not manifest:
        raise FileNotFoundError("No public data manifest exists")
    for record in [f for s in manifest["sources"] for f in s["files"]] + manifest["processed_files"]:
        path = ROOT / record["path"]
        data = path.read_bytes()
        if len(data) != record["bytes"] or sha256(data) != record["sha256"]:
            raise ValueError(f"Integrity mismatch: {record['path']}")
    for record in manifest["processed_files"]:
        payload = read_json(ROOT / record["path"])
        if len(payload["rows"]) != payload["metadata"]["row_count"]:
            raise ValueError(f"Row-count mismatch: {record['path']}")
        if payload["metadata"]["source_id"] != record["source_id"]:
            raise ValueError(f"Source mismatch: {record['path']}")
    print("All raw and processed hashes, sizes, source IDs and row counts verified.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Rebuild only from preserved local raw files")
    parser.add_argument("--restore", action="store_true", help="Restore files against the existing manifest without changing it")
    parser.add_argument("--verify-only", action="store_true", help="Verify all saved file hashes without downloads or writes")
    args = parser.parse_args()
    previous = read_json(MANIFEST) if MANIFEST.exists() else {}
    if args.verify_only:
        verify_existing(previous)
        return
    if args.restore and not previous:
        parser.error("--restore requires the original public data manifest")
    sources = acquire_raw(args.offline, previous)
    builders = [(prepare_boiler, "boiler_history.json"), (prepare_steamgen, "steamgen.json"), (prepare_demand, "demand_history.json")]
    processed_files = []
    for source, (builder, filename) in zip(sources, builders):
        payload = builder(source)
        relative_path = "data/processed/" + filename
        path = ROOT / relative_path
        write_json(path, payload)
        raw = path.read_bytes()
        processed_files.append({"path": relative_path, "source_id": source["source_id"], "bytes": len(raw), "sha256": sha256(raw), "row_count": payload["metadata"]["row_count"]})
        print(f"Prepared {filename}: {payload['metadata']['row_count']:,} rows ({len(raw):,} bytes)")
    if args.restore:
        verify_existing(previous)
        return
    write_json(MANIFEST, {"schema_version": 1, "project": "Industrial Boiler Intelligent Optimization Course Prototype", "prepared_at_utc": utc_now(), "pipeline": "scripts/prepare_public_data.py", "provenance_note": "Public data downloaded under user authorization. Sources are separate physical/simulated systems; they are never merged as one real plant.", "sources": sources, "processed_files": processed_files}, pretty=True)
    verify_existing(read_json(MANIFEST))


if __name__ == "__main__":
    main()
