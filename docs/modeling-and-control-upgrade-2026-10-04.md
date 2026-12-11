# Modeling and control upgrade

Date: 2026-10-04. The ultimate goal remains plant adoption. This round resulted in operational, re-alignable, verifiable model and control improvements; The site equipment was not connected and the simulation verification was not written as an on-site acceptance.

## How do we use it now?

1. Run root directory `启动演示.cmd`, local pages are opened; existing pages are pressed `Ctrl+F5` Refresh.
2. Opens the Control Experiment Model in the upper right corner of the Run General or Control Experiment and selects the " Measuring Status Three MPC ".
3. Select normal simulation measurements, or "noise, delay and data loss." The new model uses a physical predictor; the change settings will take effect at the next run scene.
4. After running, you can see process/3D/point/event, control comparison, and saved experiments can reopen and export complete JSON. Measuring expired events will show " Keep Command ".
5. Project Validation presentation 11 Thermal inspection and 36 Group fixed control experiments, with the default opening of the measurement estimate. You can switch scenes, information conditions, and three sets of indicators for delivery, inventory, solver; different demand multipliers and sensor conditions will not be mixed in a set of comparisons.

The default model still retains the previous round of controllers. This is not to ignore new realizations: the new approach has quantifiable advantages, as well as obvious costs and modelling deviations, and is not yet suitable to replace the default scheme with a few indicators.

Practical Control Experiment Interface (image in the local project archive)

## 1. Controls begin to use simulation measurements

New Module `backend/api/advanced_control.py` Fulfill pressure/cook-to-manufacturer gas monitor and three segments `[2,2,4]` Action MPC. Predicted time horizons 8 min, 9 An action variable, which retains load and change rate constraints, records the soft pressure constraints, planned actions, solvency and end-of-pipe inventory changes.

At each point, the controller will read only the measurements that have arrived and the historical actions that have been imposed. The delay package will be revised at the source and then reset to the current level. Current observation needs and equipment availability are assumed to be known, future needs and future shutdowns will not be available to the controller. Old measurements use the experimental strategy of maintaining a load and record continuous steps; this is not an equipment protection measure.

The pressure/flow in the figure is a simulation of the real value of the object; the controller's estimate is shown in a separate "pre-control estimated pressure" in the setting window, showing the control time and the age of the most effective measure, and avoiding the use of the object `t` Estimated and `t+1`. The process output is used as a simultaneous reading.

Fixed certification includes six scenarios, two information conditions, three controllers, total **36 / 36 Completion**. Each time. 60 Minutes, fixed parameters and seeds, no ex post facto winners.

For example, "demand surge, normal simulation measurements, estimated state, feed = 202 This group:

| Indicators | Three paragraphs MPC | Single MPC | PI |
|---|---:|---:|---:|
| Fuel kg | 2,544.084 | 2,519.987 | 2,531.484 |
| Not available t | 0.4473 | 0.9372 | 0.5759 |
| Pressure crossing in minutes. | 0 | 0 | 10 |
| End-of-life reserve change MJ | −62.0 | −520.9 | +57.1 |

MPC reduces fuel shortages in each of the six estimated status scenarios, and increases fuel shortages. 24 The minute pressure is crossed. So it's not written as "overall PI" or "energy-efficient."

Pressure estimate MAE approximation 0.009 – 0.034 bar, but the heat of the furnace is still around 206 – 827 MJ: Unlike the actual simulation object, the flow extrapolation is closer to the nominal equivalent. The interface completes the error of the three furnaces. The deviation requires recognition and independent validation and cannot be masked with small pressure errors.

The above figures are fixed**60 Minute base**. Actual page default **120 min, feed= 42** As a result, the figures for fuel, shortages, etc. in the screenshot are different; they are not two conflicting results of the same round of experiments.

Full extrapolation, full result, failure strategy, impregnated digestion and single seed limitations Control methods and results (local project archive)、[ Original JSON](research/2026-10-04/control-validation.json)、[ Pre-frozen local agreements](research/2026-10-04/control-validation-protocol.json).

## 2. Steam mother tubes increase mass and internal energy in two states

