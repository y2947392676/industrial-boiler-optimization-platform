"""Safe public reads; role-checked writes only enqueue provider work."""
import re
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from operations.audit import record_event
from operations.permissions import require_roles, role_for
from operations.views import payload
from django.core.exceptions import ValidationError
from . import config
from .models import AiAnalysis, AiFeedback
from .service import enqueue, snapshot
from .validate import resolve_path


def target(text):
    match = re.fullmatch(r'(rule|forecast)[-:]([1-9]\d{0,18})', text or '')
    if not match:
        raise ValueError('invalid_event')
    return match[1], int(match[2])


def event_visible(request, kind, ident):
    from .evidence import event
    try:
        episode = event(kind, ident)
    except ValueError:
        return False
    # Follow the same source/point boundary as event detail endpoints, even
    # when imported relations disagree. Orphaned analyses are not public.
    return role_for(request.user) is not None or (
        episode.source.nature != 'live' and episode.point.source.nature != 'live')


def serialize(row, admin=False):
    value = {'id': row.pk, 'event_type': row.event_type, 'episode_id': row.episode_id,
             'language': row.language, 'status': row.status, 'model_name': row.model_name,
             'created_at': row.created_at.isoformat(), 'finished_at': row.finished_at.isoformat() if row.finished_at else None,
             'error_code': row.error_code, 'response': row.response if row.status == 'succeeded' else None,
             'latency_ms': row.latency_ms, 'usage': row.usage,
             'estimated_cost_usd': str(row.estimated_cost_usd) if row.estimated_cost_usd is not None else None,
             'evidence_values': {}, 'requires_human_review': True, 'used_for_detection': False}
    if row.status == 'succeeded':
        value['evidence_window'] = {**row.evidence_pack.get('window', {}), 'unit': row.evidence_pack.get('point', {}).get('unit', 'unknown')}
        value['evidence_positions'] = {}
        for observation in row.response.get('observations', []):
            for path in observation.get('evidence', []):
                try:
                    value['evidence_values'][path] = resolve_path(row.evidence_pack, path)
                    value['evidence_positions'][path] = row.evidence_pack.get('event', {}).get('trigger', {}).get('sample_index')
                except (ValueError, TypeError, KeyError, IndexError):
                    pass
    if admin:
        value['validation'] = row.validation
    return value


@require_http_methods(['GET', 'POST'])
def analyses(request):
    if request.method == 'GET':
        try:
            kind, ident = target(request.GET.get('event'))
            lang = request.GET.get('language')
            if lang is not None and lang not in config.LANGUAGES:
                raise ValueError('invalid_language')
        except ValueError as exc:
            return JsonResponse({'error': str(exc)}, status=400)
        if not event_visible(request, kind, ident):
            return JsonResponse({'error': 'event_not_found'}, status=404)
        rows = AiAnalysis.objects.filter(event_type=kind, episode_id=ident).order_by('-id')
        if lang:
            rows = rows.filter(language=lang)
        return JsonResponse({'analyses': [serialize(r, role_for(request.user) == 'admin') for r in rows[:30]],
                             'configured': config.public()['configured'], 'enabled': config.public()['enabled']})
    if role_for(request.user) not in ('admin', 'operator'):
        return JsonResponse({'error': 'permission_denied'}, status=403)
    try:
        data = payload(request)
        kind, ident = target(data.get('event'))
        language = data.get('language', 'zh')
        if not isinstance(language, str) or language not in config.LANGUAGES:
            raise ValueError('invalid_language')
        row, created = enqueue(kind, ident, language, user=request.user)
        record_event(request.user, 'assistant.request', str(row.pk), {'event_type': kind, 'episode_id': ident, 'language': language})
        return JsonResponse(serialize(row), status=202 if created else 200)
    except (ValueError, TypeError, ValidationError):
        return JsonResponse({'error': 'invalid_analysis_request'}, status=400)


@require_http_methods(['POST'])
@require_roles('admin', 'operator', 'viewer')
def feedback(request, ident):
    try:
        row = AiAnalysis.objects.get(pk=ident, status='succeeded')
        if not event_visible(request, row.event_type, row.episode_id):
            return JsonResponse({'error': 'event_not_found'}, status=404)
        data = payload(request)
        rating, comment = data.get('rating'), data.get('comment', '')
        if rating not in ('useful', 'not_useful') or not isinstance(comment, str) or len(comment) > 500:
            raise ValueError()
        entry = AiFeedback.objects.create(analysis=row, user=request.user, rating=rating, comment=comment)
        record_event(request.user, 'assistant.feedback', str(row.pk), {'rating': rating})
        return JsonResponse({'id': entry.pk}, status=201)
    except (AiAnalysis.DoesNotExist, ValidationError, ValueError, TypeError):
        return JsonResponse({'error': 'invalid_feedback'}, status=400)


@require_http_methods(['GET'])
def status(request):
    from .runtime import assistant_snapshot
    return JsonResponse({**snapshot(), 'service': assistant_snapshot()})


@require_http_methods(['POST'])
@require_roles('admin')
def settings_view(request):
    try:
        data = payload(request)
        if set(data) != {'enabled'} or type(data['enabled']) is not bool:
            raise ValueError()
        cfg = config.load()
        if data['enabled'] and not cfg['configured']:
            return JsonResponse({'error': 'not_configured'}, status=409)
        cfg['enabled'] = data['enabled']
        config.save(cfg)
        record_event(request.user, 'assistant.configure', 'enabled', {'enabled': cfg['enabled']})
        return JsonResponse(config.public())
    except (ValueError, ValidationError, OSError):
        return JsonResponse({'error': 'configuration_update_failed'}, status=400)


@require_http_methods(['POST'])
@require_roles('admin')
def test_connection(request):
    cfg = config.load()
    if not cfg['enabled'] or not cfg['configured']:
        return JsonResponse({'error': 'not_configured_or_disabled'}, status=409)
    existing = AiAnalysis.objects.filter(event_type='connection', status__in=('queued', 'running')).first()
    row = existing or AiAnalysis.objects.create(event_type='connection', language='en', trigger='test', requested_by=request.user)
    record_event(request.user, 'assistant.test_connection', str(row.pk))
    return JsonResponse({'id': row.pk, 'status': row.status}, status=202)
