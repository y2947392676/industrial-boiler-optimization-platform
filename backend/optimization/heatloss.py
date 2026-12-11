"""Boiler efficiency by the indirect (heat-loss) method (2026-11-21).

eta = 100 - (q2 + q3 + q4 + q5 + q6), all in % of the fuel's lower heating value (the basis of GB/T 10184 and of
the platform's fuel model); the higher-heating-value figure is also given.
  q2  flue-gas loss: sensible heat of dry flue gas and water vapour leaving at the flue-gas temperature, above the
      combustion-air temperature; from a combustion calculation on the fuel's ultimate analysis and the measured
      flue-gas O2 (dry), with mean heat capacities of each gas
  q3  incomplete combustion: CO in the dry flue gas (12.64 MJ/Nm3)
  q4  unburned carbon in ash or slag (solid fuels): entered by the user from an ash analysis; 0 for gas and oil
  q5  radiation and convection from the casing: entered by the user at rated load and scaled by rated / actual load
  q6  sensible heat of ash and slag: entered by the user; 0 for gas and oil
Only what the instruments give is calculated; q4, q5 and q6 are stated inputs. Not modelled: condensation of flue-gas
water (the result is a lower bound when the flue gas is below its dew point), blow-down, fuel preheat, air-heater
leakage. Results are estimates for operator advice, not an acceptance test.
"""
import math

import numpy as np

# Mean volumetric heat capacity between 0 C and t, kJ/(Nm3 K) (standard combustion tables, e.g. boiler textbooks).
_T = [0, 100, 200, 300, 400, 500, 600]
_CP = {
    'CO2': [1.5998, 1.7003, 1.7873, 1.8627, 1.9297, 1.9887, 2.0411],
    'N2':  [1.2946, 1.2958, 1.2996, 1.3067, 1.3163, 1.3276, 1.3402],
    'O2':  [1.3059, 1.3176, 1.3352, 1.3561, 1.3775, 1.3980, 1.4168],
    'H2O': [1.4943, 1.5052, 1.5223, 1.5424, 1.5654, 1.5897, 1.6148],
    'air': [1.2971, 1.3004, 1.3071, 1.3172, 1.3289, 1.3427, 1.3565],
    'SO2': [1.7334, 1.8130, 1.8883, 1.9553, 2.0156, 2.0700, 2.1198],
}
AIR_MOISTURE_G_PER_KG = 10.0        # humidity of combustion air, g water / kg dry air (GB/T 10184 default)
CO_HEATING_VALUE = 12636.0          # kJ/Nm3
LATENT_KJ_PER_KG_WATER = 2500.0     # for the higher-heating-value figure
MAX_FLUE_C = 600.0

# Natural gas components: molar mass, LHV (MJ/kg), moles of C and H atoms, O and N atoms per molecule.
_GAS = {
    'CH4': (16.043, 50.03, 1, 4, 0, 0), 'C2H6': (30.069, 47.52, 2, 6, 0, 0), 'C3H8': (44.096, 46.35, 3, 8, 0, 0),
    'C4H10': (58.122, 45.75, 4, 10, 0, 0), 'N2': (28.014, 0.0, 0, 0, 0, 2), 'CO2': (44.010, 0.0, 1, 0, 2, 0),
}
FUELS = {
    # Typical compositions; a plant should enter its own fuel analysis.
    'natural_gas': {'kind': 'gas', 'volume_pct': {'CH4': 94.0, 'C2H6': 3.0, 'C3H8': 0.7, 'C4H10': 0.3, 'N2': 1.4, 'CO2': 0.6}},
    'light_oil': {'kind': 'liquid', 'mass_pct': {'C': 86.2, 'H': 13.4, 'O': 0.1, 'N': 0.0, 'S': 0.2, 'W': 0.1, 'A': 0.0}, 'lhv_mj_per_kg': 42.7},
    'heavy_oil': {'kind': 'liquid', 'mass_pct': {'C': 85.6, 'H': 11.0, 'O': 0.5, 'N': 0.4, 'S': 2.0, 'W': 0.5, 'A': 0.0}, 'lhv_mj_per_kg': 40.6},
}
# Siegert coefficients for a cross-check of q2 (German 1. BImSchV, LHV basis): q2 = (t_fg - t_air)(A2 / (21 - O2) + B).
SIEGERT = {'natural_gas': (0.66, 0.009), 'light_oil': (0.68, 0.007), 'heavy_oil': (0.68, 0.007)}


