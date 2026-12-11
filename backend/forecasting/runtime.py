"""One training worker per database, with independent continuous heartbeat."""
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import signal
import threading
import uuid
from django.conf import settings
from django.db import close_old_connections
from operations.database_identity import database_identity
from operations.runtime_lock import exclusive_lock
from operations.state_file import write_json_atomic

LOG = logging.getLogger('operations.forecast_trainer')


def identity():
    return hashlib.sha256(database_identity(settings.DATABASES['default']).encode()).hexdigest()


def trainer_lock():
    return exclusive_lock(Path(settings.OPERATIONS_RUNTIME_DIR)/('trainer-'+identity()[:20]+'.lock'))


def state_path():
    return Path(settings.OPERATIONS_RUNTIME_DIR)/('trainer-status-'+identity()[:20]+'.json')


def write_state(status, error_code=None):
    destination = state_path()
    value = {'status': status, 'heartbeat_at': datetime.now(timezone.utc).isoformat(),
             'database_identity': identity(), 'pid': os.getpid(), 'error_code': error_code}
    return write_json_atomic(destination, value)


def heartbeat_loop(stopped, state, interval_seconds=2):
    while not stopped.wait(interval_seconds):
        try:
            write_state(state['status'], state['error_code'])
        except Exception as error:
            LOG.error('forecast_heartbeat_failed', extra={'failure_type': type(error).__name__})


def trainer_snapshot():
    unavailable = {'status': 'unavailable', 'heartbeat_at': None}
    try:
        path = state_path()
        if path.stat().st_size > 8192:
            return unavailable
        value = json.loads(path.read_text(encoding='utf-8'))
        age = (datetime.now(timezone.utc)-datetime.fromisoformat(value['heartbeat_at'])).total_seconds()
        if value.get('database_identity') != identity() or not 0 <= age < 15:
            return unavailable
        return {'status': value['status'] if value['status'] in ('ready', 'degraded') else 'unavailable',
                'heartbeat_at': value['heartbeat_at'], 'error_code': value.get('error_code')}
    except (OSError, ValueError, TypeError, KeyError):
        return unavailable


def run_trainer(*, once=False, interval_seconds=2):
    from .training import recover_jobs, run_pending
    if not .5 <= interval_seconds <= 60:
        raise ValueError('trainer_interval_out_of_range')
    stopped = threading.Event()
    heartbeat_stop = threading.Event()
    token = uuid.uuid4().hex
    state = {'status': 'ready', 'error_code': None}
    def stop(*_):
        stopped.set()
    previous = {name: signal.signal(name, stop) for name in (signal.SIGINT, signal.SIGTERM)}
    try:
        with trainer_lock():
            recover_jobs()
            write_state('ready')
            thread = threading.Thread(target=heartbeat_loop, args=(heartbeat_stop, state),
                                      name='forecast-heartbeat', daemon=True)
            thread.start()
            try:
                while not stopped.is_set():
                    close_old_connections()
                    try:
                        had_job = run_pending(token)
                        state.update(status='ready', error_code=None)
                    except Exception as error:
                        LOG.error('forecast_trainer_cycle_failed', extra={'failure_type': type(error).__name__})
                        state.update(status='degraded', error_code='training_cycle_failed')
                        had_job = False
                    if once:
                        break
                    if not had_job:
                        stopped.wait(interval_seconds)
            finally:
                heartbeat_stop.set()
                thread.join(timeout=3)
                close_old_connections()
                write_state('stopped')
    finally:
        for name, handler in previous.items():
            signal.signal(name, handler)
