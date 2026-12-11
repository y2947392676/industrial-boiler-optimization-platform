"""Short actual-browser Agent checks on a new SQLite DB and non-production port."""
import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--preview',action='store_true',help='Interactive isolated fake-client preview, never primary data')
    browser_mode=parser.add_mutually_exclusive_group()
    browser_mode.add_argument('--knowledge-browser',action='store_true',help='Run the platform-knowledge chat checks instead of the general Agent browser checks')
    browser_mode.add_argument('--runtime-browser',action='store_true',help='Run runtime troubleshooting checks with isolated saved failure fixtures')
    parser.add_argument('--no-open',action='store_true')
    parser.add_argument('--seconds',type=int,default=1800)
    args=parser.parse_args()
    if not args.output and not args.preview:parser.error('--output required outside preview')
    if not 1<=args.seconds<=(14400 if args.preview else 3600):parser.error('--seconds must be 1..14400 for preview, otherwise 1..3600')
    out=(args.output or ROOT/'tmp/agent-preview'/('preview-'+time.strftime('%Y%m%dT%H%M%S')+'-'+secrets.token_hex(3))).resolve()
    out.mkdir(parents=True,exist_ok=False)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    if port==8000:raise RuntimeError('Refuse production port')
    env=os.environ.copy()
    env.update(BOILER_DATABASE_PATH=str(out/'isolated.sqlite3'),BOILER_RUNTIME_DIR=str(out/'run'),
               BOILER_BACKUP_DIR=str(out/'backups'),BOILER_JOB_RUNTIME_DIR=str(out/'jobs'),BOILER_PORT=str(port),
               BOILER_SECRET_KEY=secrets.token_urlsafe(64),BOILER_AGENT_CLIENT='fake',BOILER_AGENT_OFFLINE_ISOLATED='1',
               BOILER_ASSISTANT_CONFIG=str(out/'no-provider-config.json'),DJANGO_SETTINGS_MODULE='config.settings',
               BOILER_AGENT_POLICY=str(out/'policy.json'),STEAMLAB_TEST_ISOLATED='1',
               STEAMLAB_TEST_URL=f'http://127.0.0.1:{port}',STEAMLAB_TEST_OUTPUT=str(out/'browser'))
    os.environ.update(env);sys.path.insert(0,str(ROOT/'backend'))
    import django
    django.setup()
    from django.core.management import call_command
    with (out/'migration.log').open('w',encoding='utf-8') as log:call_command('migrate',interactive=False,stdout=log)
    from django.contrib.auth import get_user_model
    from django.test import Client
    from industrial.models import DataSource,Asset,MeasurementPoint,ImportBatch,Observation
    from alerts.models import WarningRule,AlertEpisode
    from forecasting.models import ForecastTask,ForecastRun,ForecastEpisode
    source=DataSource.objects.create(key='agent-ui-fixture',name='Offline fixture',nature='replay',metadata={'synthetic_faults':True,'public_agent_evidence':True})
    asset=Asset.objects.create(source=source,key='fixture-boiler',name='Offline boiler')
    point=MeasurementPoint.objects.create(source=source,asset=asset,key='steam_pressure',name='Pressure',unit='unknown')
    batch=ImportBatch.objects.create(source=source,idempotency_key='fixture',payload_sha256='0'*64,method='test')
    Observation.objects.bulk_create([Observation(point=point,batch=batch,identity=f'i:{i}',sample_index=i,
        value=None if i==120 else 10+i/100,quality='missing' if i==120 else 'good') for i in range(160)])
    rule=WarningRule.objects.create(point=point,name='Fixture missing',kind='missing')
    episode=AlertEpisode.objects.create(rule=rule,source=source,asset=asset,point=point,scope='replay',trigger_key='i:120',
        trigger_position={'sample_index':120,'quality':'missing'},last_position={'sample_index':120},rule_snapshot={'kind':'missing'})
    task=ForecastTask.objects.create(point=point,name='Fixture forecast',enabled=False)
    forecast=ForecastRun.objects.create(task=task,status='anomalous',scope='replay',data_position={'sample_index':125},actual=11.25,predicted=10,residual=1.25,threshold=.5,anomalous=True)
    ForecastEpisode.objects.bulk_create([ForecastEpisode(task=task,source=source,asset=asset,point=point,trigger_run=forecast,last_run=forecast) for _ in range(51)])
    sessions={}
    for role in ('operator','viewer'):
        user=get_user_model().objects.create_user(username='fixture-'+role,password='Agent-Offline-2026!',is_staff=role=='operator')
        client=Client();client.force_login(user);sessions[role]=client.session.session_key
    if args.runtime_browser or args.preview:
        from forecasting.models import TrainingJob
        from jobs.models import Job
        from django.utils import timezone
        TrainingJob.objects.create(task=task,revision=task.revision,status='failed',
            error_code='insufficient_contiguous_data',finished_at=timezone.now())
        operator=get_user_model().objects.get(username='fixture-operator')
        Job.objects.create(owner=operator,kind='simulation',status='failed',configuration={},
            idempotency_key='synthetic-failed-calculation',payload_sha256='0'*64,
            error={'code':'calculation_failed','message':'Synthetic isolated failure; not a factory incident.'},
            finished_at=timezone.now())
    env.update(AGENT_TEST_SESSIONS=json.dumps(sessions),AGENT_TEST_EVENT=f'rule:{episode.pk}')
    from jobs.processes import spawn_owned,terminate
    processes=[];streams=[]
    proof={'scope':'new isolated DB; fake client; network blocked in worker/browser','port':port,'status':'running'}
    try:
        commands=[
            ('web',[sys.executable,'backend/manage.py','runserver',f'127.0.0.1:{port}','--noreload']),
            ('agent',[sys.executable,'backend/manage.py','run_agent','--serve-seconds',str(args.seconds+60) if args.preview else '240'])]
        if args.preview:commands.append(('calculation',[sys.executable,'backend/manage.py','runworker']))
        for name,command in commands:
            stream=(out/(name+'.log')).open('wb');streams.append(stream)
            processes.append(spawn_owned(command,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=stream,stderr=stream))
        for _ in range(100):
            try:
                with urllib.request.urlopen(env['STEAMLAB_TEST_URL']+'/api/ops/session/',timeout=2):break
            except OSError:time.sleep(.2)
        else:raise RuntimeError('isolated web did not start')
        if args.preview:
            url=env['STEAMLAB_TEST_URL']+'/#/login?next=data'
            print('OFFLINE FIXTURE ONLY - no real LLM requests',flush=True)
            print('Open: '+url,flush=True)
            print('Test account: fixture-operator / Agent-Offline-2026!',flush=True)
            print('Open Operations assistant with the robot button at bottom right. Close with Ctrl+C.',flush=True)
            if not args.no_open:
                import webbrowser
                webbrowser.open(url)
            end=time.monotonic()+args.seconds
            try:
                while time.monotonic()<end and all(p.poll() is None for p,_ in processes):time.sleep(.5)
            except KeyboardInterrupt:pass
            proof['status']='preview_closed'
            return
        with (out/'browser.log').open('wb') as log:
            browser_script='scripts/agent-runtime-browser.cjs' if args.runtime_browser else 'scripts/agent-knowledge-browser.cjs' if args.knowledge_browser else 'scripts/agent-browser.cjs'
            result=subprocess.run(['node',browser_script],cwd=ROOT,env=env,stdout=log,stderr=log,timeout=150)
        if result.returncode:raise RuntimeError('browser verification failed; see browser.log')
        from jobs.models import Job
        if Job.objects.filter(status='queued').exists():
            with (out/'calculation-worker.log').open('wb') as log:
                worker=subprocess.run([sys.executable,'backend/manage.py','runworker','--once'],cwd=ROOT,env=env,stdout=log,stderr=log,timeout=120)
            assert worker.returncode==0
            job=Job.objects.order_by('-created_at').first()
            assert job.status=='succeeded',job.error
            proof['confirmed_job']={'status':job.status,'kind':job.kind,'experiment_id':job.experiment_id,'scope':'isolated simulation only'}
        from assistant.models import AiCall,AgentCall
        proof.update(status='passed',old_provider_calls=AiCall.objects.count(),live_agent_calls=AgentCall.objects.filter(mode='live').count())
        assert proof['old_provider_calls']==proof['live_agent_calls']==0
    except Exception as exc:
        proof.update(status='failed',error=type(exc).__name__);raise
    finally:
        for process,protection in reversed(processes):terminate(process,protection)
        for stream in streams:stream.close()
        (out/'verification.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
