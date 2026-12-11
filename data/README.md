# Public data and reproducible processing

This folder holds the public data the prototype actually uses. The three datasets come from different equipment or models. **They do not represent one real plant and are not combined into a single multi-boiler site dataset.**

| File | Nature of the source | Processed size | Use |
| --- | --- | --- | --- |
| `processed/boiler_history.json` | Real historical measurements of one coal-fired boiler at a chemical plant in Zhejiang | 86,400 rows, 5 s interval | Real historical display; validation of process-variable forecasting |
| `processed/steamgen.json` | KU Leuven DaISy steam generator simulation benchmark | 9,600 rows, 3 s interval | Input-output dynamic identification; not a ready-made simulator that responds to new actions |
| `processed/demand_history.json` | SustainGym cogeneration process-steam target series | 25,958 rows, usually 15 min interval, 12 continuous segments | Steam demand forecasting; not confirmed end-use consumption measurements |

Download links, licences, byte counts and SHA256 hashes of the original files are in `../sources/public_data_manifest.json`. In the GitHub version, the DaISy raw data and its processed output are restored locally with `scripts/prepare_public_data.py --restore`. The processing scripts use only the Python standard library and never execute downloaded Python, pickle, ONNX or Excel formulas.

## Running

From the project root:

```powershell
python scripts/prepare_public_data.py
python scripts/prepare_public_data.py --offline
python scripts/prepare_public_data.py --verify-only
```

The first run downloads and checks the original files. Later runs reuse the originals, verify the existing hashes and never overwrite the originals. `--offline` rebuilds from the local originals; `--verify-only` only checks the hash, size, source identifier and row count of every raw and processed file. Rebuilding the processed JSON offline reproduces the same SHA256.

## Data conventions

Every processed file has the structure `{ "metadata": {...}, "rows": [...] }`. `metadata` contains the source, nature of the data, field mapping, units, sampling period, quality checks, processing rules and limitations.

- Zhejiang data: only the outlet steam temperature, which the paper states explicitly, is labelled `degC`. Units not confirmed by the source, such as pressure and flow, are `null` and must not be converted to MPa, t/h or percentages on assumption. `TE_8303` is the air temperature at the primary-air preheater outlet, not the feedwater temperature. Missing values stay `null`; among the selected fields, desuperheating water flow has 30 missing values and the others have none. The authors' imputed values are not used.
- SteamGen: pressure in psi, steam flow in kg/s, oxygen in percent; fuel and air are the normalised inputs of the source file. The units of the water-level output and the load disturbance are not stated and are left unknown. The time column is elapsed simulation seconds and must not be turned into calendar timestamps.
- Cogen: `steam_klb_h` corresponds to `Target Process Steam`, in klb/h. The original table has 25,972 rows; 14 rows with duplicate timestamps (10 of them with conflicting targets) are removed by keeping the first occurrence in the file, and the rows are then sorted by time. The 11 time gaps are kept without interpolation, which gives 12 `segment_id` values. Training windows must not cross segments. The cleaned row count and the 253 complete days used in the paper come from different filtering rules; the metadata explains both.
- The original time zone of the two calendar time series is not stated, so the ISO strings carry no `Z` and no invented offset. The interface should show "source time zone unknown" and must not claim a conversion to UTC.

## Licences and attribution

- Zhejiang data: Figshare, CC0. The authors, paper DOI and data DOI are still kept for citation.
- DaISy: the website asks for citation; no standard CC or MIT licence has been confirmed, so unrestricted redistribution or commercial use must not be claimed.
- SustainGym Cogen: covered by the separate CC BY-NC-SA 4.0 licence for Cogen, not only by the broader licence of the repository as a whole. The original licence text is kept in `raw/cogen/LICENSE`.

These datasets demonstrate offline modelling under the stated sources and conditions. Real industrial energy savings, real-time closed-loop control and multi-boiler site performance still need independent validation.
