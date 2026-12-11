"""Local-only web controls for the classroom replay demo (演示模式).

The page drives the same launcher as 开始回放演示.cmd / 注入故障.cmd /
停止回放演示.cmd, so the data path is unchanged: historical rows still enter
through the HTTP ingest endpoint and the detectors never read fault labels.

Writes are accepted only when all of these hold:
- the request comes from this computer (loopback address, loopback Host,
  no forwarding headers), so the temporary share gateway and LAN clients
  cannot drive it;
- the user is a signed-in operator or admin, with CSRF (AccessPolicyMiddleware);
- the target is the demo session (variant ``demo``), never clean/faults.
Every accepted action is written to the audit log.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from alerts.models import AlertEpisode
from forecasting.models import ForecastEpisode
from industrial.models import DataSource
from operations.audit import record_event
from operations.permissions import role_for
from operations.runtime_lock import exclusive_lock

from . import demo_launcher
from .demo_state import build_timeline, parse_time, phase, score, unmatched_events
from .demo_progress import detector_progress
from .liveness import player_liveness
from .evaluation import TOLERANCE
from .storage import directory, read_json, write_json

CADENCE = 5
LOOPBACK = ('127.0.0.1', '::1')
FORWARDING = ('HTTP_X_FORWARDED_FOR', 'HTTP_X_FORWARDED_HOST', 'HTTP_FORWARDED', 'HTTP_X_REAL_IP')


def console_dir():
    return demo_launcher.runtime_dir()


def local_request(request):
    port = settings.LOCAL_HTTP_PORT
    hosts = getattr(settings, 'REPLAY_DEMO_LOCAL_HOSTS', None) or (
        '127.0.0.1:%d' % port, 'localhost:%d' % port, '[::1]:%d' % port)
    return (request.META.get('REMOTE_ADDR') in LOOPBACK
            and request.META.get('HTTP_HOST', '').lower() in hosts
            and not any(request.META.get(name) for name in FORWARDING))


def control(request):
    local, role = local_request(request), role_for(request.user)
    allowed = local and role in ('operator', 'admin')
    reason = None if allowed else 'not_local' if not local else 'login_required' if role is None else 'operator_required'
    return {'local': local, 'role': role, 'allowed': allowed, 'reason': reason}


def refuse(request):
    value = control(request)
    if value['allowed']:
        return None
    status = 403 if value['reason'] in ('not_local', 'operator_required') else 401
    return JsonResponse({'error': 'demo_control_' + value['reason'], 'control': value}, status=status)


def launcher_busy():
    try:
        with exclusive_lock(console_dir() / 'launcher.lock'):
            return False
    except ValueError:
        return True


def tail_jsonl(path, limit=64 * 1024):
    path = Path(path)
    if not path.exists():
        return []
    with path.open('rb') as stream:
        stream.seek(max(0, path.stat().st_size - limit))
        lines = stream.read().decode('utf-8', 'replace').splitlines()
    result = []
    for line in lines[1:] if path.stat().st_size > limit else lines:
        try:
            result.append(json.loads(line))
        except ValueError:
            continue
    return result


def after(entries, action, moment):
    """Newest launcher record for `action` written at or after the web request."""
    started = parse_time(moment)
    for entry in reversed(entries):
        at = parse_time(entry.get('at'))
        if entry.get('action') == action and started and at and at >= started:
            return entry
    return None


def demo_sources():
    rows = DataSource.objects.filter(nature='replay').order_by('-id')[:30]
    return [row for row in rows if row.metadata.get('variant') == 'demo'
            and row.metadata.get('replay_of') == 'zhejiang_boiler_2025']


def current_source(busy=None):
    """The demo the launcher points to, or a newer one the launcher is preparing."""
    pointer = read_json(console_dir() / 'active.json') or {}
    sources = demo_sources()
    chosen = next((row for row in sources if row.key == pointer.get('session')), None)
    newest = sources[0] if sources else None
    preparing = False
    if newest is not None and newest.enabled and newest != chosen and (launcher_busy() if busy is None else busy):
        state = read_json(directory(newest.key) / 'status.json') or {}
        if state.get('state') in ('preparing', 'prepared') and not (directory(newest.key) / 'FAILED.txt').exists():
            chosen, preparing = newest, True
    return chosen, pointer, preparing


def episodes(source):
    events = []
    for item in AlertEpisode.objects.filter(source=source).select_related('point', 'rule').order_by('-id')[:300]:
        index = item.trigger_position.get('sample_index')
        if type(index) is int:
            events.append({'event_type': 'rule', 'id': item.pk, 'point_key': item.point.key, 'sample_index': index,
                           'kind': item.rule_snapshot.get('kind', item.rule.kind), 'detected_at': item.detected_at.isoformat(),
                           'condition_active': item.condition_active,
                           'recovered_index': (item.recovered_position or {}).get('sample_index')})
    for item in ForecastEpisode.objects.filter(source=source).select_related(
            'point', 'trigger_run', 'recovered_run').order_by('-id')[:300]:
        index = item.trigger_run.data_position.get('sample_index')
        if type(index) is int:
            events.append({'event_type': 'forecast', 'id': item.pk, 'point_key': item.point.key, 'sample_index': index,
                           'kind': 'prediction_deviation', 'detected_at': item.detected_at.isoformat(),
                           'condition_active': item.condition_active,
                           'recovered_index': item.recovered_run.data_position.get('sample_index') if item.recovered_run_id else None})
    return sorted(events, key=lambda event: (event['sample_index'], event['event_type'], event['id']))


def fault_windows(folder, cursor):
    truth = read_json(folder / 'ground_truth.json', {}) or {}
    rows = [dict(item, origin='plan') for item in truth.get('faults', [])]
    rows += [dict(item, origin='interactive') for item in demo_injections(folder)]
    # Real gaps in the 2022 source over the whole remaining day can be long;
    # show the ones already reached plus the next few.
    upcoming = 0
    for number, item in enumerate(truth.get('source_missing', []), 1):
        if cursor is None or item['start_index'] > cursor:
            upcoming += 1
            if upcoming > 3:
                break
        rows.append({'id': 'M' + str(number), 'origin': 'source_missing', 'type': 'source_missing',
                     'point_key': item['point_key'], 'start_index': item['start_index'], 'end_index': item['end_index'],
                     'start_raw_time': item.get('start_raw_time')})
    return [row for row in rows if type(row.get('start_index')) is int and type(row.get('end_index')) is int]


def demo_injections(folder):
    from .storage import injections
    return injections(folder.name)


def requests(folder):
    result = {}
    for path in sorted(folder.glob('demo-injection-*.json'))[:200]:
        value = read_json(path, {}) or {}
        fault = value.get('fault') or {}
        if fault.get('id'):
            result[fault['id']] = {'requested_at': value.get('requested_at'), 'committed_at': value.get('committed_at'),
                                   'origin': value.get('origin', 'cmd')}
    return result


@require_http_methods(['GET'])
def state(request):
    now = time.time()
    console = console_dir()
    action = read_json(console / 'web-action.json')
    finished = after(tail_jsonl(console / 'actions.jsonl'), action.get('action'), action.get('requested_at')) if action else None
    failed = after(tail_jsonl(console / 'errors.jsonl'), action.get('action'), action.get('requested_at')) if action else None
    busy = launcher_busy()
    source, pointer, preparing = current_source(busy)
    body = {'control': control(request), 'menu': {key: {'type': kind, 'point_key': point}
                                                  for key, (kind, point) in demo_launcher.MENU.items()},
            'tolerance_samples': TOLERANCE, 'cadence_seconds': CADENCE, 'session': None,
            'action': {key: action.get(key) for key in ('action', 'requested_at', 'detached', 'settled')} if action else None,
            'action_error': failed.get('error') if failed else (action or {}).get('error')}
    status, running, enabled = {}, False, False
    live = {'state': 'absent'}
    player_failed = player_stopped = False
    if source is not None:
        folder = directory(source.key)
        status = read_json(folder / 'status.json', {}) or {}
        live = player_liveness(folder, status)
        running = live['running']
        enabled = source.enabled
        metadata = source.metadata
        cursor = status.get('last_sample_index') if type(status.get('last_sample_index')) is int else None
        played = cursor is not None and cursor >= metadata['play_start']
        windows = fault_windows(folder, cursor if played else None)
        # Read cursors first. If the following episode query sees a later commit,
        # that is safe; the reverse order could finalize a false miss in a race.
        processing = detector_progress(source)
        events = episodes(source)
        rows = build_timeline(windows, events, cursor if played else None,
                              tolerance=TOLERANCE, cadence=CADENCE, requests=requests(folder), processing=processing)
        stray = unmatched_events(events, windows, play_start=metadata['play_start'], tolerance=TOLERANCE)
        player_failed, player_stopped = (folder / 'FAILED.txt').exists(), (folder / 'STOPPED.txt').exists()
        body['session'] = {
            'key': source.key, 'enabled': enabled, 'running': running, 'preparing': preparing,
            'created_at': pointer.get('created_at') if pointer.get('session') == source.key else None,
            'prepare_seconds_last': pointer.get('prepare_seconds'),
            'player': {key: status.get(key) for key in ('state', 'speed', 'last_sample_index', 'last_raw_time',
                                                        'updated_at', 'http_errors', 'error_code')},
            'range': {key: metadata.get(key) for key in ('train_end', 'seed_start', 'play_start', 'play_end', 'plan_id')},
            'finished': (folder / 'DONE.txt').exists(), 'stopped': (folder / 'STOPPED.txt').exists(),
            'failed': player_failed, 'liveness': live, 'processing': processing,
            'timeline': rows, 'unmatched': stray[-10:], 'score': score(rows, stray),
        }
    body['phase'] = phase(busy=busy, action=action, finished_action=finished, error=failed,
                          preparing=preparing or status.get('state') == 'preparing', running=running,
                          player_state=status.get('state'), enabled=enabled, now_seconds=now,
                          action_seconds=parse_time(action.get('requested_at')).timestamp()
                          if action and parse_time(action.get('requested_at')) else None,
                          liveness=live['state'], failed=player_failed, stopped=player_stopped)
    return JsonResponse(body)


def spawn_launcher(arguments):
    """Start demo_launcher.py detached, so a platform restart does not kill the player.

    The web service runs inside a kill-on-close Job; CREATE_BREAKAWAY_FROM_JOB
    works once jobs/processes.py allows breakaway. If an older platform
    process does not allow it, start inside the Job and report detached=False.
    """
    console = console_dir()
    console.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(Path(demo_launcher.__file__).resolve()), *arguments, '--origin', 'web']
    with (console / 'web-launcher.log').open('a', encoding='utf-8') as log:
        kwargs = dict(cwd=str(settings.PROJECT_DIR), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        if os.name == 'nt':
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            try:
                subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kwargs)
                return True
            except OSError:
                subprocess.Popen(command, creationflags=flags, **kwargs)
                return False
        subprocess.Popen(command, start_new_session=True, **kwargs)
        return True


def request_action(request, action, arguments):
    try:
        with exclusive_lock(console_dir() / 'request.lock'):
            return _request_action(request, action, arguments)
    except ValueError as error:
        if str(error) != 'service_lock_active':
            raise
        return JsonResponse({'error': 'demo_launcher_busy'}, status=409)


def _request_action(request, action, arguments):
    console = console_dir()
    previous = read_json(console / 'web-action.json')
    if launcher_busy():
        return JsonResponse({'error': 'demo_launcher_busy'}, status=409)
    if previous and not previous.get('settled'):
        moment = parse_time(previous.get('requested_at'))
        done = (after(tail_jsonl(console / 'actions.jsonl'), previous.get('action'), previous.get('requested_at'))
                or after(tail_jsonl(console / 'errors.jsonl'), previous.get('action'), previous.get('requested_at')))
        if moment and not done and time.time() - moment.timestamp() < 30:
            return JsonResponse({'error': 'demo_launcher_busy'}, status=409)
    # Record the request time before spawning so a fast launcher result is never older.
    value = {'action': action, 'requested_at': demo_launcher.now(), 'user': request.user.get_username()}
    write_json(console / 'web-action.json', value)
    try:
        value['detached'] = detached = spawn_launcher(arguments)
    except OSError:
        write_json(console / 'web-action.json', dict(value, settled=True, error='launcher_spawn_failed'))
        return JsonResponse({'error': 'launcher_spawn_failed'}, status=503)
    write_json(console / 'web-action.json', value)
    record_event(request.user, 'replay_demo_' + action, target='replay-demo',
                 details={'detached': detached, 'remote': request.META.get('REMOTE_ADDR')})
    return JsonResponse({'state': action + '_requested', 'detached': detached}, status=202)


@require_http_methods(['POST'])
def start(request):
    refused = refuse(request)
    if refused:
        return refused
    source, _, preparing = current_source()
    if source is not None:
        live = player_liveness(directory(source.key), read_json(directory(source.key) / 'status.json', {}))
        if live['state'] == 'unknown':
            return JsonResponse({'error': 'demo_state_unverified'}, status=409)
        if preparing or live['running']:
            return JsonResponse({'state': 'already_running', 'session': source.key})
    for other in DataSource.objects.filter(nature='replay', enabled=True).order_by('-id')[:200]:
        if other.pk != getattr(source, 'pk', None) and (directory(other.key) / 'RUNNING.lock').exists():
            return JsonResponse({'error': 'other_replay_running'}, status=409)
    return request_action(request, 'start', ['start', '--no-browser', '--retire-previous'])


@require_http_methods(['POST'])
def stop(request):
    refused = refuse(request)
    if refused:
        return refused
    source, _, _ = current_source()
    if source is None or not source.enabled:
        return JsonResponse({'state': 'no_demo'})
    return request_action(request, 'stop', ['stop'])


@require_http_methods(['POST'])
def inject(request):
    refused = refuse(request)
    if refused:
        return refused
    try:
        data = json.loads(request.body or b'{}')
    except ValueError:
        return JsonResponse({'error': 'invalid_json'}, status=400)
    choice = data.get('choice') if isinstance(data, dict) else None
    if not isinstance(choice, str) or choice not in demo_launcher.MENU:
        return JsonResponse({'error': 'invalid_choice'}, status=400)
    source, pointer, preparing = current_source()
    if (source is None or preparing or pointer.get('session') != source.key or not source.enabled
            or not player_liveness(directory(source.key), read_json(directory(source.key) / 'status.json', {}))['running']):
        return JsonResponse({'error': 'demo_not_running'}, status=409)
    try:
        result = demo_launcher.inject_choice(choice, origin='web')
    except ValueError as error:
        message = str(error)
        code = 'injection_overlaps_existing_fault_on_point' if 'overlaps' in message else \
            'fault_outside_play_range' if 'outside_play_range' in message else \
            'replay_feed_busy' if 'feed_busy' in message else 'injection_refused'
        return JsonResponse({'error': code}, status=409)
    except Exception as error:  # call_command wraps ValueError as CommandError
        message = str(error)
        code = 'injection_overlaps_existing_fault_on_point' if 'overlaps' in message else \
            'fault_outside_play_range' if 'outside_play_range' in message else 'injection_refused'
        return JsonResponse({'error': code, 'detail': type(error).__name__}, status=409)
    fault = result['fault']
    record_event(request.user, 'replay_demo_inject', target=source.key,
                 details={'fault_id': fault['id'], 'type': fault['type'], 'point_key': fault['point_key'],
                          'start_index': fault['start_index']})
    return JsonResponse({'state': 'injected', 'fault': {key: fault.get(key) for key in (
        'id', 'type', 'point_key', 'start_index', 'end_index', 'length', 'magnitude_sigma')}}, status=201)
