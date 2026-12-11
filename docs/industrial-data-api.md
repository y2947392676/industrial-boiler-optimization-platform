# Industrial data API

Implementation date: 2026-10-09. The `industrial` Django app imports public historical data and provides a separate interface for live plant observations. Its data mappings are separate from the original boiler parameters and 3D bindings.

## Data Model

| Table | Purpose |
|---|---|
| `industrial_datasource` | Source name, nature, original web site, permission, description of time/unit, enablement, collection of token hash |
| `industrial_asset` | Equipment files belonging to one source |
| `industrial_measurementpoint` | Device point, name, unit, description; point key is the only source |
| `industrial_observation` | Values, quality, original time, reliable time zone time or sample serial number, time of receipt, import batch |
| `industrial_importbatch` | SHA256, request SHA256, receipt and addition |

Source nature: `public_measured` It's open industry. `simulated` It's a simulation. `live` It's the source of the configuration for on-site access. `live` The equipment does not in itself prove to be online, but only if data are actually received to support the receiving link.

`observed_at` Must be the real measurement time of the time zone; keep NULL while the time zone is unknown, save `raw_time` and `sample_index`. `received_at` It is the time of receipt of the system and cannot be a substitute for the time of measurement. `quality=good` Only means that the source has given decomposition values, which does not mean that the sensor has been calibrated, the boiler is safe or no anomalies have occurred. `missing` Corresponds to NULL, cannot be supplemented 0. `uncertain` 、 `bad` Records from sources that have numerical but of poor quality may be kept.

## Open history data import

Current standardized list: `data/public_ingestion/zhejiang_boiler_2025/manifest.json`. Its CSV maintains SHA256 and its original public files are recorded in the list with source data and limitations. Unidentified units in publicly available information are `unknown` and are not subject to unauthorized conversion.

```powershell
.\.venv\Scripts\python.exe backend/manage.py import_industrial_data data/public_ingestion/zhejiang_boiler_2025/manifest.json
```

Command to verify CSV files according to list SHA 256, create sources, devices, stations and batches within a single service, per 1, 000 bar in rows. Whole batch failed to roll back; same list reruns back `replayed=true`. The old values of the same point and time/sampling serial numbers do not allow to be covered by another batch silently. The progress shown in the import does not represent a submission.

The list includes `source`, `assets`, `points`, `observations`. `observations` is `{"path":"observations.csv","format":"csv","sha256":"...","rows":864000}`, directory of the relative list of paths.CSV is listed as `point_key,sample_index,observed_at,value,quality,raw_time`; Values and time gaps are processed as missing, and missing values must be marked at `missing`. Importing CLI does not accept `live` source.

## Query API

| Method and Path | Parameters/Return |
|---|---|
| `GET /api/industrial/sources/` | `sources` Source list, equipment/points/observations; `database.vendor` is the current real database engine and does not return passwords, user names or addresses |
| `GET /api/industrial/points/?source=来源key` | `points`, each of which is key, name, unit, description, aset_key, source_key |
| `GET /api/industrial/observations/?source=来源key&point=测点key&limit=200&offset=0` | `observations`, total, limit, offset, unit;summary includes count, missing,min, max |

Query Stable by Library ID, supports infset break, limit range 1 – 1000. Count and min/max for all records of this point, numeric aggregation excludes NULL. When the source file has no time zone, observation log time is kept NULL and the client should show `raw_time`, do not apply the browser time zone. Open history/fiction sources can be read in existing visitor mode; live `live` The source and measurement allows only valid login accounts to be read. Writing the token does not provide access.

## On-site collection interface

The on-site gateway is responsible for converting PLC, OPC UA, Modbus, historical library or other collection system data to the HTTP request described below. This round has been achieved and tested for the recipient, has not yet connected to the real PLC and does not claim to have an OPC UA/Modbus drive.

1. Copy and modify `docs/live_source.example.json` by physical device, confirm the stations, units, pressure/tables and source time zones. The document is only an example of inactivity.
2. Local administrator configures the source and generates the source-specific tokens:

```powershell
.\.venv\Scripts\python.exe backend/manage.py configure_industrial_source docs/live_source.example.json --token-output .local/factory-gateway.token
```

Commands to save only SHA256 in the database. The tokens write new local files and do not print tokens. The file should not be submitted to the version library, placed in the list of metadata or chat content. Windows file visibility is also controlled by parent directory ACL; On-site deployments should provide access to the gateway account in a separate arrangement. If you have a token to replace, add `--rotate-token` and provide a new output file name; The old token will expire immediately. The source can be maintained by the administrator setting `enabled` as false to stop receiving. The current source management portal is CLI and does not provide an unacknowledged configuration for HTTP API.

3. Gateway sent:

```http
POST /api/industrial/ingest/factory-gateway/
Content-Type: application/json
Authorization: Bearer <从本地私密文件读取的令牌>
Idempotency-Key: gateway-20261009-sequence-000001
```

```json
{
  "records": [
    {
      "point_key": "steam-pressure",
      "asset_key": "boiler-01",
      "observed_at": "2026-10-09T15:00:00+03:00",
      "value": 8.2,
      "quality": "good"
    }
  ]
}
```

The above values are only examples of interfaces, not industry. Time can be UTC `Z` or explicitly offsets, must come from actual collection; no time-zone time or longer than the current server time is accepted 5 The minutes' future value. `sample_index` Optional, but always required by field sources `observed_at`. Maximum batch 1, 000 Article. Maximum number of requests 256 KiB; A limited number must be sent and NAN/Infinity, Boolean, numeric string and unknown point not accepted. `asset_key` / `source_key` It must be consistent with the equipment and source.

First successful return HTTP 201, in `batch_id` 、 `rows_received` 、 `rows_created` 、 `duplicates` 、 `payload_sha256` 、 `replayed=false`. The same Idempotency-Key and the same content return HTTP 200 、 `replayed=true`;same or same time variable returns 409, the data will not be covered. 400 This is a data validation error. 401 As the source certificate is invalid/not enabled, 413 For the request to be too large. The gateway maintains a local buffer for the failure, the network fails to retest the original key and content, and then confirms the transmission when it is received successfully.

This interface recognizes only the source-specific Bearer and does not accept the replacement of the browser administrator's session; the only machine interface bypasses the browser CSRF, and the remaining platforms continue to require original account privileges and CSRF for writing interfaces. The token of one source cannot write other sources. On-site multi-machine deployment requires the configuration of HTTPS, access range, inter-lock synchronization and key safekeeping at the deployment stage; the current wheel remains in local service range.

## Validation and Borders

 `python backend/manage.py test industrial` Verifys source tokens, messages are not a substitute for tokens, CSRF boundaries, source isolation, data type, time, quality, request size, conflict, whole rolls, page-segregation, anonymous live reading protection, SHA256, unknown time zone reservation and token file generation. Specialized testing database configurations must be used, and operational databases cannot be used as a testing library.

This interface completes data repository and reading. Data cleansing strategies, equipment calibration, on-site tags, real-time forecasting services, anomaly models, mobile alarms, break-line caches at the collection gateway and factory acceptances still need to be verified individually, and not considered complete because open plant records are available in the database.
