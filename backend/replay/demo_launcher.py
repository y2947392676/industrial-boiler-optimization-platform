"""Local demo workflow shared by the three .cmd files and the local-only demo page.

Never exposes tokens. The demo page (replay/demo_web.py) starts this file as a
detached process for start/stop, and calls inject_choice() in-process.
"""
import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / 'tmp/replay-demo-console'
# Interactive fault menu shared by 注入故障.cmd and the demo page. Types and
# defaults (length, magnitude) come from replay.faults.DEFAULTS; never tuned here.
MENU = {'1': ('noise', 'steam_flow'), '2': ('oscillation', 'steam_temperature_c'),
        '3': ('dropout', 'steam_pressure'), '4': ('step', 'steam_flow'), '5': ('freeze', 'steam_flow')}


DEMO_PLAY_START = 43200  # = train_end: no bridge to drain before playback


def runtime_dir():
    """Tests may redirect the console folder; production always uses RUNTIME."""
    try:
        from django.conf import settings
        if settings.configured and getattr(settings, 'REPLAY_DEMO_CONSOLE_DIR', None):
            return Path(settings.REPLAY_DEMO_CONSOLE_DIR)
    except ImportError:
        pass
    return RUNTIME


def now():
    return datetime.now(timezone.utc).isoformat()


def health():
    from django.conf import settings
    with urllib.request.urlopen(f'http://127.0.0.1:{settings.LOCAL_HTTP_PORT}/api/ops/health/', timeout=4) as response:
        value = json.load(response)
    if value.get('application') != 'boiler-intelligence':
        raise ValueError('8000端口被其他程序占用，请查看平台健康检查。')
    return value


def ensure_ready():
    try:
        value = health()
    except OSError:
        from django.conf import settings
        if settings.LOCAL_HTTP_PORT != 8000 or getattr(settings, 'REPLAY_DEMO_CONSOLE_DIR', None):
            raise ValueError('isolated_platform_not_ready_no_primary_bootstrap') from None
        print('平台尚未运行，正在调用现有启动脚本……', flush=True)
        with (runtime_dir() / 'platform-start.log').open('a', encoding='utf-8') as log:
            result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'RemoteSigned',
                '-File', str(ROOT / 'Start-Demo.ps1'), '-NoBrowser'], cwd=ROOT,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, timeout=150)
        if result.returncode:
            raise ValueError('平台启动失败，查看tmp/replay-demo-console/platform-start.log。')
        value = health()
    if value.get('status') != 'ready':
        raise ValueError('平台健康检查未就绪，请先检查MySQL、监测和训练服务；未重启任何正在运行的服务。')


def active(required=True):
    from replay.storage import read_json, session
    value = read_json(runtime_dir() / 'active.json')
    if not value:
        if required:
            raise ValueError('没有演示会话，请先运行开始回放演示.cmd。')
        return None
    source = session(value['session'])
    if source.metadata.get('variant') != 'demo':
        raise ValueError('演示指针不是demo会话，拒绝操作。')
    return source


