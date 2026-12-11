# Boiler Operation Platform: Installation Guide (new computer)

Version: 2026-11-08. For installing the platform from scratch on a Windows computer at the plant. Day-to-day operation is covered in the [Administrator handbook](administrator-handbook.md); connecting site measurement points is covered in the [Plant integration guide](plant-integration-guide.md). Chinese original: [安装手册.md](安装手册.md).

## 1. What you need

| Item | Requirement |
| --- | --- |
| Operating system | Windows 10/11 or Windows Server, 64-bit |
| Python | 3.11 or newer (the development environment uses 3.13); tick "Add to PATH" during installation |
| MySQL | 8.4 (Community Edition is enough), service set to start automatically |
| Platform package | A complete copy of the platform folder that **must include the built `frontend\dist`** (this folder is not in the git repository; if it is missing, run `重新构建前端.cmd` ("rebuild front end") on a computer with Node.js) |
| Offline dependencies (no internet access) | A folder of wheel files, see section 3 |
| Port | The web interface uses port 8000 by default; open it only on the local machine or the plant intranet |

## 2. Database and account, created first by the database administrator

Run in MySQL (choose your own password and never write it in any document or chat):

```sql
CREATE DATABASE boiler_platform CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin;
CREATE USER 'boiler_app'@'localhost' IDENTIFIED BY '<password>';
GRANT ALL PRIVILEGES ON boiler_platform.* TO 'boiler_app'@'localhost';
```

## 3. Preparing offline dependencies when there is no internet access

On a computer with internet access and the same Python version, go to the platform folder and run:

```
python -m pip download -r requirements.lock.txt -d wheelhouse
```

Copy the `wheelhouse` folder to the plant computer together with the platform folder.

## 4. Installation

First run a check only, without changing anything (it lists what is missing and the steps it would take):

```
python scripts\install\install_platform.py --target <platform folder>
```

When nothing is missing, run the real installation. The database password is passed only through an environment variable; the installer writes it to `<platform folder>\.local\database.json` and never displays it or writes it to a log:

```
set BOILER_INSTALL_DB_PASSWORD=<password>
python scripts\install\install_platform.py --target <platform folder> --apply --db-host 127.0.0.1 --db-port 3306 --db-name boiler_platform --db-user boiler_app [--wheelhouse <wheel folder>]
set BOILER_INSTALL_DB_PASSWORD=
```

The installer, in order: creates the virtual environment `.venv` → installs the pinned dependency versions from `requirements.lock.txt` → writes the database configuration → creates the tables (migrate) → starts the web service once temporarily and checks `/api/ops/health/` and the new interface `/v2/` (`/` also opens the new interface; the old interface is at `/legacy/`). The result of every step is written to `<platform folder>\tmp\install-report.json` (without the password).

Then create the first administrator account. Either start the platform, open http://127.0.0.1:8000/ on the local machine and click "Create administrator" in the notice at the top, or use the command:

```
<platform folder>\.venv\Scripts\python.exe backend\manage.py createsuperuser
```

## 5. Starting and daily use

- Start, stop, back up and rehearse a restore with `平台运维.cmd` ("platform operations"; see the [Administrator handbook](administrator-handbook.md)).
- An administrator should run `scripts\admin\Set-MySQLResilience.ps1 -Apply` once (MySQL restarts automatically after a crash and is backed up every night).
- Plant mode: when the platform is used only on the plant intranet, turn off temporary external sharing; see the [Administrator handbook](administrator-handbook.md).

## 6. Upgrading

After copying in a new version, **back up first** (`平台运维.cmd backup`), then run:

```
python scripts\install\install_platform.py --target <platform folder> --apply --upgrade
```

For a folder that already has `.local\database.json`, the installer refuses to run without `--upgrade`, so that it never creates tables in the production database by mistake.

## 7. Installation drill record

On 2026-11-08 a fresh installation drill was carried out on the development computer: export from a git commit into an empty folder, connect to a temporary MySQL instance, install according to this guide and pass the health check. The results are in `docs/research/2026-11-08/phase9/install_drill.json` and the phase 9 notes. The drill used the local pip cache or the internet and has not been repeated on another computer. When installing on a plant computer for the first time, start with the check-only run described in section 4.
