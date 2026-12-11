"""Initialize only this project's MySQL databases; never store the admin password."""
from __future__ import annotations
import getpass
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def private_directory(path):
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        identity = subprocess.check_output(["whoami"], text=True).strip()
        subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r",
                        f"{identity}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"],
                       check=True, stdout=subprocess.DEVNULL)
    else:
        path.chmod(0o700)


def main():
    import MySQLdb
    folder = ROOT / ".local"
    private_directory(folder)
    targets = [
        ("database.mysql.json", "boiler_platform", "boiler_app", None),
        ("database.verify.json", "boiler_platform_verify", "boiler_app_verify", "test_boiler_platform"),
    ]
    if any((folder / name).exists() for name, *_ in targets):
        raise RuntimeError("Project MySQL configuration already exists; refusing to replace credentials.")
    password = getpass.getpass("MySQL administrator password (hidden): ")
    db = MySQLdb.connect(host="127.0.0.1", port=3306, user="root", passwd=password,
                         charset="utf8mb4", connect_timeout=5, autocommit=True)
    password = None
    try:
        with db.cursor() as cursor:
            cursor.execute("SELECT VERSION(), @@default_storage_engine")
            version, engine = cursor.fetchone()
            if engine.lower() != "innodb":
                raise RuntimeError("InnoDB is required; no server settings were changed.")
            for _, database, user, test_name in targets:
                cursor.execute("SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME IN (%s,%s)", (database, test_name or database))
                if cursor.fetchone():
                    raise RuntimeError("A target database already exists; refusing to claim or overwrite it.")
                cursor.execute("SELECT 1 FROM mysql.user WHERE User=%s", (user,))
                if cursor.fetchone():
                    raise RuntimeError("A target account already exists; refusing to alter it.")
            for filename, database, user, test_name in targets:
                app_password = secrets.token_urlsafe(36)
                cursor.execute(f"CREATE DATABASE `{database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin")
                cursor.execute("CREATE USER %s@'localhost' IDENTIFIED BY %s", (user, app_password))
                cursor.execute(f"GRANT ALL PRIVILEGES ON `{database}`.* TO %s@'localhost'", (user,))
                if test_name:
                    cursor.execute(f"GRANT ALL PRIVILEGES ON `{test_name}`.* TO %s@'localhost'", (user,))
                config = {"engine": "mysql", "host": "127.0.0.1", "port": 3306,
                          "name": database, "user": user, "password": app_password}
                if test_name:
                    config["test_name"] = test_name
                destination = folder / filename
                descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                    json.dump(config, stream, indent=2)
                check = MySQLdb.connect(host=config["host"], port=config["port"], user=user,
                                         passwd=app_password, db=database, charset="utf8mb4")
                check.close()
                print(f"Prepared {database}: connection verified; private configuration saved.", flush=True)
            print(f"MySQL {version}; default application database has NOT been switched.", flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Connector exceptions can include account/host; never include passwords or SQL.
        print(f"Setup failed: {type(error).__name__}; code={error.args[0] if error.args and isinstance(error.args[0], int) else 'configuration'}. No credentials printed.", file=sys.stderr)
        raise SystemExit(1)
