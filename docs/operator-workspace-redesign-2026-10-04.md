# Operator workspace redesign

This round completes six pages of the entire version under the user's mandate to “do what you think you want before you see”. Vue, Django, research models, open data and local experiments are kept. The page uses a readable, natural vertical layout to replace the previously compressed desktop single screen layout.

## How to View

Double-click the root directory `启动演示.cmd`, browser opens `http://127.0.0.1:8000`. There are already tabs available at `Ctrl+F5`. Dependence, fonts, charts and 3D assets are on-line, showing no reliance on the extranet. Local platform stopped after debugging.

It is suggested that you should first check in order: run the overview ⁇ predictive analysis ⁇ optimize the workstation ⁇ control experiments ⁇ experimental records. The top right corner " Models and Methods" opens the corresponding principle on the current page.

## Pages and Behaviours

| Page | Actual changes | Screenshots |
| --- | --- | --- |
| Run Overview | Large indicators, three boiler convection surges, selected equipment checks, event time bands, supply and demand linked to pressure maps; retention process/3D/point/incident transition | Overview (local project archive) |
| Public Data | Three source selection, loading between original lines, signal selection, chart and record location; meaning of time and unit retention source | Data (local project archive) |
| Analysis of projections | Validation set selection separated from current view model; complete test set indicators, actual time interval trends, disability, model comparison and inter-area table | Projections (local project archive) |
| Optimization of the workstation | Demand input, candidate curve, solver status code, three boiler load distributions and all candidate lists; selected options for dynamic validation | Optimization (local project archive) |
| Control experiments | Supply and demand/pressures, step control instructions, heat retention, PI indicator comparisons; advanced models to show pre-control observations and the eight-step plan | Control (local project archive) |
| Experimental records | Recent 50, scene filtering, choice of two parallels, condition check, original playback | Experiment (local project archive) |

 3D Device View (local project archive)Retains equipment details. Russian narrow screenshot (local project archive) Displays a response layout. Pages, formulas and interactive support for Chinese and Russian.

## It's a direct connection log.

Models and Methods Workstation (local project archive) There are seven modules: Data, Physical Processes, Forecasting, Optimizing Distribution, State Estimates, MPC Control and Experimental Evaluation. 18 KaTeX formulas show variables, units, assumptions, current replay frame readings and locations of provenance against the current code.

- The difference between the production and the actual delivery is explained by boiler heating, inter-sector energy revenues and expenses, and stock of mother tube quality.
- An independent source of training to identify ANN/Ridge/continuing values on publicly available data for comparison and control predictors. 220 sample points are for preview purposes only and do not recalculate the full test set MAE.
- The static phase contains a list of SLSQP partial decompositions, with no commitment to global excellence. Dynamic policy weights do not change the static candidate selection.
- Individual MPCs, three eight-step MPCs, and monitors each describe; observations are available at control step t and the post-implementation process is at the next step. Pressure soft restraints are not equal to hard security.
- Fuel comparisons show a combination of delivery, supply shortages, pressure and late start-up energy. There is no automatic declaration of energy savings based on a lower single fuel.

## Data and interactive questions for the current round

1. The model selected on the projection page is not consistent with the main indicator: the cards and curves are now synchronized with the viewing model, and the validation set recommendations remain independent.
2. The interval records are drawn at equal intervals: the real numerical time coordinates are changed; when the time is invalid, they are clearly reduced to the source line number.
3. Displays the link after the sample skips the missing values: History API returns the breakout position of each field and detects the missing sections that have been jumped between the sample points. 86, 400 Two instances of this were verified in the boiler records.
4. Control command time labels are followed by error in frame, equipment is misfitted by location, and mismanufacturing when delivery is missing: processed by real control time, device ID, field synonym.
5. There is no basis for the experiment to show that the conditions are still consistent: check the demand/capacity trajectory, initial state, process parameters, fingerprints, restraints, units and information conditions.
6. The bullet window switch lost keyboard focus, multiple requests lead to premature recovery of the running buttons: repaired and directed back.
7. A small positive gap is rounded to 0.00 but shows a reminder: change to `<0.01` and so on.

## Validation records

- `pnpm --dir frontend build`: TypeScript passes with production construction. Sheets, rationale and evidence panels are loaded on demand; the construction still suggests that the initial diagram pack and 3D packages, as required, exceed 500 kB, and this is maintained.
- `python backend/manage.py test api --noinput` : 53 adopted, including new 5 API testing for the source data interval/missing breakline.
- `scripts/operations-check.cjs` : Original 14 The semantic examination of the data passes.
- `scripts/workbench-semantics-check.cjs`: 12 Time, delivery, equipment, initial state and comparative conditions check passed.
- `scripts/forecast-chart-check.cjs --browser`: 15 source indicators, real value axes, breaklines, zooms, legends, keyboards, and PNG check passed.
- Six pages x three languages x desktop/cellular layout check passed; two additional sets of data are covered by the projection page. The page is allowed to scroll vertically and the long table is rolled horizontally within its own container.
- Logical workstation complete. 7 Modules, 18 formulae, actual frame reading and trilingual validation; after focus recovery 39 The target return is passed. The record of the first failure and after the restoration is maintained.
- Actual UI complete optimisation program dynamically run save export (experimental) 19 ) and three MPC/degradable sensors 120 Step Run and Playback (Experience 20 It's an experiment. 20 Yes. 4 Obsolete measurement steps; export control reports SHA 256 It's consistent with the binding values of the experiment.
- A state of the button is also used for the delayed response to the check and request; it does not send a new test request to the service and does not serve as a model result.

Detailed machine records and source prints are available. Validation in current cycle (local project archive). The browser check is kept at `tmp/frontend-rebuild-2026-10-04/qa-*`; backup is available before editing in the same directory at `before/`.

## References and boundaries

Adopt [Apache ECharts](https://echarts.apache.org/handbook/en/basics/import/) Chart and chart mechanisms [KaTeX](https://katex.org/docs/api). See Arco Design Pro Vue, Vben, shadowcn-vue's workspace level and component organizations without their business examples and without copying the entire management template. Version, permission and actual use range Source Index (local project archive)The extensive pre-survey is kept as an independent record.

The current round upgrades are the operational interface, evidence expression and data reading reliability. The current process is still a recording of hypothetical analog objects; independent, non-temperature prototypes have not yet reached the control closed loop; no additional target plant tagging data or industrial energy efficiency validation has been added.
