"""Operating indicators for efficiency and combustion review, computed from measured points.

Each indicator names the point roles it needs; a source without them gets an explicit list of
missing inputs instead of a number. Roles come from the source metadata ('point_roles', written
by the tag-mapping import) or, for the public datasets, from the mapping below. Reference bands
are the 5-95 % range of the same source's longer history, not design or safety limits.
Values describe the data source only; they are not efficiency guarantees for a target plant.
"""
from functools import lru_cache
import math

import numpy as np
from django.db.models import Max
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from operations.permissions import role_for
from .models import DataSource, MeasurementPoint, Observation

PUBLIC_ROLES = {
    'zhejiang_boiler_2025': {'steam_flow': 'steam_flow', 'steam_pressure': 'steam_pressure', 'steam_temperature_c': 'steam_temperature',
                             'drum_pressure': 'drum_pressure', 'oxygen_left': 'o2', 'oxygen_right': 'o2', 'primary_air_flow': 'air_flow',
                             'secondary_air_flow': 'air_flow', 'desuperheating_water_flow': 'spray_flow', 'desuperheater_valve': 'spray_valve'},
    'tupras_boiler_2013': {'feedwater_flow': 'feedwater_flow', 'feedwater_temperature_c': 'feedwater_temperature',
                           'feedwater_pressure': 'feedwater_pressure', 'steam_flow': 'steam_flow',
                           'steam_temperature_c': 'steam_temperature', 'steam_pressure': 'steam_pressure'},
    'hydronic_dryad_2024_b305': {'b1_firing_rate': 'firing_rate', 'b1_outlet_water_temperature_c': 'supply_temperature',
                                 'b1_inlet_water_temperature_c': 'return_temperature', 'b2_firing_rate': 'firing_rate',
                                 'b2_outlet_water_temperature_c': 'supply_temperature', 'b2_inlet_water_temperature_c': 'return_temperature'},
}
O2_AIR = 20.9                 # oxygen in dry air, % by volume
CONDENSING_RETURN_C = 54.4    # 130 degF: commonly cited upper return temperature for condensing gas boilers
LOW_FIRING = 30.              # % of the source firing scale; an assumption shown with the result
KGF_CM2_TO_MPA, ATMOSPHERE_MPA = .0980665, .101325
SIEGERT = {'natural_gas': (.66, .009), 'light_oil': (.68, .007)}   # A2, B for the flue-gas loss formula
INDICATORS = {
    'excess_air': ('o2',),
    'o2_imbalance': ('o2', 'o2'),
    'air_steam_ratio': ('air_flow', 'steam_flow'),
    'spray_ratio': ('spray_flow', 'steam_flow'),
    'mass_balance': ('feedwater_flow', 'steam_flow'),
    'thermal_output': ('steam_flow', 'steam_pressure', 'steam_temperature', 'feedwater_temperature'),
    'condensing_share': ('firing_rate', 'return_temperature'),
    'low_load_share': ('firing_rate',),
    'water_delta_t': ('supply_temperature', 'return_temperature'),
    'flue_gas_loss': ('flue_gas_temperature', 'air_temperature', 'o2'),
    # Analyzer-style combustion efficiency = 100 - dry flue-gas loss (2026-11-08). It leaves out incomplete
    # combustion, surface and blowdown losses, so it is always above the boiler efficiency.
    'combustion_efficiency': ('flue_gas_temperature', 'air_temperature', 'o2'),
}
MAX_SAMPLES = 20000
SERIES_POINTS = 240


def roles_for(source):
    metadata = source.metadata if isinstance(source.metadata, dict) else {}
    configured = metadata.get('point_roles')
    return configured if isinstance(configured, dict) else PUBLIC_ROLES.get(source.key, {})


def excess_air(o2):
    """Excess air in % from flue-gas oxygen (dry basis approximation)."""
    return o2 / (O2_AIR - o2) * 100


def siegert_loss(flue_c, air_c, o2, fuel):
    """Dry flue-gas heat loss in % of fuel input: (t_flue - t_air) * (A2 / (21 - O2) + B)."""
    a2, b = SIEGERT[fuel]
    return (flue_c - air_c) * (a2 / (21 - o2) + b)


def _enthalpy(pressure_mpa, temperature_c):
    from iapws import IAPWS97
    try:
        value = IAPWS97(P=float(pressure_mpa), T=float(temperature_c) + 273.15).h
    except (NotImplementedError, ValueError, TypeError):
        return math.nan
    return value if value is not None and math.isfinite(value) else math.nan


