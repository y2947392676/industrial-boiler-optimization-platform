from .options import load,mode


def action(row):
    return {'id':row.pk,'tool':row.tool,'arguments':row.arguments,'sha256':row.sha256,'status':row.status,
            'expires_at':row.expires_at.isoformat(),'job_id':str(row.job_id) if row.job_id else None,'error_code':row.error_code}


def run(row,detail=True):
    result={'id':row.pk,'conversation_id':row.conversation_id,'parent_run_id':row.parent_run_id,'language':row.language,
            'message':row.message,'event_context':row.event_context,'status':row.status,'mode':row.mode,
            'model_requests':row.model_requests,'tool_calls':row.tool_calls,'error_code':row.error_code,
            'created_at':row.created_at.isoformat(),'usage':row.usage,'estimated_cost_usd':str(row.estimated_cost_usd) if row.estimated_cost_usd is not None else None,
            'final_answer':row.final_answer if row.status=='succeeded' else None,
            'human_review_required':True}
    if detail:
        result['actions']=[action(a) for a in row.actions.order_by('id')]
        result['steps']=[{'index':s.index,'kind':s.kind,'tool_name':s.tool_name,'arguments':s.arguments,
            'status':s.status,'error_code':s.error_code,'latency_ms':s.latency_ms,
            'evidence_id':s.evidence.pk if hasattr(s,'evidence') else None,
            'evidence_sha256':s.evidence.sha256 if hasattr(s,'evidence') else None} for s in row.steps.select_related('evidence')]
        result['validation_errors']=row.validation.get('errors',[])
    return result


def status():
    policy=load();client_mode=mode()
    return {'mode':client_mode,'agent_enabled':policy['agent_live_enabled'] if client_mode=='live' else True,
            'live_provider_checked':False,'limits':{k:v for k,v in policy.items() if k not in ('legacy_events_enabled','agent_live_enabled')}}
