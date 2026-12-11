"""Read projection of alerts.rootcause for the operator loop.

Only allowlisted fields leave this module: numeric IDs, allowlisted quantities and units, statistics, fixed
part names and reviewed check wording. Point names and operator notes are free text written by people or
imported files, so they are never passed to the model (a note only shows that one exists).
"""
from alerts import rootcause
from alerts.models import AlertEpisode
from assistant.evidence import NAMES, safe_unit
from . import adapters
from .policy import AgentError


def get_root_cause(args, context):
    kind, episode = adapters.target(args['event'], context)
    if kind != 'rule':
        raise AgentError('event_invalid')
    episode = AlertEpisode.objects.select_related('source', 'asset', 'point').get(pk=episode.pk)
    result = rootcause.analyse(episode, args.get('language', 'en'))
    if result['status'] != 'ready':
        return {'event': args['event'], 'status': result['status']}
    points = [{'point_id': row['point_id'], 'quantity': row['point_key'] if row['point_key'] in NAMES else 'unspecified',
               'unit': safe_unit(row['unit']), 'part': row['part'], 'part_approximate': row['part_approx'],
               'is_alarm_point': row['is_alarm_point'], 'shift_sd': row.get('shift_sd'), 'direction': row.get('direction'),
               'missing_share': row['missing_share'], 'alarm_mean': row.get('alarm_mean'), 'reference_mean': row.get('reference_mean')}
              for row in result['points']]
    return {'event': args['event'], 'status': 'ready', 'position_field': result['position_field'], 'trigger': result['trigger'],
            'windows': result['windows'], 'window_samples': result['window_samples'], 'points': points,
            'parts': [{'part': p['part'], 'score': p['score'], 'approximate': p['approx'], 'check': p['check']} for p in result['parts']],
            'other_active_alarms': [{'event': 'rule:%d' % row['episode_id'], 'kind': row['kind']} for row in result['other_active_alarms']],
            'recent_actions': [{'event': 'rule:%d' % row['episode_id'], 'action': row['action'], 'has_note': bool(row['note']), 'at': row['at']}
                               for row in result['recent_actions']],
            'meaning': 'Statistical lead for where to look first; not a diagnosis. A shift can be a consequence as easily as a cause.',
            'limitations': result['limitations']}
