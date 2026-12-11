"""Single schema registry for the operator loop and read-only protocol adapters."""
from dataclasses import dataclass
import json
from . import adapters
from .policy import AgentError, validate_schema
from .snapshots import bounded, readonly_deadline

VERSION = 'operator-tools-v3-rootcause'
ID = {'type': 'integer', 'minimum': 1, 'maximum': 2**53-1}
LANG = {'type': 'string', 'enum': ['zh', 'en', 'ru']}
EVENT = {'type': 'string', 'pattern': r'(rule|forecast):[1-9]\d{0,14}', 'maxLength': 24}


def obj(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    handler: object
    proposal: bool = False

    def definition(self):
        return {'type': 'function', 'function': {'name': self.name, 'description': self.description, 'parameters': self.schema}}


TOOLS = {t.name: t for t in [
    Tool('list_events', 'List available recorded rule/forecast warnings, numeric source and point IDs and trigger coordinates. A warning is not a diagnosis.',
         obj({'source_id': ID, 'kind': {'type':'string','enum':['rule','forecast']}, 'active': {'type':'boolean'},
              'limit': {'type':'integer','minimum':1,'maximum':20}}), adapters.list_events),
    Tool('get_event_evidence', 'Get allowlisted evidence and known units for one event. Use list_events IDs or explicit event context.',
         obj({'event':EVENT, 'language':LANG}, ['event']), adapters.get_event_evidence),
    Tool('get_measurements', 'Read received records for a numeric point ID; use exactly one of start_index/start_time (timezone required), never invent coordinates.',
         obj({'source_id':ID, 'point_id':ID, 'start_index':{'type':'integer','minimum':0,'maximum':2**53-1},
              'start_time':{'type':'string','maxLength':50}, 'count':{'type':'integer','minimum':1,'maximum':300}}, ['point_id']), adapters.get_measurements),
    Tool('get_forecast_status', 'Read recorded forecast/model status for task_id or point_id. Does not train or change detectors.',
         obj({'task_id':ID,'point_id':ID}), adapters.get_forecast_status),
]}

from . import extensions
from . import health
from . import rootcause_tool
from . import kgraph_tool
for extension in [
    Tool('get_root_cause','For one rule event: points of the same asset ranked by how far their recent mean moved from an earlier reference window, grouped by plant part, with a reviewed look-and-compare check per part, other active alarms and recent operator actions. A statistical lead, not a diagnosis.',
         obj({'event':EVENT,'language':LANG},['event']),rootcause_tool.get_root_cause),
    Tool('query_knowledge_graph','Read the knowledge graph learned from public boiler data: plant parts, measured points, learned influence edges (gain on held-out data, lag, sign, confidence) and the simulation-test score. Optional point limits it to that point and adds point_summary (strongest candidate even when no edge was kept). Associations, not proven causes. Cite scalar paths such as data.point_summary.strongest_candidate_gain_test or data.edges[0].gain_test, never a whole list.',
         obj({'point':{'type':'string','enum':['primary_air_flow','secondary_air_flow','oxygen_left','oxygen_right','drum_pressure','steam_flow','steam_pressure','steam_temperature_c','desuperheater_valve','desuperheating_water_flow']}}),kgraph_tool.query_knowledge_graph),
    Tool('simulate_sensor_fault','Inject one synthetic sensor fault into held-out public boiler data and diagnose it with the knowledge graph and with a mean-shift baseline; returns both rankings and alarm delay. Nothing is saved. Cite scalar paths such as data.graph_method.true_fault_rank or data.graph_method.propagation_edges[0], never a whole list.',
         obj({'point':{'type':'string','enum':['primary_air_flow','secondary_air_flow','oxygen_left','oxygen_right','drum_pressure','steam_flow','steam_pressure','steam_temperature_c','desuperheater_valve','desuperheating_water_flow']},
              'fault_type':{'type':'string','enum':['noise','oscillation','spike_train','step','drift','freeze','dropout']},
              'magnitude_sigma':{'type':'number','minimum':0,'maximum':20},'start':{'type':'integer','minimum':0,'maximum':4000}},['point','fault_type']),kgraph_tool.simulate_sensor_fault),
    Tool('get_system_status','Read current monitor/trainer/calculation heartbeat reports, source freshness, forecast task/model availability and scoped queues. Unavailable is not proof of a stopped process. No raw logs or equipment health claims.',
         obj({'source_id':ID,'point_id':ID,'limit':{'type':'integer','minimum':1,'maximum':5}}),health.get_system_status),
    Tool('get_error_summary','Read bounded recent saved calculation/training failures, forecast conditions and current degraded heartbeat codes. Not raw logs. Own calculation jobs only unless admin; point/source filters exclude calculation jobs. Empty is not proof of health.',
         obj({'source_id':ID,'point_id':ID,'service':{'type':'string','enum':['all','monitor','trainer','forecast','calculation']},
              'hours':{'type':'integer','minimum':1,'maximum':168},'limit':{'type':'integer','minimum':1,'maximum':10}}),health.get_error_summary),
    Tool('propose_simulation','Propose a local simulation with explicit parameters; creates pending action only, a human must confirm.',
         obj({'scenario':{'type':'string','enum':['steady','surge','derating']},'demand_scale':{'type':'number','minimum':.5,'maximum':1.5},
              'seed':{'type':'integer','minimum':0,'maximum':2**32-1},'horizon':{'type':'integer','minimum':30,'maximum':240}},['scenario','demand_scale','seed','horizon']),extensions.propose_simulation,True),
    Tool('propose_optimization','Propose a local static optimization; does not calculate or apply loads until a human confirms the calculation task.',
         obj({'demand':{'type':'number','minimum':1,'maximum':110},'strategy':{'type':'string','enum':['balanced','economy','tracking']}},['demand','strategy']),extensions.propose_optimization,True),
    Tool('get_job','Read current local job status; only its owner or an administrator can query it.',
         obj({'job_id':{'type':'string','maxLength':36,'pattern':r'[a-f0-9-]{36}'}},['job_id']),extensions.get_job),
    Tool('list_experiments','List saved local simulation configuration and numeric KPIs. Not real-factory results.',obj({'before_id':ID,'limit':{'type':'integer','minimum':1,'maximum':20}}),extensions.list_experiments),
    Tool('get_experiment','Read one saved local simulation, excluding arbitrary metadata and full trajectories.',obj({'experiment_id':ID},['experiment_id']),extensions.get_experiment),
    Tool('get_dispatch_reference','Run a bounded local static reference calculation, not saved or applied to equipment.',obj({'demand':{'type':'number','minimum':1,'maximum':110}},['demand']),extensions.get_dispatch_reference),
]:TOOLS[extension.name]=extension


def definitions(context):
    context.role()
    return [t.definition() for t in TOOLS.values() if (not t.proposal or context.role() in ('operator','admin') and not context.public_only) and (not context.public_only or t.name not in health.PRIVATE_TOOLS|{'get_job'})
            and (t.name not in health.PRIVATE_TOOLS or context.role() in ('operator','admin'))]


def execute(name, arguments, context):
    context.role()
    tool = TOOLS.get(name)
    if tool is None:
        raise AgentError('unknown_tool')
    if tool.proposal and (context.public_only or context.role() not in ('operator','admin')):
        raise AgentError('permission_denied', 403)
    if len(json.dumps(arguments, ensure_ascii=False, allow_nan=False)) > 8192:
        raise AgentError('arguments_too_large')
    validate_schema(arguments, tool.schema)
    if tool.proposal:
        return bounded(tool.handler(arguments, context))
    with readonly_deadline():
        return bounded(tool.handler(arguments, context))
