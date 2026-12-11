# Automated forecasting API

Interface prefix: `/api/forecasting/`. Browser uses existing login sessions. All writing operations verify CSRF; administrators can configure tasks and request training, and operators and read-only users can view data allowed by their permissions.

The interface is located by source, equipment, and location and does not map the public history of the single coal-fired boiler to the state of the DKVR plant.

## Access.

| Request | Purpose |
|---|---|
| `GET summary/` | Sources, points, task catalogues, operational profiles and permissions |
| `GET tasks/?source=KEY&point=KEY&limit=50&offset=0` | List forecast tasks by data source, equipment, or measurement point |
| `POST tasks/` | Create a forecast task |
| `GET tasks/{id}/` | Task configuration, current model report and recent check results |
| `POST tasks/{id}/` | Administrator update task, carry `expected_revision` |
| `POST tasks/{id}/train/` | Administrator requests independent backstage training to carry `expected_revision`, back to HTTP 202 |
| `GET runs/?task=ID` | Query check history |
| `GET episodes/?task=ID` | Query regular records of forecast deviations |
| `GET screen/?source=KEY&point=KEY` | Read-only industrial visual screenshots |

Tasks are disabled to stop checking and keep model, anomaly, and running records. Check history and model versions will not be adapted as the configuration is updated. The configuration changes for impact models will have to be retrained; old models will not be used for new projection lengths or windows.

Automatically place the corresponding version of the training in the stand-alone queue when creating a start-up task or updating the start-up task; Saves the configuration but does not queue when the source is suspended. Training does not block HTTP. The same version of the training has been queued or run, and repeats manual training back to HTTP 409 `training_already_queued`.

## Configure Fields

| Fields | Scope and meaning |
|---|---|
| `name` | 1-200 characters |
| `source_key`、`point_key` | Sources entered and their points; sites are not changed after the task is created |
| `enabled` | boolean value;suspension of evidence |
| `window_samples` | 240 – 12, 000, number of recent source samples trained to read, default 2, 400 |
| `lag_samples` | 3-60, number of historical samples per input, default 12 |
| `horizon_samples` | 1-60, Samples for Future Projections, Default 12 |
| `check_interval_seconds` | 5-86, 400, background check cycle, default 30 seconds |
| `retrain_interval_seconds` | 60–2,592,000, If you have new source data, you will be allowed to retrain at intervals. Default 86, 400 seconds |
| `min_consecutive` | 1/100, Unusual events after successive deviations exceed calibration thresholds, default 2 |
| `anomaly_quantile` | 0.9-0.999, Empirical fractions of absolute prediction of disability in independent calibration blocks, default 0.99 |

The training window must also meet `window_samples >= 6 × (lag_samples + horizon_samples + 10)` to maintain separate training, validation, calibration and testing segments.

For example, every single source is clear. 5 A sample of seconds, predictions. 12 A sample. 60 sec; if sampling spacing is unknown, only the number of samples is shown and the number of samples is not assumed to be in seconds.

```json
{
  "name": "蒸汽温度自动预测",
  "source_key": "zhejiang_boiler_2025",
  "point_key": "steam_temperature_c",
  "window_samples": 2400,
  "lag_samples": 12,
  "horizon_samples": 12,
  "check_interval_seconds": 30,
  "min_consecutive": 2,
  "anomaly_quantile": 0.99
}
```

Mission response is top-level task object, including `id` 、 `revision`, configuration, source nature, `train_status` 、 `latest_training` 、 `latest_model` and `latest_run`. Read an individual task extra return recent 20 individual `model_history` 、 `runs_total` and `latest_forecast_run` The latter is the record of the current model, the latest version of the current mission, with projections for the non-empty future; `latest_run` The state of up-to-date inspection is maintained at all times, even if the inspection is unpredictable. `GET runs/?task=ID&limit=20` Query for recent history check.

`train_status` Yes. `queued` 、 `running` 、 `succeeded` 、 `failed` 、 `superseded` or `not_trained`. Backstage failure returns only fixed `error_code`. Private tokens that combine parameters and work processes do not appear in API.

 `latest_model.report` contains time-series partitioning, validation of MAE/RMSE for candidate models, selected model independent testing indicators, persistent baseline testing indicators, calibration fractions and sample volumes. The candidate models are Prolonged Forecast, Ridge Return and MLP. Unusual thresholds and projections provide self-reserved calibration segments, which are not equipment safety limits or statistical confidence intervals for guaranteed coverage.

