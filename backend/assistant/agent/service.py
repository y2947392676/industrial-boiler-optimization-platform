"""Durable bounded tasks: one model round per advance, no provider on web requests."""
from datetime import datetime, time as day_time, timedelta, timezone as datetime_timezone
import json
import re
import time
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from operations.audit import record_event
from operations.permissions import role_for
from jobs.service import queue_lock
from assistant import config
from assistant.client import ClientError
from assistant.models import AgentConversation,AgentRun,AgentStep,AgentEvidence,AgentAction
from . import options,billing
from .policy import AgentError,ToolContext,safe_question,SENSITIVE
from .registry import definitions,execute,VERSION,EVENT
from .prompts import SYSTEM,VERSION as PROMPT_VERSION,FINISH
from .snapshots import encoded,digest
from .answer import validate_answer

ACTIVE=('queued','running')
MAX_ACTIVE_PER_USER=2


def actor(user_id):
    user=get_user_model().objects.filter(pk=user_id,is_active=True).first()
    if role_for(user) not in ('operator','admin'):
        raise AgentError('permission_denied',403)
    return user


def visible(query,user):
    if role_for(user) not in ('operator','admin'):
        raise AgentError('permission_denied',403)
    return query if role_for(user)=='admin' else query.filter(owner=user)


def enqueue(user,data):
    from .policy import validate_schema
    if not isinstance(data,dict) or set(data)-{'message','language','conversation_id','parent_run_id','event_context','request_key'}:
        raise AgentError('invalid_request')
    user=actor(user.pk)
    message=safe_question(data.get('message'))
    language=data.get('language','zh')
    key=data.get('request_key')
    if language not in ('zh','en','ru') or not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',key):
        raise AgentError('invalid_request')
    event=data.get('event_context','')
    if not isinstance(event,str):raise AgentError('invalid_request')
    if event:
        validate_schema(event,EVENT)
        from .adapters import target
        target(event,ToolContext(user))
    for field in ('conversation_id','parent_run_id'):
        if field in data and (type(data[field]) is not int or data[field]<1):raise AgentError('invalid_request')
    policy=options.load();mode=options.mode()
    body_hash=digest(data)
    with transaction.atomic():
        queue_lock()
        existing=AgentRun.objects.filter(owner=user,request_key=key).first()
        if existing:
            if existing.payload_sha256!=body_hash:raise AgentError('idempotency_conflict',409)
            return existing,False
        if AgentRun.objects.filter(owner=user,status__in=ACTIVE).count()>=MAX_ACTIVE_PER_USER:
            raise AgentError('user_queue_full',429)
        today=timezone.localdate()
        zone=timezone.get_current_timezone()
        start=timezone.make_aware(datetime.combine(today,day_time.min),zone).astimezone(datetime_timezone.utc)
        end=timezone.make_aware(datetime.combine(today+timedelta(days=1),day_time.min),zone).astimezone(datetime_timezone.utc)
        if AgentRun.objects.filter(created_at__gte=start,created_at__lt=end).count()>=policy['daily_run_cap']:
            raise AgentError('daily_run_cap',429)
        if AgentRun.objects.filter(status__in=ACTIVE).count()>=8:raise AgentError('queue_full',429)
        parent=None
        if data.get('conversation_id'):
            conversation=AgentConversation.objects.filter(pk=data['conversation_id'],owner=user).first()
            if conversation is None:raise AgentError('conversation_not_found',404)
            if timezone.now()-conversation.updated_at>timedelta(hours=24):raise AgentError('conversation_expired',409)
        else:
            if data.get('parent_run_id'):raise AgentError('conversation_required')
            conversation=AgentConversation.objects.create(owner=user,language=language)
        if conversation.runs.filter(status__in=ACTIVE).exists():raise AgentError('conversation_busy',409)
        if data.get('parent_run_id'):
            parent=conversation.runs.filter(pk=data['parent_run_id'],owner=user,status='succeeded').first()
            if parent is None:raise AgentError('parent_run_invalid')
            if not event:event=parent.event_context
        row=AgentRun.objects.create(conversation=conversation,owner=user,parent_run=parent,request_key=key,payload_sha256=body_hash,
                message=message,language=language,event_context=event,mode=mode,prompt_version=PROMPT_VERSION,toolset_version=VERSION)
        conversation.language=language;conversation.save()
        record_event(user,'agent.enqueue',str(row.pk),{'mode':mode,'language':language})
        return row,True


