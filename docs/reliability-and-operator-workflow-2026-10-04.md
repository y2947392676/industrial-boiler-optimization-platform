# Reliability and operator workflow

User authorization for current cycle: no real-use scenario access, reliable operation, and improved interface around duty assignments. Original course information, training products and algorithms have not been modified; scientific proof source fingerprints still match.

## Delivered acts

### Lasting Count Tasks

Simulates and optimizes the submission of the task first to return the task ID, then to be calculated by an independent workingr. The state is queued, running, successful, unsuccessful, cancelled, interrupted or timed out.(a) Task retention configuration, time, sponsor, error and link to the original task; Successful results are preserved in the same database service as the experiment. The same user, same calibration or other key returns the same task with the same parameter, and the same key returns the same task with different parameters at 409. Queue by default up to 8 Queue jobs, done by single worker, and the default single task 180 hard timeout.

Cancel and timeout will terminate the actual calculation process tree. Windows sub-processes are created by hanging up to include the Job Object before resuming the execution, covering the two tiers of the Python virtual environment and the real interpreter. Worker restarts the unsubmitted running task record to be aborted, pending a significant re-testing by the operator; no silent rerun for uncertainty.

The front-end can query the job that is still running after it has been refreshed and re-open the completed result from the job record. The process of restoring the delay in initializing the new result, the old session response to the new identity, the loss of track of the cancelled task, and the cancellation of the request happens to be successful but the result is not loaded. The task does not have a false completion percentage.

API Change: `POST /api/simulate/` 、 `POST /api/experiments/` 、 `POST /api/optimize/` Also return task description, usually HTTP 202; external scripts need to be rotated `GET /api/jobs/<id>/`. `GET /api/optimize/` Read only recent successful optimisation and return when no history exists 404. The new interface uses uniform `/api/jobs/`. The script of the old phase browser needs to be updated if it assumes simultaneous return of the complete simulation; the current script is already using the new contract.

### Account, operation and restoration

The first administrator is set up by the user of the machine without a pre-defined password. The service-end execution authority and the CSRF verification, the last valid administrator may not be disabled or downgraded; the audit retains identity, time, movement and object.

Local entry is changed to Waterress + Subvisor + worker. Web/worker exits with re-entry by 2-30 seconds, with output and request logs rotated. Health pages check Web, databases, computation processes, queues and recent backups.SQLite online backup with SHA256, completeness check and table lines; Pre-recover check service cessation, backup consistency, and maintenance of old library.

Current status (image in the local project archive)

### Duty review process

The overview is based on an "unusual footage simulation evidence verification proposal processing records and results" organization. Supports the current, pending review, full-session filtering, synchronizing events with playback; confirmation of receipt, preservation of notes, case resolution, review of operator history can be made for existing experiments. Public default previews do not save for review when there is no experimental ID, but must be log-in and stored first.

The review event must actually exist at the point of departure of the selected segment of the experiment, and the time must be the only and consistent. Each time a desired version is submitted, the old version is submitted with a conflict of return, the interface is kept in draft and reloaded.

Three languages, mobile phone layout, missing data, read-only identity, failed re-testing, and keyboard window operations are checked. The following screenshots are checked using clearly marked browser kits, not plant data or actual user processing records.

Duty review interface (browser kit) (image in the local project archive)

## Validation and data protection

A uniform index of evidence:validation.json (local project archive). It records the evidence file and the realization file SHA256, distinguishing between real local API, isolation process, browser kit and user platform only.

| Authentication | Results and scope |
|---|---|
| Django Full Test | 95 was adopted, 0 failed; Including former API 56, Jobs 19, operations 10, reports 10 |
| The actual browser process in the stand-alone library | 24 Passed: Initialization/entry, submission, refreshing, retrieval of results, review, conflict, audit, backup, permission and trilingual phone interface |
| Actual Job Action | 5 was adopted: Optimizing results, cancelling, retrying new task linkages, retaining original cancellation records |
| Review interface browser folder | 36 pass; no real POST, specializing in missing, conflicting, read-only and failed states |
| Calculating process failure injection | 6 Passed: singleworker, forced killing, interrupted recovery, cancellation, hard timeout, one-time saving |
| The daemon's down. | Actual Web/worker interpreter recovered after killing, normal stop-out of whole tree, all exit of process after daemon is killed; independent port 8013 closed |
| Delay responding to competition | 6 pass; extract from the actual front-end and verify it with controllable Promise, without impersonating a full browser test |
| Account simultaneous and restored locks | Only one of the two initializations was successful; one of the downgrading administrators was retained; the service lock activity was refused to resume |
| Database Restoration | Read only online backup from the library and restore it in stand-alone target; Hash, integrity, same number of table lines |
| Actual 8000 entrance | 10 read-only inspection, no POST; six workspaces, running health, first account form, keyboard closure and no JS uncaptured anomaly |
| Frontend Build | vue-tsc and Vite pass and still > 500 kB subcontract volume hint |

Create a stand-alone backup before and after upgrading. Original user database **21 A field-by-field sequenced experiment SHA 256 Fully consistent**, no account numbers, tasks or review records were created for testing in the library. The database has been migrated and new services are already available `http://127.0.0.1:8000` Starts, Web, database and worker are ready. For the first time, you set up a personal administrator account with Run and Account Number Quantities.

## Boundary reserved

- No access to on-site data or equipment, no targeting plant tagging, and no change in the algorithm returns conclusion.
- `check --deploy` The original lack of intermediates and fixed weak keys has been addressed.HTTP, which is still the current HTTP, maintains W004/W008/W012/W016 Four HTTPS, HSTS and Security Cookie alerts without silent shielding; The offline production deployment was not completed.
- Supervisor can restart the web/worker subprocess; it has to rerun the start-up portal when it is killed or the computer is restarted, and the Windows service has not yet been registered.
- Database snapshots do not contain open data, training models, front-end builders or signature keys; project assets need to be kept separately.
- The default Bootstream still follows the first sync calculation and caches the default simulation of the true logic; the calculation submitted by the user is in constant queue.
- There are clear types of new tasks/meetings/review data and old research interfaces still exist `any` / There is no claim that the strict type of full-silo relocation has been completed.

Start, stop, environment variable, backup restoration command and account range [ Manual for Local Operation and Recovery](local-operation-and-recovery-2026-10-04.md).