def start(no_browser=False, retire_previous=False):
    from replay.prepare import prepare
    from replay.storage import directory, read_json, write_json
    from operations.runtime_lock import exclusive_lock
    from industrial.models import DataSource
    from forecasting.models import ForecastTask
    from replay.liveness import player_liveness, recover_demo
    begun = time.monotonic()
    RUNTIME = runtime_dir()
    with exclusive_lock(RUNTIME / 'launcher.lock'):
        ensure_ready()
        previous = active(required=False)
        if previous and (directory(previous.key) / 'RUNNING.lock').exists():
            live = player_liveness(directory(previous.key), read_json(directory(previous.key) / 'status.json', {}))
            if live['state'] == 'orphaned' and retire_previous:
                recover_demo(previous)
                previous.refresh_from_db()
            elif not live['running']:
                raise ValueError('demo_state_unverified' if live['state'] == 'unknown' else 'demo_interrupted_restart_required')
        if previous and player_liveness(directory(previous.key))['running']:
            if not previous.enabled:
                raise ValueError('来源已退役但播放器锁仍存在，请先检查，不要删除锁。')
            info = read_json(RUNTIME / 'active.json')
            print('当前演示已在运行，复用原会话。', flush=True)
            if not no_browser:
                webbrowser.open(info['url'], new=2)
            return dict(info, reused=True)
        others = list(DataSource.objects.filter(nature='replay', enabled=True))
        if any((directory(item.key) / 'RUNNING.lock').exists() for item in others):
            raise ValueError('已有其他回放正在运行，请先停止，避免演示与评估相互干扰。')
        if previous and previous.enabled:
            if not retire_previous:
                raise ValueError('上次演示已停止但尚未退役，请先运行停止回放演示.cmd，再重新开始。')
            # Same as 停止回放演示.cmd on a session whose player has already ended:
            # disable the source, keep every stored row, then create a new session.
            from django.core.management import call_command
            from io import StringIO
            call_command('replay_retire', session=previous.key, stdout=StringIO())
            value = read_json(RUNTIME / 'active.json')
            value.update(state='retired', retired_at=now())
            write_json(RUNTIME / 'active.json', value)
            print('上次演示已结束，已退役（数据保留）。', flush=True)
        print('正在创建独立演示来源、复制训练段并准备三个冻结模型……', flush=True)
        prepare_started = time.monotonic()
        with (RUNTIME / 'prepare.log').open('a', encoding='utf-8') as log, redirect_stdout(log):
            # Classroom demo starts playing right at the training cut-off. The evaluation
            # sessions keep play_start=45540; there the 2340-sample bridge has to be
            # processed by the forecast detectors first, which took 3–5 minutes of
            # "nothing happens" on screen (2026-10-19 user test). Still unseen data.
            source = prepare(variant='demo', plan=ROOT / 'data/replay/plans/demo-v1.json', play_start=DEMO_PLAY_START)
        prepared_seconds = time.monotonic() - prepare_started
        folder = directory(source.key)
        # The demo page shows cause and effect; it links to the full wall screen.
        from django.conf import settings
        url = f'http://127.0.0.1:{settings.LOCAL_HTTP_PORT}/#/workspace/demo?source=' + source.key
        info = {'session': source.key, 'state': 'prepared', 'created_at': now(), 'url': url,
                'prepare_seconds': round(prepared_seconds, 3), 'speed': 10,
                'model_ids': dict(ForecastTask.objects.filter(point__source=source).values_list('pk', 'current_model_id'))}
        write_json(RUNTIME / 'active.json', info)
        command = [sys.executable, str(ROOT / 'backend/manage.py'), 'replay_play', '--session', source.key, '--speed', '10']
        kwargs = {}
        if os.name == 'nt':
            kwargs.update(creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        with (folder / 'console.log').open('a', encoding='utf-8') as log:
            child = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **kwargs)
        deadline = time.monotonic() + 20
        while not (folder / 'RUNNING.lock').exists():
            if child.poll() is not None or time.monotonic() > deadline:
                raise ValueError('播放器没有就绪，请运行停止脚本并查看该会话console.log。')
            time.sleep(.1)
        info.update(state='launched', launcher_pid=child.pid, launched_at=now(),
                    start_to_open_seconds=round(time.monotonic() - begun, 3))
        write_json(RUNTIME / 'active.json', info)
        write_json(folder / 'demo-launch.json', info)
        print('历史数据回放已启动，接入和监测补齐后曲线开始推进。', flush=True)
        print('大屏：' + url, flush=True)
        if not no_browser:
            webbrowser.open(url, new=2)
        return info


