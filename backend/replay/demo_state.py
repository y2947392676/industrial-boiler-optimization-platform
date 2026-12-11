"""Pure helpers for the demo page: which injected fault led to which alarm.

No Django imports, so the matching rules can be checked without a database.
The window rule is the same as replay.evaluation.matches(): an alarm on the
same point whose trigger sample lies in [start, end + tolerance].
"""
from datetime import datetime


def parse_time(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None


def seconds_between(earlier, later):
    first, second = parse_time(earlier), parse_time(later)
    if first is None or second is None or first.tzinfo is None or second.tzinfo is None:
        return None
    return round((second - first).total_seconds(), 1)


def in_window(event, fault, tolerance):
    return (event['point_key'] == fault['point_key']
            and fault['start_index'] <= event['sample_index'] <= fault['end_index'] + tolerance)


def build_timeline(faults, events, cursor, *, tolerance, cadence, requests=None, processing=None):
    """One row per fault window, oldest first.

    faults: dicts with id, origin ('plan' | 'interactive' | 'source_missing'),
            type, point_key, start_index, end_index (and optional raw times).
    events: dicts with event_type, id, point_key, sample_index, detected_at,
            condition_active, recovered_index.
    requests: interactive fault id -> {'requested_at', 'committed_at'} (wall clock).
    """
    requests = requests or {}
    processing = processing or {}
    rows = []
    for fault in sorted(faults, key=lambda item: (item['start_index'], str(item['id']))):
        # Only alarms on data already played count; nothing is "detected" in advance.
        hits = sorted((event for event in events if cursor is not None and event['sample_index'] <= cursor
                       and in_window(event, fault, tolerance)),
                      key=lambda event: (event['sample_index'], event['id']))
        if cursor is None or cursor < fault['start_index']:
            stage = 'scheduled'
        elif cursor <= fault['end_index']:
            stage = 'active'
        else:
            stage = 'ended'
        through = processing.get(fault['point_key'], {}).get('through')
        complete = (type(through) is int and through >= fault['end_index'] + tolerance
                    and cursor is not None and cursor > fault['end_index'] + tolerance)
        if hits:
            verdict = 'detected'
        elif complete:
            verdict = 'missed'
        elif stage == 'scheduled':
            verdict = 'scheduled'
        else:
            verdict = 'watching'
        request = requests.get(fault['id']) if fault.get('origin') == 'interactive' else None
        detection = None
        if hits:
            first = hits[0]
            delay = first['sample_index'] - fault['start_index']
            detection = {'event_type': first['event_type'], 'event_id': first['id'], 'kind': first.get('kind'),
                         'sample_index': first['sample_index'], 'delay_samples': delay,
                         'delay_data_seconds': delay * cadence, 'detected_at': first.get('detected_at'),
                         'wall_seconds': seconds_between(request.get('committed_at'), first.get('detected_at')) if request else None,
                         'recovered': not first.get('condition_active', True),
                         'recovered_index': first.get('recovered_index'), 'event_count': len(hits)}
        rows.append({key: fault.get(key) for key in (
            'id', 'origin', 'type', 'point_key', 'start_index', 'end_index', 'start_raw_time', 'magnitude_sigma', 'length')}
            | {'stage': stage, 'verdict': verdict, 'detection': detection,
               'processed_through': through, 'evaluation_complete': complete,
               'requested_at': request.get('requested_at') if request else None,
               'committed_at': request.get('committed_at') if request else None})
    return rows


def unmatched_events(events, faults, *, play_start, tolerance):
    """Alarms during playback that belong to no known window (possible false alarms)."""
    return [event for event in events if event['sample_index'] >= play_start
            and not any(in_window(event, fault, tolerance) for fault in faults)]


def score(rows, unmatched):
    synthetic = [row for row in rows if row['origin'] in ('plan', 'interactive')]
    decided = [row for row in synthetic if row['verdict'] in ('detected', 'missed')]
    return {'synthetic_started': sum(row['stage'] != 'scheduled' for row in synthetic),
            'synthetic_detected': sum(row['verdict'] == 'detected' for row in synthetic),
            'synthetic_missed': sum(row['verdict'] == 'missed' for row in synthetic),
            'synthetic_decided': len(decided),
            'source_missing_seen': sum(row['origin'] == 'source_missing' and row['stage'] != 'scheduled' for row in rows),
            'source_missing_detected': sum(row['origin'] == 'source_missing' and row['verdict'] == 'detected' for row in rows),
            'unmatched_alarms': len(unmatched)}


def phase(*, busy, action, finished_action, error, preparing, running, player_state, enabled, now_seconds, action_seconds,
          liveness=None, failed=False, stopped=False):
    """What the page should say about the demo as a whole.

    busy: the launcher lock is held. action: last web request (start/stop) or None.
    finished_action / error: the launcher reported completion / failure after it.
    """
    pending = (action is not None and not action.get('settled') and not finished_action and not error
               and action_seconds is not None and now_seconds - action_seconds < 30)
    if busy or pending:
        kind = action.get('action') if action else None
        if kind == 'stop':
            return 'stopping'
        return 'preparing' if preparing or kind == 'start' else 'busy'
    if failed or player_state == 'failed':
        return 'failed'
    if liveness == 'unknown':
        return 'unverified'
    if liveness == 'orphaned' or (enabled and not running and player_state in ('playing', 'bridge', 'draining', 'interrupted')):
        return 'interrupted'
    if running:
        if liveness == 'unresponsive':
            return 'stalled'
        if player_state in ('bridge', 'bridge_draining'):
            return 'warming'
        if player_state == 'draining':
            return 'finishing'
        return 'playing'
    if preparing:
        return 'preparing'
    if stopped or player_state == 'stopped':
        return 'stopped'
    if enabled:
        return 'ended'
    return 'idle'
