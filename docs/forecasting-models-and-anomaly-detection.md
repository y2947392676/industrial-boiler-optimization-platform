# Forecasting models and anomaly detection

This module trains and monitors one numeric time series per `industrial.MeasurementPoint`. Public history, simulation, and live plant inputs have separate source labels. The module flags forecast deviations. A verified equipment fault requires independent evidence.

## Data and configuration

A task specifies the measurement point, forecast horizon `horizon_samples` (1–60), history window `window_samples` (240–12000), input lag `lag_samples` (3–60), check interval (5–86400 seconds), automatic retraining interval, number of consecutive deviations, and calibration residual quantile (0.9–0.999). The window must contain four nonoverlapping time blocks. The sampling interval comes from source metadata when available, otherwise from the median positive difference between consecutive time-zone-aware timestamps. If the interval is unknown, the interface displays forecast steps only.

Public historical observations are ordered by `sample_index` or, when that is absent, by `observed_at`. Live sources use time-zone-aware timestamps. The model reads a bounded recent window. A missing or non-finite value, a quality flag other than `good`, a gap in source position, or an interval more than 50% above or below the normal spacing invalidates windows that cross it. The pipeline leaves gaps unfilled. The `good` flag means that the source supplied a value.

## Model selection and evaluation

The chronological window is split into training (60%), model selection (15%), residual calibration (12.5%), and final testing (12.5%). Each supervised input and its full multistep target must fit inside one block. Each block needs at least 12 usable windows. The trainer reports a specific error when there are too few.

The candidates are persistence, standardized ridge regression with alpha 10, and an MLP with one hidden layer of 24 units. The MLP uses seed 42, up to 150 iterations, no random early stopping, and no shuffling. The training report preserves the iteration count and convergence status. Input and target scalers are fitted using the training block only.

Each model predicts the full horizon directly. The trainer chooses the model with the lowest validation MAE and freezes it before looking at the test block. The report lists test MAE, RMSE, MAE by step, and persistence performance on exactly the same test windows. The interface identifies persistence when it wins.

The model artifact stores numeric parameters in JSON. The monitor evaluates numeric matrix operations. The independent trainer is the only process that loads the training estimators.

## Deviations and anomaly events

The calibration block provides an empirical absolute-error quantile for each step. The first-step quantile is used as the deviation threshold. The other quantiles supply the widths of the plotted empirical prediction intervals. Constant series use a tiny scale-dependent floor to avoid floating-point noise. Interpret the intervals as empirical uncertainty, separate from engineering limits.

The monitor compares an observation with the one-step forecast made using only the preceding lag window. It scores the residual only when the observation was outside the model's training data. Otherwise it records `training_overlap`. It then uses the latest lag window including the current measurement to produce the next multistep forecast and records the source position and forecast origin.

An anomaly opens once the configured number of consecutive residuals exceeds the threshold. Continued deviations are grouped into the same event. A valid normal residual records recovery. Missing or invalid data leaves the event open. Events identify the data source, asset, measurement point, model version, triggering and recovery checks, and evidence. Changes in operating conditions, measurement quality, and model drift are possible investigation leads. The field `confirmed_equipment_fault` remains false.

## Background processing and historical review

The standalone `run_forecast_trainer` process uses a per-database exclusive lock and queue ownership to prevent duplicate training. Closing the web page leaves monitoring running. A separate thread updates the process heartbeat during training. Interrupted jobs are marked as failed. A new model is installed only if the task configuration version still matches, and a failed job preserves the previous model.

The monitor calls `forecasting.monitor.evaluate_due()` on each task's schedule. Tasks without models are queued for training. Changing the task configuration invalidates the previous model. The initial review for a public historical task checks at most the last 60 points of the final test block and labels the result `tail_window_review`. Later cycles process up to 100 new points in source order, scheduling another cycle immediately when the batch is full. Late backfills leave the stored cursor in place.

Each actual check creates a `ForecastRun` with its time, source position, model version, forecast, and status. The status `data_unchanged` preserves the forecast at its original source position when no new data arrives. Live data can be marked `data_stale`. Source timestamps more than five seconds ahead trigger `clock_skew` and remain unconsumed. An `inference_error` on one task leaves the other jobs eligible for checks.

After a configuration change or retraining, the monitor can recompute a forecast with the new model at the same source position. It records `forecast_recomputed_without_scoring` without re-scoring old observations, moving the cursor backward, or carrying over the old model's horizons or bands.

## Scope and verification

This univariate model uses one measurement series at a time. Work orders, planned outages, and causal relationships between tags are outside the model. Fault recall and localization accuracy require verified fault labels. Distribution changes can invalidate empirical intervals, so interpret deviations alongside equipment limits and operator checks.

The isolated SQLite tests in `forecasting.tests_engine` cover chronological splits, training-only scaling, gaps, trainer deduplication and failure handling, configuration conflicts, restart recovery, queue behavior, historical review, multistep source coordinates, event aggregation and recovery, missing data, pausing, late backfills, batch processing across 300 new observations, damaged model isolation, timestamp-only historical sources, future timestamps, and exclusive locks. MySQL, HTTP, and browser behavior are covered by separate integration checks.

Initialize tasks for the public source explicitly:

```powershell
.\.venv\Scripts\python.exe backend/manage.py seed_forecast_tasks --source zhejiang_boiler_2025 --queue
.\.venv\Scripts\python.exe backend/manage.py run_forecast_trainer --once
```

The one-shot invocation handles one queued job. A resident trainer continues processing the queue. Local tests are distinct from industrial field validation.
