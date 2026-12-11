"""The address of the computer behind a request, for sign-in limits and the loopback-only setup (2026-11-24).

Without configured trusted proxies this is REMOTE_ADDR, as before. When the request comes from one of the
reverse proxies in .local/site.json (trusted_proxies), the X-Forwarded-For list is read from the right and the
first address that is not itself a trusted proxy is the client. A header from any other sender is ignored, so a
browser cannot choose its own address.
"""
import ipaddress

from django.conf import settings


def _ip(text):
    try:
        return str(ipaddress.ip_address(text.strip()))
    except ValueError:
        return None


def client_address(request):
    remote = request.META.get('REMOTE_ADDR', '')
    trusted = set(getattr(settings, 'SITE', {}).get('trusted_proxies') or [])
    if not trusted or _ip(remote) not in trusted:
        return remote[:64]
    for item in reversed(request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')):
        address = _ip(item)
        if address is None:
            # A malformed hop cannot be attributed; fall back to the proxy itself (one shared budget).
            return remote[:64]
        if address not in trusted:
            return address[:64]
    return remote[:64]


def is_loopback(address):
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False
