"""One database-owned assistant with a heartbeat independent of API latency."""
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import signal
import threading
from django.conf import settings
from django.db import close_old_connections
from operations.database_identity import database_identity
from operations.runtime_lock import exclusive_lock
from operations.state_file import write_json_atomic
from . import config

LOG = logging.getLogger('operations.assistant')


def identity():
    return hashlib.sha256(database_identity(settings.DATABASES['default']).encode()).hexdigest()


def state_path():
    return Path(settings.OPERATIONS_RUNTIME_DIR)/('assistant-status-'+identity()[:20]+'.json')


def write_state(status):
    write_json_atomic(state_path(), {'status': status, 'heartbeat_at': datetime.now(timezone.utc).isoformat(),
                                    'database_identity': identity(), 'pid': os.getpid()})


def assistant_snapshot():
    cfg = config.load()
    if not cfg['enabled'] or not cfg['configured']:
        return {'status': 'disabled', 'heartbeat_at': None, 'error_code': cfg.get('error_code')}
    try:
        if state_path().stat().st_size > 8192:
            raise ValueError()
        value = json.loads(state_path().read_text('utf-8'))
        age = (datetime.now(timezone.utc)-datetime.fromisoformat(value['heartbeat_at'])).total_seconds()
        if value['database_identity'] != identity() or not 0 <= age < 15:
            raise ValueError()
        return {'status': value['status'] if value['status'] in ('ready', 'degraded') else 'unavailable', 'heartbeat_at': value['heartbeat_at']}
    except (ValueError, TypeError, KeyError, OSError):
        return {'status': 'unavailable', 'heartbeat_at': None}


def run_assistant(once=False, interval_seconds=2):
    from .service import scan, run_pending, recover
    from django.db import connection
    from .agent import service as agent_service, options as agent_options
    from .models import AgentRun
    if not .5 <= interval_seconds <= 60:
        raise ValueError('assistant_interval_out_of_range')
    stopped, heartbeat_stop = threading.Event(), threading.Event()
    state = {'status': 'disabled'}
    def stop(*_):
        stopped.set()
    def beat():
        while not heartbeat_stop.wait(2):
            try:
                write_state(state['status'])
            except Exception:
                LOG.error('assistant_heartbeat_failed')
    previous = {name: signal.signal(name, stop) for name in (signal.SIGINT, signal.SIGTERM)}
    try:
        with exclusive_lock(Path(settings.OPERATIONS_RUNTIME_DIR)/('assistant-'+identity()[:20]+'.lock')):
            recover()
            agent_installed = AgentRun._meta.db_table in connection.introspection.table_names()
            if agent_installed:
                agent_service.recover()
            thread = threading.Thread(target=beat, name='assistant-heartbeat', daemon=True)
            thread.start()
            try:
                while not stopped.is_set():
                    close_old_connections()
                    cfg = config.load()
                    state['status'] = 'ready' if cfg['enabled'] and cfg['configured'] else 'disabled'
                    write_state(state['status'])
                    try:
                        policy = agent_options.load()
                        scan({**cfg, 'enabled': cfg['enabled'] and policy['legacy_events_enabled']})
                        busy = run_pending()
                        if agent_installed:
                            busy = agent_service.run_pending() or busy
                    except Exception:
                        LOG.error('assistant_cycle_failed')
                        state['status'], busy = 'degraded', False
                    if once:
                        break
                    if not busy:
                        stopped.wait(interval_seconds)
            finally:
                heartbeat_stop.set();thread.join(timeout=3)
                write_state('stopped');close_old_connections()
    finally:
        for name, handler in previous.items():
            signal.signal(name, handler)
