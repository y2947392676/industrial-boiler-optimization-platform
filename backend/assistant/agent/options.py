"""Nonsecret policy; offline mode is allowed only with an explicit isolated DB."""
import json
import os
from pathlib import Path
from django.conf import settings
from .policy import AgentError

DEFAULT = {'agent_live_enabled':False, 'legacy_events_enabled':False, 'max_model_requests':8,
           'max_tool_calls':12, 'max_tools_per_response':3, 'max_output_tokens':1800,
           'max_input_bytes':49152, 'run_timeout':180, 'daily_run_cap':50,
           'run_cost_cap_usd':0, 'daily_cost_cap_usd':0}


def load():
    value = dict(DEFAULT)
    path = Path(getattr(settings,'AGENT_POLICY_PATH',settings.OPERATIONS_RUNTIME_DIR/'agent-policy.json'))
    try:
        if path.exists():
            raw = json.loads(path.read_text('utf-8'))
            if not isinstance(raw,dict) or set(raw)-set(DEFAULT):
                raise ValueError()
            value.update(raw)
        for key in ('agent_live_enabled','legacy_events_enabled'):
            if type(value[key]) is not bool:
                raise ValueError()
        for key in ('max_model_requests','max_tool_calls','max_tools_per_response','max_output_tokens','max_input_bytes','run_timeout','daily_run_cap'):
            if type(value[key]) is not int or not 1 <= value[key] <= DEFAULT[key]:
                raise ValueError()
        for key in ('run_cost_cap_usd','daily_cost_cap_usd'):
            if type(value[key]) not in (int,float) or not 0 <= value[key] <= 10:
                raise ValueError()
    except (OSError,ValueError,TypeError):
        raise AgentError('invalid_agent_policy',503) from None
    return value


def mode():
    value = getattr(settings,'AGENT_CLIENT_MODE',os.environ.get('BOILER_AGENT_CLIENT','live'))
    if value not in ('live','fake','replay'):
        raise AgentError('invalid_client_mode',503)
    if value != 'live':
        database = str(settings.DATABASES['default']['NAME'])
        expected = os.environ.get('BOILER_DATABASE_PATH')
        trusted_test = getattr(settings,'AGENT_TEST_ISOLATED',False) and ('memory' in database or 'test' in Path(database).name)
        if not trusted_test and (not expected or database != expected or not getattr(settings,'AGENT_OFFLINE_ALLOWED',False)):
            raise AgentError('offline_requires_isolated_database',503)
    return value
