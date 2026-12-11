"""Where to look first for one alarm: which points of the same asset moved with it, on which part, and what was done.

For every point of the alarm's asset the readings just before the trigger (alarm window) are compared with an
earlier reference window: the shift of the mean in units of the reference spread ranks the points, and points
are grouped by plant part (the 3D binding). It is a statistical lead for an operator, not a diagnosis: a large
shift can be a consequence as easily as a cause, and a missing-data share marks an acquisition problem.
"""
import re
from datetime import datetime

import numpy as np
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from industrial.models import Observation
from operations.permissions import role_for
from .models import AlertAction, AlertEpisode

ALARM_SAMPLES = 30
REFERENCE_SAMPLES = 300
GAP_SAMPLES = 10
TOP_POINTS = 8

# Same rules as frontend/src/v2/plant-binding.ts (partOf); keep the two lists in the same order.
PART_RULES = [
    (r'desuperheat|attemperat|减温', 'SteamOutlet', True), (r'drum|汽包', 'UpperDrum', False),
    (r'oxygen|\bo2\b|氧量|economi|省煤', 'Economizer', False),
    (r'primary_air|secondary_air|air_flow|forced|一次风|二次风|送风', 'ForcedFan', False),
    (r'induced|draft|引风|furnace_pressure|炉膛负压', 'InducedFan', False), (r'flue|exhaust|排烟|烟气', 'FlueOutlet', False),
    (r'feed_?water|给水', 'FeedwaterInlet', False), (r'fuel|gas_flow|coal|燃料|燃气|给煤', 'FuelInlet', False),
    (r'burner|flame|fir(e|ing)_?\d*_?rate|燃烧器|燃烧率|火焰', 'Burner', False), (r'steam|蒸汽', 'SteamOutlet', False),
    (r'safety|安全阀', 'SafetyValves', False), (r'blowdown|排污', 'Blowdown', False),
    (r'pressure|压力', 'UpperDrum', True), (r'temp|温度', 'SteamOutlet', True),
]
# Reviewed, look-and-compare wording only: no equipment action, no setpoint change, no diagnosis.
CHECKS = {
    'Economizer': {'zh': '对照 DCS 画面核对氧量读数，查看氧量分析仪最近的校验记录。', 'en': 'Compare the O2 reading with the DCS display and look up the latest analyser calibration record.',
                   'ru': 'Сверьте показание O2 с экраном РСУ и проверьте запись о последней поверке газоанализатора.'},
    'FuelInlet': {'zh': '在趋势页对照燃料流量与燃烧率、蒸汽流量是否同步变化。', 'en': 'In Trends, compare fuel flow with firing rate and steam flow to see whether they moved together.',
                  'ru': 'На странице трендов сравните расход топлива с нагрузкой горелки и расходом пара.'},
    'Burner': {'zh': '在趋势页对照燃烧率与燃料、风量测点，并查看交接班记录中的燃烧调整。', 'en': 'In Trends, compare firing rate with fuel and air points, and check the shift log for combustion changes.',
               'ru': 'На странице трендов сравните нагрузку горелки с топливом и воздухом; посмотрите журнал смены.'},
    'ForcedFan': {'zh': '对照送风量与燃料量的比例，查看风机相关报警记录。', 'en': 'Compare air flow with fuel flow and look at fan-related alarm records.',
                  'ru': 'Сравните расход воздуха с расходом топлива и посмотрите записи тревог по вентилятору.'},
    'InducedFan': {'zh': '对照炉膛负压与引风相关测点，查看是否有同时出现的报警。', 'en': 'Compare furnace draft with induced-draft points and look for alarms at the same time.',
                   'ru': 'Сравните разрежение в топке с точками дымососа и найдите одновременные тревоги.'},
    'FlueOutlet': {'zh': '对照排烟温度与负荷、氧量的变化，查看最近的吹灰或清洗记录。', 'en': 'Compare flue-gas temperature with load and O2, and look up the latest soot-blowing or cleaning record.',
                   'ru': 'Сравните температуру уходящих газов с нагрузкой и O2; найдите запись о последней обдувке или очистке.'},
    'FeedwaterInlet': {'zh': '对照给水流量与蒸汽流量的平衡，核对流量计读数与 DCS 是否一致。', 'en': 'Compare feedwater flow with steam flow and check that the flowmeter reading matches the DCS.',
                       'ru': 'Сравните расход питательной воды с расходом пара и сверьте расходомер с РСУ.'},
    'UpperDrum': {'zh': '对照汽包压力、水位与蒸汽流量的变化，核对就地表与 DCS 读数。', 'en': 'Compare drum pressure, level and steam flow, and check the local gauge against the DCS.',
                  'ru': 'Сравните давление и уровень в барабане с расходом пара; сверьте местный прибор с РСУ.'},
    'SteamOutlet': {'zh': '对照蒸汽流量、压力与温度的变化，查看用汽侧是否有记录的负荷变化。', 'en': 'Compare steam flow, pressure and temperature, and look for recorded load changes on the consumer side.',
                    'ru': 'Сравните расход, давление и температуру пара; найдите записи о том, как менялось потребление пара.'},
}
GENERIC = {'zh': '在趋势页对照该部件的其他测点，并查看交接班记录。', 'en': 'In Trends, compare the other points of this part and read the shift log.',
           'ru': 'На странице трендов сравните другие точки этого узла и прочитайте журнал смены.'}


