"""Bounded reads in source order; invalid values and gaps break training windows."""
from datetime import datetime
import math
import statistics
from industrial.models import Observation


def position(row):
    return {'observation_id': row['id'], 'observed_at': row['observed_at'].isoformat() if row['observed_at'] else None,
            'sample_index': row['sample_index'], 'raw_time': row['raw_time'], 'order_field': row.get('order_field')}


def coordinate(row):
    if row.get('order_field') == 'sample_index':
        return row['sample_index']
    if row['observed_at'] is not None:
        return row['observed_at'].timestamp()
    return row['sample_index']


def order_field(point):
    if point.source.nature == 'live':
        return 'observed_at'
    return 'sample_index' if Observation.objects.filter(point=point, sample_index__isnull=False).exists() else 'observed_at'


FIELDS = ('id', 'observed_at', 'sample_index', 'raw_time', 'value', 'quality')


def load_series(point, count):
    field = order_field(point)
    queryset = Observation.objects.filter(point=point, **{field+'__isnull': False})
    rows = list(queryset.order_by('-'+field, '-id').values(*FIELDS)[:count])
    rows.reverse()
    for row in rows:
        row['order_field'] = field
    return rows


def load_after(point, previous, *, lag, limit=100):
    """Bounded forward batch from the saved source coordinate, with preceding lag context."""
    field = order_field(point)
    coordinate_value = previous[field]
    if coordinate_value is None:
        return [], 0
    queryset = Observation.objects.filter(point=point, **{field+'__isnull': False})
    upcoming = list(queryset.filter(**{field+'__gt': coordinate_value}).order_by(field, 'id').values(*FIELDS)[:limit])
    context = list(queryset.filter(**{field+'__lte': coordinate_value}).order_by('-'+field, '-id').values(*FIELDS)[:lag])
    context.reverse()
    rows = context+upcoming
    for row in rows:
        row['order_field'] = field
    return rows, len(context)


MAX_EXOGENOUS_POINTS = 8


def exogenous_points(point):
    """Other points of the same asset and source, at most eight, in key order."""
    from industrial.models import MeasurementPoint
    return list(MeasurementPoint.objects.filter(source_id=point.source_id, asset_id=point.asset_id)
                .exclude(pk=point.pk).order_by('key')[:MAX_EXOGENOUS_POINTS])


def aligned_values(points, rows):
    """Values of other points at the source coordinates of rows: a list of columns, None where missing or invalid.

    Coordinates are matched exactly on the target point's order field (sample index for historical data,
    timestamp for live data, where a gateway cycle shares one timestamp). No interpolation."""
    if not rows:
        return [[] for _ in points]
    field = rows[0]['order_field']
    keys = [row[field] for row in rows]
    present = [key for key in keys if key is not None]
    columns = []
    for other in points:
        found = {}
        if present:
            values = Observation.objects.filter(point=other, **{field+'__gte': min(present), field+'__lte': max(present)}) \
                .values_list(field, 'value', 'quality')
            for key, value, quality in values:
                if quality == 'good' and value is not None and math.isfinite(value):
                    found[key] = float(value)
        columns.append([found.get(key) for key in keys])
    return columns


def cadence(point, rows):
    configured = point.source.metadata.get('sampling_interval_s')
    if isinstance(configured, (int, float)) and math.isfinite(configured) and configured > 0:
        return float(configured)
    deltas = [(b['observed_at']-a['observed_at']).total_seconds() for a,b in zip(rows, rows[1:])
              if a['observed_at'] and b['observed_at'] and b['observed_at'] > a['observed_at']]
    return float(statistics.median(deltas)) if deltas else None


def usable(row):
    return row['quality'] == 'good' and row['value'] is not None and math.isfinite(row['value'])


def contiguous(rows, sampling_seconds=None):
    if not rows or not all(usable(row) for row in rows):
        return False
    for previous, current in zip(rows, rows[1:]):
        if previous['observed_at'] and current['observed_at']:
            delta = (current['observed_at']-previous['observed_at']).total_seconds()
            if delta <= 0 or sampling_seconds and not .5*sampling_seconds <= delta <= 1.5*sampling_seconds:
                return False
        elif previous['sample_index'] is not None and current['sample_index'] is not None:
            if current['sample_index'] != previous['sample_index']+1:
                return False
        else:
            return False
    return True
