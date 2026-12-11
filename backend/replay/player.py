"""A loopback HTTP feeder. The detector receives no synthetic-fault labels."""
import json
import os
import threading
import time
import urllib.error
import urllib.request
from django.conf import settings
from django.db.models import Count, Max
from industrial.models import DataSource, Observation
from forecasting.models import ForecastTask
from alerts.models import WarningRule
from operations.state_file import write_json_atomic
from .faults import apply_fault, DEFAULTS
from .prepare import POINTS, expand_fault
from .storage import directory, feed_guard, injections, read_json, session, token_file, utc_now, write_json


def progress(source):
    return Observation.objects.filter(point__source=source).aggregate(last=Max('sample_index'))['last']


def validate_models(source):
    tasks = list(ForecastTask.objects.filter(point__source=source).select_related('current_model'))
    if len(tasks) != 3:
        raise ValueError('three_replay_tasks_required')
    ids = {}
    for task in tasks:
        model = task.current_model
        if (not task.enabled or model is None or model.revision != task.revision
                or model.data_position.get('sample_index', source.metadata['train_end']) >= source.metadata['train_end']
                or model.training_position.get('sample_index', source.metadata['train_end']) >= source.metadata['train_end']):
            raise ValueError('replay_models_not_ready_or_training_leakage')
        ids[task.pk] = model.pk
    return ids


def source_records(original, start, end):
    rows = Observation.objects.filter(point__source=original, sample_index__gte=start, sample_index__lt=end).order_by(
        'sample_index', 'point_id').values('point__key', 'sample_index', 'raw_time', 'value', 'quality')
    records = []
    for row in rows:
        row['point_key'] = row.pop('point__key')
        records.append(row)
    if len(records) != (end - start) * 10:
        raise ValueError('source_frame_incomplete')
    return records


