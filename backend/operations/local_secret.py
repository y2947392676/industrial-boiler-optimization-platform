"""Persistent private local signing key; never a checked-in default."""
import os
import secrets
import time


def secret_key(project_dir):
    configured = os.environ.get("BOILER_SECRET_KEY")
    if configured:
        if len(configured) < 50:
            raise RuntimeError("BOILER_SECRET_KEY must contain at least 50 characters")
        return configured
    folder = project_dir / ".local"
    folder.mkdir(exist_ok=True)
    target = folder / "django-secret.key"
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        for _ in range(20):
            value = target.read_text(encoding="utf-8").strip()
            if len(value) >= 50:
                return value
            time.sleep(.05)
        raise RuntimeError("Local signing key file is invalid")
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        value = secrets.token_urlsafe(64)
        stream.write(value)
    return value
