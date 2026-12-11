# Equipment warning API

Update: 2026-10-09. This paper describes the actual realization of the project, which does not represent on-site acceptance or failure diagnostic certification.

## Functions and nature of data

The early warning is regularly read by the independent monitoring process of new observations in MySQL, generating events according to the configured rules.

- `missing`: The source is clearly marked as missing and the value is empty; effective follow-up observations support recovery.
- `above`/`below` exceeds the upper and lower limit of the administrator's configuration; continuous sample numbers and independent recovery thresholds can be set to reduce the repetition of early warning triggered by short-term fluctuations.
- `stale`: For in situ sources only, no new data are available by the time of observation. Overtime for seconds, the number of consecutive times must be 1.

The early warning of disclosure of industrial history is a historical review. `scope=historical`;the simulation record is `simulated` It's a live connection. `live`. The history record is original `sample_index` / `raw_time`, there is no known time zone without making up for absolute time. `detected_at` 、 `recovered_at` It's platform processing time. The real view is here. `trigger_position` 、 `recovered_position`.

None of the missing, overstretched, communication time-outs can independently prove the damage to the equipment. The possible causes and verification steps in the details are static alerts, `diagnosis_confirmed=false`; the system does not impersonate these signals as large models. There is currently no mobile phone delivery, automatic stoppage, or real device control.

## Permissions and Status

Visitors can only search for open history and simulation sources; log-ins and valid accounts can search for site sources. Field events cannot be accessed via ID by bypassing access, and visitors are not included in the site records. The administrator's configuration rules; operators and administrators confirm and write notes. Browser writing must use session and CSRF tokens and not accept the Bearer token replacement for collecting interfaces.

Anomalous conditions and artificial confirmation are two separate states:

| `condition_active` | `acknowledged` | `status` | Meaning |
|---|---|---|---|
| true | false | `active_unacknowledged` | The anomaly is still pending. It has not been confirmed. |
| true | true | `active_acknowledged` | The anomaly's still there. We've been checked. |
| false | false | `cleared_unacknowledged` | Data support restored, not confirmed |
| false | true | `cleared_acknowledged` | Data supported recovery, confirmed |

The manual interfaces are identified and noted only, and the equipment is not manually marked for restoration operations. The restoration is supported by new observations and records are maintained.

## Query Interface

Basic path `/api/alerts/`

| Method and Path | Result |
|---|---|
| `GET summary/` | Quantity, rules, directory of visible sources/equipment/points, privileges, recent check times, monitoring of the heartbeat of services |
| `GET rules/` | Regular Page Break |
| `GET episodes/` | Early warning incident break |
| `GET episodes/<id>/` | Details of single events, recommendations for static verification and recent records of the processing of 200 |

Rule and Event List Accept `limit` (Default 50, 1 – 200)、 `offset` (Default 0 Max 1, 000, 000 ); return `{rules|episodes: [], total, limit, offset}`. Details of the event are passed `actions_total` Description of the total amount of records processed, `actions` For the nearest 200 bar, in chronological order.

Joint screening: `source` 、 `asset` 、 `point` (All are key); `scope=history|live|all`; `severity=warning|critical` There you go. `history` This includes public measurements of history and simulation records, which are still clearly distinguished from return events. `condition_active=true|false` 、 `acknowledged=true|false` 、 `status`;rule support `enabled=true|false`. Illegal parameter returns 400.

For example:

```text
/api/alerts/episodes/?scope=live&asset=boiler-a&condition_active=true&limit=50
/api/alerts/summary/?source=public-boiler
```

`summary` It's... `counts` and `scopes` Based on visible data and screening conditions; for visitors `scopes.live=null`. `sources/assets/points` is a visible directory without an order to collect it. The device directory is the largest 2, 000 Maximum number of points 5, 000 item. The size of the equipment for the current project is much below this limit; the larger size needs to be extended to a separate directory page break interface.

`monitor.status` Yes. `ready` 、 `degraded` or `unavailable`;heart beats more than 15 The second or database identity mismatch is not considered available. `last_evaluated_at` This is the time of the physical inspection. This is not the latest sampling time for the equipment.

Sequenced field contains `id/revision/name/description` 、 `source_key/source_name/source_nature` 、 `asset_key/asset_name` 、 `point_key/point_name/unit` 、 `kind/severity/threshold/clear_threshold/min_consecutive/enabled` 、 `last_processed_id/last_evaluated_at/definition_locked` and create an update.