def wait_detector(source, index, stop_path, timeout=300):
    """Drain bridge/tail backlog, using only detector cursors and measurements."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop_path.exists():
            return False
        task_positions = list(ForecastTask.objects.filter(point__source=source)
                              .values_list('last_observation_id', flat=True))
        covered = Observation.objects.filter(pk__in=task_positions, sample_index__gte=index).count() == 3
        pending_rules = False
        for rule in WarningRule.objects.filter(point__source=source, enabled=True):
            if Observation.objects.filter(point_id=rule.point_id, id__gt=rule.last_processed_id,
                                          sample_index__lte=index).exists():
                pending_rules = True
                break
        if covered and not pending_rules:
            return True
        time.sleep(.25)
    raise ValueError('detector_drain_timeout')


def play(key, speed=10, *, transport=None, drain=True, after_frame=None):
    if type(speed) not in (int, float) or not 0 < speed <= 1000:
        raise ValueError('replay_speed_out_of_range')
    source = session(key)
    if not source.enabled:
        raise ValueError('replay_source_retired')
    metadata, folder = source.metadata, directory(key)
    model_ids = validate_models(source)
    # Every committed frame must contain all points. Refuse a manually partial feed.
    coverage = list(Observation.objects.filter(point__source=source).values('point_id')
                    .annotate(n=Count('id'), last=Max('sample_index')))
    last = progress(source)
    if len(coverage) != 10 or any(item['last'] != last or item['n'] != last - metadata['seed_start'] + 1 for item in coverage):
        raise ValueError('replay_resume_has_gaps_or_partial_frames')
    lock = folder / 'RUNNING.lock'
    from operations.runtime_lock import exclusive_lock
    from .liveness import process_identity
    with exclusive_lock(folder / 'player-ownership.lock'):
        source.refresh_from_db(fields=['enabled'])
        if not source.enabled:
            raise ValueError('replay_source_retired')
        try:
            with lock.open('x', encoding='utf-8') as stream:
                stream.write(json.dumps({'pid': os.getpid(), 'started_at': utc_now(),
                    'process_created_at': process_identity(os.getpid())['created_at']}))
        except FileExistsError:
            raise ValueError('replay_already_running_do_not_remove_lock') from None
    state = {'state': 'bridge', 'speed': speed, 'last_sample_index': last, 'last_raw_time': None,
             'sent_rows': max(0, last - metadata['train_end'] + 1) * 10, 'http_errors': 0,
             'started_at': utc_now(), 'updated_at': utc_now(), 'model_ids': model_ids}
    stop_path = folder / 'stop.request'
    heartbeat_stop = threading.Event()
    def heartbeat():
        # Feeder liveness is separate from received measurements. Keep the
        # status fresh during bridge drain, HTTP waits and slow playback too.
        while not heartbeat_stop.wait(1):
            write_json_atomic(folder / 'status.json', dict(state, updated_at=utc_now()))
    heartbeat_thread = threading.Thread(target=heartbeat, name='replay-status', daemon=True)
    heartbeat_thread.start()
    secret = None
    try:
        secret = token_file(key).read_text(encoding='utf-8').strip()
        for name in ('DONE.txt', 'STOPPED.txt', 'FAILED.txt'):
            (folder / name).unlink(missing_ok=True)
        ground_truth = read_json(folder / 'ground_truth.json')
        original = DataSource.objects.get(key=metadata['replay_of'])
        log = (folder / 'feeder.log').open('a', encoding='utf-8')
        with log:
            log.write(utc_now() + ' start speed=' + str(speed) + '\n')
            def save(force=False):
                if force or time.monotonic() - save.last >= 1:
                    state['updated_at'] = utc_now()
                    write_json(folder / 'status.json', state)
                    save.last = time.monotonic()
            save.last = 0

            def send(records):
                first, final = records[0]['sample_index'], records[-1]['sample_index']
                request_key = key + ':' + str(first) + '-' + str(final)
                body = json.dumps({'records': records}, separators=(',', ':'), allow_nan=False).encode()
                for attempt in range(5):
                    try:
                        if transport:
                            result = transport(key, request_key, {'records': records}, secret)
                        else:
                            request = urllib.request.Request(
                                'http://127.0.0.1:' + str(settings.LOCAL_HTTP_PORT) + '/api/industrial/ingest/' + key + '/',
                                data=body, headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + secret,
                                                    'Idempotency-Key': request_key}, method='POST')
                            with urllib.request.urlopen(request, timeout=15) as response:
                                result = json.load(response)
                        if result.get('rows_created', 0) + result.get('duplicates', 0) != len(records):
                            raise ValueError('incomplete_http_batch_result')
                        return
                    except (OSError, ValueError):
                        state['http_errors'] += 1
                        save(True)
                        log.write(utc_now() + ' http_failure key=' + request_key + ' attempt=' + str(attempt + 1) + '\n')
                        log.flush()
                        if attempt == 4:
                            raise ValueError('http_ingestion_retries_exhausted') from None
                        time.sleep(.25 * 2 ** attempt)

            cursor = last + 1
            bridged = cursor > metadata['play_start']
            played_start = None
            cached, cache_end = [], cursor
            while cursor < metadata['play_end'] and not stop_path.exists():
                actual_ids = dict(ForecastTask.objects.filter(pk__in=model_ids).values_list('pk', 'current_model_id'))
                if actual_ids != model_ids:
                    raise ValueError('replay_model_changed')
                bridge = cursor < metadata['play_start']
                if not bridge and not bridged:
                    state['state'] = 'bridge_draining'
                    save(True)
                    if drain and not wait_detector(source, metadata['play_start'] - 1, stop_path):
                        break
                    bridged = True
                if not bridge and played_start is None:
                    played_start = (time.monotonic(), cursor)
                final = min(cursor + (100 if bridge else 1), metadata['play_start'] if bridge else metadata['play_end'])
                with feed_guard(key):
                    if bridge:
                        records = source_records(original, cursor, final)
                    else:
                        if cursor >= cache_end:
                            cache_end = min(cursor + 100, metadata['play_end'])
                            cached = source_records(original, cursor, cache_end)
                        records = [dict(row) for row in cached if row['sample_index'] == cursor]
                        interactive = injections(key)
                        faults = ground_truth['faults'] + interactive
                        for index, row in enumerate(records):
                            for fault in faults:
                                if fault['point_key'] == row['point_key'] and fault['start_index'] <= cursor <= fault['end_index']:
                                    records[index] = apply_fault(records[index], fault, metadata['sigma_diff'][row['point_key']])
                        if ground_truth.get('injections', []) != interactive:
                            ground_truth['injections'] = interactive
                            write_json(folder / 'ground_truth.json', ground_truth)
                    send(records)
                    state.update(state='bridge' if bridge else 'playing', last_sample_index=final - 1,
                                 last_raw_time=records[-1]['raw_time'], sent_rows=state['sent_rows'] + len(records))
                    save()
                cursor = final
                if after_frame:
                    after_frame(cursor)
                if not bridge:
                    scheduled = played_start[0] + (cursor - played_start[1]) * 5 / speed
                    # Remain responsive to stop requests, including at 1x playback.
                    while not stop_path.exists() and time.monotonic() < scheduled:
                        time.sleep(min(.1, max(0, scheduled - time.monotonic())))
            stopped = stop_path.exists()
            if not stopped and drain:
                state['state'] = 'draining'
                save(True)
                stopped = not wait_detector(source, metadata['play_end'] - 1, stop_path)
            if dict(ForecastTask.objects.filter(pk__in=model_ids).values_list('pk', 'current_model_id')) != model_ids:
                raise ValueError('replay_model_changed')
            state['state'] = 'stopped' if stopped else 'finished'
            save(True)
            (folder / ('STOPPED.txt' if stopped else 'DONE.txt')).write_text(utc_now() + '\n', encoding='utf-8')
            if stopped:
                stop_path.unlink(missing_ok=True)
            log.write(utc_now() + ' ' + state['state'] + '\n')
        return state
    except Exception as error:
        state.update(state='failed', error_code=str(error) if isinstance(error, ValueError) else 'replay_feeder_failed',
                     updated_at=utc_now())
        write_json(folder / 'status.json', state)
        (folder / 'FAILED.txt').write_text(state['error_code'] + '\n', encoding='utf-8')
        raise
    finally:
        secret = None
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=3)
        write_json_atomic(folder / 'status.json', dict(state, updated_at=utc_now()))
        lock.unlink(missing_ok=True)


def inject(key, kind, point, *, length=None, magnitude=None):
    source = session(key)
    if source.metadata['variant'] not in ('demo', 'faults') or not source.enabled:
        raise ValueError('interactive_injection_requires_enabled_demo_or_faults')
    if kind not in DEFAULTS or point not in POINTS:
        raise ValueError('invalid_injection_type_or_point')
    with feed_guard(key):
        start = max(progress(source) + 1, source.metadata['play_start'])
        definition = {'id': 'I' + str(len(injections(key)) + 1), 'type': kind, 'point_key': point,
                      'offset': start - source.metadata['play_start'],
                      'length': DEFAULTS[kind][0] if length is None else length,
                      'magnitude_sigma': DEFAULTS[kind][1] if magnitude is None else magnitude, 'period': 6}
        truth = read_json(directory(key) / 'ground_truth.json')
        item = expand_fault(definition, original=DataSource.objects.get(key=source.metadata['replay_of']),
            seed=truth['seed'], ordinal=10000 + len(injections(key)),
            play_start=source.metadata['play_start'], play_end=source.metadata['play_end'])
        for prior in truth['faults'] + injections(key):
            if prior['point_key'] == point and start <= prior['end_index'] and prior['start_index'] <= item['end_index']:
                raise ValueError('injection_overlaps_existing_fault_on_point')
        with (directory(key) / 'injections.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(item, allow_nan=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        return item
