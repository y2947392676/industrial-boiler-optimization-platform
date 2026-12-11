"""Bounded direct HTTPS JSON client. Never log headers or server response text."""
import json
import socket
import time
import urllib.error
import urllib.request


class ClientError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def usage_fields(value):
    if not isinstance(value, dict):
        return {}
    keys = ('prompt_tokens', 'completion_tokens', 'total_tokens', 'prompt_cache_hit_tokens', 'prompt_cache_miss_tokens')
    return {key: value[key] for key in keys if type(value.get(key)) is int and value[key] >= 0}


def complete(configuration, messages):
    payload = {'model': configuration['model'], 'messages': messages, 'stream': False,
               'thinking': {'type': 'enabled' if configuration['thinking'] else 'disabled'},
               'response_format': {'type': 'json_object'}, 'max_tokens': 1800}
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
    request = urllib.request.Request(configuration['base_url'].rstrip('/')+'/chat/completions', data=raw,
                                    headers={'Authorization': 'Bearer '+configuration['api_key'], 'Content-Type': 'application/json'})
    started = time.monotonic()
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=configuration['timeout_seconds']) as response:
            body = response.read(256*1024+1)
        if len(body) > 256*1024:
            raise ClientError('invalid_json')
        value = json.loads(body, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        choice = value['choices'][0]
        content = choice['message'].get('content')
        if not isinstance(content, str) or not content.strip():
            raise ClientError('empty_response')
        if choice.get('finish_reason') not in (None, 'stop'):
            raise ClientError('invalid_json')
        try:
            data = json.loads(content, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            json_valid = True
        except (ValueError, TypeError):
            data, json_valid = None, False
        return {'data': data, 'model_text': content, 'json_valid': json_valid, 'usage': usage_fields(value.get('usage')), 'latency_ms': round((time.monotonic()-started)*1000)}
    except ClientError:
        raise
    except urllib.error.HTTPError as exc:
        code = 'http_'+str(exc.code) if exc.code in (401, 402, 429) else 'http_5xx' if 500 <= exc.code < 600 else 'network_error'
        exc.close()
        raise ClientError(code) from None
    except (TimeoutError, socket.timeout):
        raise ClientError('timeout') from None
    except urllib.error.URLError as exc:
        raise ClientError('timeout' if isinstance(exc.reason, (TimeoutError, socket.timeout)) else 'network_error') from None
    except (ValueError, KeyError, TypeError, IndexError, UnicodeError):
        raise ClientError('invalid_json') from None
    except OSError:
        raise ClientError('network_error') from None
