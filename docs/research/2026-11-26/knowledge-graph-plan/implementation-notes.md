# Knowledge graph and fault simulation

Author: Claude User requests: "Put a map of knowledge on the system and look after it and then we actually add it to it and then do the simulation."

Practice: A quick first edition was made, but the content was true. The relationship in the drawings was indeed derived from data, and the simulations were indeed injected with faults, given points, and there was no “false drawings” by hand. The page marked the “first edition”. `方案.md` (No.) 2 Photo from Flickr page of the World Cup. 1 – 4 Simplified steps are achieved and follow-up is programme-based.

## 1.

**Backend `backend/kgraph/` (new)**
- `learn.py`
  - Craft skeletons: manual by boiler process 10 bar widget relationship.
  - Learning: public measurements using the Zhejiang boiler (Zhejiang boiler) 30 average of seconds, before 70% Study, later 30% The Granger type of test for each of the two stations: 10 The change in minutes improves the prediction of changes in B, leaving data for improvement in all three paragraphs. The arrow direction changes first by whom (relatively ahead), or in a larger direction; the relationship with the skeleton is marked with high confidence and used for diagnostic purposes.
  - Diagnosis: Each point is predicted from the upstream point, with a residual z value; the anomaly of each candidate origin is transmitted along a spectra, with the highest degree of cosine similarity (Root-KGD) to the actual residual pattern. The drop point is directly listed as the primary suspect.
  - Alarm threshold: Set with training session 200 normal window, target error rate 5%.
  - Simulation: Using the platform's own fail-injectors `replay/faults.py` (7 Type of failure) injects in a random window where data are left. `alerts/rootcause.py`.
- `views.py` / `urls.py`
  - `GET /api/kgraph/`: returns the map without model coefficients.
  - `GET /api/kgraph/simulate/?point=&type=&magnitude=&start=`: Run a simulation.
  - Both interfaces are read-only and visitors are available without saving anything.
- `management/commands/build_knowledge_graph.py`: Offline generation `data/processed/knowledge_graph.json` (version kg-2026-11-26.1).
- `tests.py` : 11 Tests. Synthetic data are able to learn "drive" relationships with direction, lag, positive and negative numbers; relationships that do not correspond to the skeleton are marked with low confidence and do not participate in diagnosis; no correlation between unrelated points; thresholds are derived from training segments; failure of injections can be found; breakwires can be identified; interfaces and parameters are normal.
- `config/settings.py` and `kgraph` application, `config/urls.py` and `api/kgraph/`.