Independent prototype mass `M` And total ingenuity. `U` Evolution, by coolProp HEOS Inverse Pressure, Temperature, and Thrust, overtly calculates the flow, heat change, limited delivery, and limited discharge. The phase or value clearly fails when it exceeds the defined domain, and does not sneak back into normal range.

Completed 4 scene x 1 s/ 5 s Two steps long. Together. 8 Sub-run,**11 / 11 Check passed**. Maximum cumulative quality book balance `5.68e-12 kg` The energy gap. `2.51e-4 J`; long-step stress differentials `0.01164%`. The account book shares weights, which indicate only consistency, not industrial precision. The insulation of steam compared to the radon constant check supplements the independent thermal relationship verification.

The pressure peaks at low demand. 13.333 bar(a), higher than assumed 12 bar excretion opening threshold, reflecting limited excretion capacity, cannot be interpreted as certified security control.

**The prototype of the material has not yet been integrated into the three preceding paragraphs of the MPC.** The current control experiment still uses the previous round of process objects.

For more details. Physical and constant experiments. (local project archive)、[ Full result](research/2026-10-04/thermal-header.json). CoolProp is kept in an independent research directory and the main application does not depend on its import.

## 3. Scientific results and version binding

- Add read-only `/api/engineering/`. Check the source code and demand boundary data when reading the report. 256; the results of the missing, failed or expired will not be presented as valid current figures.
- The new mode experiments preserve actual control versions, sensor parameters, step-by-step measurement packages, estimation status, actions, search for diagnosis, real process state and corresponding control report fingerprints.
- The export only adds controls to the reporting fingerprinting values consistent with the experimental binding values. The current source document is validated. The original parameters and diagnosis are retained in the old experiment; the expiry of the report does not affect the retrieval of the historical experiment, but does not attach to it any new test findings that are not matched.
- The default engine, the original public model and the trained control model are not covered; this wheel is backed up at `tmp/engineering-2026-10-04/before`.

## 4. Validation and reproduction

Backend Full **48 / 48 The test is passed** and includes the measurement of causality, delayed re-laying, genuine isolation, restraint, failure retreat, persistence of the two processes, report failure processing, and actual API preservation/re-laying. Production construction is passed; 90 There are no anomalies in the group desktop layout.

The new browser integrated acceptance uses a real local interface to complete 120-minute measurements of degradation experiments, preservation, mode restoration, export and processing of obsolete reports, as shown below. Integrated inspection (local project archive). Local experiments generated by the acceptance are clearly marked composite data. The independent component also validates the C-Russian interface, the missing/failed/expired door controls, and the narrow screen display.

Final three-language desktop/cellular project page**122 Read-only inspection passed**, including 6 scene x 2 Table values for each information condition are compared to API, source fingerprints, default estimation conditions and control settings. 390 Px problem with bullet windows beyond sight, as detailed in Page Acceptance (local project archive); Practical Chinese Contrast (local project archive).

```powershell
# 所有后端测试
.\.venv\Scripts\python.exe backend/manage.py test api

# 独立物性实验；缺少隔离 CoolProp 依赖时明确 unavailable，不生成替代值
.\.venv\Scripts\python.exe scripts/research/evaluate_thermal_header.py

# 冻结的控制验证；改动源码需要显式版本化协议，不能静默复用本次结论
.\.venv\Scripts\python.exe scripts/research/evaluate_advanced_control.py

# 已启动本地平台时运行，会新增一条合成实验记录
node scripts/engineering-integration-check.cjs
```

Test database separated from actual experimental database; browser accepts and accepts an independent local Chrome session and does not connect to an existing browser. Temporary services are discontinued after validation, 8000/5173 are not monitored. A summary of the validation and fingerprints are available. implementation-validation.json (local project archive).

## Next Priority

Resolution of coherency and model mismatches: The PI, individual MPCs, three MPCs are allocated the same consolidation budget for independently trained/processed recognition response parameters, and are evaluated using multiple sub-tests and long-cycle inventory comparisons that are not integrated. The non-temperature tubings are combined with the boiler side mass/energy boundary and the monitors are updated.

The parallel preparation for the plant is a read-only site access contract: equipment/point identification, unit, pressure/pressure, source time stamp, mass code, sampling rate, missing and reconnection rules.
