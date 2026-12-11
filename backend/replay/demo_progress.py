"""Detector cursors, read before episodes so a committed alarm cannot be missed by a final verdict."""
from alerts.models import WarningRule
from forecasting.models import ForecastTask
from industrial.models import Observation
from .prepare import POINTS


def detector_progress(source):
    points = list(source.points.values_list('id', 'key'))
    tasks = list(ForecastTask.objects.filter(point__source=source).values('point_id', 'enabled', 'last_observation_id'))
    rules = list(WarningRule.objects.filter(point__source=source).values('point_id', 'enabled', 'last_processed_id'))
    ids = {row['last_observation_id'] for row in tasks} | {row['last_processed_id'] for row in rules}
    positions = {row['id']: row for row in Observation.objects.filter(pk__in=ids, point__source=source)
                 .values('id', 'point_id', 'sample_index')}

    def cursor(rows, field, point_id):
        if not rows or any(not row['enabled'] for row in rows):
            return None
        samples = [positions.get(row[field], {}) for row in rows]
        if any(item.get('point_id') != point_id or type(item.get('sample_index')) is not int for item in samples):
            return None
        return min(item['sample_index'] for item in samples)

    result = {}
    for point_id, key in points:
        rule_index = cursor([row for row in rules if row['point_id'] == point_id], 'last_processed_id', point_id)
        forecast_index = cursor([row for row in tasks if row['point_id'] == point_id], 'last_observation_id', point_id) if key in POINTS else None
        required = [rule_index] + ([forecast_index] if key in POINTS else [])
        result[key] = {'rules': rule_index, 'forecast': forecast_index,
                       'through': min(required) if all(type(item) is int for item in required) else None}
    return result
