# Plant Integration Guide

Version: 2026-11-01 (phase 3). For the engineers connecting the platform to a boiler house, and for the plant's IT or automation staff. The commands, scripts and templates used in this guide are all in the project folder and have been verified end to end against local simulated devices (see `docs/research/2026-11-01/phase3/说明.md`). **They have not yet been run at a real plant.** Chinese original: [工厂接入指南.md](工厂接入指南.md).

## 1. Overall approach: read-only, bypass, shadow operation first

```text
DCS / PLC / OPC UA server ──(read-only)──> acquisition gateway ──HTTP batches──> platform ──> operator browser
     control network                      monitoring zone (separate computer or the platform server)
```

- **Read-only**: the gateway only reads data. Its code contains no call that writes to a PLC, DCS or OPC UA server, and it refuses to start if the configuration file contains any write-related field. This follows the idea of the NAMUR Open Architecture (NOA): a separate monitoring and optimization channel alongside the control system.
- **Bypass**: the platform is not part of any control loop, so a fault in it does not affect boiler operation. Its optimization results are recommendations only.
- **Shadow operation first**: at least 4 weeks of watching without acting. Only after the data has proved its value is the next step discussed (see section 6).

## 2. Preparing the tag mapping table

Template: [`docs/handbook/tag-mapping-template.csv`](tag-mapping-template.csv) (UTF-8; Chinese version: [测点映射模板.csv](测点映射模板.csv)). One row per measurement point:

| Column | Meaning | Example |
| --- | --- | --- |
| asset_key / asset_name / asset_kind | Equipment ID, name and type; must be identical on every row of the same equipment | boiler-1 / Boiler 1 / steam_boiler |
| point_key / point_name | Point ID (lower-case letters, digits, - and _) and display name | steam_flow / Main steam flow |
| unit | Unit, for example t/h, MPa, degC, %; leave empty if unknown and the platform records it as "not stated" | t/h |
| role | Role of the point, which determines the efficiency indicators that can be computed, for example o2, steam_flow, feedwater_flow, flue_gas_temperature, air_temperature | steam_flow |
| plant_part | The matching component of the 3D model, for example SteamOutlet, FlueOutlet, Burner | SteamOutlet |
| protocol / address | For opcua, the NodeId (such as `ns=2;s=Boiler1.SteamFlow`); for modbus, `hr:<register>` or `ir:<register>` (counting from 0); manual means not read through the gateway | opcua / ns=2;s=… |
| data_type | Modbus only: int16, uint16, int32, uint32, float32, float32_swapped | float32 |
| scale / offset | Conversion: actual value = raw value × scale + offset | 0.1 / 0 |
| low_limit / high_limit | Lower and upper limits for review, taken from the process procedures or the alarm setting list. **They are not safety interlock values** | 8.5 / 10.5 |

Preview first (nothing is written):

```powershell
.venv\Scripts\python.exe -X utf8 backend\manage.py import_tag_mapping mapping.csv --source-key plant-a --source-name "Plant A boiler house" --sampling-seconds 5 --fuel natural_gas --pressure-basis gauge
```

Resolve every entry under errors in the report. Warnings, such as "no unit", "no role" or "no limits", do not block the import. When everything is confirmed, add:

```powershell
--apply --token-output D:\gateway\token.txt --gateway-config D:\gateway\gateway.json --platform-url http://<platform address>:8000 --opcua-endpoint opc.tcp://<OPC server>:4840 --modbus-host <gateway IP> --modbus-port 502 --modbus-unit 1
```

`--apply` creates the site data source, equipment, points, roles and 3D mappings, and sets up missing-data, timeout (5 times the sampling period, at least 60 seconds) and limit rules for every point. It also produces two things:
- The gateway token, written only to the new file you specify; it is never displayed or logged.
- The gateway configuration.

The import writes to the production database, so back up first (`平台运维.cmd` → 4).

## 3. Installing and running the acquisition gateway

1. The gateway can run on the platform server or on a separate edge computer. It needs Python 3.13 and `tools/gateway/requirements.txt` (asyncua, pymodbus).
2. Do a single trial run first: `python tools\gateway\gateway.py --config D:\gateway\gateway.json --once`, then look at `gateway.state\status.json`.
3. For continuous operation, use a Windows scheduled task "At startup" or the plant's usual service manager, with the same command without `--once`.
4. How the gateway behaves:
   - All points read in one cycle share a single timestamp.
   - Points that cannot be read are reported as "missing".
   - Every reading is first written to the local queue `queue.sqlite3` and then sent in batches of at most 1,000 readings or 200 KB.
   - When the platform is unreachable, the gateway **keeps reading every cycle** and the readings go into the local queue; only the send attempts back off gradually (at most once every 60 seconds). After recovery the backlog is sent in the original order, and no batch is stored twice. (Corrected 2026-11-08: previously the gateway also slowed down its reading while the platform was unreachable, so readings were lost at the source; see the phase 9 notes.)
   - Data refused by the platform (for example for a point that does not exist) goes into the rejected table and does not block the data behind it.
   - status.json records the number of reads, readings sent, backlog, rejected readings, the latest error and the clock difference to the platform.
