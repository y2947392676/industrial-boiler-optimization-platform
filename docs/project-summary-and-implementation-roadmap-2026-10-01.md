# Project summary and implementation roadmap

> Follow-up status update: users identified 2026-10-08 The first edition has been completed and the latest status and mode of operation are available. [README](../README.md). The following is a summary of the historical phase prior to implementation.

Date organized: 2026-10-01. Collator: Codex. This is a summary based on the dialogue, the project resource materials and the open resource research that has been conducted, not a verbatim chat, nor a new mission letter for the teacher. To be used for the subsequent design, development and classroom preparation of the project.

The user agrees to try first in the direction of the discussion, and clearly requires a three-language Russian, English, and Chinese system. The next step should be to validate the single boiler dynamic model, with a three-language interface based and gradually accessing predictions, optimization and controls.

**Project location is clear.**

The project is a stand-alone industrial boiler in a postgraduate course at the Polytechnic University in St. Petersburg. `<platform folder>`.

It is recommended that the product be positioned as an “industrial boiler smart optimization and decision support platform” and that the boiler operator complete the process of “Looking at the state of operation-predictation needs-comparable running programs-testing control effects in simulations-release and export experiments.” This positioning is the direction in which discussions take place; specific functions, parameters, and technical versions still need to be validated when they are achieved.

The user’s explicit product requirements are in Russian, English and Chinese, and it is hoped that the system will be perfect, beautiful and complete.

**Three common source definitions of course ranges.**

| Information | Confirmed | What can't be inferred from information |
| --- | --- | --- |
| Information Physics Optimization Platform PDF (local project archive) 9 | 3 presents multi-boiler scenes and projections of future steam demand; 4-8 page gives data engineering, ANN, multi-purpose optimization, simplification, MPC, Django operator application | No complete data, equipment parameters, final target formulae, binding thresholds, sampling cycle and acceptance score |
| Innovative project management PPT (local project archive) 28 | Page < 9 > requests the selection of application areas, research related work and products, definition of project objectives and innovative features, demonstration of technology options; and industry AI and steam boiler process | The illustrative database is not already available; the boiler number in the screenshot is not the required number of equipment; the algorithm presented is not all mandatory |
| The teacher's whiteboard photo. (local project archive) | Users specify that they are responding to the next session; identifiable points relate to the AI product application area, task name, target function or evaluation guidelines | Title and some tailings are unclear; no definite reporting time, number of pages, language of submission or deadline for completion |

PDF efficiency gains, increased vapour production and lower fuel consumption are examples of objectives. Real realization should define demand, the quality of the gas supply, variables and units before setting targets and constraints, and an unlimited increase in the production of steam cannot be the default target. Django appears clearly in the title of the mission; the mandatory nature of the remaining listed technologies is not fully supported.

Two types of predictions in the course must be separated: the steam demand forecast answers “how much steam will be needed in the future”; the boiler response response answers “How will the boiler change in its given state and control.” Simplifying the MPC needs dynamic response models that can be used for multi-step predictions, and static curves alone are not sufficient to verify control effects.

**The information and programme work is currently being completed.**

| Item | Current status and evidence |
| --- | --- |
| Source archival and verification | The three original items were retained. Their SHA256 checksums were recalculated on October 1, 2026, and matched the [source register](../sources/reference-notes.md). |
| Source Parsing | PDF, PPT content and whiteboard checked; PDF and PPT extract and rendering files at `tmp/analysis` are analytical products |
| Similar systems and open resource research | Accessed official products, papers, open-source projects and data descriptions; selected public documents checked lines, fields and times in memory |
| Three-language requirements | Written [README](../README.md) Unrealised interface switch |
| Reusable Project Data Set | No official landing, cleansing, versioning and access applications yet |
| Modelling, optimization and control | ANN has not been trained to run the project optimization experiment, complete the autodynamic simulation or MPC validation |
| System delivery | Unfinished Web application or accepted experimental report |

The previous open data check only demonstrates that candidate resources are available and does not mean that data on the user’s plant or course specified equipment have been obtained.

**Resources are available for different purposes.**

The following is a compilation of the results of previous studies. The links point to the original publisher; the project has not yet archived a full copy of these external resources. 256.

