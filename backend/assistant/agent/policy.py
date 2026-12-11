"""Server-owned identity and field validation; model arguments never grant access."""
from dataclasses import dataclass
import math
import re
from operations.permissions import role_for


class AgentError(ValueError):
    def __init__(self, code, status=400):
        self.code, self.status = code, status
        super().__init__(code)


@dataclass(frozen=True)
class ToolContext:
    user: object = None
    public_only: bool = False
    run: object = None

    def role(self):
        value = role_for(self.user)
        if self.public_only:
            return 'viewer'
        if value is None:
            raise AgentError('authentication_required', 401)
        return value

    def source(self, source):
        self.role()
        if self.public_only and (source.nature == 'live' or source.nature == 'replay' and source.metadata.get('public_agent_evidence') is not True):
            raise AgentError('source_forbidden', 403)
        return source


def validate_schema(value, schema):
    kind = schema.get('type')
    valid = {'object': lambda: isinstance(value, dict), 'array': lambda: isinstance(value, list),
             'string': lambda: isinstance(value, str), 'integer': lambda: type(value) is int,
             'number': lambda: type(value) in (int, float) and math.isfinite(value),
             'boolean': lambda: type(value) is bool}
    if kind not in valid or not valid[kind]():
        raise AgentError('invalid_arguments')
    if 'enum' in schema and value not in schema['enum']:
        raise AgentError('invalid_arguments')
    if kind == 'object':
        props = schema.get('properties', {})
        if set(value) - set(props) or set(schema.get('required', [])) - set(value):
            raise AgentError('invalid_arguments')
        for key, item in value.items():
            validate_schema(item, props[key])
    elif kind == 'array':
        if len(value) > schema.get('maxItems', 20):
            raise AgentError('invalid_arguments')
        for item in value:
            validate_schema(item, schema['items'])
    elif kind == 'string':
        if not schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', 500):
            raise AgentError('invalid_arguments')
        if 'pattern' in schema and not re.fullmatch(schema['pattern'], value):
            raise AgentError('invalid_arguments')
    elif kind in ('number', 'integer'):
        if not schema.get('minimum', -1e100) <= value <= schema.get('maximum', 1e100):
            raise AgentError('invalid_arguments')


SENSITIVE = re.compile(r'(?i)bearer\s|sk-[a-z0-9_-]{8,}|[a-z]:[\\/]|https?://|(?:/home/|/users/)|\\\\|\b(?:api[_ -]?key|password|hostname)\s*[:=]')


def safe_question(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 2000 or SENSITIVE.search(value):
        raise AgentError('question_invalid_or_sensitive')
    return value.strip()
