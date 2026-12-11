# Boiler Operation Platform: Administrator Handbook

Version: 2026-10-31 (phase 0). Below, "platform folder" means the folder the platform is installed in (on the development computer it was `D:\Codex\工业锅炉智能优化平台`). Chinese original: [管理员手册.md](管理员手册.md).

## 1. Components

| Part | Description |
| --- | --- |
| Web service | Django + waitress at http://127.0.0.1:8000 (since 2026-11-08 both / and /v2/ open the new interface; the old interface is at /legacy/) |
| Background processes | Calculation service (simulation and optimization jobs), early-warning monitor and model training, started together by the start script and restarted by a watchdog |
| Database | Local MySQL 8.4, Windows service name `MySQL84`, business database `boiler_platform`, account `boiler_app` |
| Private configuration | `.local\` (database connection, secret key, DeepSeek configuration). **Never copy it into any upload package or chat** |
| Logs and run state | `tmp\run\` (health status, service logs, daily backup log) |

## 2. Single operations entry point

Double-click **`平台运维.cmd`** ("platform operations") in the platform folder to open the menu, or run it from the command line with an argument, for example `平台运维.cmd status`.

| Number / argument | Purpose |
| --- | --- |
| 1 / status | Shows the status of the web service and each background service, MySQL84, the latest backup and the latest restore drill |
| 2 / start | Starts the platform (starting MySQL84 first if needed); same as the desktop shortcut "启动锅炉平台" ("Start boiler platform") |
| 3 / stop | Stops the platform and shuts down MySQL84 properly; same as the desktop shortcut "关闭锅炉平台" ("Stop boiler platform") |
| 4 / backup | Makes an online logical backup immediately; MySQL84 must be running |
| 5 / drill | Rehearses restoring the latest backup on a newly created temporary MySQL instance, without connecting to the production database |
| 6 / build | Rebuilds the front end (after changing the interface); refresh with Ctrl+F5 when done |
| 7 / admin | Shows the MySQL resilience settings (see section 5) |

The existing `.cmd` files in the root folder and the desktop shortcuts still work.

## 3. Shutting down

Before turning off the computer, double-click "Stop boiler platform" or run `平台运维.cmd stop`. When Windows shuts down it gives services very little time to stop, and MySQL was killed several times because of this (see `docs/research/2026-10-29/mysql-crash/`).

## 4. Backups and restore drills

- **Location**: `backups\boiler-mysql-<time>-<number>.sql`, with a `.manifest.json` of the same name (table list and SHA-256) and a `.verification.json`. Each backup is about 0.9 GB.
- **Manual backup**: menu item 4.
- **Daily automatic backup**: after running the script in section 5 with `-Apply`, a scheduled task calls `scripts\admin\Nightly-Backup.ps1` every day at 02:30. It skips automatically when the database is not running or a backup was made within the last 20 hours, and writes the result to `tmp\run\nightly-backup.log`. The script **never deletes old backups**; when disk space is tight, delete old backups by hand only after a drill on a newer backup has passed.
- **Restore drill**: menu item 5, recommended once a month and before any major change. It imports the latest backup into a temporary MySQL instance (random port, temporary folder), checks the table list, runs CHECK TABLE on every table and compares row counts, then deletes the temporary data. The result is written to `tmp\restore-drills\<time>\restore-drill.json`; `status` `passed` means it passed. The 2026-10-31 drill of the 10-25 backup passed: the import took 48 seconds, 43/43 tables were sound and the key counts matched the snapshot taken at backup time (`docs/research/2026-10-31/phase0/restore-drill/`).
- **Restoring a backup to the production database**: this cannot be undone. Stop the platform first, preserve the current data directory, configuration and error logs, and let the person in charge decide. The command is `backend\manage.py backup_database --restore <backup> --destination boiler_platform`; the detailed rules are in the "MySQL testing and recovery isolation" section of `AGENTS.md`.

## 5. MySQL resilience settings

Script: `scripts\admin\Set-MySQLResilience.ps1`.

| How it is run | Result |
| --- | --- |
| Without arguments | Only shows the current settings and the changes it would make; changes nothing |
| `-Apply` (administrator) | MySQL84 restarts automatically after an unexpected exit (after 1 minute the first two times and after 5 minutes the third time; the count resets after a day), and the daily backup task is registered |
| `-Undo` (administrator) | Reverts both of the above |

To run as administrator, right-click "Windows PowerShell", choose "Run as administrator", then run:

```powershell
& '<platform folder>\scripts\admin\Set-MySQLResilience.ps1' -Apply
```

Adding a Defender exclusion for the data directory is not recommended: the 10-29 crash only happened around the same time as a Defender update, and there is no direct evidence linking them. If it happens again, preserve the logs first and then discuss.

## 6. Testing rules (when changing code)

- Back-end tests run only on an isolated SQLite database or on a temporary MySQL instance created automatically by `scripts\verify_mysql.py`. **Never create a test database on the production instance on port 3306**, even if its name contains "test".
- Browser checks use an isolated preview created by `scripts\verify_agent.py --preview` (separate database, random port, synthetic accounts).
- After changing a source file of the assistant's knowledge (listed in `backend\assistant\knowledge\loader.py`), review the knowledge material and bump the version with `scripts\update_agent_knowledge.py --write --version <new version> --reviewed-on <date>`; otherwise the assistant refuses to run with `knowledge_source_changed`.
- After changing `backend\api\engine.py`, `advanced_control.py`, `plant.py`, `predictors.py` or `data.py`, the control validation under "Engineering evidence" becomes stale (it records fingerprints of these files). Rerun `scripts\research\evaluate_advanced_control.py --output-directory docs\research\<date>\... --report-date <date>`, confirm the control results match the previous report, then point the `control` path in `backend\api\engineering_reports.py` to the new report. From 2026-11-13 to 11-23 it stayed stale for exactly this reason (see `docs\research\2026-11-23\system-check\说明.md`).
- After changing code, run the unified acceptance check `node scripts\verify.cjs --output <folder>` once (isolated database and services, browser checks included) and confirm that every stage passes.

## 6a. Efficiency curves in the boiler house configuration

"Optimization and control → Methods and validation → Boiler efficiency (indirect / heat-loss method)" can compute an efficiency curve for each boiler in batch from site flue-gas temperature and flue-gas oxygen content. The result is a curve in the same format as the boiler house configuration (`config_curve`). The platform never writes it into the configuration automatically. Whether to replace the teaching-assumption curve with it, and from which date, is decided by the administrator after checking the data source and the entered values such as q5 (radiation loss); the source is then noted in the configuration remarks.

## 7. Accounts and permissions

- There are three roles: administrator, operator and viewer. On first run, when no account exists yet, the top of the new interface shows "Create administrator"; click it to create the first administrator in a dialog (only possible on the computer running the platform; other computers are refused). The `createsuperuser` command in the [Installation guide](installation-guide.md) also works.
- Account management (adding accounts, changing roles, enabling and disabling, resetting passwords) is in the "Account management" panel on the "System" page of the new interface, visible only to administrators. At least one enabled administrator must remain: the only administrator cannot have its role changed or be disabled. Making someone an administrator, disabling an account and changing your own role each ask for confirmation again. Every change is written to the audit log.
- Other people can register themselves in the "Sign in" dialog. A newly registered account can only view until an administrator assigns a role.
- Changing passwords (since 2026-11-24): anyone signed in clicks "Change password" on the "Account" card of the "System" page and enters the current and the new password; their sessions in other browsers or on other computers are then signed out. When someone forgets their password, an administrator clicks "Reset password" for that account in "Account management", sets a new password and hands it over in person or through a reliable channel; all existing sessions of that account are signed out. The audit log records only who reset whose password, never the password. There is no e-mail recovery. The command `<platform folder>\.venv\Scripts\python.exe backend\manage.py changepassword <user name>` still works (for example when the only administrator forgets the password).
- Editing site information, the audit log and full backup verification are for now under "Settings" in the old interface (/legacy/).
- Passwords must have at least 10 characters and must not be a common password or digits only. A sign-in session lasts at most 8 hours and ends when the browser is closed. Failed sign-ins are counted over 15 minutes: after 10 failures from the same computer, or 20 failures in total for the same account from other computers, sign-in is paused until the 15-minute window has passed. Sign-ins on the computer running the platform are not subject to the "20 per account" limit, so an administrator can still sign in locally while someone elsewhere keeps guessing the password. Entering the wrong current password when changing a password also counts.
- Viewing needs no sign-in; acknowledging alarms and submitting calculations need an operator or administrator account; only administrators can change system settings.

## 8. Temporary external sharing

The desktop shortcuts "开启临时网址" ("Open temporary link") and "关闭临时网址" ("Close temporary link") are for temporary remote demonstrations: visitors from outside can only view, not sign in or change anything. The free account allows at most 4 hours per session and 1 GB of traffic per month. This feature should be disabled in a production deployment at a plant.

### Plant mode (since 2026-11-08)

Write the following into `.local\site.json` and restart the platform to enter plant mode (without the file, the platform stays in the original local mode):

```json
{"factory_mode": true, "lan_hosts": ["boiler-pc", "10.20.0.15"], "bind": "10.20.0.15", "https": false}
```

- Temporary external sharing refuses to start (`scripts/temporary_share.py` reads the same file; if the file cannot be parsed, plant mode is assumed).
- Host names or IP addresses in `lan_hosts` may access the web interface; `bind` is the address the web service listens on, and only in plant mode may it be something other than 127.0.0.1.
- Set `https` to true only when a reverse proxy in front handles HTTPS; the sign-in cookie is then sent only over HTTPS. Setting it to true while accessing over plain HTTP makes sign-in impossible.
- `trusted_proxies` (optional, since 2026-11-24, plant mode only): the list of the reverse proxy's own IP addresses, for example `"trusted_proxies": ["127.0.0.1"]` (when the proxy and the platform run on the same computer). Only for requests from these addresses does the platform read the real client address from `X-Forwarded-For`, so that failed sign-ins are counted per computer. Without it, everyone behind the proxy shares the proxy's address, and one person entering a wrong password 10 times locks the whole plant out for 15 minutes. The proxy must set `X-Forwarded-For` (IIS ARR, Caddy and nginx all support this). Leave this setting out when there is no proxy. Creating the first administrator is also judged by the real address, so access through the proxy is refused for that step.
- If the configuration is wrong (unknown field, malformed host name, binding to an external address outside plant mode, and so on), the platform refuses to start and says which entry is wrong.
- "Site information" on the System page shows whether the platform is in local or plant mode and whether temporary external sharing is disabled.
- Setting up the reverse proxy and HTTPS certificate (for example with IIS or Caddy) has not been rehearsed on the development computer and needs separate confirmation when required.

## 9. Operations assistant (DeepSeek)

- Enter the key locally with `配置DeepSeek密钥.cmd` ("configure DeepSeek key") in the root folder; it is stored only in `.local\`. The switch stays off after saving.
- The switch on the production platform is currently off. Real calls cost money, so turning it on needs a decision by the person in charge; the platform has cost limits per question and per evaluation run.

## 10. Troubleshooting

| Symptom | What to do first |
| --- | --- |
| Port 8000 does not open | `平台运维.cmd status`; read the logs in `tmp\run\`; check whether MySQL84 is running |
| Start-up reports a database error | The start script distinguishes "migrations pending", "database connection failed" and "configuration error". For a connection failure, check the MySQL84 service and the MySQL error log first. **Do not modify or delete the data directory yourself** |
| Start-up says "a database upgrade is needed" | Normal since 2026-11-25: when there are new database migrations, the start button first backs up the database automatically (into `backups\`; it only counts as successful once verified), then upgrades, then starts. The production backup is about 1 GB and takes a few minutes. Results are in `tmp\run\upgrade-*.json` and `tmp\run\upgrade-last.log` |
| Start-up says "the automatic backup did not succeed" | Nothing was upgraded, the platform did not start and the database is unchanged. Read the reason in `tmp\run\upgrade-last.log`: `not_enough_disk_space` means the backup disk lacks space (at least 2 GB, or 1.5 times the last backup); otherwise the MySQL tools are usually unavailable. Fix it, then click start again |
| Start-up says "the upgrade did not complete" | A backup was made but the upgrade failed midway, and the platform did not start. The log contains the backup file name. Do not keep clicking start; keep the log and let the person in charge decide whether to restore from that backup (see the restore rules in section 4) |
| Upgrading by hand | With the platform stopped, run `backend\manage.py upgrade_database` (backs up first, then upgrades, same as the start button); or, as before, run `backup_database` first and then `migrate` |
| MySQL84 will not start | An administrator first preserves the error log and data directory (a cold copy must be made after the service has stopped), then investigates; see `docs/research/2026-10-29/mysql-crash/` |
| Forecasts do not update | Public historical data is not updated any more. For replay or site data sources, check in order: latest observation → is the forecast task enabled → is there a model → are the early-warning monitor and training service ready |
| The database keeps growing | Check old backups in `backups\`. When there is no new data, the forecast check only updates the same record (since phase 0); duplicate records accumulated earlier can be compacted, but only after a backup and with the approval of the person in charge |
