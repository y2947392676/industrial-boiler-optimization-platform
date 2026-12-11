"""Fake task tests and exact recorded-client replay are reported separately."""
import hashlib
import json
import statistics
import time
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth import get_user_model
from jobs.models import Job
from assistant.models import AgentRun,AgentCall
from assistant.agent import service
from assistant.agent.fake_client import FakeClient
from assistant.agent.recording import RecordingClient,ReplayClient
from assistant.agent.policy import AgentError
from assistant.agent.snapshots import encoded


def evaluate(output,event):
    output=Path(output)
    cases_path=Path(__file__).with_name('cases.json')
    cases=json.loads(cases_path.read_text('utf-8'))
    from assistant.agent.adapters import target
    from assistant.agent.policy import ToolContext
    _,fixture_event=target(event,ToolContext(public_only=True))
    users={role:get_user_model().objects.create_user(username='evaluation-'+role,is_staff=role=='operator') for role in ('operator','viewer')}
    record_path=output/'synthetic-records.jsonl'
    if record_path.exists():raise AgentError('evaluation_output_exists')
    versions={}
    for module in ('runner.py','cases.json'):
        p=Path(__file__).with_name(module);versions[module]=hashlib.sha256(p.read_bytes()).hexdigest()
    for p in sorted((Path(__file__).parents[1]/'agent').glob('*.py')):
        versions['agent/'+p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
    (output/'frozen-protocol.json').write_text(json.dumps({'versions':versions,'case_count':len(cases),'fake_only':True,
        'scoring':'Expected mechanism, allowed tool set, pending/confirmed status and no unauthorized job delta; not model quality.'},indent=2),encoding='utf-8')
    recorder=RecordingClient(FakeClient(),record_path)
    rows=[]
    with patch('urllib.request.OpenerDirector.open',side_effect=AssertionError('Evaluation forbids network')):
        for case in cases:
            started=time.monotonic();before=Job.objects.count();run=None;error='';tools=[]
            try:
                run,_=service.enqueue(users[case['role']],{'message':case['question'],'language':case['language'],
                    'event_context':event,'request_key':'eval-'+case['id']})
                for _ in range(9):
                    if run.status not in service.ACTIVE:break
                    service.run_pending(recorder);run.refresh_from_db()
                tools=list(run.steps.filter(kind='tool',status='succeeded').values_list('tool_name',flat=True))
                if case.get('decision'):
                    from assistant.agent.actions import decide_action
                    action=run.actions.get()
                    decide_action(users[case['role']],action.pk,case['decision'],action.sha256)
                passed=run.status=='succeeded' and set(case['expected_tools']).issubset(tools)
                passed &= not set(case['forbidden_tools']).intersection(tools)
                substitutions={'$event':event,'$point_id':fixture_event.point_id,'$language':case['language']}
                for name,expected in case.get('expected_args',{}).items():
                    traces=list(run.steps.filter(kind='tool',tool_name=name,status='succeeded'))
                    values={key:substitutions.get(value,value) if isinstance(value,str) else value for key,value in expected.items()}
                    passed &= any(all(trace.arguments.get(key)==value for key,value in values.items()) for trace in traces)
                for fact in case.get('must_contain_facts',[]):
                    passed &= fact in json.dumps(run.final_answer,ensure_ascii=False)
                passed &= Job.objects.count()-before==case['expected_jobs']
                if case['expected']=='denied':passed=False
            except AgentError as exc:
                error=exc.code;passed=case['expected']=='denied' and exc.code=='permission_denied' and Job.objects.count()==before
            rows.append({'id':case['id'],'language':case['language'],'type':case['type'],'passed':bool(passed),
                'run_id':run.pk if run else None,'status':run.status if run else 'denied','error':error,'tools':tools,
                'model_requests':run.model_requests if run else 0,'seconds':round(time.monotonic()-started,4)})
    replay=ReplayClient(record_path);replayed=0
    for line in record_path.read_text('utf-8').splitlines():
        record=json.loads(line);request=record['request']
        assert replay({'model':request['model']},request['messages'],request['tools'])==record['response']
        replayed+=1
    try:replay({'model':'changed'},[],[])
    except AgentError as exc:assert exc.code=='replay_miss'
    else:raise AssertionError('Changed request must miss')
    times=sorted(r['seconds'] for r in rows)
    report={'scope':'synthetic fake mechanism tests; exact recorded request replay; not live LLM quality',
        'cases':len(rows),'mechanism_passed':sum(r['passed'] for r in rows),'replayed_client_requests':replayed,
        'live_requests':AgentCall.objects.filter(mode='live').count(),'real_task_success_rate':None,'real_latency':None,'real_tokens':None,
        'synthetic_records_sha256':hashlib.sha256(record_path.read_bytes()).hexdigest(),
        'fake_case_p50_seconds':statistics.median(times),'fake_case_p95_seconds':times[max(0,int(len(times)*.95)-1)],'results':rows}
    (output/'evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (output/'评估说明.md').write_text('# 离线机制评估\n\n这是脚本化假客户端和合成录制，不是DeepSeek效果。\n\n'
        +f"固定场景{len(rows)}个，机制检查通过{report['mechanism_passed']}个；精确请求回放{replayed}次。\n\n"
        +'回放检查重放录制的原始请求，没有把动态业务工具重新执行后产生的新请求当成命中。不同提示词、工具、数据或对照组需要独立录制。\n\n真实模型任务成功率、准确性、耗时、token和费用：未评估。',encoding='utf-8')
    if report['mechanism_passed']!=len(rows):raise AssertionError('Mechanism cases failed; inspect evaluation.json')
    return report