def inject_choice(choice, origin='cmd'):
    """Append one menu fault to the running demo; returns the stored definition."""
    from django.core.management import call_command
    from replay.storage import directory, write_json
    from replay.liveness import player_liveness
    source = active()
    if not source.enabled or not player_liveness(directory(source.key))['running']:
        raise ValueError('当前demo未在运行；请先开始回放。')
    if not isinstance(choice, str) or choice not in MENU:
        raise ValueError('请选择1至5。')
    started = now()
    kind, point = MENU[choice]
    from io import StringIO
    capture = StringIO()
    call_command('replay_inject', session=source.key, type=kind, point=point, length=None, magnitude=None, stdout=capture)
    result = json.loads(capture.getvalue())
    write_json(directory(source.key) / ('demo-injection-' + result['id'] + '.json'),
               {'requested_at': started, 'committed_at': now(), 'origin': origin, 'choice': choice, 'fault': result})
    return {'session': source.key, 'fault': result}


def inject_menu(choice=None):
    active()
    if choice is None:
        print('1 噪声—主蒸汽流量\n2 振荡—出口温度\n3 缺失—出口压力\n4 阶跃—主蒸汽流量（可能漏检）\n5 卡死—主蒸汽流量（通常漏检）\n0 取消', flush=True)
        choice = input('请选择：').strip()
    if choice == '0':
        return {'state': 'cancelled'}
    result = inject_choice(choice)
    print('合成故障已排入下一帧；是否报警取决于实际检测结果。', flush=True)
    return result


def stop():
    from django.core.management import call_command
    from replay.storage import directory, read_json, write_json
    from io import StringIO
    from operations.runtime_lock import exclusive_lock
    from replay.liveness import player_liveness, recover_demo
    RUNTIME = runtime_dir()
    with exclusive_lock(RUNTIME / 'launcher.lock'):
        source = active(required=False)
        if source is None:
            print('没有需要停止的演示。', flush=True)
            return {'state': 'no_demo'}
        live = player_liveness(directory(source.key), read_json(directory(source.key) / 'status.json', {}))
        if live['state'] == 'orphaned':
            return recover_demo(source)
        if live['state'] == 'unknown':
            raise ValueError('demo_state_unverified')
        capture = StringIO()
        call_command('replay_stop', session=source.key, stdout=capture)
        deadline = time.monotonic() + 45
        while (directory(source.key) / 'RUNNING.lock').exists():
            if time.monotonic() > deadline:
                raise ValueError('停止等待超时，未退役、未删除锁，请查看播放器日志。')
            time.sleep(.2)
        call_command('replay_retire', session=source.key, stdout=capture)
        value = read_json(RUNTIME / 'active.json')
        value.update(state='retired', retired_at=now())
        write_json(RUNTIME / 'active.json', value)
        print('回放已停止并退役，历史记录保留。再次开始将新建会话。', flush=True)
        return {'session': source.key, 'state': 'retired'}


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('start', 'inject', 'stop'))
    parser.add_argument('--choice', choices=('0',) + tuple(MENU))
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--retire-previous', action='store_true',
                        help='start: retire a finished/stopped previous demo first (data kept).')
    parser.add_argument('--origin', choices=('cmd', 'web'), default='cmd')
    options = parser.parse_args()
    sys.path.insert(0, str(ROOT / 'backend'))
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
    import django
    django.setup()
    console = runtime_dir()
    console.mkdir(parents=True, exist_ok=True)
    try:
        result = start(options.no_browser, options.retire_previous) if options.action == 'start' else inject_menu(options.choice) if options.action == 'inject' else stop()
        with (console / 'actions.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'at': now(), 'action': options.action, 'origin': options.origin, 'result': result}, ensure_ascii=False) + '\n')
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as error:
        safe = str(error) if isinstance(error, ValueError) else type(error).__name__
        with (console / 'errors.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'at': now(), 'action': options.action, 'origin': options.origin, 'error': safe}, ensure_ascii=False) + '\n')
        print('未完成：' + safe + '\n日志：' + str(console), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
