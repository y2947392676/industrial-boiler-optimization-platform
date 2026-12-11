"""Independent queue, per-request daily reservation, retries, and safe results."""
from datetime import timedelta
from decimal import Decimal
import json
import logging
import time
from django.db import transaction
from django.db.models import Max, Sum
from django.utils import timezone
from alerts.models import AlertEpisode
from forecasting.models import ForecastEpisode
from . import config
from .client import complete, ClientError, usage_fields
from .evidence import build_pack, event, encoded
from .models import AiAnalysis, AiCall, AssistantCursor, AssistantDay
from .prompts import PROMPT_VERSION, SYSTEM, SCHEMA
from .validate import validate

LOG = logging.getLogger('operations.assistant')
FINAL = ('succeeded', 'failed_validation', 'failed', 'disabled', 'skipped_cap')


def eligible(source):
    return source.enabled and (source.nature == 'live' or source.nature == 'replay' and source.metadata.get('notify') is True
                               and source.metadata.get('variant') not in ('clean', 'faults'))


def enqueue(kind, ident, language, *, trigger='manual', user=None):
    if language not in config.LANGUAGES or trigger not in ('manual', 'auto'):
        raise ValueError('invalid_analysis_request')
    obj = event(kind, ident)
    defaults = {'event_type': kind, 'episode_id': ident, 'language': language,
                'source_key': obj.source.key, 'trigger': trigger,
                'requested_by': user if getattr(user, 'is_authenticated', False) else None}
    if trigger == 'auto':
        return AiAnalysis.objects.get_or_create(auto_key=f'{kind}:{ident}:{language}', defaults=defaults)
    pending = AiAnalysis.objects.filter(event_type=kind, episode_id=ident, language=language,
                                       status__in=('queued', 'running')).order_by('id').first()
    return (pending, False) if pending else (AiAnalysis.objects.create(**defaults), True)


def scan(configuration):
    """The first start skips existing events; disabled scans also advance cursors."""
    with transaction.atomic():
        cursor, created = AssistantCursor.objects.get_or_create(pk=1, defaults={
            'last_rule_episode_id': AlertEpisode.objects.aggregate(v=Max('id'))['v'] or 0,
            'last_forecast_episode_id': ForecastEpisode.objects.aggregate(v=Max('id'))['v'] or 0})
        if created:
            return 0
        cursor = AssistantCursor.objects.select_for_update().get(pk=1)
        count = 0
        for kind, cls, field in [('rule', AlertEpisode, 'last_rule_episode_id'), ('forecast', ForecastEpisode, 'last_forecast_episode_id')]:
            for obj in cls.objects.select_related('source').filter(pk__gt=getattr(cursor, field)).order_by('id')[:100]:
                if configuration['enabled'] and configuration['configured'] and eligible(obj.source):
                    for lang in configuration['auto_languages']:
                        _, added = enqueue(kind, obj.pk, lang, trigger='auto')
                        count += int(added)
                setattr(cursor, field, obj.pk)
        cursor.save()
        return count


def reserve(analysis, configuration):
    from .budget import reserve_daily_call
    with transaction.atomic():
        day = reserve_daily_call(configuration['daily_call_cap'])
        if day is None:
            return None
        return AiCall.objects.create(analysis=analysis, day=day, model_name=configuration['model'],
                                     prices=configuration['price_per_million'])


def cost(usage, prices):
    if 'prompt_tokens' not in usage or 'completion_tokens' not in usage:
        return None
    hit = min(usage.get('prompt_cache_hit_tokens', 0), usage['prompt_tokens'])
    miss = usage['prompt_tokens']-hit
    return (Decimal(hit)*Decimal(str(prices['input_cache_hit'])) + Decimal(miss)*Decimal(str(prices['input_cache_miss'])) +
            Decimal(usage['completion_tokens'])*Decimal(str(prices['output'])))/Decimal(1000000)


def finish(analysis, status, error=''):
    analysis.status, analysis.error_code, analysis.finished_at = status, error, timezone.now()
    if status != 'succeeded':
        analysis.response = {}
    calls = list(analysis.calls.all())
    analysis.attempts = len(calls)
    analysis.latency_ms = sum(c.latency_ms for c in calls)
    analysis.usage = {key: sum(c.usage.get(key, 0) for c in calls) for key in
                      ('prompt_tokens', 'completion_tokens', 'total_tokens', 'prompt_cache_hit_tokens', 'prompt_cache_miss_tokens')}
    costs = [c.estimated_cost_usd for c in calls if c.estimated_cost_usd is not None]
    analysis.estimated_cost_usd = sum(costs) if costs else None
    analysis.save()
    LOG.info('analysis_finished', extra={'analysis_id': analysis.pk, 'outcome': status, 'error_code': error})
    return analysis


