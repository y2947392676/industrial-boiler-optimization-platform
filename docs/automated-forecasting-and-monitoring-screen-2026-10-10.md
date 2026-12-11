# Automated forecasting and monitoring screen

2026-10-10 This round does not operate on-site equipment, issue an external site or send a mobile phone notification.

## Use

Double-click the desktop " Start the boiler platform " or run the root directory `Start-Demo.ps1`. The starter now manages the web page, computing, early warning monitoring, model training four services; closes the backstage of the browser and stops the platform four services.

- **Automated projection and abnormality**: View tasks, model comparisons, independent tests, future projections, recent inspections and history. Administrators can create, edit, suspend or request retrain. Set projected steps, check intervals, consecutive deviations; display corresponding lengths when sampling intervals are known.
- **Runs a visual screen**: selects the source and the point, view the device's matrix, the latest reading, the measuring and forecasting curve, the rule warning, predicting deviations, and the backstage state. Supports browsers to fully screen and return to the workstation. Russian, Chinese, desktops are full screen layouts, mobile phones are rolling vertically.
- The configuration changes the version check, the old model exits from the current configuration, and the history check stays. After a successful training, the future prediction of the new model can be generated even if no new observations are made; this calculation does not re-evaluate the anomalies of the old sample.

## Backstage Process

```mermaid
flowchart LR
  A[公开导入或现场 HTTP 接入] --> B[(MySQL 工业观测)]
  C[管理员配置测点预测任务] --> D[训练队列]
  B --> E[独立模型训练进程]
  D --> E
  E --> F[(模型版本与时间分块评价)]
  B --> G[独立后台监测]
  F --> G
  G --> H[(预测检查和偏差事件)]
  H --> I[预测工作页与工业大屏]
  B --> I
```

The window is divided into four sections of training, validation, calibration and testing over time. Models are selected by validation error, and reference segments are used for intervalidation and abnormality thresholds. Test segments are not used to select models or thresholds. Future predictions and judgement preservation models, original time/sampling locations, actual values, projections, deviations and thresholds are detailed. [ Models and abnormal methods](forecasting-models-and-anomaly-detection.md)、[ Interface description](automated-forecasting-api.md).

Monitoring progresses according to the coordinates of source data. The first public history review only examined the most recent 60 points in the test period, which did not mean that the entire history had been scanned; Thereafter, up to 100 additional samples per batch in sequence continue to be checked, without skipping the short-term anomalies of the back end of the transmission. The missing or non-continuous window does not calculate the deviation, nor does it automatically assume that the deviation has been restored. No new data are available to advance the projection starting point to the current clock; On-site overtime, advance time and model computation failure are shown separately.

## Current database and model results

The main bank has moved to a new table and has created three tasks for the Zhejiang Chemical Plant to make the boiler history publicly available: steam flow, steam pressure, steam temperature. Using the latest 2,400 samples (5-second sample, approximately 200-minute) for each mission, 12 steps (60-second) are projected, every 30-second check, with two successive deviations over the threshold. These settings are the initial configuration of the current round, which can be modified.

Each model has 277 available windows for independent testing, and MAE aggregates 12 projection steps; for the current three tasks, Ridge is selected by the validation section.

| Points | Select Model Test MAE | Continuous value test MAE | Units |
| --- | ---: | ---: | --- |
| Vapour flow. | 0.410894 | 0.330981 | Source not indicated |
| Vapour pressure. | 0.010291 | 0.012437 | Source not indicated |
| Vapour temperature | 0.123365 | 0.236805 | °C |

The flow of Ridge is worse than the continuation value in the later test period, so it cannot be claimed that all the sites are better predicted. Temperature ANN reaches the 150-time limit; the report retains a sequestering mark and does not declare a complete contraction. MySQL results snapshot (local project archive). These values are from the latest window of the individual publicly available device and cannot be extended to the performance assurance of the targeted plant.

The statistical deviation indicates that the new reading exceeds the empirical threshold of the model used, and the restoration indicates that the subsequent valid reading returns to the threshold; neither of these items has been identified as equipment failure or maintenance completed. No malfunctioning labels, no failure accuracy, recall rate or early warning periods are currently detected. The original pressure and flow units are not clear and no physical units are self-refilled.

## Large screen reference and data range

Reference is made to documents of the official interfaces of ThingsBoard SCADA, Siemens Performance Insight, Ignition Perspective and Grafana, using asset/point level, trend and event interface, fixed grid and full screen access. References (local project archive)Retains the web site and the design used in practice. The page was created for the project, using the space, contrast and response suggestions of the project's UI UX Pro Max skills.

The current screen displays one open device, 10 stations, and does not map these data to eight real online boilers in a three-dimensional boiler room. Unknown units, no model, no access, no quality or service are not clearly visible. Forecasting the use of false lines and areas of experience; historical sources are not marked on-site online. There are no random real-time readings or uncollected OE/production indicators.

## Validation of evidence and subsequent scope

Validation records are at `docs/research/2026-10-10/forecasting/`, summarized in Validate evidence (local project archive) 259 MySQL backend tests, 11 stand-alone processes and synthesis on-site input checks, 8 isolation administrator browsers, and all three-language desktop/cellular 15 group page checks pass; Vue type checks, front-end builders, four service start/stop and resource consistency checks pass. Actual intercepts are at `docs/assets/forecast-2026-10-10/`.

The real independent backstage process completed automatic training on synthesis field input, future predictions, triggers for new data deviations from HTTP and recovery tests; These tests use segregation SQLite, while primary business data and models are written in stand-alone MySQL. The administrator browser interacts with the isolation library. Check the main library interface for read-only. Four main platform services were stopped after validation, 8,000 ports were closed and three tasks and models were kept in MySQL; The re-use of the start-up portal will allow continued monitoring.

The current round is an automatic forecast, deviation judgement and screen. Production worksheets/plan shut-down background, model drift evaluation, DeepSeek evidence question and answer, mobile phone notification retesting, manual processing of predicting events, and equipment interfaces and acceptances at the target plant still need to be completed. The manual confirmation process for early warning of existing rules of procedure is maintained; the current automated recording of events and evidence does not pretend to have the same processing process in place.
