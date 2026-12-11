"""Real concurrent registration regression; requires an explicit fresh database."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier


def main():
    database = os.environ.get("BOILER_DATABASE_PATH")
    if not database or Path(database).exists():
        raise RuntimeError("Probe requires a new BOILER_DATABASE_PATH; existing databases are never modified")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.db import connections
    from django.test import Client, override_settings
    from operations.models import AuditEvent, RegistrationAttempt

    call_command("migrate", interactive=False, verbosity=0)
    User = get_user_model()
    with override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]):
        User.objects.create_user("probe_owner", is_staff=True, is_superuser=True)

        def compete(names, address):
            barrier = Barrier(len(names))
            def submit(name):
                try:
                    client = Client(enforce_csrf_checks=True)
                    token = client.get("/api/ops/session/").json()["csrf_token"]
                    barrier.wait(timeout=10)
                    response = client.post("/api/ops/register/", json.dumps({"username": name, "password": "Only-Fixture-Secret-581!"}),
                                           content_type="application/json", HTTP_X_CSRFTOKEN=token, REMOTE_ADDR=address)
                    return response.status_code, response.json()
                finally:
                    connections.close_all()
            with ThreadPoolExecutor(max_workers=len(names)) as pool:
                return list(pool.map(submit, names))

        duplicate = compete(["RaceReader", "racereader"], "192.0.2.20")
        assert sorted(status for status, _ in duplicate) == [201, 400], duplicate
        assert next(body for status, body in duplicate if status == 400)["field_errors"]["username"] == ["username_exists"]
        RegistrationAttempt.objects.bulk_create([RegistrationAttempt(address="192.0.2.30") for _ in range(4)])
        budget = compete(["budget_one", "budget_two"], "192.0.2.30")
        assert sorted(status for status, _ in budget) == [201, 429], budget
        assert RegistrationAttempt.objects.filter(address="192.0.2.30").count() == 5
        assert User.objects.count() == 3
        assert AuditEvent.objects.filter(action="account.register").count() == 2
        assert RegistrationAttempt.objects.filter(success=True).count() == 2
        assert not User.objects.exclude(username="probe_owner").filter(is_staff=True).exists()
        assert not User.objects.exclude(username="probe_owner").filter(is_superuser=True).exists()
        print(json.dumps({"duplicate_statuses": sorted(status for status, _ in duplicate),
                          "budget_statuses": sorted(status for status, _ in budget),
                          "viewer_only": True, "successful_registrations": 2, "existing_database_modified": False}))
    connections.close_all()


if __name__ == "__main__":
    main()
