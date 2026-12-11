# Industrial platform survey and redesign roadmap

Date: 2026-10-03. Target audience: Current local Vue + Django industrial boiler intelligence optimization platform.

**It is recommended that the current application be retained and that the “credible process model, reliable data, operator decision-making, recyclable effects” be completed in layers.** The first round of modification of the operational overview and data semantics; immediate follow-up of the materiality and observable state experiment; re-entry to a replacement readable data adaptor. 3D is used to locate equipment, to see the state of association and the interpretation structure, and whether it can be used in a real plant depends on the station binding, the source of parameters and the supporting evidence.

## 1. Needs separated from evidence

- **Original documentation request:** PDF No. 3 The page describes historical/process data, boiler models, demand projections, multi-target optimization, recommended operational points and operators Web; 7 The page calls for simplification of the MPC; 8 Page confirmation: Django Operator Application. Original and SHA 256 Keep on `sources/来源清单.json`.
- **User target:** 2026-10-03 Users say that teachers choose better student outcomes for use in factories. 2026-10-08 Demonstrating as milestones; no target plant interfaces, equipment specifications and acceptance contracts.
- **Recommendation of the present report:** First, to make a read-only observation and operational proposal at the upper level, and then to write on the site a separate authorization and engineering boundary. The current mandate covers local development and dependency, with no on-site equipment operation or external deployment.
- **Scope of evidence:** Official documents, version of LICENSE/README, relevant source codes and release metadata; FUXA and Grafana anonymous demonstration, illustrations of the official interface between ThingsBoard and Fledge; application of five practical process encapsulations locally. None of the candidates have been installed and run, much less verification of their deployment to a targeted plant.

** 21 (overlapping):8 industrial platforms/ gateways (local project archive)、 7 interface references (local project archive)、 10 modelling/control tools (local project archive). The itemized URL, version, licence boundary and original record can be found in the corresponding source index. The quantity is not supported by quality, and the selected type is based on the appropriate reason below.

## 2.