def terminate(row,status,error=''):
    row.status=status;row.error_code=error;row.finished_at=timezone.now()
    if status!='succeeded':
        row.final_answer={}
        row.actions.filter(status='pending').update(status='expired')
    calls=list(row.calls.all())
    row.usage={key:sum(c.usage.get(key,0) for c in calls) for key in ('prompt_tokens','completion_tokens','total_tokens')}
    costs=[c.estimated_cost_usd for c in calls if c.estimated_cost_usd is not None]
    row.estimated_cost_usd=sum(costs) if costs else None
    with transaction.atomic():
        queue_lock()
        current=AgentRun.objects.select_for_update().get(pk=row.pk)
        if current.cancel_requested:
            row.status='cancelled';row.final_answer={}
            row.actions.filter(status='pending').update(status='expired')
        save_run(row)
    return row


def save_run(row):
    # cancel_requested belongs to concurrent HTTP actions, never a worker snapshot.
    row.save(update_fields=[field.name for field in AgentRun._meta.concrete_fields if not field.primary_key and field.name!='cancel_requested'])


def step(row,kind,**kwargs):
    return AgentStep.objects.create(run=row,index=row.steps.count()+1,kind=kind,**kwargs)


def initialize(row):
    from assistant.knowledge.loader import context as knowledge_context
    user=actor(row.owner_id)
    if row.event_context:
        from .adapters import target
        target(row.event_context,ToolContext(user))
    prior=[]
    if row.parent_run_id:
        for old in row.conversation.runs.filter(owner=user,status='succeeded',id__lte=row.parent_run_id).order_by('-id')[:2]:
            prior.append({'event':old.event_context,'answer':old.final_answer,'at':old.finished_at.isoformat()})
    knowledge=knowledge_context(row.message,row.language,row.toolset_version)
    # Preloaded documentation is an explicit context step, never a fabricated tool call.
    # Persist messages and snapshot together so interruption cannot create duplicate context.
    with transaction.atomic():
        trace=step(row,'context',tool_name='platform_knowledge')
        AgentEvidence.objects.create(step=trace,payload=knowledge,sha256=digest(knowledge))
        row.messages=[{'role':'system','content':SYSTEM}, {'role':'user','content':json.dumps(
            {'question':row.message,'language':row.language,'event':row.event_context,
             'platform_knowledge':{**knowledge,'evidence_step':trace.index},
             'prior_verified_answers':prior},ensure_ascii=False)}]
        row.save(update_fields=['messages'])


