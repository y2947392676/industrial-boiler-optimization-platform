"""Native tools client, no redirects/proxies, bounded JSON and sanitized errors."""
import json
import socket
import urllib.error
import urllib.request
from assistant.client import NoRedirect, ClientError, usage_fields
from .snapshots import encoded


def request_payload(configuration, messages, tools):
    return {'model':configuration['model'],'messages':messages,'tools':tools,'tool_choice':'auto',
               'thinking':{'type':'disabled'},'stream':False,'max_tokens':configuration.get('max_output_tokens',1800)}


def complete_tools(configuration, messages, tools):
    if not configuration.get('enabled') or not configuration.get('configured'):
        raise ClientError('disabled')
    if configuration['base_url'].rstrip('/') not in ('https://api.deepseek.com','https://api.deepseek.com/v1'):
        raise ClientError('invalid_configuration')
    payload=request_payload(configuration,messages,tools)
    request=urllib.request.Request(configuration['base_url'].rstrip('/')+'/chat/completions',data=encoded(payload),
        headers={'Authorization':'Bearer '+configuration['api_key'],'Content-Type':'application/json'})
    try:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        with opener.open(request,timeout=configuration['timeout_seconds']) as response:
            raw=response.read(262145)
        if len(raw)>262144:
            raise ClientError('invalid_response')
        value=json.loads(raw,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
        choice=value['choices'][0]
        if choice['finish_reason'] not in ('tool_calls','stop'):
            raise ClientError('invalid_response')
        message=choice['message']
        # Never retain reasoning_content, response IDs or HTTP envelopes.
        return {'message':{'role':'assistant','content':message.get('content'), 'tool_calls':message.get('tool_calls',[])},
                'usage':usage_fields(value.get('usage'))}
    except urllib.error.HTTPError as exc:
        code='http_'+str(exc.code) if exc.code in (401,402,429) else 'http_5xx' if exc.code>=500 else 'network_error'
        exc.close();raise ClientError(code) from None
    except (TimeoutError,socket.timeout):
        raise ClientError('timeout') from None
    except urllib.error.URLError:
        raise ClientError('network_error') from None
    except (ValueError,TypeError,KeyError,IndexError,UnicodeError):
        raise ClientError('invalid_response') from None