Sequence of events includes the above-mentioned location fields, `rule_id/rule_name/kind/severity/scope`, Double Status and `revision` 、 `trigger_position/last_position/recovered_position` 、 `trigger_value/peak_value` 、 `evidence` 、 `location_snapshot/rule_snapshot` and platform processing time. The name, level and conditions of the rules are explained in a snapshot at the time of the incident and the old records are not rewritten by subsequent changes to the rules.

## Administrator creates, changes rules

 `POST rules/` Example (must be replaced with the configured source and point; the following threshold values are only examples requested, not boiler safety limits):

```json
{
  "name": "测点上限核查",
  "source_key": "configured-source",
  "point_key": "configured-point",
  "kind": "above",
  "severity": "warning",
  "threshold": 10,
  "clear_threshold": 9.5,
  "min_consecutive": 3,
  "enabled": true,
  "description": "经现场审核后填写阈值依据与单位"
}
```

Unknown fields, non-limited values, Boolean values, empty names, illegal rules and restoration thresholds are rejected. `missing` No numerical threshold set; `stale` Positive number `threshold` The process limit is not set automatically when the source unit is unknown.

`POST rules/<id>/` To partially update, must include `expected_revision`. Returns the current rule; and sends changes or old version requests return 409. Once the rules are running (the time of inspection, the location or event to be processed), the source/point, type, threshold, recovery threshold, number of consecutive periods cannot be modified and returns `rule_definition_locked`; New rules are needed. Name, description, level of severity and enabler can be modified; the snapshot of an existing event remains unchanged.

The new rule starts with an incremental check of the data already stored at the site, creating a historical record; the new version of the rule does not cover the events of the old rule. The processing cursor of each rule is kept in the database, monitoring continues after restarting, and repeat checks do not create the same event again.

## Operator confirm and comment

`POST episodes/<id>/actions/`:

```json
{"action":"acknowledge","note":"已查看，正在核查采集链路","expected_revision":1}
```

or `action="note"` At this point, `note` Always. Most comments 2, 000 character. Successfully returns full event details, version increments; version conflicts, double confirmed return 409. Events that do not exist or do not have access to return 404. Confirms and notes the operator, the time, and writes in the Platform Audit Log. The operation does not change `condition_active`.

## Portability and Authentication

The independent process `run_alert_monitor` reads new data in sequence every round, without waiting for a simulation mission to be completed. The data source or rule suspends the check and does not delete the early warning. Late observations are kept in the original data sheet, but do not call back the current event status; cumulative skips are kept in the rule record.

Automation tests of interfaces cover on-site segregation of visitors, aggregation without leakage, roles and CSRFs, cross-source relationships, illegal/too big input, page-by-page screening, version conflicts, definitional protection of operational rules, snapshot retention, and confirmation does not represent restoration.

Recoverable independent process alignment: implement `./.venv/Scripts/python.exe scripts/alerts-live-smoke.py` in the project root directory. Scripts use temporary SQLite, random test certificates and composite observations, do not listen to web portals and do not read official database configurations. It conducts the opening, collection and validation of physical HTTP views and intermediates, initiates a genuine independent monitoring process to verify that continuous excess triggers, confirmations remain irregular, restore thresholds, no new data overtime and anonymous on-site isolation, after which the sub-processes are stopped and the database and log files are closed.

Save this result in `docs/research/2026-10-09/alerts/live-smoke.json` : 15 The inspection passed, 6 Bar synthesis observations, generation only 1 Threshold event. This evidence validates that the back-office continues to process the link, which is not equal to a real device connection or MySQL pressure test.

## Reference Design Basis

- [ThingsBoard Official Alarms Document](https://thingsboard.io/docs/user-guide/alarms/)The distinction is maintained in order to avoid the miswriting of “reading” as “equipment has been restored”.
- [ThingsBoard Official Alarm Rules Document](https://thingsboard.io/docs/user-guide/alarm-rules/)The project uses a definitive threshold, a continuous sample and a recovery threshold, without copying its full rule engine or claiming to meet an industrial safety certification.

Date of visit: 2026-10-09. This is a framework reference and the project does not connect ThingsBoard external service.
