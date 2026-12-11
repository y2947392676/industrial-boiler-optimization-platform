"""Restricted calculation and result projections; never forward arbitrary job JSON."""
import math
from api.models import Experiment
from jobs.models import Job
from assistant.evidence import finite_number
from .policy import AgentError
from .actions import propose


def propose_simulation(args,context):return propose('simulation',args,context)
def propose_optimization(args,context):return propose('optimization',args,context)


def numeric_projection(value,allowed):
    return {key:finite_number(value[key]) for key in allowed if isinstance(value,dict) and key in value}


KPI_FIELDS=('fuel_kg','steam_t','delivered_t','unserved_t','tracking_mae','tracking_rmse','production_tracking_mae',
            'pressure_min','pressure_max','constraint_violations','fuel_equivalent_kg','vented_kg','initial_stored_energy_mj','final_stored_energy_mj')
CONFIG_FIELDS=('scenario','strategy','demand_scale','seed','horizon','controller_mode','sensor_profile','predictor')


def experiment_projection(row):
    config={}
    values=row.configuration if isinstance(row.configuration,dict) else {}
    for key in CONFIG_FIELDS:
        value=values.get(key)
        if type(value) in (int,float) and math.isfinite(value):config[key]=value
        elif isinstance(value,str) and value in ('steady','surge','derating','balanced','economy','tracking','standard','estimated_sequence','nominal','degraded','auto','physics','linear','ann'):config[key]=value
    return {'id':row.pk,'nature':'simulated','configuration':config,'kpis':numeric_projection(row.kpis,KPI_FIELDS),
            'units':{'fuel_kg':'kg','delivered_t':'t','unserved_t':'t','tracking_mae':'t/h','pressure_min':'bar(a)','pressure_max':'bar(a)'}}


def list_experiments(args,context):
    query=Experiment.objects.defer('result','metadata').order_by('-id')
    if 'before_id' in args:query=query.filter(id__lt=args['before_id'])
    return {'experiments':[experiment_projection(row) for row in query[:args.get('limit',10)]]}


def get_experiment(args,context):
    row=Experiment.objects.defer('result','metadata').filter(pk=args['experiment_id']).first()
    if row is None:raise AgentError('experiment_not_found',404)
    return experiment_projection(row)


def get_job(args,context):
    if context.public_only:raise AgentError('permission_denied',403)
    query=Job.objects.all()
    if context.role()!='admin':query=query.filter(owner=context.user)
    row=query.filter(pk=args['job_id']).first()
    if row is None:raise AgentError('job_not_found',404)
    return {'job_id':str(row.pk),'status':row.status,'kind':row.kind,'experiment_id':row.experiment_id,
            'nature':'simulated','cancel_requested':row.cancel_requested}


def get_dispatch_reference(args,context):
    import json,os,sys,subprocess
    from pathlib import Path
    from jobs.processes import spawn_owned,terminate
    process,guard=spawn_owned([sys.executable,'-m','assistant.agent.reference',str(args['demand'])],
        cwd=Path(__file__).resolve().parents[2],env=os.environ.copy(),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    try:
        raw,_=process.communicate(timeout=4)
        if process.returncode or len(raw)>8192:raise AgentError('reference_unavailable')
        return json.loads(raw)
    except subprocess.TimeoutExpired:raise AgentError('tool_timeout') from None
    finally:terminate(process,guard)
