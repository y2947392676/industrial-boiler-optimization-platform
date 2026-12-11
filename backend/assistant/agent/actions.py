"""Pending proposals and atomic confirmation; calculation stays in the existing worker."""
from datetime import timedelta
import hashlib
from pathlib import Path
from django.db import transaction
from django.utils import timezone
from api import engine,predictors,plant
from jobs.service import validate,submit,queue_lock,JobError
from operations.audit import record_event
from operations.permissions import role_for
from assistant.models import AgentAction
from .policy import AgentError
from .snapshots import digest


def version():
    files=[Path(m.__file__) for m in (engine,predictors,plant)]+[predictors.ARTIFACT,predictors.REPORT]
    return hashlib.sha256(''.join(hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else 'absent' for p in files).encode()).hexdigest()


def propose(kind,args,context):
    if context.run is None or context.public_only or context.role() not in ('operator','admin'):
        raise AgentError('permission_denied',403)
    try:configuration=validate(kind,args)
    except (JobError,ValueError,TypeError,OverflowError):raise AgentError('invalid_calculation_arguments') from None
    body={'kind':kind,'configuration':configuration,'calculation_version':version()}
    fingerprint=digest(body)
    existing=context.run.actions.filter(sha256=fingerprint,status='pending',expires_at__gt=timezone.now()).first()
    row=existing or AgentAction.objects.create(run=context.run,tool='propose_'+kind,arguments=body,sha256=fingerprint,
                                             expires_at=timezone.now()+timedelta(minutes=15))
    return {'action_id':row.pk,'status':row.status,'kind':kind,'configuration':configuration,
            'expires_at':row.expires_at.isoformat(),'nature':'simulated','note':'Pending human confirmation; no equipment action.'}


def decide_action(user,ident,decision,sha256):
    from .service import actor
    user=actor(user.pk)
    if decision not in ('confirm','reject'):raise AgentError('invalid_decision')
    with transaction.atomic():
        queue_lock()  # Lock in the same order as jobs.submit, including SQLite writers.
        row=AgentAction.objects.select_for_update().select_related('run').filter(pk=ident).first()
        if row is None:raise AgentError('action_not_found',404)
        if user.pk!=row.run.owner_id and role_for(user)!='admin':raise AgentError('permission_denied',403)
        if sha256!=row.sha256 or digest(row.arguments)!=row.sha256:raise AgentError('action_payload_changed',409)
        if row.status!='pending':return row
        if row.expires_at<=timezone.now() or row.run.status in ('cancelled','interrupted','failed','failed_validation','limit_reached'):
            row.status='expired';row.save(update_fields=['status']);return row
        if row.arguments['calculation_version']!=version():
            row.status='expired';row.error_code='calculation_version_changed';row.save(update_fields=['status','error_code']);return row
        if decision=='confirm':
            try:
                job,_=submit(user,row.arguments['kind'],row.arguments['configuration'],'agent-action:'+str(row.pk))
            except JobError as exc:raise AgentError(exc.code,exc.status) from None
            row.job=job
        row.status='confirmed' if decision=='confirm' else 'rejected'
        row.decided_by=user;row.decided_at=timezone.now();row.save()
        record_event(user,'agent.action.'+row.status,str(row.pk),{'run_id':row.run_id,'job_id':str(row.job_id) if row.job_id else None})
        return row
