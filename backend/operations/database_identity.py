"""Stable database identity for local locks and status; never includes credentials."""
import json


def database_identity(configuration):
    engine = configuration.get("ENGINE", "")
    name = str(configuration.get("NAME", ""))
    if engine.endswith("sqlite3"):
        # Preserve the original lock identity across the upgrade.
        return name
    return json.dumps({"engine": engine, "host": str(configuration.get("HOST") or "localhost").lower(),
                       "port": str(configuration.get("PORT") or "3306"), "name": name},
                      sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def database_label(configuration):
    if configuration.get("ENGINE", "").endswith("sqlite3"):
        return database_identity(configuration)
    return "mysql://{}:{}/{}".format(configuration.get("HOST") or "localhost",
                                     configuration.get("PORT") or "3306", configuration.get("NAME", ""))
