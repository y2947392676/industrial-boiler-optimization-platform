# System packaging and delivery validation

This round implements locally achievable items in engineering, front-end and in-house assessments, based on the user's authorization “as you say these changes”. The objective of the modification is long-term use and handover, without adding field data or changing the original boiler, ANN, optimization or control calculation.

## Directly viewed changes

The overview is organized according to "Strategic process maps/equipment event review trends ". The review column defaults that clicks on "Examination" to enter evidence, comment and process history; "All original events" are always available. Pressure and measurement of risk keep a visible hint that 3D is still used as an equipment interpretation view.

Review shows that the policy is saved on the current browser and can be closed or adjusted. Default minimum delivery difference 0.1 t/h, continuous threshold 2 Minutes, affect only the current/reviewed list `delivery_shortfall` Snippet; the current range only uses data from before the cursor. Unknown values or time information are kept for manual checking. 0.004 t/h clips may not be included in the priority list, but the current actual gaps, original events, and records of kept reviews are not deleted. This is not a factory alarm threshold or model parameter.

The experimental record supports page breaks, scenes and Moscow calendar dates. The selection can be kept across the page, and comparability checked according to their original results. The task record adds the same page, date and scene filter, as well as the status, calculation type filter. Empty results and reading failure are clearly shown; reading failure keeps the previous list and hints instead of being recorded.

## Interface and code boundary

`GET /api/experiments/` and `GET /api/jobs/` Keep original `experiments` / `jobs` Numeric fields, add `page,page_size,total,total_pages,has_next,has_previous`. Default per page 20 Max 100 Press `-created_at,-id` Sort. Date contains two ends of the day, empty set is no. 1 / 1 Pages, page numbers are too condensed to the end. Unknown, duplicated and illegal parameters return 400. The list query does not contain complete results, the permissions rules are the same. Reconnecting active tasks is used `status=active`, does not depend on whether the mandate can be included on the first page of history.

 `frontend/src/contracts.ts` Defines and validates Experiment, Frame, Optimization, page breaks and key extensions. Core reading accepts unknown first, then validates the TypeScript type assertion as a server data validation. Non-values, non-limited values, duplicate device identity, time reverses or unlawful optimization results are rejected; The missing fields of the old experiment were kept missing, and fingerprints of extended and scientific sources were retained.

Task sessions, playbacks, experimental lists and reports are exported to `frontend/src/composables`. The mission logic retains the key epoch and accounts and supplements the protection of late and reconnected responses in the same session that do not cover the new task. The report freezes the experimental snapshots before requesting current proof, and only adds current control evidence to the SHA256 match. `tsconfig.contracts.json` opens the module; The entire project has not yet declared the total removal of any or full quantity.

The health round is separated from the complete back-up verification. `verified` indicates that it was fully validated at the last time at `checked_at` and that the current file metadata remain unchanged, and does not mean that every refreshment is reinstated in Hashi. The file changes to shale and the old backup is unverified; The administrator is re-corrected by `POST /api/ops/backup/verify/`. The recovery path is still fully verified. Existing services and new startup are now using the same overall ready condition, and the page can respond but not all are available when the worker is not available.

## Local validation and delivery

Backend 95 Item plus current round 17 Total 112 The item is adopted and contains a break exceeding the maximum of the original record, the Moscow date boundary, the scope of permissions, the list of SQLs not taking results, as well as healthy reading without in-depth scanning, backup change invalids, visible verification rights/CSRFs.

Unified Validation Entry `pnpm --dir frontend test` Manages new libraries, random ports, migrations, service life cycles and real browsers. Real process validates account numbers, calculations, playbacks, reviews, backups, cancellations and retests; history tests are created separately 65 It's an experiment. 125 Task, check by actual API more than old 50 / 100 The upper limit records, cross-page comparisons, old format playbacks, group filters and trilingual screens. The front-end checks the data compacts, session/presentation of competitive and review displays strategy separately; review the fixure validation separates the records from the real API persistence validation.

The software delivery package consists of source code, front-end construction, model and open data, lock files and migration, recorded item by item SHA256. Excludes actual databases, passwords/conferences, signing keys, virtual environments, node_modules and logs. The clean catalogue exercise has installed Python and locked dependencies to re-assemble after extraction services; It does not claim to have completed the dependent installation of the new operating system, much less to have been prepared for a complete plant.

Final code, evidentiary fingerprints, number of tests and actual record retention checks recorded in Checklist for the current round (local project archive). The previous report is not rewrited as evidence in this cycle. [ Manual for Local Operation and Recovery](local-operation-and-recovery-2026-10-04.md)I'll see you at delivery. [ Software delivery and unified validation](software-delivery-and-verification-2026-10-04.md).

## Practical limitations retained

No access to on-site equipment, no target plant identification data, no on-site control or energy efficiency inspection. The permitted boundaries of publicly available research data are maintained. The complete results of the mission and the experiment are still stored over and over again; Long-term capacity policies, such as backup/audit, have not been automated and no space is being exchanged for the deletion of historical research evidence. Currently deployed locally, single worker/SQLite has not claimed to have been multiple-manage, long-term load, power outage or retrofitted. The front-end ECharts/Three component construction package is still large and the construction warning remains valid.
