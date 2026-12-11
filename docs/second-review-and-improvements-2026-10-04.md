# Second review and improvements

Following the completed six-page layout, this round focuses on physical operations, data semantics, abnormal recovery, and relay performance. The problems identified have been directly repaired. The core of raw materials, training products and control calculations has not changed and no new plant effects conclusions have been produced.

## Check process and results

1. **Configure, running, preserving and reopening: adopted.** The duration of the experiment and the random seeds were previously fixed as 120/42 and the historical records could not be fully reproduced through the interface. Two parameters can now be set, validated and restored; The standard mode is as long as 30 – 240 minutes, and the three-part measurement mode is as long as 30 – 120 minutes. Practically run and preserved experiments **21:60 minutes, feed 202**, reopening original parameters;Re-run requests are checked consistently. The current version of the model still needs to be checked with the original records. See Configure Interface (local project archive).
2. **General overview, event and control playback: pass.** The currently recorded scene, duration, seed and to-do settings are shown separately. PI curves match at the only real time and are no longer mismatched by array position; frame and repetition time are left empty. Some equipment data missing do not hide the entire chart of the process. Pipeline animations are stopped by recorded production/delivery, unknown value is not afloat, and secondary routes with zero loads still stored in heat are mobile. Overview (local project archive).
3. **Measurements of expiry and recovery: adopted.** Real experiments. 20 No. No. 16 The minutes are recorded as `stale_measurement_hold`, there is no new plan. The interface now indicates that "maintains the previous command without solving the new plan, hides the blank plan and misleading coordinates warning; resumes the plan when you return to the normal frame. The actual instructions in the record are consistent with the previous frame, and other process curves continue to be visible. Keep command. (local project archive)and Normal plan. (local project archive).
4. **Data interval, time coordinates and error retrying: pass.** Shows clearly that the current loading and non-applied input is already in place. When loading with the source fails, mark the retention of the old result and clear the old map if the source fails. The complete original range is checked for time quality to avoid showing the sample mask error/rewinding time. Rejects the date, date and seconds that do not exist and the missing time zone is mixed with the known time zone. Fault recovery check. (local project archive), using the local 503 response kit, without modification of the original data.
5. **Projection chart, scaling and export: pass.** Original numeric axis at real coordinates 5 It's possible to show nearby observations. 9 Yes. 06: 00 Show nearby sampling 04: 00. The label now comes from the scale itself, and the suspended reading still points to real observations. Legends, zooms, keyboard positioning and PNG export continue to be checked. The date axis is not the source extrapolation time zone.
6. **Two experiments compared to touch screen layout: adopted.** Compare the full time grid, actual measurement/observator configuration check; The cut-off cannot be judged to be consistent. Loading failed to support re-trying and refusing to display when returning experiment ID mismatches; The reasons for this lack of evidence are the Chinese-Russian readable name.A narrow screen navigation adds six short text labels and removes temporary tips for old languages when cutting off a language. Optimizes the page cut for return during the request, resulting in the correct restoration of the actually calculated demand value upon arrival. See Russian Touch screen interface (local project archive).

## Performance measurement

Execute Same Charts 20 Second Cursor Update **20 Sub-full chart update + 20 Sub Cursor `setOption`**; changed to both **0** Replay cursor uses an independent light-covered layer, and the Equivalent Comment does not repeat the whole picture; the true boundary/incident changes are still updated.

This measure does not mean that all chart operations are no longer repainted, nor is it equal to a reduction of the same proportion in the first-screen loading time. The position of the zoom after zoom/size changes, the cursor in PNG and the legend have been verified. In addition, 15 million-point sequences are validated.

## Validation range

- Production construction and TypeScript check passed, final entry `index-b8-mnebk.js`.
- Backend**56** Test passed, including historical API **8 Item** Specialized testing.
- Data/comparison syntax**16**, time pair**9**, original syntax**14**
- New chart returns**8 Item**, existing projections **15 Item** Check passed.
- Overview/Control Real Browser**40 Item**, data/comparison**18 Item**, configuration/rehabilitation**8 Item** Check passed.
- **6 complete process** and overview**4** link check passed; no browser operating abnormally.
- Practical experiments 21 are saved using real local API calculations; failure, error ID, cut-off track, delayed response etc. are tested using browser kits, not as a result of new scientific experiments.
- The fingerprints of the engineering certification sources remain valid and the control and material reports remain valid. Machine Validation Records (local project archive). The initial failure record is maintained, including the failure of the sequence of tests caused by the script clicking and waiting for the response; the correction waits for the order to be passed, without which the experiment was created again.

## View the remaining boundary

Double-click the root directory `启动演示.cmd`, pages already pressed `Ctrl+F5` Upon completion of the rotation test, the service has been closed.

It is still a simulation platform based on clear assumptions, with target plant data tagging and on-site validation still pending. The front-end construction still has an initial diagram pack and an as-needed reminder of Three.js over 500 kB; the current round does not close the volume check to eliminate the tip. Old experiments, old model reports and raw data remain.