def thermal_output_mw(steam_tph, steam_p, steam_c, feed_c, feed_p=None, unit='kgf/cm2', gauge=True):
    """Heat to steam in MW from IAPWS-IF97 enthalpies; pressure unit and gauge/absolute as stated."""
    def mpa(value):
        value = value * KGF_CM2_TO_MPA if unit == 'kgf/cm2' else value * .1 if unit in ('bar', 'bar_g', 'bar_a') else value
        return value + (ATMOSPHERE_MPA if gauge else 0)
    feed_pressure = mpa(feed_p) if feed_p is not None and math.isfinite(feed_p) else mpa(steam_p) + .5
    rise = _enthalpy(mpa(steam_p), steam_c) - _enthalpy(feed_pressure, feed_c)
    return steam_tph / 3.6 * rise / 1000


def _series(point, samples):
    """Newest samples of one point keyed by source position (sample index, else timestamp).

    Timestamps are snapped to the source's sampling grid when the interval is configured (2026-11-08), so
    instruments read a little apart within one cycle still align; the newest reading in a cell wins.
    Historical sources keep exact sample-index matching."""
    field = 'sample_index' if Observation.objects.filter(point=point, sample_index__isnull=False).exists() else 'observed_at'
    rows = list(Observation.objects.filter(point=point, **{field + '__isnull': False}).order_by('-' + field)
                .values_list(field, 'value', 'quality')[:samples])
    metadata = point.source.metadata if isinstance(point.source.metadata, dict) else {}
    interval = metadata.get('sampling_interval_s')
    snap = field == 'observed_at' and isinstance(interval, (int, float)) and math.isfinite(interval) and interval > 0
    result = {}
    for position, value, quality in rows:
        key = round(position.timestamp() / interval) if snap else position
        result.setdefault(key, value if quality == Observation.Quality.GOOD else None)
    return result


def _align(columns):
    keys = sorted(set.intersection(*(set(column) for column in columns))) if columns else []
    return keys, [np.array([np.nan if column[key] is None else column[key] for key in keys], dtype=float) for column in columns]


def _values_for(columns, kind):
    """Arrays of the roles one indicator needs, aligned on the positions all of them share.

    Aligning per indicator keeps one point with gaps or its own timestamps from blocking the others.
    """
    roles = set(INDICATORS[kind]) | ({'feedwater_pressure'} & set(columns) if kind == 'thermal_output' else set())
    selected = [(role, column) for role in sorted(roles) for column in columns.get(role, [])]
    _, arrays = _align([column for _, column in selected])
    values = {}
    for (role, _), array in zip(selected, arrays):
        values.setdefault(role, []).append(array)
    return values


def compute(values, kind, context):
    """Per-sample indicator values (NaN where inputs are missing); context carries units and assumptions."""
    if kind == 'excess_air':
        return excess_air(np.nanmean(np.vstack(values['o2']), axis=0))
    if kind == 'o2_imbalance':
        return np.abs(values['o2'][0] - values['o2'][1])
    if kind == 'air_steam_ratio':
        return np.sum(np.vstack(values['air_flow']), axis=0) / values['steam_flow'][0]
    if kind == 'spray_ratio':
        return values['spray_flow'][0] / values['steam_flow'][0] * 100
    if kind == 'mass_balance':
        return (values['feedwater_flow'][0] - values['steam_flow'][0]) / values['steam_flow'][0] * 100
    if kind == 'thermal_output':
        feed_p = values.get('feedwater_pressure', [None])[0]
        result = np.full(values['steam_flow'][0].shape, np.nan)
        # IF97 calls are slow; evaluate an even subsample and leave the rest NaN.
        for index in np.unique(np.linspace(0, result.size - 1, min(result.size, SERIES_POINTS)).astype(int)):
            args = [values['steam_flow'][0][index], values['steam_pressure'][0][index], values['steam_temperature'][0][index],
                    values['feedwater_temperature'][0][index], None if feed_p is None else feed_p[index]]
            if all(arg is None or math.isfinite(arg) for arg in args):
                result[index] = thermal_output_mw(*args, unit=context.get('pressure_unit', 'kgf/cm2'), gauge=context.get('gauge', True))
        return result
    if kind == 'condensing_share':
        on = values['firing_rate'][0] > 0
        return np.where(on, (values['return_temperature'][0] <= CONDENSING_RETURN_C) * 100., np.nan)
    if kind == 'low_load_share':
        firing = values['firing_rate'][0]
        return np.where(firing > 0, (firing < LOW_FIRING) * 100., np.nan)
    if kind == 'water_delta_t':
        return values['supply_temperature'][0] - values['return_temperature'][0]
    if kind in ('flue_gas_loss', 'combustion_efficiency'):
        fuel = context.get('fuel')
        if fuel not in SIEGERT:
            return None
        loss = siegert_loss(values['flue_gas_temperature'][0], values['air_temperature'][0], np.nanmean(np.vstack(values['o2']), axis=0), fuel)
        return loss if kind == 'flue_gas_loss' else 100 - loss
    raise ValueError('unknown_indicator')


