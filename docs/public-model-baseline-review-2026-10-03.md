# Public model baseline review

Date: 2026-10-03. Linear Ridge, current round, retain original ANN, original report and original data.**Ridge better than the existing ANN for SteamGen pressure prediction, and SteamGen traffic forecast still wins by ANN; Cogen continues to select the continuation value according to the pre-established MAE standard.** These are offline prediction comparisons of open data, which do not represent real industrial energy savings and do not directly switch controllers.

Recurring command (run at root directory):

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_public_baselines.py
```

Update only `data/models/public_baselines_report.json`. Script calls directly `scripts/train_models.py` in which two sample tectonic functions are performed on the same basis as the original target time 70% / 15% / 15% split;no retrain ANN, no overwrite `.joblib` Or original `*_report.json`. This calculation is time-consuming. 0.90 seconds, 1.03 sec, does not contain Python start time.

| Tasks | Training / Validation / Testing Samples | Projected advance |
| --- | --- | --- |
| SteamGen | 6,714 / 1,440 / 1,440 | 3 seconds |
| Cogen | 17,999 / 3,894 / 3,837 | 1 hours |

Ridge uses exactly the same features as ANN, targets for persistent value residuals, and standardization of input/disables only for training segments. Use SVD solver with cut-off, fix the alpha grid as `0.01, 0.1, 1, 10, 100, 1000, 10000`. Only compare the validation collection**main target MAE** selection alpha; The main targets are SteamGen pressure and Cogen steam target. Alpha does not calculate the corresponding test predictions until after the freeze, does not reformulate the training and validation set, and does not modify the grid by testing the scores. SteamGen uses a common alpha multi-output model and does not adjust alpha separately for traffic.

The final offline candidate selection for the three types of method is also used only to validate the master target MAE. SteamGen choose Ridge (alpha=) 1 ); Cogen selects a continuous value, although the candidate for Ridge (alpha=) 10000 ) is slightly lower and does not change the original selected indicator to RMSE. alpha = 10000 At the edge of the given grid, it is not possible to claim that the best regularization strength has been found across the board.

| Data and targets | Methodology | Validate MAE | Authentication RMSE | Test MAE | Test RMSE |
| --- | --- | ---: | ---: | ---: | ---: |
| SteamGen Pressure (psi) | Continuous value [v] | 1.996618 | 2.565322 | 1.759191 | 2.317979 |
| SteamGen Pressure (psi) | Ridge | 0.605143 | 0.750219 | 0.604410 | 0.761494 |
| SteamGen Pressure (psi) | Original ANN | 0.641383 | 0.800907 | 0.631534 | 0.796989 |
| SteamGen traffic (kg/s) | Continuous value [v] | 0.292283 | 0.389945 | 0.286703 | 0.429058 |
| SteamGen traffic (kg/s) | Ridge | 0.095300 | 0.128544 | 0.084582 | 0.112192 |
| SteamGen traffic (kg/s) | Original ANN | 0.056555 | 0.077691 | 0.055848 | 0.074093 |
| Cogen steam target (klb/h) | Continuous value [v] | 14.421724 | 32.158219 | 10.656973 | 34.521039 |
| Cogen steam target (klb/h) | Ridge | 16.746912 | 32.063804 | 12.350754 | 34.194787 |
| Cogen steam target (klb/h) | Original ANN | 16.873030 | 33.103211 | 14.707013 | 36.051884 |

Reviewed scripts and checked processed data item by item SHA 256, the original model/report source fingerprint, characterization, sample number and training segment standardized parameters; the recalculated ANN is consistent with the continuous value test MAE/RMSE. Read the original data, models and reports. The two original ANN reports are unchanged. " 140 The warning reached the upper limit and has not yet been contained in the next series is fully stored in the new report. `models.residual_mlp.training.warnings` Medium.

The boundary of interpretation must be retained:

- This is an ex post facto comparison of tested areas that have already been examined. The previous exploratory review also examined Ridge, so it cannot be called a completely new, unobserved validation test.
- In order to maintain direct comparability with the original report, there are no changes in the time cut for this round. The Cogen Validation/testing boundary has 3 predictions issued earlier than the final target of the previous phase, and the report clearly records that no boundary clearance has been claimed.
- SteamGen updates the predictions for a step-by-step observation of a simulation baseline; Cogen is a historical process vapour target. The two are not in the same plant area and cannot be combined into a set of on-site closed-ring evidence.
- The best methods vary from one goal to another, not to refer to ANN in general, or Ridge in general, as being better than ANN in general. The target winner of the report is used for comparison purposes only, and there is no configuration model deployed for goal-to-target switching.
- No conclusions have been established on multistep free-roll error, confidence interval, cross-plantization or control stability.

Methodological reference:[scikit-learn Ridge](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model. Ridge.html) and [ Description of data leakage and pre-treatment](https://scikit-learn.org/stable/common_pitfalls.html). Numerical evidence is based on the new JSON report for this item.
