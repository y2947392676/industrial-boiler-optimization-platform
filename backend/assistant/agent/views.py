import json
from functools import wraps
from django.db import IntegrityError,OperationalError
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from operations.permissions import require_roles
from operations.audit import record_event
from assistant.models import AgentRun,AgentConversation,AgentEvidence,AgentAction
from .policy import AgentError
from . import service,serializers


def endpoint(methods):
    def decorate(fn):
        @require_http_methods(methods)
        @require_roles('operator','admin')
        @wraps(fn)
        def wrapped(request,*args,**kwargs):
            try:return fn(request,*args,**kwargs)
            except AgentError as exc:return JsonResponse({'error':exc.code},status=exc.status)
            except (ValueError,TypeError,UnicodeError):return JsonResponse({'error':'invalid_request'},status=400)
            except (IntegrityError,OperationalError):return JsonResponse({'error':'retry_after_conflict'},status=409)
        return wrapped
    return decorate


def body(request):
    if len(request.body)>8192:raise AgentError('request_too_large',413)
    value=json.loads(request.body,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
    if not isinstance(value,dict):raise AgentError('invalid_request')
    return value


def owned(ident,user):
    row=service.visible(AgentRun.objects.all(),user).filter(pk=ident).first()
    if row is None:raise AgentError('run_not_found',404)
    return row


@endpoint(['GET','POST'])
def runs(request):
    if request.method=='POST':
        row,created=service.enqueue(request.user,body(request))
        return JsonResponse(serializers.run(row),status=202 if created else 200)
    query=service.visible(AgentRun.objects.all(),request.user)
    if request.GET.get('all')!='1':query=query.filter(owner=request.user)
    offset=int(request.GET.get('offset','0'));limit=int(request.GET.get('limit','30'))
    if not 0<=offset<=1000000 or not 1<=limit<=50:raise AgentError('invalid_pagination')
    total=query.count();rows=query.order_by('-id')[offset:offset+limit]
    return JsonResponse({'runs':[serializers.run(r,False) for r in rows],
                         'total':total,'offset':offset,'limit':limit,'has_more':offset+limit<total})


@endpoint(['POST'])
def conversations(request):
    data=body(request)
    if set(data)-{'language'} or data.get('language','zh') not in ('zh','en','ru'):raise AgentError('invalid_request')
    row=AgentConversation.objects.create(owner=request.user,language=data.get('language','zh'))
    return JsonResponse({'id':row.pk},status=201)


@endpoint(['GET'])
def detail(request,ident):
    return JsonResponse(serializers.run(owned(ident,request.user)))


@endpoint(['POST'])
def cancel(request,ident):
    row=owned(ident,request.user)
    with transaction.atomic():
        from jobs.service import queue_lock
        queue_lock()
        AgentRun.objects.filter(pk=row.pk,status__in=service.ACTIVE).update(cancel_requested=True)
        # The worker owns an in-flight transition; a queued task can finish immediately.
        AgentRun.objects.filter(pk=row.pk,status='queued').update(status='cancelled',finished_at=timezone.now())
    record_event(request.user,'agent.cancel',str(row.pk))
    row.refresh_from_db();return JsonResponse(serializers.run(row))


@endpoint(['GET'])
def evidence(request,ident):
    row=AgentEvidence.objects.select_related('step__run').filter(pk=ident).first()
    if row is None:raise AgentError('evidence_not_found',404)
    owned(row.step.run_id,request.user)
    return JsonResponse({'id':row.pk,'step':row.step.index,'payload':row.payload,'sha256':row.sha256})


@endpoint(['GET'])
def status(request):
    return JsonResponse(serializers.status())


@endpoint(['POST'])
def decide(request,ident,decision):
    from .actions import decide_action
    row=AgentAction.objects.filter(pk=ident).first()
    if row is None:raise AgentError('action_not_found',404)
    owned(row.run_id,request.user)
    result=decide_action(request.user,ident,decision,body(request).get('sha256'))
    return JsonResponse(serializers.action(result))
