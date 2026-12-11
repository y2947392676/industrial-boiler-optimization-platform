"""Persist exactly the bounded, allowlisted JSON visible to the model."""
from contextlib import contextmanager
import copy
import hashlib
import json
import time
from django.db import connection, DatabaseError
from django.utils import timezone
from .policy import AgentError


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def bounded(value, limit=8192):
    result = {'data': copy.deepcopy(value), 'truncated': False, 'captured_at': timezone.now().isoformat()}
    def arrays(node):
        if isinstance(node, list):
            if node:
                yield node
            for item in node:
                yield from arrays(item)
        elif isinstance(node, dict):
            for item in node.values():
                yield from arrays(item)
    while len(encoded(result)) > limit:
        choices = list(arrays(result['data']))
        if not choices:
            raise AgentError('tool_result_too_large')
        largest = max(choices, key=lambda row: len(encoded(row)))
        largest.pop()
        result['truncated'] = True
    return result


@contextmanager
def readonly_deadline(seconds=5):
    """Interrupt SQLite VM work, bound MySQL SELECTs, prohibit writes in read tools."""
    deadline = time.monotonic() + seconds
    connection.ensure_connection()
    sqlite = connection.vendor == 'sqlite'
    if sqlite:
        connection.connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 500)
    def guard(execute, sql, params, many, context):
        if time.monotonic() > deadline:
            raise AgentError('tool_timeout')
        if not sql.lstrip().upper().startswith('SELECT'):
            raise AgentError('readonly_violation')
        if connection.vendor == 'mysql':
            sql = sql.replace('SELECT', 'SELECT /*+ MAX_EXECUTION_TIME(5000) */', 1)
        value = execute(sql, params, many, context)
        if time.monotonic() > deadline:
            raise AgentError('tool_timeout')
        return value
    try:
        with connection.execute_wrapper(guard):
            yield
        if time.monotonic() > deadline:
            raise AgentError('tool_timeout')
    except DatabaseError:
        raise AgentError('tool_timeout' if time.monotonic() >= deadline else 'tool_database_error') from None
    finally:
        if sqlite:
            connection.connection.set_progress_handler(None, 0)
