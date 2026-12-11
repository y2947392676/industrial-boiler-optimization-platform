# Steam-demand forecasting evaluation protocol, v2

November 11, 2026, Moscow time

The v1 protocol and its results remain in the local archive under `evaluation-v1/`. Version 2 was specified after examining the v1 test results, so its test estimates may be optimistic. To limit this bias, the windows, split fractions, margins, seeds, and interval coverage levels match v1. This protocol was committed before the v2 run.

## Findings from the v1 smoke run

| Observation | Cause |
|---|---|
| The two baselines performed differently by horizon. For Cogen, persistence gave errors of 8.1 at one hour and 47.4 at 24 hours. The same-hour-yesterday baseline gave about 50 at both horizons. | Version 1 selected one model using the mean error across 24 horizons, masking horizon-specific differences. |
| Cogen selected ridge regression, with a test error of 40.1 versus 31.9 for persistence. Ridge regression had the best TUPRAS test error (2.55) but was not selected. | The average-error comparison selected the same-hour-yesterday baseline as the sole reference. |
| The Building 305 nominal 90% interval covered 67% of test observations. | The calibration segment covered low loads in September–October. The November–December heating season had larger errors. A fixed calibration window did not adapt to the change. |

## Changes

1. **Select a model for each horizon.** Apply the v1 section 6 rule separately for each forecast step from 1 to 24. The reference is the baseline with the lower validation MAE for that step. A learned model qualifies if its validation MAE is at most 0.98 times the reference and its calibration MAE is lower than the reference. Choose the eligible model with the lowest validation MAE. The final forecast takes each step from its selected model.
2. **Calibrate intervals on a rolling window.** For origin `o` and forecast step `h`, use the finite-sample conformal quantile at level 0.9 for the half-width. Include residuals from origins `p` satisfying `o−24−720 < p ≤ o−24`. This covers the previous 30 days of available residuals whose outcomes are fully observed by origin `o`. Exclude training-segment residuals, which are in-sample and tend to be smaller. If fewer than 100 residuals are available, use the fixed v1 calibration quantile. Calculate residuals from the combined forecast defined in step 1.

Model selection uses only validation and calibration data. Rolling intervals use only previously observed errors.

## Unchanged protocol

Sections 1–5, section 7 (clip the intervals at zero), sections 8–9, and the acceptance targets in section 10 of v1 still apply. In section 8, the selected model denotes the forecast combining the selected models by horizon. Report the model selected at each horizon as well.