**Frontend**
- New Page `#/knowledge` (`KnowledgePage.vue` ) and spectrograph components `KnowledgeGraph.vue`.
  - `Spectural' view: widget frames, points, lessons learned arrows (real lines with high confidence, false lines with low confidence, thicker lines with thicker ties); point arrows to see strength, lag, three-part test results, directional basis, conformity with skeletons; spot points to see up and down.
  - (a) A “simulation test” view: the selected point, the type of failure, the range and the data window shows the conclusions and ranking of the two methods, the alarm time; Point curves (raw data, post-injection, mapping expectations);(a) Diagram of the disability and threshold;(b) The graph toppointing of z values, the source of judgement, the true failure and the transmission path; Two methods, 5 for comparison; 280 Total accomplishment table and misreporting rate.
- Add "Knowledge mapping" to the left menu router.ts 、 App.vue, add an icon `graph` (AppIcon.vue In three languages, Chinese, English and Russian (in English) `kg.*` 、 `nav.knowledge`).

**Other**: Assistant's Knowledge Pack to include this page `interface_entry`, version up to platform -2026-11-26.1;operator's manual 3 This section is accompanied by a description of the page.

## 2. Results (`data/processed/knowledge_graph.json`)

- I learned. 24 article, of which 15 The bar corresponds to the process skeleton. The strongest relationship is between the flue oxygen volume and the cooling valve and the cooling water. 91% 、 95% ) between the main steam pressure and the bag pressure 97%.
- Alarm threshold z = 5.41 (training session set); data set aside 100 Misreporting of regular windows 6%.
- 280 A simulation failure. 7 Category x 10 Points x 4 A window, all set aside, random seeds 20261126):

| | No. 1 | Former 3 hit |
|---|---|---|
| Knowledge mapping methodology | 62% | 94% |
| Contrast (average offset, no mapping) | 52% | 74% |

  - Widget hit 82% The alarm rate. 85%, call the delay. 30 Seconds.
  - A significantly better graphing method is noise, oscillation, drift-type failure (the average of these types of failure varies little by comparison with the method).
  - Step failure control method first. 1 Change of Name 95% Yeah. 65% ) but before the two methods 3 All of them. 100%.
  - Both methods of freezing type failure are poor (i) 1 Call. 10% Follow-up needs to be specifically addressed.

## 3. Authentication

- `manage.py test kgraph` (SQLite) 11 Adopted.
- Front-end type check and build through.
- Isolation Preview: Temporary SQLite, Port 58731, started with `.claude/launch.json`, unconnected repository.
  - There are no translated text keys in the specs and simulation pages in the Central, English and Russian languages; no horizontal spills in the width of mobile phones at 375; and no errors in the console.
  - The details of the arrows are correct; the results are normal after changing the point and the type of failure (the main vapour flow step).
- Backend Full 675 Item (Separate SQLite) Passes ( Skipping) 2 (c) The right to self-determination, including the right to self-determination;
- Harmonization of receipt and inspection `node scripts/verify.cjs` 24 / 24 Adopted: `verify-system/verification.json` (The remaining logs were not submitted.

## 4. Limits (also written on page "i")

- There's only one coal-fired boiler. 5 Day data, most sites do not have units identified; not target plant data.
- What is learned is statistical linkages with lags, not proven causes and consequences; individual high-confidence relationships are physically weak (e.g. temperature-mitigation valves) and the first edition is not manually removed.
- Only sensor-type malfunctions were detected, and process-type malfunctions (wind deficiency, fuel disturbance) were not performed; the malfunctions were synthetic.
- Intelligent body not yet accessed: not registered `query_knowledge_graph` / `diagnose_with_graph` tool, the diagnosis is done by direct page call interface.
- No details of the response to the alarm.

## 5 Submission of notes

- Keep Codex unsubmitted when the knowledge package is submitted LoginDialog.vue Old fingerprints (new fingerprints in the working area), and 11-24 、 11-25 The same is true.
- Backup: `backups/2026-11-26_knowledge-graph/` (settings.py, urls.py, router.ts, App.vue, i18n, navigation.json, work area manifest, operator's manual, README). AppIcon.vue Only one icon was added, and the original document is available at git.

## 6. Added on the same day ( 11: 22 Create a forecast task 13: 00 Before display on the official platform, open DeepSeek, automatically login administrator when the web page is open)

- **Smart body access knowledge map**: new read-only tool `query_knowledge_graph` 、 `simulate_sensor_fault` (`backend/assistant/agent/kgraph_tool.py`, registered in registry.py; Toolset version not changed. The knowledge package is platform -2026-11-26.2. `manage.py test kgraph assistant` 162 Adopted.
- **DeepSeek Open**: `.local/deepseek.json` Create a forecast task read true (key previously configured, unviewed, unchanged; original file backed up as `.local/deepseek.json.bak-2026-11-26`; New `.local/agent-policy.json` :att_live_enabled=true, single upper limit 0.05 United States dollars, ceiling per day 1 United States dollars. Measure a real call: model deepseek-flash calls correctly `query_knowledge_graph{"point":"oxygen_left"}` It's working. 443 A token.
- **Auto-entry administrator**: submission to Codex 11-12 Writes automatic desktop login (as submitted, never submitted before). After double-clicking " Starting the boiler platform ", the browser opens the address with a one-time bill and automatically logs in to the sole administrator; limits the machine, 120 In seconds, it is valid once; no automatic log-in (intentionally, to avoid being transmitted to anyone who becomes an administrator) is accessed via a temporary offline link or proxy.
- **The official platform has been restarted to a new version**: stop- Demo.ps1 Desktop- Platform.ps1 -Action Start; no to move. `/api/kgraph/` Normal interface with simulation, page resources are newly constructed, audit logs are in 11: 28 It's been recorded once. `auth.desktop_login`. Temporary offline sharing was supposed to be closed, not reopened.
