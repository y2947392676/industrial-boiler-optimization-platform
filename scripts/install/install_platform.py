"""Install the boiler platform into a folder on a new Windows computer (2026-11-08).

    python scripts\\install\\install_platform.py --target <platform folder>                 (check and plan only)
    python scripts\\install\\install_platform.py --target <folder> --apply --db-host 127.0.0.1 --db-port 3306 \\
        --db-name boiler_platform --db-user boiler_app [--wheelhouse <folder>] [--web-port 8000]

Steps (each one is skipped when already done): check prerequisites -> create .venv -> install the pinned
packages from requirements.lock.txt (from a local wheel folder when given, for computers without internet)
-> write .local/database.json -> migrate -> start the web service once and check /api/ops/health/ and /v2/.
The database and its account are created beforehand by the database administrator (see the install guide).
The database password is read only from the environment variable BOILER_INSTALL_DB_PASSWORD; it is written
to .local/database.json and never printed or logged. Nothing here touches a plant or a control system.
The report (no secrets) is saved as tmp/install-report.json in the target folder.
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

MIN_PYTHON = (3, 11)


def run(command, cwd, env=None, timeout=1800):
    done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    return done.returncode, (done.stdout + done.stderr)[-4000:]


def venv_python(target):
    return target / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def port_free(port):
    with socket.socket() as probe:
        try:
            probe.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


def checks(target, args):
    result = []
    def add(name, ok, detail=''):
        result.append({'check': name, 'ok': bool(ok), 'detail': detail})
    add('python_version', sys.version_info[:2] >= MIN_PYTHON, '%d.%d' % sys.version_info[:2])
    add('platform_files', (target / 'backend' / 'manage.py').is_file() and (target / 'requirements.lock.txt').is_file(), str(target))
    add('frontend_built', (target / 'frontend' / 'dist' / 'index.html').is_file(),
        'frontend/dist must come with the package (or be built with Node.js: 重新构建前端.cmd)')
    add('mysql_client_tools', bool(shutil.which('mysql') or list(Path(os.environ.get('ProgramFiles', 'C:/Program Files')).glob('MySQL/MySQL Server */bin/mysql.exe'))),
        'needed for backups and restore drills, not for running the platform')
    add('web_port_free', port_free(args.web_port), str(args.web_port))
    if args.wheelhouse:
        add('wheelhouse', Path(args.wheelhouse).is_dir(), str(args.wheelhouse))
    if args.apply:
        add('db_password_in_environment', bool(os.environ.get('BOILER_INSTALL_DB_PASSWORD')), 'BOILER_INSTALL_DB_PASSWORD')
        add('db_arguments', all([args.db_host, args.db_name, args.db_user]), 'db host, name and user')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--target', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--wheelhouse', type=Path)
    parser.add_argument('--db-host', default='127.0.0.1')
    parser.add_argument('--db-port', type=int, default=3306)
    parser.add_argument('--db-name', default='boiler_platform')
    parser.add_argument('--db-user', default='boiler_app')
    parser.add_argument('--web-port', type=int, default=8000)
    parser.add_argument('--force-db-config', action='store_true', help='Replace an existing .local/database.json')
    parser.add_argument('--upgrade', action='store_true',
                        help='Allow --apply on a folder that already has .local/database.json (migrations then run on that database)')
    args = parser.parse_args()
    target = args.target.resolve()
    if args.apply and (target / '.local' / 'database.json').exists() and not (args.upgrade or args.force_db_config):
        print('Refusing: this folder already has .local/database.json, so --apply would migrate that database.\n'
              'Back it up first (平台运维.cmd backup), then rerun with --upgrade.')
        return 3
    started = time.monotonic()
    report = {'target': str(target), 'apply': args.apply, 'checks': checks(target, args), 'steps': []}

    def step(name, ok, detail=''):
        report['steps'].append({'step': name, 'ok': bool(ok), 'detail': detail, 'at_s': round(time.monotonic() - started, 1)})
        print(('OK   ' if ok else 'FAIL ') + name + (' - ' + detail if detail else ''), flush=True)
        return ok

    blocking = [c for c in report['checks'] if not c['ok'] and c['check'] in
                ('python_version', 'platform_files', 'frontend_built', 'web_port_free', 'wheelhouse', 'db_password_in_environment', 'db_arguments')]
    for c in report['checks']:
        print(('ok   ' if c['ok'] else 'MISS ') + c['check'] + (' (' + c['detail'] + ')' if c['detail'] else ''), flush=True)
    plan = ['create .venv' if not venv_python(target).exists() else 'keep existing .venv',
            'install requirements.lock.txt' + (' from ' + str(args.wheelhouse) if args.wheelhouse else ' (needs internet or a pip cache)'),
            'write .local/database.json' if args.force_db_config or not (target / '.local' / 'database.json').exists() else 'keep existing .local/database.json',
            'migrate', 'start web once and check /api/ops/health/ and /v2/']
    report['plan'] = plan
    if not args.apply or blocking:
        print('\nPlan:' + ''.join('\n  - ' + item for item in plan))
        if blocking:
            print('\nResolve the missing items first.' if args.apply else '\nNothing was changed (dry run). Add --apply to install.')
        else:
            print('\nNothing was changed (dry run). Add --apply to install.')
        return finish(target, report, started, 0 if not blocking or not args.apply else 2)

    python = venv_python(target)
    if not python.exists():
        code, out = run([sys.executable, '-m', 'venv', str(target / '.venv')], cwd=target)
        if not step('create .venv', code == 0, out[-300:] if code else ''):
            return finish(target, report, started, 1)
    else:
        step('create .venv', True, 'already present')
    pip = [str(python), '-m', 'pip', 'install', '--disable-pip-version-check', '-r', 'requirements.lock.txt']
    if args.wheelhouse:
        pip += ['--no-index', '--find-links', str(args.wheelhouse.resolve())]
    code, out = run(pip, cwd=target, timeout=3600)
    if not step('install packages', code == 0, out[-500:] if code else ''):
        return finish(target, report, started, 1)

    config_path = target / '.local' / 'database.json'
    if args.force_db_config or not config_path.exists():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config = {'engine': 'mysql', 'host': args.db_host, 'port': args.db_port, 'name': args.db_name, 'user': args.db_user,
                  'password': os.environ['BOILER_INSTALL_DB_PASSWORD']}
        config_path.write_text(json.dumps(config, indent=1), encoding='utf-8')
        step('write .local/database.json', True, f'{args.db_user}@{args.db_host}:{args.db_port}/{args.db_name} (password not shown)')
    else:
        step('write .local/database.json', True, 'kept existing file')

    env = {key: value for key, value in os.environ.items() if not key.startswith('BOILER_') or key in ('BOILER_DB_CONFIG', 'BOILER_TEST_MYSQL_ROOT')}
    env.pop('BOILER_INSTALL_DB_PASSWORD', None)
    env.setdefault('BOILER_DB_CONFIG', str(config_path))
    env['BOILER_PORT'] = str(args.web_port)
    code, out = run([str(python), '-X', 'utf8', 'backend/manage.py', 'migrate', '--noinput'], cwd=target, env=env)
    if not step('migrate', code == 0, out[-500:] if code else ''):
        return finish(target, report, started, 1)
    code, out = run([str(python), '-X', 'utf8', 'backend/manage.py', 'check'], cwd=target, env=env)
    step('django check', code == 0, out[-300:])

    log = (target / 'tmp')
    log.mkdir(exist_ok=True)
    with (log / 'install-web.log').open('wb') as stream:
        web = subprocess.Popen([str(python), '-X', 'utf8', 'backend/manage.py', 'serve_local'], cwd=target, env=env,
                               stdout=stream, stderr=stream, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            health, page = None, None
            for _ in range(90):
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{args.web_port}/api/ops/health/', timeout=3) as response:
                        health = json.loads(response.read().decode('utf-8'))
                    with urllib.request.urlopen(f'http://127.0.0.1:{args.web_port}/v2/', timeout=5) as response:
                        page = response.status
                    break
                except OSError:
                    time.sleep(1)
            step('web health', health is not None and health.get('database', {}).get('status') == 'ready',
                 'database ' + str((health or {}).get('database', {}).get('status')) + ', web ' + str((health or {}).get('web', {}).get('status')))
            step('new interface /v2/', page == 200, str(page))
        finally:
            web.terminate()
            try:
                web.wait(20)
            except subprocess.TimeoutExpired:
                web.kill()
    print('\nNext: create the first administrator with\n  .venv\\Scripts\\python.exe backend\\manage.py createsuperuser\n'
          'then start the platform with 平台运维.cmd start (see docs/handbook/installation-guide.md).')
    return finish(target, report, started, 0 if all(s['ok'] for s in report['steps']) else 1)


def finish(target, report, started, code):
    report['duration_s'] = round(time.monotonic() - started, 1)
    report['exit_code'] = code
    try:
        (target / 'tmp').mkdir(exist_ok=True)
        (target / 'tmp' / 'install-report.json').write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    except OSError:
        pass
    return code


if __name__ == '__main__':
    sys.exit(main())
