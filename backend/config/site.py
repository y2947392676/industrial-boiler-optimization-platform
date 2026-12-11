"""Site mode from an optional .local/site.json (2026-11-08).

    {"factory_mode": true, "lan_hosts": ["boiler-pc", "10.20.0.15"], "bind": "10.20.0.15", "https": false}

Without the file the platform stays as before: local only (127.0.0.1), no factory mode.
factory_mode: the temporary public link (scripts/temporary_share.py) refuses to start, and the plant
              network host names in lan_hosts are accepted; only then may the web service bind to a
              non-loopback address.
https:        set only when a reverse proxy terminates HTTPS in front of the platform; cookies are then
              marked Secure. Setting it while serving plain HTTP would make sign-in fail.
trusted_proxies: (factory mode only, 2026-11-24) IP addresses of the reverse proxy. Only for requests from
              these addresses is the client address read from X-Forwarded-For, so sign-in limits count each
              computer separately instead of the proxy once. Leave empty without a proxy.
"""
import ipaddress
import json
import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

DEFAULTS = {'factory_mode': False, 'lan_hosts': [], 'bind': '127.0.0.1', 'https': False, 'trusted_proxies': []}
HOST = re.compile(r'^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$')


def site_path(project_dir):
    return Path(os.environ.get('BOILER_SITE_CONFIG', str(Path(project_dir) / '.local' / 'site.json')))


def site_settings(project_dir):
    path = site_path(project_dir)
    if not path.exists():
        if 'BOILER_SITE_CONFIG' in os.environ:
            raise ImproperlyConfigured('The explicitly selected site configuration is missing.')
        return dict(DEFAULTS)
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise ImproperlyConfigured('Site configuration is not valid JSON.') from None
    if not isinstance(data, dict) or set(data) - set(DEFAULTS):
        raise ImproperlyConfigured('Site configuration has unknown fields.')
    result = {**DEFAULTS, **data}
    if not isinstance(result['factory_mode'], bool) or not isinstance(result['https'], bool):
        raise ImproperlyConfigured('factory_mode and https must be true or false.')
    hosts = result['lan_hosts']
    if not isinstance(hosts, list) or len(hosts) > 20 or not all(isinstance(h, str) and (HOST.match(h) or _ip(h)) for h in hosts):
        raise ImproperlyConfigured('lan_hosts must be up to 20 host names or IP addresses.')
    bind = result['bind']
    if not isinstance(bind, str) or not _ip(bind):
        raise ImproperlyConfigured('bind must be an IP address.')
    if not ipaddress.ip_address(bind).is_loopback and not result['factory_mode']:
        raise ImproperlyConfigured('Binding beyond this computer requires factory_mode.')
    proxies = result['trusted_proxies']
    if not isinstance(proxies, list) or len(proxies) > 10 or not all(isinstance(p, str) and _ip(p) for p in proxies):
        raise ImproperlyConfigured('trusted_proxies must be up to 10 IP addresses.')
    if proxies and not result['factory_mode']:
        raise ImproperlyConfigured('trusted_proxies requires factory_mode.')
    result['trusted_proxies'] = [str(ipaddress.ip_address(p)) for p in proxies]
    return result


def _ip(text):
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def trusted_origins(site, port):
    scheme = 'https' if site['https'] else 'http'
    origins = []
    for host in site['lan_hosts']:
        name = '[%s]' % host if ':' in host else host
        origins += [f'{scheme}://{name}', f'{scheme}://{name}:{port}']
    return origins