class HeatLossError(ValueError):
    pass


def _cp(gas, t):
    return float(np.interp(t, _T, _CP[gas]))


def _heat(gas, t):
    """kJ/Nm3 from 0 C to t."""
    return _cp(gas, t) * t


def gas_ultimate(volume_pct):
    """Mass ultimate analysis (%) and LHV (MJ/kg) of a natural gas from its volume (molar) composition."""
    total = sum(volume_pct.values())
    if not 99.0 <= total <= 101.0:
        raise HeatLossError('gas composition must add up to 100 %')
    mass = {k: v / total * _GAS[k][0] for k, v in volume_pct.items()}
    m = sum(mass.values())
    c = sum(volume_pct[k] / total * _GAS[k][2] * 12.011 for k in volume_pct) / m * 100
    h = sum(volume_pct[k] / total * _GAS[k][3] * 1.008 for k in volume_pct) / m * 100
    o = sum(volume_pct[k] / total * _GAS[k][4] * 15.999 for k in volume_pct) / m * 100
    n = sum(volume_pct[k] / total * _GAS[k][5] * 14.007 for k in volume_pct) / m * 100
    lhv = sum(mass[k] / m * _GAS[k][1] for k in volume_pct)
    return {'C': c, 'H': h, 'O': o, 'N': n, 'S': 0.0, 'W': 0.0, 'A': 0.0}, lhv


def resolve_fuel(fuel):
    """Ultimate analysis (mass %, as fired) and LHV in kJ/kg for a named fuel or a custom analysis."""
    if isinstance(fuel, str):
        if fuel not in FUELS:
            raise HeatLossError('fuel must be natural_gas, light_oil, heavy_oil or a custom analysis')
        spec = FUELS[fuel]
        if spec['kind'] == 'gas':
            ult, lhv = gas_ultimate(spec['volume_pct'])
        else:
            ult, lhv = dict(spec['mass_pct']), spec['lhv_mj_per_kg']
        return fuel, ult, lhv * 1000
    if not isinstance(fuel, dict):
        raise HeatLossError('fuel must be a name or an object')
    if 'volume_pct' in fuel:
        comp = fuel['volume_pct']
        if not isinstance(comp, dict) or set(comp) - set(_GAS) or not all(_num(v, 0, 100) for v in comp.values()):
            raise HeatLossError('volume_pct takes CH4, C2H6, C3H8, C4H10, N2, CO2 in % by volume')
        ult, lhv = gas_ultimate({k: float(v) for k, v in comp.items()})
        return 'custom_gas', ult, lhv * 1000
    ult = fuel.get('mass_pct')
    keys = ('C', 'H', 'O', 'N', 'S', 'W', 'A')
    if not isinstance(ult, dict) or set(ult) - set(keys) or not all(_num(ult.get(k, 0), 0, 100) for k in keys):
        raise HeatLossError('mass_pct takes C, H, O, N, S, W (moisture), A (ash) in % as fired')
    ult = {k: float(ult.get(k, 0)) for k in keys}
    if not 99.0 <= sum(ult.values()) <= 101.0:
        raise HeatLossError('mass_pct must add up to 100 %')
    lhv = fuel.get('lhv_mj_per_kg')
    if lhv is None:   # Mendeleev's formula, kJ/kg, from the ultimate analysis
        lhv_kj = 339 * ult['C'] + 1030 * ult['H'] - 109 * (ult['O'] - ult['S']) - 25 * ult['W']
    elif _num(lhv, 5, 60):
        lhv_kj = float(lhv) * 1000
    else:
        raise HeatLossError('lhv_mj_per_kg must be 5..60')
    return 'custom', ult, lhv_kj


