# Local operation and recovery

This round only enhances the reliability of the software. `127.0.0.1`, does not use this configuration as an external deployment, real equipment access or security locking programme.

## Start and Stop

Double-click `启动演示.cmd` Or run `Start-Demo.ps1`. The entrance check the migration status before launching the subvisor. 2026-10-10 It manages Waters HTTP, calculates workker, early warning monitoring, model training four services; training and abnormality check run separately. Default port 8000. Unsettled explicitly refuses to start, and does not automatically cover or move the laboratory library.

 `Stop-Demo.ps1` Checks the project path, Python path, command and process creation time, then stop subvisor and its subprocesses through this project stop.request; it does not scan for other items.

Supervisor retreats from restarting (2/30 seconds) after web/worker exits, rather than disguise the aborted task as completed. If it itself is killed, Windows Job Object will end its own subprocess; The process itself will not be automatically restarted by the operating system. It is not currently a Windows service, but will need to restart the portal after it is shut down. Computation of interruption recovery and manual re-testing is provided by the mission module.

The Windows subprocesses are created to hang up, first bind Job Object, then resume execution, and avoid having the `.venv` starter produce a physical interpreter instead of a life cycle management. The starter, the actual interpreter and the offspring are included in the exit check; it cannot just watch the starter PID disappear and claim that the service has been shut down.

`tmp/run/supervisor.json` Record sub-process status, PID, number of restarts and library/port bindings; `supervisor.jsonl` 、 `application-web.jsonl` 、 `application-worker.jsonl` With services `*.stderr.log` Use structured JSON, single file rotation threshold 3 MiB, most 4 An historical file. The request log contains the requested ID, path, status code and time-consuming, without recording the request body, password or Cookie.

## Account numbers and permissions

If you do not log in, you can still choose to browse as a visitor. For the first time, you can set the administrator's username and password through the "Create Manager" entrance; the normal registration page does not automatically grant the administrator. There is no built-in administrator password. Initialization is only allowed for loopback requests, and database writing ensures that at least two entries are successful. 10 character, and checked for similarity by common Django passwords, pure numbers and user names.

Normal `POST /api/ops/register/` Creates a viewer and login automatically, with permissions allocated by an existing administrator; already logged-in session cannot be registered and toggle another account. Each address is registered separately. 15 min 5 The number of times a failed format/ password/repeat name is also taken in, and the login stream does not consume the number of registrations. The user name goes to the endspace, Unicode is standardized, and case checking renames are ignored when new; existing user names are not rewrited. `operations.0002_registrationattempt` Adds only a new registration trial form.

Login/registration/initiation of server sessions and CSRF; Browser does not write passwords or sessions into localStorage. The password of the page is confirmed before submission; The authoritative password rule is still implemented by the server. Returning the workpage allows only six local working area names and does not accept external URLs. Loss of connection does not automatically reissue the creation request.(b) Lack of access to e-mail retrieval services; Local maintainers can reset passwords using `manage.py changepassword 用户名` of Django.

An anonymous user can still read a demonstration; viewer can read only; an optator can submit and cancel a calculation task that he/she is authorized to operate; admin can also manage the account number, view the audit and create a backup. The service needs to reread the role each time the account number is disabled. The last valid administrator cannot be disabled or downgraded.

Login uses Django sessions and CSRF token, rotates token at login, and all API writing checks CSRF. 10 failed login from the same address 15 minutes. Sessions have a maximum of 8 hours and expire after closing the browser. The current HTTP Cookie only applies to the loopback, and is not configured for a public HTTPS deployment.

Constant signature key randomly generated from `.local/django-secret.key`, do not output to log, do not put in database backup. `BOILER_SECRET_KEY` Provide at least 50. Do not put `.local` Shares as open source. Replaces the key with a valid session.

Audit records of applied events such as account numbers, login, assignments and review of recommendations, API only allowed administrators to read and did not modify/delete the audit interface; this was not an immutable audit facility to prevent tampering with by its own database administrator.

## Backup online and stoppage recovery

The administrator can create an online SQLite snapshot in an interface or run:

```powershell
.\.venv\Scripts\python.exe backend/manage.py backup_database
```

