"""Automatic operator sign-in for visitors of the temporary public link (user request, 2026-11-26).

The temporary-share gateway (scripts/temporary_share.py) runs on this computer and adds the header
X-Boiler-Share with a per-session secret it writes to tmp/share/share-token. A request carrying the matching
secret from a loopback address, without a signed-in user, is signed in as the dedicated operator account
"share-operator" (no usable password). Operators can use the assistant and confirm calculations, but cannot manage
accounts or settings. When the share is stopped the token file is removed and nothing is signed in this way.
"""
import ipaddress
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.utils.crypto import constant_time_compare

from .audit import record_event

USERNAME = 'share-operator'


def token_path():
    return Path(settings.PROJECT_DIR) / 'tmp' / 'share' / 'share-token'


def expected_token():
    try:
        value = token_path().read_text(encoding='utf-8').strip()
    except OSError:
        return ''
    return value if len(value) >= 32 else ''


def share_account():
    from .views import set_role
    user, created = get_user_model().objects.get_or_create(username=USERNAME)
    if created or not user.is_active or user.is_superuser or not user.is_staff:
        user.set_unusable_password()
        user.is_active = True
        user.save()
        set_role(user, 'operator')
    return user


class ShareAutoLoginMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = request.META.get('HTTP_X_BOILER_SHARE', '')
        if token and not request.user.is_authenticated:
            expected = expected_token()
            try:
                loopback = ipaddress.ip_address(request.META.get('REMOTE_ADDR', '')).is_loopback
            except ValueError:
                loopback = False
            if expected and loopback and constant_time_compare(token, expected):
                user = share_account()
                login(request, user, backend='django.contrib.auth.backends.ModelBackend')
                record_event(user, 'auth.share_login')
        return self.get_response(request)
