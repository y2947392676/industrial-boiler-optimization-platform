"""Owned disposable MySQL process used by verification and restore rehearsals."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from operations.mysql_tools import find_mysql_tool, _protect_directory


@contextmanager
def temporary_mysql(output):
    import MySQLdb
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    root=Path(tempfile.mkdtemp(prefix='boiler-mysql-owned-')).resolve()
    _protect_directory(root)
    binary=Path(find_mysql_tool('mysql')).with_name('mysqld.exe' if os.name=='nt' else 'mysqld')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    if port in (3306,8000):raise RuntimeError('Refusing primary port')
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    args=[str(binary),'--no-defaults','--basedir='+str(binary.parent.parent),'--datadir='+str(root/'data')]
    process=None;stream=None;configuration=None
    proof={'port':port,'datadir':str(root/'data'),'owned_temporary_instance':True}
    try:
        with (output/'initialization.log').open('wb') as log:
            subprocess.run(args+['--initialize-insecure','--console'],check=True,stdout=log,stderr=log,timeout=90,creationflags=flags)
        stream=(output/'server.log').open('wb')
        process=subprocess.Popen(args+['--bind-address=127.0.0.1','--port='+str(port),'--mysqlx=OFF','--skip-log-bin','--console'],
            stdout=stream,stderr=stream,creationflags=flags)
        connection=None
        for _ in range(120):
            if process.poll() is not None:raise RuntimeError('Disposable MySQL exited')
            try:
                connection=MySQLdb.connect(host='127.0.0.1',port=port,user='root',connect_timeout=1,charset='utf8mb4')
                break
            except MySQLdb.OperationalError:time.sleep(.2)
        if connection is None:raise RuntimeError('Disposable MySQL startup timeout')
        password=secrets.token_urlsafe(40)
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT @@port,@@datadir,@@server_uuid')
                actual_port,actual_data,server_uuid=cursor.fetchone()
                if actual_port!=port or Path(actual_data).resolve()!=root/'data':
                    raise RuntimeError('Unexpected MySQL process; refusing DDL')
                proof['server_uuid']=server_uuid
                cursor.execute("ALTER USER 'root'@'localhost' IDENTIFIED BY %s",[password])
                cursor.execute('CREATE DATABASE boiler_platform_verify CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin')
        finally:connection.close()
        configuration={'engine':'mysql','host':'127.0.0.1','port':port,'name':'boiler_platform_verify','user':'root',
            'password':password,'test_name':'test_boiler_platform'}
        config_path=root/'database.json'
        config_path.write_text(json.dumps(configuration),encoding='utf-8')
        (root/'instance.json').write_text(json.dumps(proof),encoding='utf-8')
        env=os.environ.copy();env.pop('BOILER_DATABASE_PATH',None)
        env.update(BOILER_DB_CONFIG=str(config_path),BOILER_TEST_MYSQL_ROOT=str(root),BOILER_RUNTIME_DIR=str(root/'runtime'),
            BOILER_BACKUP_DIR=str(root/'backups'),BOILER_JOB_RUNTIME_DIR=str(root/'jobs'),
            BOILER_ASSISTANT_CONFIG=str(root/'no-provider.json'),BOILER_AGENT_POLICY=str(root/'no-policy.json'),
            BOILER_SECRET_KEY=secrets.token_urlsafe(64),STEAMLAB_TEST_ISOLATED='1')
        yield {'configuration':configuration,'environment':env,'proof':proof,'root':root}
    finally:
        if process is not None and process.poll() is None:
            if configuration:
                try:
                    connection=MySQLdb.connect(host='127.0.0.1',port=port,user='root',passwd=configuration['password'],connect_timeout=2)
                    connection.shutdown();connection.close()
                except MySQLdb.Error:pass
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.terminate();process.wait(timeout=10)
        if stream:stream.close()
        proof['stopped']=process is None or process.poll() is not None
        (output/'instance.json').write_text(json.dumps(proof,indent=2),encoding='utf-8')
        if root.parent!=Path(tempfile.gettempdir()).resolve() or not root.name.startswith('boiler-mysql-owned-'):
            raise RuntimeError('Unexpected cleanup path')
        if proof['stopped']:shutil.rmtree(root)
