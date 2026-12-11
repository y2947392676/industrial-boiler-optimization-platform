import json
import math

import numpy as np
from django.core.management.base import BaseCommand, CommandError

from industrial import indicators
from industrial.models import Asset, DataSource
from optimization import curves

STEAM_UNITS = ('t/h', 'т/ч')
MAX_EVALUATED = 6000  # IAPWS-IF97 calls are slow; an even subsample keeps the command to seconds


class Command(BaseCommand):
    help = ('Fit a part-load efficiency curve for one boiler from its own measurements. Read-only: prints the fit '
            'and the curve block to put into a plant configuration; nothing is saved. Efficiency = heat to steam '
            '(IAPWS-IF97, from the thermal_output roles) / (fuel_flow x LHV). Needs points with roles steam_flow (t/h), '
            'steam_pressure, steam_temperature, feedwater_temperature and fuel_flow (fuel units per hour).')

    def add_arguments(self, parser):
        parser.add_argument('--source', required=True)
        parser.add_argument('--asset', required=True)
        parser.add_argument('--capacity-tph', type=float, required=True, help='Rated steam output of this boiler, t/h')
        parser.add_argument('--lhv-mj', type=float, required=True, help='Lower heating value per fuel unit (MJ/kg or MJ/Nm3), as measured or contracted')
        parser.add_argument('--samples', type=int, default=20000, help='Newest samples per point to use (max 20000)')

    def handle(self, *args, **options):
        source = DataSource.objects.filter(key=options['source']).first()
        asset = Asset.objects.filter(source=source, key=options['asset']).first() if source else None
        if asset is None:
            raise CommandError('source or asset not found')
        if not 0 < options['capacity_tph'] <= 1000 or not 1 <= options['lhv_mj'] <= 200:
            raise CommandError('capacity 0-1000 t/h and LHV 1-200 MJ per unit are required')
        data = indicators._asset_values(asset.pk, source.pk, max(100, min(options['samples'], indicators.MAX_SAMPLES)))
        needs = set(indicators.INDICATORS['thermal_output']) | {'fuel_flow'}
        missing = sorted(role for role in needs if not data or not data['columns'].get(role))
        if missing:
            raise CommandError('missing point roles: ' + ', '.join(missing))
        roles = indicators.roles_for(source)
        steam_point = asset.points.filter(key__in=[k for k, r in roles.items() if r == 'steam_flow']).first()
        if steam_point is None or steam_point.unit not in STEAM_UNITS:
            raise CommandError('steam_flow must be recorded in t/h (found %r)' % (steam_point.unit if steam_point else None))
        wanted = sorted(needs | ({'feedwater_pressure'} & set(data['columns'])))
        selected = [(role, data['columns'][role][0]) for role in wanted]
        _, arrays = indicators._align([column for _, column in selected])
        values = {role: array for (role, _), array in zip(selected, arrays)}
        size = values['steam_flow'].size
        if size == 0:
            raise CommandError('the points share no reading at a common position or time')
        context = data['context']
        heat_mw, load, fuel = [], [], []
        for index in np.unique(np.linspace(0, size - 1, min(size, MAX_EVALUATED)).astype(int)):
            row = {role: float(values[role][index]) for role in wanted}
            if not all(math.isfinite(v) for v in row.values()) or row['steam_flow'] <= 0 or row['fuel_flow'] <= 0:
                continue
            heat_mw.append(indicators.thermal_output_mw(row['steam_flow'], row['steam_pressure'], row['steam_temperature'], row['feedwater_temperature'],
                                                        row.get('feedwater_pressure'), unit=context.get('pressure_unit', 'kgf/cm2'), gauge=context.get('gauge', True)))
            load.append(row['steam_flow'] / options['capacity_tph'])
            fuel.append(row['fuel_flow'])
        if not heat_mw:
            raise CommandError('no complete readings with positive steam and fuel flow')
        eta = np.array(heat_mw) / (np.array(fuel) * options['lhv_mj'] / 3600.0)
        try:
            fit = curves.fit_from_measurements(np.array(load), eta)
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        fit['reference'] = 'source %s, asset %s, LHV %.3f MJ per fuel unit, %d complete readings' % (source.key, asset.key, options['lhv_mj'], len(eta))
        self.stdout.write(json.dumps({'mode': 'read_only', 'source': source.key, 'asset': asset.key, 'fit': fit,
                                      'config_curve': curves.to_config_curve(fit)}, ensure_ascii=False))