def _num(v, lo, hi):
    return v is not None and not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) and lo <= v <= hi


def combustion(ult):
    """Theoretical air and flue gases per kg of fuel (Nm3/kg) from the ultimate analysis in mass %."""
    C, H, O, N, S, W = (ult[k] for k in ('C', 'H', 'O', 'N', 'S', 'W'))
    v0 = 0.0889 * (C + 0.375 * S) + 0.265 * H - 0.0333 * O
    return {'air': v0, 'CO2': 1.866 * C / 100, 'SO2': 0.7 * S / 100, 'N2': 0.79 * v0 + 0.8 * N / 100,
            'H2O': 0.111 * H + 0.0124 * W + 0.0161 * v0 * AIR_MOISTURE_G_PER_KG / 10}


def calculate(fuel='natural_gas', flue_temp_c=None, o2_dry_pct=None, air_temp_c=20.0, co_ppm=0.0, q4_pct=0.0,
              q5_rated_pct=None, load_ratio=1.0, q6_pct=0.0):
    """Efficiency and losses for one operating point. Raises HeatLossError on inputs outside the method's range."""
    problems = []
    if not _num(flue_temp_c, 30, MAX_FLUE_C):
        problems.append(f'flue_temp_c must be 30..{MAX_FLUE_C:.0f}')
    if not _num(air_temp_c, -40, 80):
        problems.append('air_temp_c must be -40..80')
    if not _num(o2_dry_pct, 0, 18):
        problems.append('o2_dry_pct must be 0..18 (dry flue gas)')
    if not _num(co_ppm, 0, 20000):
        problems.append('co_ppm must be 0..20000')
    for name, value, hi in (('q4_pct', q4_pct, 30), ('q6_pct', q6_pct, 10)):
        if not _num(value, 0, hi):
            problems.append(f'{name} must be 0..{hi}')
    if q5_rated_pct is None or not _num(q5_rated_pct, 0, 10):
        problems.append('q5_rated_pct (radiation loss at rated load) must be 0..10; take it from the boiler test report or the standard table')
    if not _num(load_ratio, 0.1, 1.2):
        problems.append('load_ratio must be 0.1..1.2')
    if problems:
        raise HeatLossError('; '.join(problems))
    if _num(flue_temp_c, 30, MAX_FLUE_C) and flue_temp_c <= air_temp_c:
        raise HeatLossError('flue_temp_c must be above air_temp_c')
    name, ult, lhv = resolve_fuel(fuel)
    th = combustion(ult)
    alpha = 21.0 / (21.0 - o2_dry_pct)                       # excess-air ratio from dry O2 (complete combustion)
    excess = (alpha - 1) * th['air']
    dry = {'CO2': th['CO2'], 'SO2': th['SO2'], 'N2': th['N2'] + 0.79 * excess, 'O2': 0.21 * excess}
    water = th['H2O'] + 0.0161 * excess * AIR_MOISTURE_G_PER_KG / 10
    v_dry = sum(dry.values())
    t, ta = float(flue_temp_c), float(air_temp_c)
    gas_heat = sum(v * (_heat(g, t) - _heat(g, ta)) for g, v in dry.items()) + water * (_heat('H2O', t) - _heat('H2O', ta))
    q2 = gas_heat / lhv * 100
    q3 = CO_HEATING_VALUE * (co_ppm / 1e6) * v_dry / lhv * 100
    q5 = float(q5_rated_pct) / float(load_ratio)
    q4_eff = float(q4_pct)
    if q4_eff:
        q2 *= (1 - q4_eff / 100)                              # unburned fuel makes no flue gas (GB/T 10184 correction)
    eta_lhv = 100 - (q2 + q3 + q4_eff + q5 + float(q6_pct))
    hhv = lhv + LATENT_KJ_PER_KG_WATER * (9 * ult['H'] + ult['W']) / 100
    # Dew point of the flue-gas water (partial pressure at 101.325 kPa), to flag condensing operation.
    p_w = water / (v_dry + water) * 101.325
    dew = _dew_point(p_w)
    out = {'fuel': name, 'ultimate_mass_pct': {k: round(v, 3) for k, v in ult.items()}, 'lhv_kj_per_kg': round(lhv, 1),
           'hhv_kj_per_kg': round(hhv, 1), 'excess_air_ratio': round(alpha, 4), 'theoretical_air_nm3_per_kg': round(th['air'], 4),
           'flue_gas_dry_nm3_per_kg': round(v_dry, 4), 'flue_gas_water_nm3_per_kg': round(water, 4),
           'losses_pct': {'q2_flue_gas': round(q2, 3), 'q3_incomplete': round(q3, 3), 'q4_unburned_carbon': round(q4_eff, 3),
                          'q5_radiation': round(q5, 3), 'q6_ash_heat': round(float(q6_pct), 3)},
           'efficiency_lhv_pct': round(eta_lhv, 3), 'efficiency_hhv_pct': round(eta_lhv * lhv / hhv, 3),
           'flue_dew_point_c': round(dew, 1), 'condensing': bool(t < dew)}
    if name in SIEGERT:
        a2, b = SIEGERT[name]
        out['siegert_q2_check_pct'] = round((t - ta) * (a2 / (21 - o2_dry_pct) + b), 3)
    return out