`latest_run` Provision `status` 、 `checked_at` 、 `scope` 、 `data_position`, actual, projected, residual, threshold, abnormal judgement and evidence; detailed response also provided `forecast` array. `is_current_model` The old check used to distinguish between reservations and the current task model.

Additional information for predicting an anomaly `trigger_run` 、 `last_run` 、 `recovered_run`, saves the model ID of each inspection, the model configuration version, the actual value, the projection value, the margin, the threshold, the state and the source location. `recovered_run` It's empty. `recovery_semantics=prediction_residual_within_model_threshold` Indicates that the projected residuals return to the corresponding model threshold; the trigger and restoration may use different models and the model number shall be displayed and retained. This recovery is not equivalent to the repair of a mechanical failure.

Create a forecast task `revision` Add, current model is not working, old training mark in queue is `superseded`. The original check of progress and the unusual retention that has occurred, pending the new model, does not treat the modified configuration as evidence of restoration.

## Screenshots

`source` Organisation `key` 、 `name` 、 `nature` 、 `enabled` 、 `sample_interval_seconds` and `time_semantics`. The sampling interval is read only from the specified source metadata and does not speculate about unknown engineering units.

`sources` is the current user's visible source selection directory. `assets` and `points` belongs to the selected source. Each point contains `latest_observation`, provide raw values, mass, time zone `observed_at` Or original. `raw_time` 、 `sample_index` Time of receipt with database `received_at`.

 `freshness.status`

| Value | Meaning |
|---|---|
| `historical` | Open history reality, not claiming real time online |
| `simulated` | Simulation Source |
| `fresh` | The original collection time at the site is within the time limit shown. |
| `stale` | Site sites were not updated in a timely manner or had no effective collection time |
| `clock_skew` | The original time on site exceeds the time of the platform by 5 seconds and must check the clock |
| `no_data` | No library observation. |
| `paused` | Source paused |

Smallness only explains whether the collection is timely and does not prove that the equipment is healthy. The timeout is shown at `max(60 秒, 3 × 明确采样间隔)`, which is used for large-screen data status; user-configured early warning rules are used for equipment alerts over time.

`series` Most 200 One observation, sorted by sample location of the source. `forecast` For the most recent examination of the current version of the model with future projections, which is currently selected, there is no available model or no such version of the projection is empty. Retention of the projected source location and inspection time should be shown in the chart; the latest check, if missing or collected over time, does not interpret the retained projection as currently normal for the equipment. `step` 、 `predicted` 、 `lower` 、 `upper` 、 `observed_at` 、 `sample_index` 、 `raw_time` and `offset_seconds`. The original time zone is unknown without creating a fictional time zone. `episodes` This is an early warning from the old rule of missing, upper and lower limits or the collection of overtime. `forecast_episodes` It is the anomalies resulting from the model prediction deviations; both provide original evidence and do not claim that the mechanical malfunctions were diagnosed.

`counts.rule_alerts` and `counts.forecast_alerts` Count separately and count only the selected source. `monitor` It's an independent examination of the heartbeat. `trainer` It is the heart beat of an independent training process. Closing the browser does not stop backstage checks; closing the entire platform stops two types of processes.

returns most 80 A spot card, 200 tasks, 30 It's an anomaly of all kinds. `points_truncated` Whether or not to look at other sources. If no source is selected, give preference to a visible source that has been configured and enabled. Returns empty when no data source is available.

## Combining with Errors

 `expected_revision` must be equal to the current task version. Expired changes return HTTP 409; training queues cannot be synchronized with HTTP requests.

Page Break `limit` Scope 1 – 200, `offset` Scope 0 – 1, 000, 000. JSON write request maximum 32 KiB, does not accept unknown fields, non-limited values or error types.

Hide field source and direct ID query for task returns HTTP 404. Database busy returning HTTP 503 is a fixed error code that does not contain SQL, connection password or drive abnormal text.