def _summary(series):
    finite = series[np.isfinite(series)]
    if finite.size == 0:
        return None
    return {'mean': float(finite.mean()), 'min': float(finite.min()), 'max': float(finite.max()), 'samples': int(finite.size)}


@lru_cache(maxsize=16)
def _reference(source_id, newest_id, asset_id, kind, samples):
    """5-95 % band of an indicator over the longer history; cached until new data arrives."""
    data = _asset_values(asset_id, source_id, samples)
    if data is None or kind not in data['available']:
        return None
    series = compute(_values_for(data['columns'], kind), kind, data['context'])
    finite = series[np.isfinite(series)] if series is not None else np.array([])
    return None if finite.size < 30 else [float(np.percentile(finite, 5)), float(np.percentile(finite, 95))]


def _asset_values(asset_id, source_id, samples):
    source = DataSource.objects.get(pk=source_id)
    roles = roles_for(source)
    points = [point for point in MeasurementPoint.objects.filter(asset_id=asset_id, source_id=source_id).order_by('key') if point.key in roles]
    if not points:
        return None
    columns = {}
    for point in points:
        columns.setdefault(roles[point.key], []).append(_series(point, samples))
    have = {role: len(found) for role, found in columns.items()}
    available = [kind for kind, needs in INDICATORS.items()
                 if all(have.get(role, 0) >= needs.count(role) for role in set(needs))]
    metadata = source.metadata if isinstance(source.metadata, dict) else {}
    pressure_points = [point for point in points if roles[point.key] in ('steam_pressure', 'feedwater_pressure')]
    context = {'pressure_unit': pressure_points[0].unit if pressure_points else None, 'gauge': metadata.get('pressure_basis', 'gauge') != 'absolute',
               'fuel': metadata.get('fuel')}
    return {'columns': columns, 'available': available, 'context': context, 'have': have}


def asset_indicators(source, asset, samples, reference_samples):
    data = _asset_values(asset.pk, source.pk, samples)
    have = data['have'] if data else {}
    newest = Observation.objects.filter(point__source=source).aggregate(value=Max('id'))['value'] or 0
    result = []
    for kind, needs in INDICATORS.items():
        missing = sorted({role for role in needs if have.get(role, 0) < needs.count(role)})
        entry = {'key': kind, 'needs': list(needs), 'missing': missing}
        if data and not missing:
            series = compute(_values_for(data['columns'], kind), kind, data['context'])
            if series is None:
                entry['missing'] = ['fuel_type']
            else:
                entry['summary'] = _summary(series)
                if entry['summary'] is None:
                    # The points exist but share no valid reading at a common position or time.
                    entry['missing'] = ['aligned_data']
                    result.append(entry)
                    continue
                step = max(1, series.size // SERIES_POINTS)
                entry['series'] = [None if not math.isfinite(v) else round(float(v), 4) for v in series[::step]]
                entry['reference_p5_p95'] = _reference(source.pk, newest, asset.pk, kind, reference_samples)
                if kind == 'thermal_output':
                    entry['assumption'] = {'pressure_unit': data['context']['pressure_unit'], 'gauge_pressure': data['context']['gauge']}
        result.append(entry)
    return result


@require_http_methods(['GET'])
def indicators(request):
    key = request.GET.get('source')
    try:
        hours = float(request.GET.get('hours', 24))
    except (TypeError, ValueError):
        hours = -1
    if not key or len(key) > 80 or not 0 < hours <= 24 * 31:
        return JsonResponse({'error': 'invalid_indicator_request'}, status=400)
    sources = DataSource.objects.all() if role_for(request.user) else DataSource.objects.exclude(nature=DataSource.Nature.LIVE)
    source = sources.filter(key=key).first()
    if source is None:
        return JsonResponse({'error': 'source_not_found'}, status=404)
    interval = (source.metadata or {}).get('sampling_interval_s') if isinstance(source.metadata, dict) else None
    interval = interval if isinstance(interval, (int, float)) and interval > 0 else 60
    samples = int(min(MAX_SAMPLES, max(30, hours * 3600 / interval)))
    reference = int(min(MAX_SAMPLES * 2, samples * 10))
    roles = roles_for(source)
    return JsonResponse({
        'source': {'key': source.key, 'name': source.name, 'nature': source.nature}, 'window': {'hours': hours, 'samples': samples,
        'sampling_interval_s': interval}, 'roles': roles,
        'assets': [{'key': asset.key, 'name': asset.name, 'indicators': asset_indicators(source, asset, samples, reference)}
                   for asset in source.assets.order_by('key')],
        'assumptions': {'o2_basis': 'dry flue gas, 20.9 % O2 in air', 'condensing_return_c': CONDENSING_RETURN_C,
                        'low_firing_percent': LOW_FIRING, 'reference': '5-95 % of the source history, not a design limit',
                        'enthalpy': 'IAPWS-IF97'},
        'scope': 'indicators of this data source only; not efficiency guarantees for a target plant'})