| Resources | Recommended use | Application of borders and status |
| --- | --- | --- |
| [ SPbPU M5 Platform](https://ics.spbstu.ru/en/m5_platform) and [ Examples of products](https://ics.spbstu.ru/en/products_examples) | Understanding the product positioning, demand forecasting, multi-boiler operating recommendations and multi-target presentation of the relevant platform at the school | Product research conducted and a complete set of directly operational project source codes and supporting data not available |
| [ SPbPU Related boiler Modelling and Prediction Control Papers](https://www.mdpi.com/2076-3417/16/18/9304) | Reference to the combination of ANN, demand projections, multi-target optimization and MPC | The previously reconciled data availability statement indicates that the data is not publicly available; it cannot directly reproduce the results of its private data, nor can it be used as a percentage of its energy efficiency as an accomplishment of the project |
| [Zhejiang's real boiler data and papers](https://www.nature.com/articles/s41597-025-05096-4),[ Data Dissemination Page](https://springernature.figshare.com/articles/dataset/A_long-tailed_distribution_time-series_dataset_in_boiler_equipment/28868849) | Real data engineering, process variable prediction, missing values and long-tail study | Single boiler, about 5 God. 5 Second sample, second sample 86, 400 Articles, 30 process variables;CC 0. Original CSV has been checked in memory; not a complete multi-boiler demand and combustion data set |
| [ Daisy SteamGen Note](https://ftp.esat.kuleuven.be/pub/SISTA/data/process_industry/steamgen.txt) | Dynamic system identification and time-series model reference | Simulation of data, 9, 600 Articles, 3 Second sample, second sample 4 Enter and 4 Output. Incorporated fuel input cannot be considered as the actual fuel quality directly; data files are not available to respond to new control actions; standard open licences have not been confirmed |
| [SustainGym CogenEnv](https://chrisyeh96.github.io/sustaingym/cogenenv.html) and [ Run Data](https://github.com/chrisyeh96/sustaingym/blob/main/sustaingym/data/cogen/ambients_data/operating_data.xlsx) | Vapour target sequence prediction, energy movement reference | Joint Cyclops cogeneration scene. 25, 972 Articles, 26 (b) Fields with repetitive and unsequenced time; `Target Process Steam` It is the target amount, which cannot be directly equated to the verified end-of-life consumption measurements. Cogen is used in part [CC BY-NC-SA 4.0](https://github.com/chrisyeh96/sustaingym/blob/main/sustaingym/envs/cogen/LICENSE) |
| [ Examples of steam single boilers](https://simulationresearch.lbl.gov/modelica/releases/v12.0.0/help/Buildings_DHC_Plants_Steam_Examples.html) | One of the first candidates to assess single boiler dynamics simulations | Low- and medium-pressure saturation model routes need to check media, parameters and control interfaces; default constant efficiency cannot be used to demonstrate efficiency improvement. The machine is not yet operational. |
| [ThermoPower](https://github.com/casella/ThermoPower) | Assess a more appropriate dynamic model when the pressure range or excess steam process does not match the Builders | Modelling and environmental configurations are more complex; examples should be selected that are operational and do not start directly from the complete power plant model. The machine is not yet operational |
| [FlixOpt](https://github.com/flixOpt/flixopt) and [ Yokogawa boiler engine optimization case](https://www.yokogawa.com/ca/library/resources/yokogawa-technical-reports/reducing-costs-and-co2-emissions-by-btg-optimizing-control-service/) | Reference energy movement realization and industrial operator decision-making processes, respectively | The former does not amount to a complete boiler dynamic control platform, while the latter does not provide all the codes and data required for the project, as the manufacturer case |

Two independent experimental directions are maintained for implementation: an open authentic data validation prediction capability, and a physical simulation to verify movement and control. The data of the different plants cannot be adjoined and claim to be from the same system.

**The suggested structure and interface already have a preliminary orientation.**

Data access and quality check The training needs model and the boiler response model The multi-boiler load distribution and multi-target candidate scheme Simplify the MPC ⁇ Independent Dynamic Object ⁇ Record status feedback and test results. Operators select scenarios, compare recommendations and view results through Web workstations.

| Part | Current Recommendations | Status |
| --- | --- | --- |
| Frontend | Vue 3、TypeScript、Vue I18n、Plotly | Pending verification of this machine environment and locking in compatible versions |
| Backend and Data | Django、DRF、PostgreSQL | Django has a curriculum basis; specific versions and the remaining options are pending validation |
| Models and Optimization | Python, ANN tool, pymoo, SciPy | The absence of large networks or complex algorithms is bound to be better, with comparable baselines established first |
| Dynamic Simulation | OpenModrica with a suitable boiler model | Validation of the operationality of the single machine and determination of the external control interface and multi-machine connection |
| Apply Structure | Single modularized backend, time-consuming calculation separated from Web request | Additional task queues as needs are calculated and not split into large numbers of stand-alone services at an early stage |

It is recommended that six pages be run overviews, data management, prediction analysis, optimization of workstations, control experiments, experiments and reports. The core interaction is to view simultaneously changes in boiler loads, expected indicators, constraints and relative baselines after clicking on an optimisation programme.

Visual suggestions are for light background, dark text, restrained green colours; text and icons are used to supplement state colours. The running overview adds a clear 2-D view of boilers and pipe signs. First, the state, recommendations and operational relationships are made clear and the complex 3-D display is next.

The three languages should cover navigation, checking tips, status, alarms, charts and reports. The three languages share data, formulae and experiment numbers; the equipment number and the user’s original note are maintained. Toggle language does not change units, time zones, filter conditions, current schemes or calculation tasks. Create a uniform glossary of terms and check the Russian complex, longer text and font cover.

Time data should record the source time zone and convert it to a unified time frame after determination; local time cannot be considered UTC directly when the source time zone is unknown. Digital input and import requires clear decimal and separator rules.

**Next step is to achieve two verifiable results.**

The first is the dynamic baseline of a single boiler that can be reproduced. First, you take an environmental count, select a model that is consistent with the assumptions and fix the version, reproduce its original example, and then add three scenarios of steady-state demand, demand step leaps and slow loads. Use the original PI controls with proven origin as the starting point to save the initial state, input, parameter, time series, solve the log and result chart.

This work is carried out on condition that: the machine is capable of running repeatedly by description; controls input or demand changes give rise to a reasonable dynamic response; there are no unexplained solvency failures or missing values; and it is able to verify the quality and energy balance of the model as well as its constraints. The approval margin should be declared prior to operation on the basis of the solver, unit and model scale, and not falsely stated as the receipt and inspection threshold set by the teacher.

The second is a trilingual overview framework, which can go hand in hand with technical validation. The products include a core Chinese-Russian glossary of terms, language switching, navigation, boiler overviews, trend maps and data source indications.

This work is carried out in three languages: Russian and English; no key text translations or layout spills; toggle language retention of page status; and the same data set is always the same value. The completion of the page does not represent algorithms, energy saving or control effects.

**Following an evidence-based push, rather than a simultaneous roll-out of all functions.**

| Order | Work and delivery | Conditions for entering the next step |
| --- | --- | --- |
| 1 | Demand and object description, first draft data dictionary, single boiler simulation baseline, trilingual overview framework | Object application is clear, dynamic simulation machine repeats, trilingual state is consistent |
| 2 | Public data are formally archived, quality reports, demand projections and boiler response projections baseline | Training and testing by time and independent scene; pre-processing only for training set; real and simulation results reported separately |
| 3 | Simplified PC single boiler, compared to PI baseline | Same initial status, needs, constraints and simulation objects; recording of tracking errors, binding violations, control changes and depletion times |
| 4 | Multi-boiler public demand and connection, load distribution, multi-target options | Equipment coupling and coordination constraints do exist outside the single machine; first, the online equipment mix is fixed and then the start-up decision is considered |
| 5 | 6 pages connected to complete process, trilingual report, experimental playback, unusual processing | Each indicator can trace sources, parameters and model versions; inadequate data, failure to solve, etc. are clearly addressed |

The impact of uncertainty in demand forecasting on fuel consumption and lack of fuel supply could be further studied, as could inter-predictation, binding interpretation and programme comparisons. These are enhancements that need to be sequenced after validation of the underlying process; no commitment to academic innovation or publication of the paper is made at this stage.

The evaluation indicator recommendations include projections of MAE/RMSE, vapour demand tracking error, pressure or fluid-level binding violations, changes in control, decomposition times, and fuel quantity and efficiency when there is a physical basis for comparison of fuel consumption.

**The next session will begin with a description of the project positioning and validation plan.**

The available project presentations are: “The project is oriented towards industrial steam boilers, establishing operational decision-making platforms in support of Russian, English and Chinese, comparing the performance of the supply and fuel consumption under clear constraints, taking into account demand forecasting, boiler response modelling, multi-purpose optimization and simplification; and initially using open data and replicability to be validated separately.”

(a) Prioritize four verifications for teachers: availability of curriculum data and acceptance of public data for simulation; Type of boiler, vapour status and permitted control range; Delivery deadlines and scoring priorities; Do you have a specified tool in the list of technology on the page 9 except Django? The report will first present the application audience, user needs, associated systems, mission names, targets and evaluation indicators. The whiteboard did not fully comply with the full procedure for delivery of the next class as required.

This round of cleanup does not start application development, environmental installation, training or deployment. The most valuable next implementation action is the validation of the environmental inventory and single boiler example for operationality, while establishing the basis for an interface that supports three languages from the first screen.
