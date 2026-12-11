# First release verification

Validation date: 2026-10-01 Target delivery: 2026-10-08 Classroom presentation. The current range is a prototype of local courses.

| Inspection | Result | Evidence |
| --- | --- | --- |
| Course source documentation | Three originals SHA256 consistent with the original list | `sources/来源清单.json` |
| Public Data | All original and processed documents SHA256, size, source identifier and line number verified | `scripts/prepare_public_data.py --verify-only` |
| Revert Data | Offline reconstruction of three processing files in line with original processing results SHA256 | Data Project Validation Record and `data/README.md` |
| Frontend | TypeScript check and Vite production build pass | `frontend/dist`; available at `frontend/pnpm-lock.yaml` |
| Backend | 11 test passed, including distribution, non-feasible demand, control rate, same scenario, aggregate fuel, storage back, no future demand leakage, open demand plug-in and static route segregation | `backend/api/tests.py` |
| Single Port Start | Start, stop, restart script approval. | `Start-Demo.ps1`、`Stop-Demo.ps1`;`tmp/run` |
| Page | Six pages are loaded and three public data sets are readable | `scripts/ui-smoke.cjs` |
| Trilingual | It's normal for the Russian-British to switch to normal. | Ibid. |
| Interactive | Select the optimisation scheme, run the reduction scene, experiment playback, JSON report download pass | Ibid. |
| Small Screen | 390 pixel width running overview without page-level spills | `tmp/ui/mobile-zh.png` |
| Offline resources | Browser prevents all non-localhost requests, the process is still passed; actual external requests are 0 | `tmp/ui/ui-test-results.json` |
| Browser Error | In the detected process, pageerror and console error are available at 0 | Ibid. |

Browser validates the use of an independent headless Chrome without connecting to other items or existing browser sessions. The test uses `http://127.0.0.1:8000`, the classroom single port mode, instead of testing only the Vite development server.

I'll see you on the interface. Run Overview in Russian (local project archive) and Chinese Run Overview (local project archive). The screenshot is the actual running interface, not the draft. The flame and water table animation is indicative and the values are derived from teaching simulations.

This record does not constitute an industrial equipment validation. ANN has not yet entered the MPC; model training has reached an iterative ceiling; simulation equipment parameters and efficiency are teaching assumptions. [ Description of models and data](models-and-data.md).

## 2026-10-02 A screen interface review

The second interface adjusts layouts, diagrams, trend and candidate maps, table breaks for desktop pages. Models, simulations, and back-end data processing are not remodified or trained in this round.

| Inspection | Result | Evidence |
| --- | --- | --- |
| Compile | TypeScript check and Vite production build pass | `frontend/dist` |
| Desktop Matrix | 5 Dimensions x 3 Languagex6 90/90 | `scripts/viewport-check.cjs`;`tmp/ui/viewport-check/results.json` |
| Check the dimensions. | 2557 × 1345 、 1920 × 1080 、 1536 × 864 、 1366 × 768 、 1280 × 720 CSS pixels; device pixels to 1 | Idem; hide content without using whole page scaling |
| Content integrity | No page spills, cards cut, key buttons crossed or embedded content scrolls | Idem; rehabilitation of KPI bottom spill from initial inspection |
| Historical data | Three sources switch normal to the next page, and the page is actually changing the data line | Ibid. |
| List of long experiments | 24 test data in browser, first/second/end page, 45 all independent check points passed | Report `fixtureCheckpoints` 、 `layoutFixtureSummary`;simulation lists do not write to databases, not model results |
| Interactive regression | Language switching, paused positions, candidate selection, downscaling, experiment playback, JSON export pass | `scripts/ui-smoke.cjs`;`tmp/ui/ui-test-results.json` |
| Cellular Compatibility | 390px width running overview without horizontal spills, using vertical layout | Ibid. |
| Errors and Networking | The error in the detected process browser is: 0 External requests 0 | Two browser reports |

Actual running screenshot: 1366 x 768 Chinese (local project archive)、 1366 x 768 Russian (local project archive)、A summary of the user screen sizes in Chinese (local project archive)、 New Optimizing Desktop (local project archive). The values in the screenshot are still derived from teaching simulations, and water levels and burning indicators are indicative.

“No scrolling” covers each of the above-mentioned desktop sizes; long tables are viewed by turning pages and navigation is used to switch six types of tasks. Cell phones, narrow-sighted areas with a browser magnified, and long windows indicate that they are not committed to all of them.