def advance(row,client=None):
    policy=options.load()
    user=actor(row.owner_id)
    context=ToolContext(user,run=row)
    row.refresh_from_db()
    if row.status not in ACTIVE:return row
    if row.cancel_requested:return terminate(row,'cancelled')
    if row.started_at and (timezone.now()-row.started_at).total_seconds()>=policy['run_timeout']:return terminate(row,'limit_reached','run_timeout')
    if row.model_requests>=policy['max_model_requests'] or row.tool_calls>=policy['max_tool_calls']:return terminate(row,'limit_reached','step_cap')
    configuration={'model':'OFFLINE_FIXTURE'}
    if row.mode=='live':
        if not policy['agent_live_enabled']:return terminate(row,'disabled','agent_disabled')
        configuration=config.load()
        if not configuration['enabled'] or not configuration['configured']:return terminate(row,'disabled','provider_disabled')
        if not policy['run_cost_cap_usd'] or not policy['daily_cost_cap_usd']:return terminate(row,'disabled','budget_required')
        from .client import complete_tools
        client=client or complete_tools
    else:
        if options.mode()!=row.mode:raise AgentError('client_mode_mismatch')
        if client is None:
            if row.mode=='fake':
                from .fake_client import FakeClient
                client=FakeClient()
            else:
                from .recording import ReplayClient
                client=ReplayClient.from_settings()
    if not row.messages:initialize(row)
    from .client import request_payload
    configuration={**configuration,'max_output_tokens':policy['max_output_tokens']}
    tools=definitions(context)+[FINISH]
    input_bytes=len(encoded(request_payload(configuration,row.messages,tools)))
    if input_bytes>policy['max_input_bytes']:return terminate(row,'limit_reached','context_limit')
    with transaction.atomic():
        queue_lock()
        claimed=AgentRun.objects.filter(pk=row.pk,status__in=ACTIVE,cancel_requested=False).update(status='running',started_at=row.started_at or timezone.now())
        if not claimed:
            row.refresh_from_db()
            return terminate(row,'cancelled') if row.cancel_requested else row
    row.status='running';row.started_at=row.started_at or timezone.now();save_run(row)
    if row.mode=='live':configuration={**configuration,'max_output_tokens':policy['max_output_tokens'],
        'budget_input_bytes':input_bytes,
        'timeout_seconds':max(1,min(configuration['timeout_seconds'],int(policy['run_timeout']-(timezone.now()-row.started_at).total_seconds())))}
    try:
        call=billing.reserve(row,configuration,policy,row.messages)
    except AgentError as exc:return terminate(row,'limit_reached',exc.code)
    row.model_requests+=1;row.save(update_fields=['model_requests'])
    started=time.monotonic();result=None
    try:
        result=client(configuration,row.messages,tools)
        message=result['message']
        calls=message.get('tool_calls')
        if not isinstance(calls,list) or not 1<=len(calls)<=policy['max_tools_per_response']:
            raise AgentError('invalid_tool_response')
        parsed=[];ids=set()
        for item in calls:
            ident=item['id'];name=item['function']['name'];raw=item['function']['arguments']
            if not isinstance(ident,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',ident) or ident in ids:
                raise AgentError('invalid_tool_response')
            if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,80}',name) or not isinstance(raw,str) or len(raw)>8192 or SENSITIVE.search(raw):
                raise AgentError('invalid_tool_response')
            args=json.loads(raw,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
            parsed.append((ident,name,args));ids.add(ident)
        if any(n=='finish' for _,n,_ in parsed) and len(parsed)!=1:raise AgentError('finish_must_be_alone')
        billing.finish(call,result,int((time.monotonic()-started)*1000))
    except Exception as exc:
        code=exc.code if isinstance(exc,(AgentError,ClientError)) else 'invalid_tool_response'
        billing.finish(call,result,int((time.monotonic()-started)*1000),code)
        step(row,'model',status='failed',error_code=code)
        if code in ('http_401','http_402','disabled'):return terminate(row,'failed',code)
        row.messages.append({'role':'user','content':'Previous request failed: '+code+'. Use an allowed tool or finish with limitations.'})
        save_run(row);return row
    step(row,'model',latency_ms=call.latency_ms)
    if row.mode=='live' and not options.load()['agent_live_enabled']:return terminate(row,'disabled','agent_disabled')
    row.refresh_from_db(fields=['cancel_requested'])
    if row.cancel_requested:return terminate(row,'cancelled')
    if parsed[0][1]=='finish':
        answer=parsed[0][2]
        validation=validate_answer(answer,row)
        rendered=validation.pop('rendered',answer);row.validation=validation
        step(row,'validation',status='succeeded' if validation['passed'] else 'failed',error_code='' if validation['passed'] else 'answer_invalid')
        if validation['passed']:
            row.final_answer=rendered
            return terminate(row,'succeeded')
        row.invalid_answers+=1
        # Two repairs after the first answer (user decision 2026-10-25); the request cap still bounds the run.
        if row.invalid_answers>=3:return terminate(row,'failed_validation','answer_invalid')
        fixes=' '.join(validation.get('details',[]))[:1500]
        row.messages.append({'role':'user','content':'Answer failed checks: '+','.join(validation['errors'])+'. '+fixes+' Correct using the same evidence and finish.'})
        save_run(row);return row
    row.messages.append({'role':'assistant','content':None,'tool_calls':[
        {'id':ident,'type':'function','function':{'name':name,'arguments':json.dumps(args,ensure_ascii=False)}} for ident,name,args in parsed]})
    for ident,name,args in parsed:
        if row.tool_calls>=policy['max_tool_calls']:return terminate(row,'limit_reached','tool_cap')
        row.tool_calls+=1
        fingerprint=digest({'name':name,'args':args})
        row.repeat_count=row.repeat_count+1 if fingerprint==row.last_tool_sha256 else 1
        row.last_tool_sha256=fingerprint
        if row.repeat_count>=3:return terminate(row,'limit_reached','repeated_tool')
        ts=time.monotonic()
        try:
            payload=execute(name,args,context)
            trace=step(row,'tool',tool_call_id=ident,tool_name=name,arguments=args,latency_ms=int((time.monotonic()-ts)*1000))
            AgentEvidence.objects.create(step=trace,payload=payload,sha256=digest(payload))
            output={**payload,'evidence_step':trace.index}
        except Exception as exc:
            code=exc.code if isinstance(exc,AgentError) else 'tool_failed'
            step(row,'tool',tool_call_id=ident,tool_name=name,arguments={},status='failed',error_code=code)
            output={'error':code}
        row.messages.append({'role':'tool','tool_call_id':ident,'content':json.dumps(output,ensure_ascii=False)})
    save_run(row);return row


def run_pending(client=None):
    row=AgentRun.objects.filter(status__in=ACTIVE).order_by('created_at','id').first()
    if row is None:return False
    try:advance(row,client)
    except AgentError as exc:terminate(row,'failed',exc.code)
    except Exception:terminate(row,'failed','agent_internal_error')
    return True


def recover():
    ids=list(AgentRun.objects.filter(status='running').values_list('id',flat=True))
    AgentAction.objects.filter(run_id__in=ids,status='pending').update(status='expired')
    AgentRun.objects.filter(id__in=ids).update(status='interrupted',error_code='interrupted',final_answer={},finished_at=timezone.now())
    from assistant.models import AgentCall
    AgentCall.objects.filter(run_id__in=ids,status='reserved').update(status='interrupted',error_code='usage_unknown',finished_at=timezone.now())
    return len(ids)