def _dew_point(p_kpa):
    """Saturation temperature of water at partial pressure p (kPa), Magnus formula."""
    if p_kpa <= 0:
        return -50.0
    g = math.log(p_kpa / 0.61094)
    return 243.04 * g / (17.625 - g)


def batch(rows, fuel, q4_pct=0.0, q5_rated_pct=None, q6_pct=0.0, min_samples=10):
    """Efficiency for many measured points of one or more boilers, and a part-load curve per boiler where the data
    allow it (fitted with curves.fit_from_measurements, the same tool used for measured input-output data)."""
    from . import curves
    if not isinstance(rows, list) or not 1 <= len(rows) <= 20000:
        raise HeatLossError('rows must be a list of 1..20000 points')
    if isinstance(min_samples, bool) or not isinstance(min_samples, int) or not 3 <= min_samples <= 200:
        raise HeatLossError('min_samples must be an integer 3..200')
    points, rejected = {}, []
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get('boiler'), str) or not 1 <= len(row['boiler']) <= 40:
            rejected.append({'row': i + 1, 'reason': 'boiler must be a name of 1..40 characters'})
            continue
        try:
            r = calculate(fuel, row.get('flue_temp_c'), row.get('o2_dry_pct'), row.get('air_temp_c', 20.0), row.get('co_ppm', 0.0),
                          q4_pct, q5_rated_pct, row.get('load_ratio'), q6_pct)
        except HeatLossError as exc:
            rejected.append({'row': i + 1, 'reason': str(exc)})
            continue
        points.setdefault(row['boiler'], []).append((float(row['load_ratio']), r['efficiency_lhv_pct'] / 100, r['condensing']))
    boilers = {}
    for key, pts in points.items():
        load = [p[0] for p in pts]
        eta = [p[1] for p in pts]
        entry = {'points': len(pts), 'condensing_points': sum(p[2] for p in pts),
                 'efficiency_lhv_pct_median': round(float(np.median(eta)) * 100, 3),
                 'load_p05_p95': [round(float(np.percentile(load, 5)), 3), round(float(np.percentile(load, 95)), 3)]}
        try:
            fit = curves.fit_from_measurements(load, eta, min_samples=min_samples)
            fit['reference'] = 'Indirect (heat-loss) method on measured flue-gas temperature and O2; q4/q5/q6 as entered'
            entry['fit'] = fit
            entry['config_curve'] = curves.to_config_curve(fit)
        except ValueError as exc:
            entry['fit_error'] = str(exc)
        boilers[key] = entry
    return {'boilers': boilers, 'rejected': rejected[:50], 'rejected_count': len(rejected)}