def part_of(point, binding):
    if point.key in binding:
        return binding[point.key], False
    text = point.key + ' ' + (point.name or '')
    for pattern, part, approx in PART_RULES:
        if re.search(pattern, text, re.I):
            return part, approx
    return None, True


def _position(episode):
    position = episode.trigger_position or {}
    if position.get('sample_index') is not None:
        return 'sample_index', int(position['sample_index'])
    if position.get('observed_at'):
        return 'observed_at', datetime.fromisoformat(position['observed_at'])
    return None, None


def _window(point, field, trigger, before, count):
    """Up to `count` readings ending `before` positions before the trigger, oldest first (None = not good)."""
    query = Observation.objects.filter(point=point, **{field + '__isnull': False})
    if field == 'sample_index':
        query = query.filter(sample_index__lte=trigger - before)
    else:
        query = query.filter(observed_at__lte=trigger)
    rows = list(query.order_by('-' + field).values_list(field, 'value', 'quality')[before if field != 'sample_index' else 0:][:count])
    rows.reverse()
    return [(position, value if quality == Observation.Quality.GOOD else None) for position, value, quality in rows]


def analyse(episode, language='en', private=True):
    # private=False for anonymous readers: recent operator actions keep their kind and time, not the note or name.
    field, trigger = _position(episode)
    if field is None:
        return {'status': 'no_position', 'episode_id': episode.pk}
    binding = (episode.source.metadata or {}).get('plant_binding') or {} if isinstance(episode.source.metadata, dict) else {}
    rows, windows = [], None
    for point in episode.asset.points.filter(source=episode.source).order_by('key'):
        alarm = _window(point, field, trigger, 0, ALARM_SAMPLES)
        reference = _window(point, field, trigger, ALARM_SAMPLES + GAP_SAMPLES, REFERENCE_SAMPLES)
        if not alarm:
            continue
        a = np.array([v for _, v in alarm if v is not None], dtype=float)
        r = np.array([v for _, v in reference if v is not None], dtype=float)
        missing = 1 - a.size / len(alarm)
        part, approx = part_of(point, binding)
        row = {'point_id': point.pk, 'point_key': point.key, 'point_name': point.name, 'unit': point.unit, 'part': part, 'part_approx': approx,
               'alarm_samples': len(alarm), 'reference_samples': len(reference), 'missing_share': round(missing, 3),
               'is_alarm_point': point.pk == episode.point_id}
        if a.size >= 3 and r.size >= 10:
            spread = float(np.std(r))
            floor = max(spread, 1e-6 * max(abs(float(np.mean(r))), 1.0))
            shift = (float(np.mean(a)) - float(np.mean(r))) / floor
            row.update(alarm_mean=round(float(np.mean(a)), 4), reference_mean=round(float(np.mean(r)), 4), reference_std=round(spread, 4),
                       shift_sd=round(shift, 2), direction='higher' if shift > 0 else 'lower')
        else:
            row['shift_sd'] = None
        rows.append(row)
        if point.pk == episode.point_id:
            windows = {'alarm': [str(alarm[0][0]), str(alarm[-1][0])], 'reference': [str(reference[0][0]), str(reference[-1][0])] if reference else None}

    def strength(row):
        # Missing data in the alarm window ranks with a shift of 3 reference deviations per 10 % missing.
        return max(abs(row['shift_sd'] or 0), 30 * row['missing_share'])
    rows.sort(key=strength, reverse=True)
    parts = {}
    for row in rows:
        key = row['part'] or 'unbound'
        entry = parts.setdefault(key, {'part': row['part'], 'score': 0.0, 'points': [], 'point_names': [], 'approx': True})
        entry['score'] = max(entry['score'], round(strength(row), 2))
        entry['approx'] = entry['approx'] and row['part_approx']
        entry['points'].append(row['point_key'])
        entry['point_names'].append(row['point_name'])
    ranked = sorted(parts.values(), key=lambda p: p['score'], reverse=True)
    lang = language if language in GENERIC else 'en'
    for entry in ranked:
        entry['check'] = (CHECKS.get(entry['part']) or GENERIC)[lang]
    actions = list(AlertAction.objects.filter(episode__asset=episode.asset).select_related('actor', 'episode__point')
                   .exclude(action=AlertAction.Action.RECOVERED).order_by('-created_at')[:8])
    others = AlertEpisode.objects.filter(asset=episode.asset, condition_active=True).exclude(pk=episode.pk).select_related('point')[:10]
    return {
        'status': 'ready', 'episode_id': episode.pk, 'position_field': field, 'trigger': str(trigger),
        'alarm_point': episode.point.key, 'windows': windows, 'window_samples': {'alarm': ALARM_SAMPLES, 'gap': GAP_SAMPLES, 'reference': REFERENCE_SAMPLES},
        'points': rows[:TOP_POINTS], 'points_total': len(rows), 'parts': ranked[:4],
        'other_active_alarms': [{'episode_id': e.pk, 'point_key': e.point.key, 'point_name': e.point.name, 'kind': e.rule_snapshot.get('kind'), 'detected_at': e.detected_at.isoformat()} for e in others],
        'recent_actions': [{'episode_id': a.episode_id, 'point_key': a.episode.point.key, 'action': a.action, 'note': a.note[:200] if private else '',
                            'has_note': bool(a.note), 'by': a.actor.username if a.actor and private else None, 'at': a.created_at.isoformat()} for a in actions],
        'method': 'shift of the alarm-window mean against an earlier reference window, in reference standard deviations; parts from the 3D binding',
        'limitations': ['A large shift can be a consequence of the alarm as easily as its cause.',
                        'Points of other assets and unmeasured quantities are not considered.',
                        'Missing data in the alarm window points to acquisition, not to the process.'],
    }


@require_http_methods(['GET'])
def root_cause(request, episode_id):
    from . import views as alert_views
    episode = alert_views._visible_episodes(request).select_related('source', 'asset', 'point').filter(pk=episode_id).first()
    if episode is None:
        return JsonResponse({'error': 'episode_not_found'}, status=404)
    language = request.GET.get('lang', 'en')
    return JsonResponse(analyse(episode, language if language in GENERIC else 'en', private=role_for(request.user) is not None))
