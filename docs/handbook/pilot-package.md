# Pilot Package (one-page summary for teachers or a plant)

Version: 2026-11-08. Chinese original: [试点材料包.md](试点材料包.md).

## What the platform is

A **read-only** operation monitoring and optimization advisory platform that sits alongside a boiler house. It acquires existing measurement points (OPC UA or Modbus TCP, read-only), checks data quality, detects anomalies, makes forecasts, computes operating indicators, recommends unit commitment and load allocation, and marks alarmed components on a 3D boiler house. Neither the platform nor the acquisition gateway has **any function that writes to equipment**; all operation is still carried out by people under the plant's procedures. The interface is available in Chinese, English and Russian, and one computer is enough to run it.

All current results come from public data and simulation and **have not yet been validated at the target plant**. That is exactly the question the pilot has to answer.

## What the plant needs to provide

| Item | Purpose | Format |
| --- | --- | --- |
| List of measurement points | Generates the platform and gateway configuration automatically | Fill in [`docs/handbook/tag-mapping-template.csv`](tag-mapping-template.csv): tag number, name, unit, range, boiler and component, protocol address, review limits |
| Read-only OPC UA or Modbus access | Data acquisition | For OPC UA, a read-only account with certificate encryption is recommended; Modbus only on an isolated network segment |
| Thermal test report for each boiler, or fuel flow measurement points | Efficiency curves, unit commitment optimization | Copy of the report, or the points |
| Minimum load, start/stop times and reserve requirements from the operating procedures | Constraints for unit commitment optimization | Plain text is enough |
| One computer in the monitoring zone | Runs the platform | Windows 10/11, see the [Installation guide](installation-guide.md) |

## 4 weeks of shadow operation

| Week | Content | Criteria |
| --- | --- | --- |
| Week 1 | Install, connect and check point by point; calibrate anomaly detection after collecting normal data | Readings match the DCS |
| Weeks 2–3 | Watch without acting: compare platform alarms one by one with DCS alarms and shift logs | Lead time, true and false alarms, on average no more than 1 alarm per 10 minutes, availability ≥ 99% |
| Week 4 | Written assessment: what was detected, what was missed, how many false alarms; compare efficiency indicators with test reports | The plant and the teacher decide whether to continue |

## Evidence available now (public data and simulation)

- Anomaly detection: on public boiler data, faults such as frozen values, missing data and sudden jumps are detected reliably, with about 1/20 of the false alarms of the old method; small drifts are not detected, and this is stated plainly.
- Forecasting: on the TUPRAS refinery boiler data, adding other points of the same boiler reduces the 12-step-ahead forecast error by 9%–31% compared with "keep the current value".
- Control: MPC clearly outperforms PI when the model is accurate; model mismatch is monitored, with automatic bumpless fallback to PI.
- Reliability: in 4.8 hours of continuous operation (simulated devices, temporary database), stopping the web service for 5 minutes lost no readings, and the backlog was sent within 45 seconds after recovery; limit alarms were raised in about 16 seconds on average; memory did not keep growing. A fresh installation into an empty folder takes about 2 minutes. See the phase 9 notes for details.
- Detailed material: the phase notes under `docs/research/2026-11-08/`.

## Risks and limitations

- Public data is not data from the target plant; results on site have to be judged by the pilot.
- Boiler efficiency needs flue-gas temperature and fuel quantity; without these points only some indicators can be given.
- The savings of optimization recommendations are model estimates. Calculating real savings needs fuel metering and a baseline agreed in advance.
