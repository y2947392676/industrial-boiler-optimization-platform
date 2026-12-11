"""Isolated calculation process. It never saves an Experiment or job state."""
import json
import os
import sys
from pathlib import Path


def main():
    import django
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from api import engine
    from api.experiment_service import run_experiment
    request_path, result_path = map(Path, sys.argv[1:3])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    # Worker may not begin computation until its parent has installed OS lifetime protection.
    gate = request_path.with_suffix(".ready")
    import time
    deadline = time.monotonic() + 15
    while not gate.exists():
        if time.monotonic() >= deadline:
            raise RuntimeError("worker parent did not authorize execution")
        time.sleep(.05)
    if request["kind"] == "simulation":
        result = run_experiment(request["configuration"])
    elif request["kind"] == "optimization":
        result = engine.optimize(**request["configuration"])
    else:
        raise ValueError("unknown calculation kind")
    result_path.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
