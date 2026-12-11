"""Shift handover summary from recorded facts only: counts, open items and operator notes for one period.

Every number is a database count over the period, and the draft text is a fixed template filled with those
numbers in the operator's language; no model writes it. Times are platform times (when an alarm was
detected or an action was recorded), which for imported history is not the time the source recorded it.
"""
from collections import Counter
from datetime import timedelta

from django.db import OperationalError
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from operations.permissions import role_for
from . import views as alert_views
from .models import AlertAction

TEMPLATES = {
    'zh': {'head': '交接班摘要（{start} 至 {end}，平台时间）', 'new': '本班新出现报警 {new} 条，其中严重 {critical} 条；目前仍未恢复 {active} 条，未确认 {unack} 条，搁置中 {shelved} 条。',
           'handled': '本班确认 {acked} 条、写说明 {notes} 条、恢复 {recovered} 条。', 'top': '报警最多的测点：{top}。', 'none_top': '本班没有新报警。',
           'advice': '优化建议：新建 {created} 条，采纳 {accepted} 条，拒绝 {rejected} 条，待决定 {pending} 条。',
           'notes_head': '本班操作员说明：', 'scope': '数字只来自平台记录，不代表现场已处理或已排除故障。'},
    'en': {'head': 'Shift handover ({start} to {end}, platform time)', 'new': '{new} new alarms this shift, {critical} critical; {active} still not recovered, {unack} unacknowledged, {shelved} shelved.',
           'handled': 'This shift: {acked} acknowledged, {notes} notes written, {recovered} recovered.', 'top': 'Points with most alarms: {top}.', 'none_top': 'No new alarms this shift.',
           'advice': 'Optimization advice: {created} created, {accepted} accepted, {rejected} rejected, {pending} pending.',
           'notes_head': 'Operator notes this shift:', 'scope': 'Counts come from platform records only; they do not mean the site has handled or ruled out a fault.'},
    'ru': {'head': 'Передача смены ({start} — {end}, время платформы)', 'new': 'Новых тревог за смену: {new}, из них критических {critical}; не восстановились {active}, не квитированы {unack}, отложены {shelved}.',
           'handled': 'За смену: квитировано {acked}, комментариев {notes}, восстановилось {recovered}.', 'top': 'Точки с наибольшим числом тревог: {top}.', 'none_top': 'Новых тревог за смену нет.',
           'advice': 'Рекомендации оптимизации: создано {created}, принято {accepted}, отклонено {rejected}, ожидают {pending}.',
           'notes_head': 'Комментарии операторов за смену:', 'scope': 'Числа взяты только из записей платформы; они не означают, что неисправность устранена или исключена.'},
}


def build(request, source_key, since, now, language):
    episodes = alert_views._visible_episodes(request)
    if source_key:
        episodes = episodes.filter(source__key=source_key)
    new = episodes.filter(detected_at__gte=since, detected_at__lt=now)
    critical = Q(rule_snapshot__severity='critical') | Q(rule_snapshot__severity__isnull=True, rule__severity='critical')
    open_now = episodes.filter(condition_active=True)
    shelved = open_now.filter(shelved_until__gt=now)
    actions = AlertAction.objects.filter(episode__in=episodes, created_at__gte=since, created_at__lt=now).select_related('actor', 'episode__point')
    counts = Counter(actions.values_list('action', flat=True))
    top = Counter(new.values_list('point__name', flat=True)).most_common(5)
    # Operator notes and names are for signed-in users only; anonymous readers (and the temporary public link)
    # get the counts but not the free text (2026-11-24).
    private = role_for(request.user) is not None
    noted = list(actions.filter(action__in=[AlertAction.Action.NOTE, AlertAction.Action.ACK, AlertAction.Action.SHELVE]).exclude(note='').order_by('created_at')[:10]) if private else []
    notes = [{'point': a.episode.point.name, 'by': a.actor.username if a.actor else None, 'at': a.created_at.isoformat(), 'text': a.note[:300]} for a in noted]
    facts = {'new': new.count(), 'critical': new.filter(critical).count(), 'active': open_now.count(),
             'unack': open_now.filter(acknowledged=False).count(), 'shelved': shelved.count(),
             'acked': counts.get(AlertAction.Action.ACK, 0), 'notes': counts.get(AlertAction.Action.NOTE, 0),
             'recovered': episodes.filter(recovered_at__gte=since, recovered_at__lt=now).count()}
    advice = None
    if role_for(request.user):
        from optimization.models import Recommendation
        rows = Recommendation.objects.filter(created_at__gte=since, created_at__lt=now)
        decided = Recommendation.objects.filter(decided_at__gte=since, decided_at__lt=now)
        advice = {'created': rows.count(), 'accepted': decided.filter(status='accepted').count(), 'rejected': decided.filter(status='rejected').count(),
                  'pending': Recommendation.objects.filter(status='pending', valid_until__gt=now).count()}
    t = TEMPLATES[language]
    fmt = '%Y-%m-%d %H:%M'
    lines = [t['head'].format(start=timezone.localtime(since).strftime(fmt), end=timezone.localtime(now).strftime(fmt)),
             t['new'].format(**facts), t['handled'].format(**facts),
             t['top'].format(top=', '.join('%s (%d)' % item for item in top)) if top else t['none_top']]
    if advice is not None:
        lines.append(t['advice'].format(**advice))
    if notes:
        lines.append(t['notes_head'])
        lines += ['- %s · %s · %s: %s' % (timezone.localtime(a.created_at).strftime('%H:%M'), n['point'], n['by'] or '—', n['text']) for a, n in zip(noted, notes)]
    lines.append(t['scope'])
    return {'period': {'start': since.isoformat(), 'end': now.isoformat(), 'time_basis': 'platform'}, 'source': source_key or None,
            'facts': facts, 'top_points': [{'point': name, 'alarms': n} for name, n in top], 'notes': notes, 'advice': advice,
            'draft': '\n'.join(lines), 'language': language, 'generated_by': 'template', 'model_used': False}


@require_http_methods(['GET'])
def shift_summary(request):
    try:
        hours = float(request.GET.get('hours', 8))
    except (TypeError, ValueError):
        hours = -1
    language = request.GET.get('lang', 'zh')
    source = request.GET.get('source') or None
    if not 1 <= hours <= 24 or language not in TEMPLATES or (source and len(source) > 80):
        return JsonResponse({'error': 'invalid_shift_request'}, status=400)
    now = timezone.now()
    try:
        return JsonResponse(build(request, source, now - timedelta(hours=hours), now, language))
    except OperationalError:
        return JsonResponse({'error': 'database_busy'}, status=503)