Snapshot Default Save To `backups` ♪ With ♪ `.manifest.json`, Records SHA 256, byte, time, completeness check, and number of rows of each table. Use SQLite backup API to support the creation of consistent snapshots when the source library is still in use. Scope is database (experiment, account number, task, review, audit); open data files, model products, front-end construction and signature keys are not in this backup and should be kept separately with the project asset.

2026-10-04 Follow-up update: perform in-depth verifications when creating snapshots and preserve independence `.verification.json`. The daily health page refreshs only the file size, nanosecond modification/create time and file identifier to show the last complete check `checked_at` ♪ Not every time 5 Recalculates the entire file Hash and scans the database in seconds. The file or list changes `stale`;as old backups are shown when no validation records are available `unverified`. The administrator can click Re-Depth Validation on the Health Page `POST /api/ops/backup/verify/` Cache status is not real-time content recounting or anti-false signing. Reactivation is still independent and does not depend on this cache.

Independent delivery packages for software, models, open data and construction and clean catalogue start-up exercises [ Software delivery and unified validation](software-delivery-and-verification-2026-10-04.md). The database backup retention cycle is currently managed by the user; research experiments and review evidence are not automatically deleted. Login attempts, mission results and backup long-term capacity maintenance still need to be developed in conjunction with real usage.

Discontinuation of service before restoration, visible designation of backup and target:

```powershell
.\Stop-Demo.ps1
.\.venv\Scripts\python.exe backend/manage.py backup_database --restore "backups\所选快照.sqlite3" --destination "backend\db.sqlite3"
```

Restore first check list, Hash, SQLite integration and row numbers; The actual target library service port or subvisor/worker lock is still active and the operation is refused. Target database already exists to be stored in the same directory at `pre-restore` and validated before replacing the target. Do not skip the check simply because the user has reached the path. Restoring new database migrations will not be automatic; Keep a backup when needed, and then display it at `manage.py migrate`.

Exercise command `scripts/operations-recovery-check.py` Read only backup for the current library, in `tmp/reliability-2026-10-04/operations/recovery` Restore to another file and check all tables without covering the user database. `scripts/operations-concurrency-check.py` Resume refusals when the independent new library is certified and issued with initialization, final administrator protection and service locks; account numbers are only fixed clips for the isolation test library and no actual platform account numbers are created.

## Isolation Authentication Settings

Environmental variables `BOILER_DATABASE_PATH` 、 `BOILER_RUNTIME_DIR` 、 `BOILER_BACKUP_DIR` 、 `BOILER_JOB_RUNTIME_DIR` and `BOILER_PORT` Browser/process acceptance can be placed in a stand-alone library, directory and port. `serve_local` Still only listening. 127.0. 0.1. Use it. `python -m operations.supervisor` Compose these settings from the start of the backend directory. Do not let two subvisor use the same runtime directory.

Health interface `/api/ops/health/` returns HTTP, database, heart beat, task count and recent backup check-up status. Only web and database, tasker normally returns back to body; health interfaces normally do not represent valid models, correct on-site controls, or have passed long-term reliability tests.

Current round `scripts/supervisor-recovery-check.py` Yes. 8013 Injection of actual processes performed by the independent library: automatically restarting and restoring ready after the termination of the actual web/worker interpreter, respectively; normal stop.request and killing actual processes, all documented processes exited and the test port closed. `tmp/reliability-2026-10-04/operations/supervisor-99e9ad21/proof.json`. The script does not occupy the default 8000; 8013 When occupied, they fail directly and do not rob existing services.

Account/CSRF/Audit/backup 10 The Django test is passed. The file library is accompanied by a certificate `operations/concurrency-de6bde89/proof.json` medium, double initialized return 201 / 409 Two administrators are downgraded at the same time. 200 / 409, always keep an effective administrator and refuse to restore the target library with service locks. It validates local co-operation controls and cannot replace long load tests.

Officially available reference:[ Django Sessions and Accounts](https://docs.djangoproject.com/en/5.2/topics/auth/default/)、[CSRF](https://docs.djangoproject.com/en/5.2/howto/csrf/)、[Waitress](https://docs.pylonsproject.org/projects/waitress/en/latest/usage.html)、[SQLite backup API](https://docs.python.org/3/library/sqlite3.html#sqlite3. Connection.backup).
