"""Short-lived, single-use local desktop sign-in; no saved passwords."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import time
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.http import require_POST

from .audit import record_event

LIFETIME_SECONDS = 120


def ticket_directory():
    folder = Path(settings.OPERATIONS_RUNTIME_DIR) / "desktop-login"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def desktop_user(username=None):
    if settings.FACTORY_MODE or settings.LOCAL_BIND not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Desktop sign-in is available only in local mode.")
    users = get_user_model().objects.filter(is_active=True)
    binding = ticket_directory() / "account.json"
    if username:
        user = users.filter(username=username).first()
        if user is None:
            raise ValueError("The desktop account does not exist or is disabled.")
    elif binding.exists():
        user = users.filter(pk=json.loads(binding.read_text(encoding="utf-8"))["user_id"]).first()
        if user is None:
            raise ValueError("The desktop account is disabled; sign in manually or bind another account.")
    else:
        admins = list(users.filter(is_superuser=True)[:2])
        if not admins and not get_user_model().objects.exists():
            return None
        if len(admins) != 1:
            raise ValueError("Choose the desktop account once with --username; no account was guessed.")
        user = admins[0]
    # Persist an account ID, never credentials. Atomic replacement for repeated clicks.
    temporary = binding.with_name("account-" + secrets.token_hex(8) + ".new")
    temporary.write_text(json.dumps({"user_id": user.pk}), encoding="utf-8")
    temporary.replace(binding)
    return user


def issue_ticket(user):
    folder = ticket_directory()
    now = time.time()
    for old in folder.glob("*.ticket"):
        try:
            if old.stat().st_mtime < now - LIFETIME_SECONDS:
                old.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
    token = secrets.token_urlsafe(32)
    target = folder / (hashlib.sha256(token.encode()).hexdigest() + ".ticket")
    data = {"user_id": user.pk, "expires_at": now + LIFETIME_SECONDS,
            "auth_hash": user.get_session_auth_hash()}
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    return token


def local_request(request):
    try:
        host = urlsplit("//" + request.get_host()).hostname
        if host != "localhost" and not ipaddress.ip_address(host or "").is_loopback:
            return False
        if not ipaddress.ip_address(request.META.get("REMOTE_ADDR", "")).is_loopback:
            return False
    except (ValueError, ValidationError):
        return False
    if settings.FACTORY_MODE:
        return False
    return not any(request.META.get(key) for key in (
        "HTTP_FORWARDED", "HTTP_X_FORWARDED_FOR", "HTTP_X_FORWARDED_HOST",
        "HTTP_X_FORWARDED_PROTO", "HTTP_X_REAL_IP", "HTTP_VIA"))


@require_POST
def sign_in(request):
    if not local_request(request):
        return JsonResponse({"error": "desktop_loopback_only"}, status=403)
    try:
        value = json.loads(request.body)
        token = value.get("ticket") if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        token = None
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return JsonResponse({"error": "desktop_ticket_invalid"}, status=401)
    target = ticket_directory() / (hashlib.sha256(token.encode()).hexdigest() + ".ticket")
    consumed = target.with_suffix("." + secrets.token_hex(8) + ".used")
    try:
        # Rename claims the ticket across processes before it can create a session.
        target.rename(consumed)
        data = json.loads(consumed.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return JsonResponse({"error": "desktop_ticket_invalid"}, status=401)
    finally:
        consumed.unlink(missing_ok=True)
    if not isinstance(data, dict):
        return JsonResponse({"error": "desktop_ticket_invalid"}, status=401)
    user = get_user_model().objects.filter(pk=data.get("user_id"), is_active=True).first()
    if (data.get("expires_at", 0) < time.time() or user is None
            or not constant_time_compare(data.get("auth_hash", ""), user.get_session_auth_hash())):
        return JsonResponse({"error": "desktop_ticket_invalid"}, status=401)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    record_event(user, "auth.desktop_login")
    from .views import snapshot
    return JsonResponse(snapshot(request))
