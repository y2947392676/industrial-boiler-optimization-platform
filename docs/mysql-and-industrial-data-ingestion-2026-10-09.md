# Mysql and industrial data ingestion

Implementation date: 2026-10-09. MySQL is currently used on this platform 8.4. 11 MySQL is still available. http://127.0.0.1:8000.

## Completed

- Creates an independent business library `boiler_platform` and an application number; MySQL root is not applied. The administrator password was not written in the project file at initialization.
- Connection configuration saves on restricted access rights for files in this machine `.local/database.json`, do not enter the code or deliver the package. `.local/database.mysql.json` (a) Be a pre-configuration for the same business connection; `.local/database.verify.json` Use another account number and a special authentication library.
- Original 21 experiments and worker status have been relocated; original `backend/db.sqlite3`, migration snapshots and original sequencing records remain in place. The original library has no account number, task or review records that can be moved and is not lost.
- Open history is managed separately from in situ sources.
- Zhejiang Chemical Plant has imported a single coal-fired boiler. 86, 400 A moment of history. 10 A spot. All right. 864, 000 bar observations; of which 863, 970 It's worth it. 30 The strip is missing.
- New database status, source/point/number of observations, curves, original time, mass tags, continuous log-over pages on the data pages; support for CERO and mobile phones.
- On-site HTTP bulk collection receiver, source-specific tokens, requests for verification, services and stylium, etc.; no field equipment has been connected and no OPC UA/Modbus driver has been added.
- MySQL logical backup, restoration, health check and worker lock fit; original SQLite isolation test path is maintained.

## How to use

1. Ensures that Windows services `MySQL84` are running; installed services are managed by Windows, and the platform starter does not reload or modify MySQL services.
2. Use the original shortcut, or run `Start-Demo.ps1`.
3. Opens the Open Data Database and In situ Access to View Library Data, selects the location. Here you can read the observations from MySQL.
4. The following open research data browsers and existing offline prediction/control experiments maintain their respective data and validation ranges. This time, open coal furnace data are not bound to a real-time reading of the 3D Zips model, nor are they retrained or declared to deploy online forecasts accordingly.

This open data is re-published in the archived original, re-connected to check the publishers and original papers, and does not falsely add new access to the target plant data. [ Source of industrial data](industrial-data-sources-2026-10-09.md). Only units exporting steam temperature have been identified, the rest 9 Unit unknown; original time zone not available, database maintained `raw_time/sample_index`, `observed_at` is empty. Original missing is NULL, `good` indicates only that there is a value.

## Field interface

Receive Path as `POST /api/industrial/ingest/<source_key>/`. Every field source uses independent Bearer tokens, most of them 1, 000 Article/approval and 256 KiB; repeating the same text with the same key does not create duplicate observations. Site time must have a time zone, the points must be pre-configured, and the source token cannot be written across sources. The field data is only read to a valid login account; the browser session is not a substitute for collecting the token.

Press [ Description of industrial data interface](industrial-data-api.md) and [ Unactivated Field Template](live_source.example.json) At this stage, the service is still bound to the master machine.

## Configure Selection and Authentication

- Reads `.local/database.json` by default; when you clearly configure MySQL, failure to connect will be reported wrong and will not quietly return to SQLite.
- `BOILER_DB_CONFIG` specifies another private connection configuration.
- `BOILER_DATABASE_PATH` has higher priority and is dedicated to SQLite isolation test/visibility retreat.
- IDE's default run-in-entry clears the filters, using the project default configuration; double-clicking on the shortcuts remains the same.

MySQL complete backend check must specify an independent authentication configuration:

```powershell
$env:BOILER_DB_CONFIG = Join-Path $PWD '.local/database.verify.json'
try {
    .\.venv\Scripts\python.exe backend/manage.py test api jobs operations reviews industrial --noinput
} finally {
    Remove-Item Env:BOILER_DB_CONFIG -ErrorAction SilentlyContinue
}
```

This account is used only for the project validation library, and the tester creates/ removes `test_boiler_platform`. Do not let multiple testers use it at the same time. `pnpm --dir frontend test` The SQLite path, which it created, is still being used and is included in the industrial test; this command is not MySQL compatible evidence.

Open data duplicate import and full read-only check:

```powershell
.\.venv\Scripts\python.exe backend/manage.py import_industrial_data data/public_ingestion/zhejiang_boiler_2025/manifest.json
.\.venv\Scripts\python.exe scripts/verify_industrial_database.py
```

## This round of evidence.

- MySQL Full Backend **168 test passed**, including industrial collection, account number/authorities, experiments, tasks, setting, review and actual backup restoration links. Log:mysql-backend-tests.log (local project archive).
- New interface. 17 The line SQLite test and the old run-up SQLite feature are also passed; the full set of MySQL and the old SQLite test cannot be replaced.
- 864, 000 All strip observations with SHA 256 CSV-by-line comparison after validation, value, sample, original time, mass fully consistent with NULL, value difference 0;repeat import still has only one import batch. Evidence:industrial-import-verification.json (local project archive).
- 21 Old experiments maintain ID, structure, non-floating point values and relationships. MySQL native JSON does not exceed part of the value when double-precision numbers are returned to text 2 IEE -754 The difference between the lowest valid bits; this is not referred to as bytes, and the original SQLite and export originals are retained in their entirety.migration-verification.json (local project archive).
- Front-end type check and build pass; China and Russia check through physical browsers at 1440 and 375 pixel width, containing MySQL status, spot selection, back-to-back page and page no horizontal spill; no browser script error:ui-validation.json (local project archive)The screenshot is at `docs/assets/mysql-2026-10-09/`.
- Generated by main library switching 93 MySQL backup for MB `backups/boiler-mysql-20261009T165650-4795b093.sql`. The document has been verified and does not pretend that this complete backup has been restored; the real round-trip test of the restoration tool was completed in the independent MySQL test library. See the operation. [MySQL Backup Statement](mysql-backups.md).

The database and reception interface is operational and does not mean that the plant site has completed a connection, data tagging, online prediction, anomaly algorithm, DeepSeek analysis, or mobile phone alert.
