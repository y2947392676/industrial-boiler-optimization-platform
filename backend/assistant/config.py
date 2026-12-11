"""Private local configuration. Public snapshots never contain key fragments."""
import json
import math
import os
from pathlib import Path
from urllib.parse import urlsplit
from django.conf import settings
from operations.state_file import write_json_atomic

LANGUAGES = ('zh', 'en', 'ru')
DEFAULT = {
    'enabled': False, 'api_key': '', 'base_url': 'https://api.deepseek.com',
    'model': 'deepseek-flash', 'thinking': False, 'timeout_seconds': 60,
    'daily_call_cap': 200, 'auto_languages': ['zh', 'en', 'ru'],
    'price_per_million': {'input_cache_hit': .006, 'input_cache_miss': .3, 'output': 1.2,
                          'price_checked_on': '2026-10-22', 'basis': 'peak_rate_upper_estimate'},
}


def path():
    return Path(getattr(settings, 'ASSISTANT_CONFIG_PATH', settings.PROJECT_DIR / '.local/deepseek.json'))


def load():
    value = {**DEFAULT, 'price_per_million': dict(DEFAULT['price_per_million'])}
    try:
        if path().exists():
            raw = json.loads(path().read_text('utf-8-sig'))
            if not isinstance(raw, dict):
                raise ValueError()
            value.update({k: raw[k] for k in DEFAULT if k in raw})
        url = urlsplit(value['base_url'])
        if url.scheme != 'https' or url.hostname != 'api.deepseek.com' or url.port not in (None, 443) or url.username or url.password or url.query or url.fragment or url.path.rstrip('/') not in ('', '/v1'):
            raise ValueError()
        if type(value['enabled']) is not bool or type(value['thinking']) is not bool:
            raise ValueError()
        if not isinstance(value['api_key'], str) or len(value['api_key']) > 1024 or any(c.isspace() for c in value['api_key']):
            raise ValueError()
        if not isinstance(value['model'], str) or not 1 <= len(value['model']) <= 100 or not all(c.isalnum() or c in '-_.' for c in value['model']):
            raise ValueError()
        for key, low, high in [('timeout_seconds', 1, 120), ('daily_call_cap', 1, 10000)]:
            if type(value[key]) is not int or not low <= value[key] <= high:
                raise ValueError()
        if not isinstance(value['auto_languages'], list) or not value['auto_languages'] or len(set(value['auto_languages'])) != len(value['auto_languages']) or any(x not in LANGUAGES for x in value['auto_languages']):
            raise ValueError()
        prices = value['price_per_million']
        for key in ('input_cache_hit', 'input_cache_miss', 'output'):
            if type(prices[key]) not in (float, int) or not math.isfinite(prices[key]) or prices[key] < 0:
                raise ValueError()
        value['configured'] = bool(value['api_key'])
        value['error_code'] = None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        value = {**DEFAULT, 'enabled': False, 'api_key': '', 'configured': False, 'error_code': 'invalid_configuration'}
    return value


def save(value):
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    if not write_json_atomic(target, {k: value[k] for k in DEFAULT}):
        raise OSError('configuration_write_failed')
    target.chmod(0o600)


def public(value=None):
    value = load() if value is None else value
    return {k: value[k] for k in ('enabled', 'configured', 'model', 'thinking', 'daily_call_cap', 'auto_languages', 'error_code')} | {
        'price_checked_on': value['price_per_million'].get('price_checked_on'),
        'cost_basis': 'peak_rate_upper_estimate',
    }