5. Clock: the platform refuses data timestamped more than 5 minutes in the future. Enable NTP time synchronisation on the gateway computer; `clock_skew_seconds` in status.json should stay within a few seconds.

## 4. Deployment and security

| Item | Recommendation |
| --- | --- |
| Where it runs | An industrial PC or server, not a personal laptop; with a UPS, and run "Stop boiler platform" before shutting down |
| Network zoning (following IEC 62443) | Put the platform and gateway in a separate monitoring zone; from the control network to the monitoring zone allow only read-only OPC UA or Modbus access; the office network may only reach the platform's web interface |
| OPC UA security | The site OPC UA server should give the gateway a read-only account only. The gateway supports certificate-based encryption (Basic256Sha256 and others, Sign or SignAndEncrypt) and user-name sign-in, see "OPC UA encryption and accounts" below; anonymous, unencrypted connections are only suitable for an isolated network segment |
| Platform | Disable the "temporary link" in plant mode; grant accounts the least privilege needed; back up every night and rehearse a restore every month (see the [Administrator handbook](administrator-handbook.md)) |
| Data volume | See section 5. With 300 points sampled every 5 seconds, the data volume has to be planned per year |

### OPC UA encryption and accounts (since 2026-11-08)

Add the following to the `opcua` section of `gateway.json` (fill in the actual paths):

```json
"opcua": {
  "endpoint": "opc.tcp://<server>:4840/",
  "username": "gateway_ro",
  "password_env": "GATEWAY_OPCUA_PASSWORD",
  "security": {"policy": "Basic256Sha256", "mode": "SignAndEncrypt",
               "certificate": "D:/gateway/gateway-cert.der", "private_key": "D:/gateway/gateway-key.pem",
               "server_certificate": "D:/gateway/server-cert.der", "application_uri": "urn:boiler-gateway"}
}
```

- The password is kept only in an environment variable (`GATEWAY_OPCUA_PASSWORD` in the example); the gateway refuses to start if `password` appears in the configuration file.
- Allowed policies: Basic256Sha256, Aes128_Sha256_RsaOaep, Aes256_Sha256_RsaPss; modes Sign or SignAndEncrypt. The gateway refuses to start if a certificate file does not exist.
- The administrator of the site OPC UA server has to add the gateway certificate to the trust list; the application URI of the certificate must match `application_uri`.
- Local test: with the simulated server offering only an encrypted endpoint and requiring a user name, anonymous connections are refused, the certificate plus the correct password reads data, and a wrong password is refused (`tools/gateway/test_gateway.py`). This has not yet been verified against a real site server.

## 5. Data volume and performance (load test results)

See section 3 of `docs/research/2026-11-01/phase3/说明.md`. On a temporary MySQL instance with 300 points sampled every 5 seconds, write throughput and query latency were measured, and the daily and yearly data volumes were projected from them. Keeping more than a year of raw data needs summary tables and a retention policy, or a switch to a time-series database; that is a decision for the person in charge.

## 6. Shadow operation pilot plan (4 weeks)

| Week | What to do | Criteria |
| --- | --- | --- |
| Week 1 | Connect and check the points: confirm unit, range, direction and 3D component one by one; after a few days of normal data accepted by the plant, calibrate the signal-shape detection with `calibrate_detectors --train-until …` (see section 7) | No errors in the mapping table; platform readings match the DCS screens (spot-check every point) |
| Weeks 2–3 | Watch without acting: compare platform alarms one by one with the DCS alarm records and shift logs; review the alarm quality panel every week | For every problem the platform finds, record how much earlier it was found and whether it was real; on average no more than 1 alarm per 10 minutes; availability ≥ 99% |
| Week 4 | Summary: which alarms are useful and which need tuning; compare the efficiency indicators with thermal test reports; record the optimization recommendations without executing them | A written assessment: what was detected, what was missed, how many false alarms, how large the indicator deviations are |

During the pilot the platform **sends no commands**, and all operation continues under the plant's existing procedures. Adopting optimization recommendations requires a separately agreed measurement and verification method and baseline.

## 7. Known limitations

- When `calibrate_detectors` is used on a site data source, add `--train-until <time with time zone>` to set the end of the clean data (by default the midpoint of the existing data is used). The data used for calibration must be normal operating data accepted by the plant.
- Efficiency indicators and related-point detection align data by timestamp: readings from the same gateway cycle are aligned automatically, and data from different gateways or cycles is never forced into pairs.
- The gateway supports only OPC UA (anonymous, or certificate encryption plus user name) and Modbus TCP holding and input registers; other protocols (such as S7 or IEC 104) need an extension. Modbus TCP itself has no encryption and may only be used on an isolated network segment.