| Level | Selection and Learning | Why does it fit? | Boundary for the current round |
| --- | --- | --- | --- |
| Operator Application | Retain Vue + Django; drawing on [FUXA](https://github.com/frangoteam/FUXA) Process objects and points navigation | Existing optimizations, model evidence, trilingual and experimental links have been made and migrations are re-introduced into integration | Self-improvement interface without copying third-party frontend, brand or Pro functions |
| Time and Event | Drawing on [ Grafana Status Timeline](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/state-timeline/) and [Open MCT](https://nasa.github.io/openmct/) Common time context | The same anomaly should point to the same frame in terms of process maps, 3D, measurements and trends. | Current simulation, no on-site alert confirmation/setting aside/audit process |
| Industrial data | Drawing on [Rapid SCADA 6](https://github.com/RapidScada/scada-v6) Value/state, user privileges, command identity | Measurements must be sourced and mass, and orders must be traceable. | Only playback values are currently available; production identity, persistent data quality and command audits have not yet been achieved |
| Protocol fit. | Select the OPC UA/historical database by the interface already available on site;[Node-RED](https://nodered.org/) It's a small-scale access test.[Fledge](https://github.com/fledge-iot/fledge) Candidates for buffer/filtration lines | Do not allow protocol details into models and front-ends; priority reuse plants have gateways | We haven't connected to the factory yet. We don't need to load both gateways. |
| Material | [CoolProp IF97/HEOS](https://coolprop.org/fluid_properties/IF97.html) | Water and steam density, gills, internal energy and phase can be verified, with more justification than random constants | The reservoir does not automatically generate boiler dynamics, geometry or valve models. |
| Movement control and dynamics | TESPy for steady-state reference; existing SciPy for split action MPC; do-mpc/ Casadi for bottlenecks | Stable state distribution, dynamic predictions and optimization to solve their respective validations, avoiding framework substitution masking model problems | Do not introduce complex solvers to Django main environment for the time being |
| Independent Authentication Object | ThermoPower/ OpenModrica or IDAES Select a small authentication object | Check the scope of application of the current model with different equation structures | Need for initialization and parameters; independent simulation is still not equal to real plant marking |

**It is not recommended to move the entire package to the latest version of ThingsBoard.** It has a process and multi-state navigation worth learning, but [v4.4 LICENSE](https://github.com/thingsboard/thingsboard/blob/v4.4/LICENSE) BSL with conditions for production use 1.1 Could not use 'Most recent CEs' for Apache 2.0 The Scada-LTS, Grafana, Modrica Tool Chain, etc. also have their respective authorized boundaries. This time, the code is not copied, and is formally introduced or distributed in a format that is reviewed with the components in their actual version.

It is not recommended that Kubernetes, the complete asset management platform, or the second SCADA editor be performed at this time. The first question for the three boilers is whether the value is credible, whether the recommendation is valid and whether the operator understands it; the size of the system is not yet sufficient to justify the complexity of these deployments.

## 3 How should we stratify?

```text
已有 PLC / DCS / 历史库
       │ 只读采集：源时间、服务端时间、质量、单位、资产 ID
       ▼
适配器 → 数据校验与历史存储 → 实测状态 / 状态估计
                                    │
                    需求预测 → 候选运行方案 → 约束和有效性检查
                                    │
                         操作员查看依据、比较、记录选择
                                    │
                         回放与事后效果验证
```

This chart represents the target structure, and currently operates a simulation, open historical data and local experimental links.

### Data is not a floating point

[OPC UA DataValue](https://reference.opcfoundation.org/specs/OPC-10000-4/7.11) Include values, state code and source/service-end time. A number is received, which does not mean that it has just been sampled, of satisfactory quality or is the correct device.

```text
asset_id, point_id, value, unit, source_timestamp, received_at,
quality, source_kind, sequence_id, calibration_version
```

Some of these fields must remain unknown when they are not made available on site; the adapter does not forge source time or mass. Pressure table/pressure, gas profile volume/mass, vapour t/h and kg/s are to be converted explicitly at the entry point. The "calculated value" on the front end point page is only a description of the original source, which does not equal the value of the OPC UA Good.

### The model has at least four duties.

1. **Appearance model:** 3D grids express spatial structures that do not calculate the lifetime of the gill, pressure or equipment. The current GLB is an original structure that does not have real equipment geometry.
2. **Process model:** Describes the dynamic relationship between input, internal energy/mass and output.
3. **Data driver model:** The effect of the migration needs to be re-validated if the training data are not consistent with the target equipment.
4. **Optimized model:** Select actions at borders, projections and costs. Solver success does not amount to physical correctness, much less security or energy conservation.

They can be connected, but not all four functions can be considered completed because of the front end drawing the boiler, using ANN and adding an MPC label.

### The material upgrade must go hand in hand with dynamic persistence.

The mother tube should gradually be upgraded from a fixed temperature state to a mass `M` and inner power `U`:

```text
dM/dt = 入口质量流率 − 实际交付流率 − 泄放流率
dU/dt = 入口焓流 − 出口焓流 − 壁面换热
rho = M / V; u = U / M
(p, T, h, phase) = 水蒸汽物性(rho, u)
```

`rho, u` Inverse to pressure/temperature should be selected to support the right input **HEOS**; CoolProp 8.0. 0 Create a forecast task 97 Backend not supported `Dmass, Umass` Enter right. 97 Available for current round `P,T` Grid proofing cannot be directly applied to the above-mentioned state of inversion.

In-house energy, in-flow fluids, in the same units as the baseline. Current fixed temperature 220° CoolProp provides physical calculations, TESPy is suitable for a stable network; the water level of the pack, double contractions and combustion dynamics require a separate model, which cannot be done in exchange for an import.

**Feasibility verified:** CoolProp Test (local project archive)The Windows raw module was actually loaded to reproduce examples of official saturation temperature and to calculate 2 / 8.5 / 10 / 11.5 / 14 bar(a)、 220° C Five superheated vapours. 10 bar(a) Point Current ideal gas density relative to IF 97 Underestimation 4.67% It's an overestimation of the constant. 0.85%; ultra-domain input reports errors as expected. This proves that the interface can be used in this machine and quantifys several approximations; it is not a dynamic model or on-site validation, and it cannot convert these percentages to energy efficiency. Relying on an independent research catalogue does not change the main presentation environment.

### The controller can only use information available at that time

The current code will simulate the hot state of the boiler directly to the controller. Improvements should be made by adding sensor models, data quality and monitors between the process reality and the controller; the real state will only be used to assess the estimated error. First, small-state estimates need not start with a large network.

Current 8 Step predictions are only a set of constant loads. You can split actions first. 2 – 3 In paragraph, a gradual load/change rate constraint is imposed and an end-to-end stock constraint or restoration segment is added. This makes it possible to judge whether the proceeds come from advance planning or consume more energy at the end of the experiment. The framework can help solve the problem, but it cannot replace this experimental definition.

## 4 Review of the current interface and scope of this round of changes

The following is a new screenshot from before the change, which is kept at `research/2026-10-03/current/`.

| Process | Discovery and Impact | Modify Direction |
| --- | --- | --- |
| Run Overview (local project archive) | I don't think so. 46 Minutes of gas. 56.0 t/h, actual delivery 51.7 Request 55.6, large volumes of steam can easily be considered as deliveries; code numbers that do not mean traffic are further misunderstandings | Actual delivery as the first indicator; co-referral of gas/request; process maps to identify two flows and stress |
| 3D Details (local project archive) | Models can be rotated, scaled, but mainly look and a few readings, which do not allow rapid location anomalies. | Retain device selection, unified time, linked to spot/incident; continue to indicate structural indications |
| Optimization of the workstation (local project archive) | There are Paretto points and dynamic validation portals, but there is a lack of comparison with recommended reasons for current operations | Next round to replace “Current/projected changes/bound/effective range”, with a physical separation between static projected benefits and dynamics |
| Control experiments (local project archive) | There's a fair comparison, but the MPC unified cyanide can be misread as better. | Follow-up display of differences and uncertainties by indicator direction; retention of default MPC not fully superior to PI |
| Public Data (local project archive) | Open source complete but not targeted plant data access and quality desk accounts | Public research data continue to be independent; field access pages will be added after the new collection/point dictionary |

This round achieves the operation of the overview, the source of the points and the simulation of events; optimization and control algorithms are not changed in this interface adaptation. Specific completion status, actual cut-off and inspection results are updated in the delivery records at the end of this document.

## 5.

| Order | Delivery | How did you prove it? |
| --- | --- | --- |
| **First step: operator's overview** | Supply and demand/pressure/fuel/deficit 4 indicators, equipment selection, process/3D/point/incident, current judgement and subsequent entry | Same frame cross view; old experiment missing unknown; event jump pause; trilingual, narrow screen and offline resources available |
| **Second step: small modelling experiment** | Independent water vapour core, non-temperature prototype, measuring noise/delayed and state estimates | Physical range, constant disability, step reduction and estimated error can be repeated; no frozen demonstration objects are covered |
| **Step 3: Fair MPC comparison** | Comparison of single action blocks with split action, physical/linear/ANN, etc. budget consolidation PI | Same initial state, demand, constraints and available information; test set freeze; simultaneous reporting of stress, shortage of supplies, fuel, end-of-life energy, failure and time; economic comparisons require service delivery to be comparable to inventory |
| **Step 4: Data access project** | Local protocol simulator/historic file adapter, unified site contract, expired/bad value processing, deweighting and buffer | Controlled tests for breakwire reconnection, messing, repetition, unit error, time error, lost value; replace real read-only endpoints |
| **Step 5: Recommendations and retroactive** | Candidates carry model versions, data time windows, constraints, forecast differences and grounds for failure; operator selection records | Inputs and models can be found and reruned from a recommendation; roles, access and records are sustainable and accepted |
| **Step six: On-site shadow running** | Synchronization of on-site data output recommendations without automatic change of equipment | Target plant marking, independent operating day validation, operator appraisal, failure and maintenance records; higher control authority discussed after agreement is met |

The second and fourth steps can be paralleled. When the plant parameters are missing, the simulator, contract and failure tests are completed without waiting; however, they cannot be used to complete the true range, efficiency or communication status of the target equipment.

### The acceptance indicator is more than just "energy efficiency"

- **Data:** Effective coverage, delayed scores, expired/disorder/bad values, units and source traceability rates.
- **Projection:** One-step and multiple-step scroll error, grouped by load, drop and disturbance; physical and simple linear baselines in the same row.
- **Fumigation:** Actual delivery, cumulative supply shortfall, pressure transboundary magnitude and duration, service vapour quality (after measurement).
- **Economic:** Calculate fuel/effective delivery of heat when service delivery is comparable with inventory at the end of the period; identify pressure and quality conditions if only tons.
- **Control and reliability:** action variability, solver failure/overtime, retreat, restart recovery, recommended inefficiency and operator acceptance reasons.

Current default source result is MPC fuel 5, 078.882 kg、PI 5, 063.285 kg, MPC approximately height 0.308%; tracking is no better than PI. Based on a saved report, this conclusion should not be erased by changing the front page colour or selecting only one scene. The goal of improvement is to generate interpretable, replicable, and maintainable evidence of value, rather than pre-written promises of savings.

## 6 How to show teachers the next edition

A complete task is recommended: demand surge to see the actual delivery is inadequate Click event positioning to look at the same mast tube pressure and equipment load to see the comparable optimisation program contrasting with the same initial operating dynamics to explain the reasons for improvement or failure to export the source, parameter and model version of the tape.

This link also shows product, modelling, and scientific capabilities. 3D is a device view; the most convincing is that every number of the same event has its origin, that the proposal can be validated and that failure will not be hidden. The decision to adopt the target plant also requires acceptance of conditions and effects on the ground, which are not replaced by local demonstrations.

## 7. Record of delivery for the current round

**Has been achieved and built to local applications:**

- The operational overview is changed to four core supply and demand/pressure indicators; delivery, production, demand and supply are clearly semantic, and pressure is depressed based on metadata.
- Processes, 3D, stations, event four view time to share the playback with the device. The event is merged into a series of blocks, click to pause and position; the list clearly contains the future record of the whole segment.
- The station shows the simulated source, unit and release time; the missing value, such as water level/temperature, is "-." The old experiment did not treat the production as a delivery and did not use undeclared pressure boundaries or predictor identities.
- The device displays a load command and a decrease; the actual device ID follows the playback to record the transfer of the process chart. Repeating the ID metadata does not create a false defined capacity.
- The current operating summary allows access to the allocation scheme, control comparison and model. The summary is a rule description of known events/values and is not an automatic cause-effect diagnosis of failure.
- Keeps the original GLB, rotation/scaling/keyboard operation, and backslides after the failure to load. Mobile phone diagrams can be viewed horizontally in the map, while the rest of the layout is fine vertically.

**Physical inspection:**

| Inspection | Results and scope |
| --- | --- |
| TypeScript and Vite Production Build | Passed; 3D engine dynamic subcontract still has size tips and resources loaded locally |
| It's a fact of running. | `scripts/operations-check.cjs` 14 / 14 Covers missing/non-limited values, old fields, event boundaries, device identities and duplicate IDs |
| New Workspace Browser Check | `scripts/operator-workspace-check.cjs` 9 Passage, including API numerical consistency, event positioning, trilingual status, moving end, old records, unsequencing device ID, GLB failure retreat; no browser script error or external request |
| Full application process | 2D 6-page smoke detection passes: open data, projections, programs, drop simulations, experimental playbacks and export |
| 3D Link to programme | Actual pixel rotation/scaling/Keyboard/Reset pass; 3 x 3 dimension pass; Pareto's initial program is aligned through POST, save, export, reload; high demand deficit remains valid |
| Desktop Layout | 5 Dimensions x 3 Languages x 6 Page 90 / 90 Passes; fixes cut-off problems for the right-hand column entry for shorter desktops |
| Physical test | Official examples, five single-phase states, extraterritorial error processing and in-house calls are completed; scope is given in the special report |
| Source | SHA256 from three original users; four source indexes registered |

New screenshot: Process Overview (local project archive)、 Points (local project archive)、 Events (local project archive)、3D (local project archive)、 Russian small desktop (local project archive)、 Cell phone. (local project archive). The result of the new workspace is kept at `research/2026-10-03/updated/verification.json`.

The validation resulted in a local simulation of the records, which were not connected to the plant, written or deployed to an external service. The main process model, control algorithm and training product were not replaced by this interface; non-temperature masters, state estimates, sub-sections, industrial collections and formal authority/audits remain the follow-up route.
