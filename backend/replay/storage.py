"""Private tokens and source-scoped runtime files; no web mutation API."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from django.conf import settings
from industrial.models import DataSource
from industrial.service import valid_key
from operations.runtime_lock import exclusive_lock
from operations.state_file import write_json_atomic


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def directory(key):
    valid_key(key)
    return Path(getattr(settings, 'REPLAY_RUNTIME_DIR', settings.PROJECT_DIR / 'tmp' / 'replay')) / key


def token_file(key):
    valid_key(key)
    return Path(getattr(settings, 'REPLAY_TOKEN_DIR', settings.PROJECT_DIR / '.local' / 'replay_tokens')) / (key + '.token')


def session(key):
    valid_key(key)
    value = DataSource.objects.filter(key=key, nature='replay').first()
    if value is None or value.metadata.get('replay_of') != 'zhejiang_boiler_2025':
        raise ValueError('replay_session_not_found')
    return value


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError('replay_file_too_large')
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, value):
    if not write_json_atomic(path, value):
        raise ValueError('replay_state_write_failed')


@contextmanager
def feed_guard(key):
    """Serialize an HTTP frame and interactive injection's starting coordinate."""
    lock = exclusive_lock(directory(key) / 'feed.lock')
    for attempt in range(200):
        try:
            lock.__enter__()
            break
        except ValueError:
            if attempt == 199:
                raise ValueError('replay_feed_busy') from None
            time.sleep(.05)
            lock = exclusive_lock(directory(key) / 'feed.lock')
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def injections(key):
    path = directory(key) / 'injections.jsonl'
    if not path.exists():
        return []
    if path.stat().st_size > 1024 * 1024:
        raise ValueError('too_many_injections')
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]
