"""Read process identity without killing anything; archive only proven orphan demo locks."""
from datetime import datetime, timezone
import os
from pathlib import Path
import time

from .demo_state import parse_time


def process_identity(pid):
    if type(pid) is not int or pid <= 0:
        return {'exists': None, 'created_at': None}
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        handle = kernel.OpenProcess(0x00101000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not handle:
            return {'exists': False if ctypes.get_last_error() == 87 else None, 'created_at': None}
        try:
            wait = kernel.WaitForSingleObject(handle, 0)
            if wait == 0:
                return {'exists': False, 'created_at': None}
            if wait != 258:
                return {'exists': None, 'created_at': None}
            stamps = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(handle, *(ctypes.byref(stamp) for stamp in stamps)):
                return {'exists': True, 'created_at': None}
            ticks = (stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime
            created = datetime.fromtimestamp(ticks / 10_000_000 - 11644473600, timezone.utc)
            return {'exists': True, 'created_at': created.isoformat()}
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return {'exists': False, 'created_at': None}
    except PermissionError:
        return {'exists': None, 'created_at': None}
    try:
        # Linux process birth, independent of wall-clock time when the lock was written.
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        boot = next(int(line.split()[1]) for line in Path('/proc/stat').read_text().splitlines() if line.startswith('btime '))
        created = datetime.fromtimestamp(boot + int(fields[19]) / os.sysconf('SC_CLK_TCK'), timezone.utc)
        return {'exists': fields[0] != 'Z', 'created_at': created.isoformat()}
    except (OSError, ValueError, StopIteration):
        return {'exists': True, 'created_at': None}


def player_liveness(folder, status=None):
    import json
    lock = Path(folder) / 'RUNNING.lock'
    if not lock.exists():
        return {'state': 'absent', 'running': False, 'recoverable': False}
    try:
        record = json.loads(lock.read_text(encoding='utf-8'))
        identity = process_identity(record.get('pid'))
        started = parse_time(record.get('started_at'))
        created = parse_time(identity['created_at'])
        recorded_birth = parse_time(record.get('process_created_at'))
        orphan = identity['exists'] is False
        # A reused PID never grants authority over the new process.
        if created and created.tzinfo and started and started.tzinfo:
            orphan |= created.timestamp() > started.timestamp() + .05
        if recorded_birth and recorded_birth.tzinfo and created and created.tzinfo:
            orphan |= abs(created.timestamp() - recorded_birth.timestamp()) > .001
        if orphan:
            return {'state': 'orphaned', 'running': False, 'recoverable': True}
        if identity['exists'] is not True or not created or not started or not started.tzinfo:
            return {'state': 'unknown', 'running': False, 'recoverable': False}
        updated = parse_time((status or {}).get('updated_at'))
        stale = updated is not None and updated.tzinfo and time.time() - updated.timestamp() > 15
        return {'state': 'unresponsive' if stale else 'running', 'running': True, 'recoverable': False}
    except (OSError, ValueError, TypeError, AttributeError):
        return {'state': 'unknown', 'running': False, 'recoverable': False}


def recover_demo(source):
    """Called only by explicit start/stop under launcher.lock; retain every row and old lock."""
    from django.db import transaction
    from industrial.models import DataSource
    from operations.runtime_lock import exclusive_lock
    from .storage import directory, feed_guard, read_json, utc_now, write_json
    if source.metadata.get('variant') != 'demo' or source.metadata.get('replay_of') != 'zhejiang_boiler_2025':
        raise ValueError('demo_recovery_scope_refused')
    folder = directory(source.key)
    with exclusive_lock(folder / 'player-ownership.lock'), feed_guard(source.key), transaction.atomic():
        source = DataSource.objects.select_for_update().get(pk=source.pk)
        status = read_json(folder / 'status.json', {}) or {}
        liveness = player_liveness(folder, status)
        if liveness['state'] != 'orphaned':
            raise ValueError('demo_recovery_identity_not_proven')
        lock = folder / 'RUNNING.lock'
        stamp = str(time.time_ns())
        write_json(folder / f'recovery-{stamp}.json', {'at': utc_now(), 'session': source.key,
            'previous_lock': read_json(lock), 'previous_status': status, 'reason': 'original_player_no_longer_exists'})
        # The player uses the same ownership guard when creating this lock.
        lock.rename(folder / f'orphan-RUNNING-{stamp}.json')
        write_json(folder / 'status.json', dict(status, state='interrupted', error_code='player_process_exited', updated_at=utc_now()))
        source.enabled = False
        source.save(update_fields=['enabled'])
    return {'session': source.key, 'state': 'interrupted_retired', 'records_retained': True}
