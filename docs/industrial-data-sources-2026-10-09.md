# Industrial data sources

October 9, 2026

The data package uses public historical measurements from one coal-fired boiler at a chemical plant in Zhejiang. The archived ZIP provides traceable measurement points and observations for the database. The project rechecked the paper and the publisher's Figshare metadata on October 9 using the existing local ZIP. The measurements are from the public source's plant.

Files for this round include the [import manifest](../data/public_ingestion/zhejiang_boiler_2025/manifest.json), [preparation script](../data/public_ingestion/prepare_zhejiang.py), [read-only verification notebook](../data/public_ingestion/quality_checks.ipynb), [quality report](../data/public_ingestion/zhejiang_boiler_2025/quality_report.json), and [file checksums](../sources/industrial_data_manifest_2026-10-09.json). This note covers package preparation and verification. The database migration records show whether and when it was imported.

## Provenance and license

The [Scientific Data paper](https://www.nature.com/articles/s41597-025-05096-4) identifies the data as an export from the boiler's DCS. The [Figshare dataset](https://springernature.figshare.com/articles/dataset/28868849) and [publisher API](https://api.figshare.com/v2/articles/28868849) provide the ZIP, checksums, and CC0 license. The downloaded API metadata snapshot matched the SHA256 of the October 1 archive. The ZIP matched the publisher's byte count and MD5 as well as the SHA256 in the original project manifest.

The project uses the CSV with missing values from `xinan_uncompleted_data.csv.zip`. It retains missing values and excludes the author's imputed and generated data. The data is released under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). Credit the authors, the paper, and dataset DOI `10.6084/m9.figshare.28868849`.

## Data granularity and checks

| Item | Result | Handling |
|---|---|---|
| Equipment | One coal-fired boiler | Separate asset `zhejiang_coal_boiler_01` |
| Original dimensions | 86,400 time steps and 30 variables | Select 10 measurement points with documented mappings |
| Long-format import | 864,000 observations and 47,228,642 bytes | Ten rows per original time step |
| Time range | 2022-03-27 14:28:54 to 2022-04-01 14:28:49 | Preserve original timestamp strings |
| Sampling interval | All 86,399 adjacent intervals are five seconds | Preserve source order and sampling |
| Timestamp uniqueness | No duplicates or reversals | Identify observations by source tag and zero-based `sample_index` |
| Time zone | Unspecified | Leave `observed_at` empty |
| Missing data | 30 attemperator-water-flow points, or 0.03472% of that tag. The other selected fields are complete. | Set `value=NULL, quality=missing` |
| Present values | 863,970 | `quality=good` means a parseable numeric value is present |
| Engineering units | The outlet steam temperature is `degC`. Nine other units are unverified. | Use `unknown` for the remaining units |
| Export checks | Compared all selected values to the historical JSON and checked CSV identity, missing values, and timestamps | Passed |

The tags cover outlet steam temperature and pressure, left drum pressure, main steam flow, primary and secondary air flow, left and right flue-gas oxygen, the attemperator control valve, and attemperator water flow. The manifest preserves the original tag mappings.

The two attemperator-water-flow gaps cover zero-based indices 11442–11469 (28 values) and 45670–45671 (two values). Treat these intervals as missing data. A calendar-time join to UTC plant observations requires a verified source time zone.

## Scope

- Use the dataset to verify ingestion, missing-value preservation, historical reads, and tag management, or for separate offline forecasting studies.
- Treat the measurements as one source asset. Models of the target plant, the Russian ДКВр boiler, and a multi-boiler facility require their own data.
- `good` and `missing` are data quality flags. Claims about anomaly-detection accuracy and energy savings require field-verified labels and measurements.
- Use values with unverified units only in their source scale. Verify units before calculating physical quantities such as fuel consumption, boiler efficiency, feedwater temperature, or plant steam output.
- DaISy SteamGen is a simulation benchmark. The SustainGym Cogen series records operating targets under a separate noncommercial license. The project keeps both as independent research sources.

## Reproduction

From the project root:

```powershell
.\.venv\Scripts\python.exe data/public_ingestion/prepare_zhejiang.py
```

The script reads the existing original files and metadata snapshot, verifies their hashes, then rebuilds the CSV, manifest, and quality report. It runs offline and leaves the original files and the database untouched. The CSV checksum is reproducible. The quality report's check time and its checksum reflect the latest run.

CSV SHA256: `93861aa12bc4f0b204f6254d53af583a362bb68751ca9ead4b16b253afb418b2`.

For actual plant ingestion, create a separate `live` source and map the real assets and tags. Supply each observation's time zone and source quality code. See the [industrial data API guide](industrial-data-api.md).