def process(analysis, configuration=None, client=None, wait=None):
    """Only the assistant service calls the provider. Web requests only enqueue."""
    live_configuration = configuration is None
    if live_configuration:
        from .agent.options import load as load_policy
        if not load_policy()['legacy_events_enabled']:
            return finish(analysis, 'disabled', 'legacy_events_disabled')
    configuration = config.load() if configuration is None else configuration
    client = complete if client is None else client
    wait = time.sleep if wait is None else wait
    if not configuration['enabled'] or not configuration['configured']:
        return finish(analysis, 'disabled', (configuration.get('error_code') or 'not_configured') if not configuration['configured'] else 'disabled')
    analysis.model_name, analysis.prompt_version = configuration['model'], PROMPT_VERSION
    analysis.started_at = timezone.now()
    try:
        if analysis.event_type == 'connection':
            pack = {'connection_test': True}
            messages = [{'role': 'system', 'content': 'Return exactly this JSON object: {"ok": true}'},
                        {'role': 'user', 'content': 'A connection test without business data. Return json.'}]
        else:
            if not analysis.evidence_pack:
                analysis.evidence_pack, analysis.evidence_sha256 = build_pack(analysis.event_type, analysis.episode_id, analysis.language)
                analysis.save(update_fields=['evidence_pack', 'evidence_sha256'])
            pack = analysis.evidence_pack
            messages = [{'role': 'system', 'content': SYSTEM+'\nJSON schema: '+json.dumps(SCHEMA, ensure_ascii=False)},
                        {'role': 'user', 'content': json.dumps({'evidence': pack}, ensure_ascii=False, allow_nan=False)}]
    except Exception:
        return finish(analysis, 'failed', 'evidence_unavailable')
    invalid_attempts, transient = 0, {}
    validations = []
    while True:
        # Respect an administrator disabling the service while a request was in flight.
        if live_configuration and (not config.load()['enabled'] or not config.load()['configured']):
            return finish(analysis, 'disabled', 'disabled')
        call = reserve(analysis, configuration)
        if call is None:
            return finish(analysis, 'skipped_cap', 'daily_cap')
        started = time.monotonic()
        result = None
        try:
            result = client(configuration, messages)
            call.usage = usage_fields(result.get('usage'))
            call.estimated_cost_usd = cost(call.usage, configuration['price_per_million'])
            data = result.get('data')
            validation = {'passed': data == {'ok': True}, 'errors': [] if data == {'ok': True} else ['connection_response']} if analysis.event_type == 'connection' else validate(data, pack)
            validation['json_valid'] = result.get('json_valid', data is not None) is True
            validations.append(validation)
            analysis.validation = {'passed': validation['passed'], 'attempts': validations}
            call.status = 'succeeded' if validation['passed'] else 'failed_validation'
            call.error_code = '' if validation['passed'] else 'invalid_output'
        except ClientError as exc:
            call.status, call.error_code = 'failed', exc.code
        except Exception:
            # Provider text or credentials may be present in exception messages.
            # Never persist or log the exception object.
            call.status, call.error_code = 'failed', 'client_error'
        call.latency_ms = round((time.monotonic()-started)*1000)
        call.finished_at = timezone.now()
        call.save()
        if call.status == 'succeeded':
            analysis.response = result['data']
            return finish(analysis, 'succeeded')
        if call.status == 'failed_validation':
            from .rejected import archive
            try:
                archive(analysis, call.pk, result, configuration)
            except (OSError, ValueError, TypeError):
                # A private evaluation excerpt must never disrupt the queue.
                LOG.warning('evaluation_excerpt_unavailable', extra={'analysis_id': analysis.pk})
            if invalid_attempts >= 1:
                return finish(analysis, 'failed_validation', 'invalid_output')
            invalid_attempts += 1
            messages = messages[:2] + [{'role': 'user', 'content': 'The previous JSON failed these checks: '+','.join(validation['errors'])+'. Return a corrected JSON from the same evidence only.'}]
            continue
        code = call.error_code
        max_retries = 2 if code in ('http_429', 'http_5xx') else 1 if code == 'timeout' else 0
        used = transient.get(code, 0)
        if used >= max_retries or len(transient) >= 4 or analysis.calls.count() >= 6:
            return finish(analysis, 'failed', code)
        transient[code] = used+1
        wait(min(8, 2**(used+1)))


def run_pending(configuration=None, client=None, wait=None):
    live_configuration = configuration is None
    configuration = config.load() if configuration is None else configuration
    with transaction.atomic():
        row = AiAnalysis.objects.select_for_update().filter(status='queued').order_by('id').first()
        if row is None:
            return False
        row.status = 'running'
        row.started_at = timezone.now()
        row.save(update_fields=['status', 'started_at'])
    process(row, None if live_configuration else configuration, client, wait)
    return True


def recover():
    # Do not resend an uncertain in-flight request after a process crash.
    return AiAnalysis.objects.filter(status='running').update(status='failed', error_code='interrupted', response={}, finished_at=timezone.now())


def snapshot():
    cfg = config.public()
    today = AiCall.objects.filter(day=timezone.localdate())
    usage = {'prompt_tokens': 0, 'completion_tokens': 0}
    for call in today.only('usage'):
        for key in usage:
            usage[key] += call.usage.get(key, 0)
    latest_error = AiCall.objects.exclude(error_code='').order_by('-id').values_list('error_code', flat=True).first()
    latest_probe = AiAnalysis.objects.filter(event_type='connection').order_by('-id').first()
    from .models import AgentCall
    from django.db import connection
    agent_calls = []
    # The code can be installed before its additive migration reaches the primary DB.
    if AgentCall._meta.db_table in connection.introspection.table_names():
        agent_calls = list(AgentCall.objects.filter(day=timezone.localdate(), mode='live'))
    for call in agent_calls:
        for key in usage:
            usage[key] += call.usage.get(key, 0)
    return {**cfg, 'today_calls': today.count()+len(agent_calls), 'today_usage': usage,
            'today_event_calls': today.count(), 'today_agent_calls': len(agent_calls),
            'calls_without_usage': sum(1 for call in list(today.only('usage'))+agent_calls if 'prompt_tokens' not in call.usage or 'completion_tokens' not in call.usage),
            'estimated_cost_usd': str((today.aggregate(v=Sum('estimated_cost_usd'))['v'] or 0)+sum(c.estimated_cost_usd or 0 for c in agent_calls)),
            'last_error_code': latest_error,
            'connection_test': {'status': latest_probe.status, 'error_code': latest_probe.error_code} if latest_probe else None}
