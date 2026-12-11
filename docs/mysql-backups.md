# MySQL backups and recovery

October 9, 2026

This note describes local SQLite and MySQL backup and restore support. See the [administrator handbook](handbook/administrator-handbook.md) for current operating procedures.

## Backup

An administrator can create a backup from system settings or run the following command from the project root.

```powershell
.\.venv\Scripts\python.exe backend/manage.py backup_database
```

The command uses the current Django database settings. It creates an online `.sqlite3` snapshot for SQLite or an `.sql` dump with `mysqldump` for MySQL. The default directory is `backups`. The command also writes a SHA256 manifest and verification record. Use `--directory` to choose another directory.

The tool checks `BOILER_MYSQL_BIN`, then PATH, then the standard Windows MySQL installation directories. For a custom installation, set the directory in the launch environment.

```powershell
$env:BOILER_MYSQL_BIN='C:/Program Files/MySQL/MySQL Server 8.4/bin'
```

The database password is passed through a temporary client configuration file with restricted permissions. On Windows, the ACL allows only the owner and SYSTEM. Other systems use a 0700 directory and 0600 file. The file is removed after success or failure. Store the resulting SQL dump as sensitive operational data.

MySQL exports a consistent snapshot of InnoDB tables with `--single-transaction --quick`. Pause schema migrations while the backup runs. The dump contains application tables and data. MySQL users, grants, triggers, routines, events, models, raw data, and local keys are outside its scope.

## Verification

SQLite verification checks the file hash, database integrity, and row counts. MySQL verification checks successful completion, the dump completion marker, the table list, and SHA256. A checksum check reports `verification: checksum` and `restore_tested: false`. The health endpoint reads the recorded result.

The development team separately tested export, modification, and restoration on an isolated MySQL test database, including a comparison of Chinese and Russian JSON values. Use a restore drill to check each operational backup.

## Restore

A restore replaces rows and schemas for matching tables. Stop the local web service and worker before starting.

```powershell
.\Stop-Demo.ps1
.\.venv\Scripts\python.exe backend/manage.py backup_database --restore 'backups/实际备份文件名.sql' --destination boiler_platform
```

Replace the placeholder with the actual backup filename. The destination must match both the configured database name and the backup manifest. The tool accepts MySQL dumps in the configured backup directory and its `pre-restore` subdirectory. The restore account should have access only to the project database.

The command checks web and worker state and creates a recovery backup under `backups/pre-restore` first. It stops for manual review if the destination contains tables outside the snapshot. On success it reconnects, checks the table list, and counts rows.

MySQL schema restoration is nontransactional. If it fails partway through, keep the service stopped and investigate using the pre-restore backup. After a successful restore, restart the platform and check login, experiment history, operational data, and job status.

## Worker scope

The worker lock uses database type, host, port, and database name. SQLite retains the legacy lock name. Supervisor status treats the MySQL service address as a database endpoint.

The current deployment uses one worker on one host. A deployment with multiple application hosts sharing MySQL would require a database-backed lease or distributed queue and coordinated recovery.
