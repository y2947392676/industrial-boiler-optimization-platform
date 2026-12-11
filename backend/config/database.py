"""Database selection shared by the web process, worker and management commands."""
import json
import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured


def database_settings(project_dir):
    # Explicit file override is retained for isolated tests and SQLite rollback.
    sqlite_path = os.environ.get("BOILER_DATABASE_PATH")
    if sqlite_path:
        return sqlite_settings(sqlite_path)
    config_path = Path(os.environ.get("BOILER_DB_CONFIG", str(project_dir / ".local" / "database.json")))
    if not config_path.exists():
        if "BOILER_DB_CONFIG" in os.environ:
            raise ImproperlyConfigured("The explicitly selected database configuration is missing.")
        return sqlite_settings(project_dir / "backend" / "db.sqlite3")
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        if config.get("engine") != "mysql":
            raise ValueError()
        required = ("name", "user", "password", "host")
        if any(not isinstance(config.get(key), str) or not config[key] for key in required):
            raise ValueError()
        port = int(config.get("port", 3306))
        if not 0 < port < 65536:
            raise ValueError()
        if config.get('test_name') and (port == 3306 or config['host'] not in ('127.0.0.1', 'localhost')):
            raise ImproperlyConfigured('MySQL tests require a disposable loopback instance on a non-primary port; the primary service must not host test databases.')
        result = {"ENGINE": "django.db.backends.mysql", "NAME": config["name"],
                  "USER": config["user"], "PASSWORD": config["password"],
                  "HOST": config["host"], "PORT": port,
                  "CONN_MAX_AGE": 60, "CONN_HEALTH_CHECKS": True,
                  "OPTIONS": {"charset": "utf8mb4", "connect_timeout": 5,
                              "isolation_level": "read committed",
                              "init_command": "SET sql_mode='STRICT_TRANS_TABLES,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'"}}
        if config.get("test_name"):
            result["TEST"] = {"NAME": config["test_name"], "CHARSET": "utf8mb4", "COLLATION": "utf8mb4_0900_bin"}
        return result
    except (OSError, ValueError, TypeError, AttributeError):
        raise ImproperlyConfigured("Invalid private database configuration; credentials are not logged.") from None


def sqlite_settings(path):
    return {"ENGINE": "django.db.backends.sqlite3", "NAME": str(path),
            "OPTIONS": {"timeout": 30, "transaction_mode": "IMMEDIATE"}}
