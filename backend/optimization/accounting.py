"""Measured energy-saving accounting against an adjusted baseline (stage 3.2 core, 2026-11-20).

Two layers are kept apart (docs/research/2026-11-18/replan/重新规划.md, 3.2):
  * opportunity estimate: what the optimizer's model says a recommendation would save (the advice log's
    "estimated saving"); a model result, never a measured saving;
  * measured savings (this module): metered fuel after a change, compared with a baseline fitted on metered data
    before the change and adjusted to the reporting period's service and weather.

Method (in the spirit of IPMVP Option C and ASHRAE Guideline 14, whole-facility regression):
  fuel_day = b0 + b1 * service_day [+ b2 * outdoor_temp_day], ordinary least squares on the baseline window.
  Independent variables are only quantities the change does not control: heat or steam delivered (the service)
  and outdoor temperature. Return temperature or boiler loads are deliberately not offered: lowering return
  temperature is one way to save fuel, and adjusting for it would remove that saving from the result.
  Savings = adjusted baseline - actual, summed over reporting days whose conditions lie inside the baseline range.
  Uncertainty of the summed savings at 90 % confidence is the ordinary-least-squares prediction interval of the
  sum, with both terms inflated for lag-1 autocorrelation of the baseline residuals (n' = n (1 - rho) / (1 + rho)):
      U = t(0.95, n' - p) * RMSE * sqrt((n / n') * (m + s' (X'X)^-1 s)),   s = sum of the reporting design rows.
  The second term is the uncertainty of the fitted coefficients; it grows when the reporting conditions lie far from
  the baseline's or the variables move together. Guideline 14's shortcut (factor 1.26 instead of this term) was
  tried first and called a false saving on a 61-day winter baseline, so the exact term is used.
  When |savings| <= U the verdict is "indeterminate": the data cannot tell a saving from noise.
A baseline that misses the qualification thresholds produces no savings number at all.
"""
import json
import math
from datetime import date
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_FILE = ROOT / 'data' / 'processed' / 'accounting_b127_daily.json'

METHOD_VERSION = 'accounting-2026-11-20.1'   # change when the method or thresholds change
MODELS = {'service': ['service'], 'service_outdoor': ['service', 't_out']}
VARIABLE_LABEL = {'service': 'service delivered', 't_out': 'outdoor temperature'}
CONFIDENCE = 0.90
MIN_BASELINE_DAYS = 60
MIN_REPORTING_DAYS = 14
MAX_ROWS = 4000
# Guideline 14 calibration thresholds as usually quoted for monthly data (hourly: 30 % / +-10 %). Daily data lies in
# between; the stricter monthly values are used so that a qualified baseline is not a generous call.
MAX_CV_RMSE_PCT = 15.0
MAX_ABS_NMBE_PCT = 5.0
MIN_DOMAIN_COVERAGE_PCT = 90.0   # below this share of reporting days inside the baseline range, the result is flagged
EXAMPLE_WINDOWS = {'baseline': ('2019-01-01', '2019-12-31'), 'reporting': ('2020-01-01', '2020-12-31')}


class AccountingError(ValueError):
    pass


def _day(text, field):
    try:
        return date.fromisoformat(str(text))
    except ValueError:
        raise AccountingError(f'{field} must be an ISO date (YYYY-MM-DD)') from None


def _number(value):
    return value is not None and not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def validate_rows(rows):
    """Daily rows: date, fuel, service, t_out (optional when not used), valid_hours (optional, default 24)."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise AccountingError(f'rows must be a list of 1..{MAX_ROWS} days')
    out, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise AccountingError('each row must be an object')
        d = _day(row.get('date'), 'date')
        if d in seen:
            raise AccountingError(f'duplicate date {d.isoformat()}')
        seen.add(d)
        clean = {'date': d}
        for key in ('fuel', 'service', 't_out'):
            value = row.get(key)
            if value is not None and not _number(value):
                raise AccountingError(f'{key} must be a finite number or null')
            clean[key] = None if value is None else float(value)
        hours = row.get('valid_hours', 24)
        if isinstance(hours, bool) or not isinstance(hours, int) or not 0 <= hours <= 24:
            raise AccountingError('valid_hours must be an integer 0..24')
        clean['valid_hours'] = hours
        out.append(clean)
    out.sort(key=lambda r: r['date'])
    return out


def _window(rows, start, end, columns, min_hours):
    """Rows inside [start, end] that pass the data-quality gate, and what was excluded and why."""
    kept, excluded = [], {'incomplete_day': 0, 'missing_value': 0, 'nonpositive_fuel': 0}
    calendar_days = (end - start).days + 1
    for r in rows:
        if not start <= r['date'] <= end:
            continue
        if r['valid_hours'] < min_hours:
            excluded['incomplete_day'] += 1
        elif r['fuel'] is None or any(r[c] is None for c in columns):
            excluded['missing_value'] += 1
        elif r['fuel'] <= 0:
            excluded['nonpositive_fuel'] += 1
        else:
            kept.append(r)
    present = len(kept) + sum(excluded.values())
    return kept, {'calendar_days': calendar_days, 'days_with_data': present, 'days_used': len(kept),
                  'days_missing': calendar_days - present, 'excluded': excluded}


def _design(rows, columns):
    return np.column_stack([np.ones(len(rows))] + [[r[c] for r in rows] for c in columns])


def fit(rows, columns):
    x, y = _design(rows, columns), np.array([r['fuel'] for r in rows])
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    resid = y - x @ coef
    n, p = len(y), len(columns) + 1
    rmse = float(math.sqrt((resid ** 2).sum() / (n - p)))
    mean = float(y.mean())
    # Lag-1 autocorrelation over consecutive calendar days only.
    pairs = [(resid[i - 1], resid[i]) for i in range(1, n) if (rows[i]['date'] - rows[i - 1]['date']).days == 1]
    rho = 0.0
    if len(pairs) >= 10:
        a, b = np.array(pairs).T
        rho = float(np.clip(np.corrcoef(a, b)[0, 1], 0.0, 0.95)) if a.std() > 0 and b.std() > 0 else 0.0
    ss_tot = float(((y - mean) ** 2).sum())
    return {'columns': columns, 'coef': [float(c) for c in coef], 'xtx_inv': np.linalg.pinv(x.T @ x).tolist(), 'n': n, 'p': p, 'rmse': rmse, 'mean_fuel': mean,
            'r2': 1 - float((resid ** 2).sum()) / ss_tot if ss_tot > 0 else 0.0,
            'cv_rmse_pct': rmse / mean * 100, 'nmbe_pct': float(resid.sum()) / ((n - p) * mean) * 100,
            'lag1_autocorrelation': rho,
            'ranges': {c: [float(min(r[c] for r in rows)), float(max(r[c] for r in rows))] for c in columns}}


def uncertainty(model, design_rows):
    """Half-width of the 90 % interval on the summed savings over the reporting design rows (fuel units)."""
    n, p, rho = model['n'], model['p'], model['lag1_autocorrelation']
    n_eff = max(p + 2.0, n * (1 - rho) / (1 + rho))
    t = float(stats.t.ppf(0.5 + CONFIDENCE / 2, n_eff - p))
    s = np.asarray(design_rows).sum(axis=0)
    parameter = float(s @ np.asarray(model['xtx_inv']) @ s)
    m = len(design_rows)
    return t * model['rmse'] * math.sqrt((n / n_eff) * (m + parameter)), n_eff, parameter


def _qualify(model):
    reasons = []
    if model['n'] < MIN_BASELINE_DAYS:
        reasons.append('too_few_baseline_days')
    if model['cv_rmse_pct'] > MAX_CV_RMSE_PCT:
        reasons.append('cv_rmse_above_threshold')
    if abs(model['nmbe_pct']) > MAX_ABS_NMBE_PCT:
        reasons.append('nmbe_outside_threshold')
    if model['columns'] and model['coef'][1] <= 0:
        reasons.append('fuel_does_not_rise_with_service')
    return reasons


def evaluate(rows, baseline, reporting, model='service_outdoor', min_valid_hours=22, synthetic_reduction=0.0, metadata=None):
    """Measured savings of the reporting window against the baseline window (both inclusive ISO date pairs)."""
    if model not in MODELS:
        raise AccountingError('model must be service or service_outdoor')
    if isinstance(min_valid_hours, bool) or not isinstance(min_valid_hours, int) or not 12 <= min_valid_hours <= 24:
        raise AccountingError('min_valid_hours must be an integer 12..24')
    if not _number(synthetic_reduction) or not 0 <= synthetic_reduction <= 0.3:
        raise AccountingError('synthetic_reduction must be 0..0.3')
    b0, b1 = (_day(v, 'baseline') for v in baseline)
    r0, r1 = (_day(v, 'reporting') for v in reporting)
    if b1 < b0 or r1 < r0:
        raise AccountingError('a window ends before it starts')
    if r0 <= b1:
        raise AccountingError('the reporting window must start after the baseline window ends')
    columns = MODELS[model]
    base_rows, base_quality = _window(rows, b0, b1, columns, min_valid_hours)
    rep_rows, rep_quality = _window(rows, r0, r1, columns, min_valid_hours)
    out = {
        'layer': 'measured_savings', 'method': 'adjusted_baseline_daily_regression', 'method_version': METHOD_VERSION, 'confidence': CONFIDENCE,
        'model': model, 'variables': columns, 'min_valid_hours': min_valid_hours,
        'windows': {'baseline': [b0.isoformat(), b1.isoformat()], 'reporting': [r0.isoformat(), r1.isoformat()]},
        'thresholds': {'min_baseline_days': MIN_BASELINE_DAYS, 'min_reporting_days': MIN_REPORTING_DAYS,
                       'max_cv_rmse_pct': MAX_CV_RMSE_PCT, 'max_abs_nmbe_pct': MAX_ABS_NMBE_PCT,
                       'min_domain_coverage_pct': MIN_DOMAIN_COVERAGE_PCT},
        'quality': {'baseline': base_quality, 'reporting': rep_quality},
        'synthetic_reduction': float(synthetic_reduction),
        'metadata': metadata,
    }
    if len(base_rows) < len(columns) + 3:
        out.update(verdict='baseline_not_qualified', qualification=['too_few_baseline_days'], baseline_model=None, result=None)
        return out
    fitted = fit(base_rows, columns)
    reasons = _qualify(fitted)
    out['baseline_model'] = fitted
    out['qualification'] = reasons
    if reasons:
        out.update(verdict='baseline_not_qualified', result=None)
        return out
    coef = np.array(fitted['coef'])
    days, in_domain = [], []
    for r in rep_rows:
        inside = all(fitted['ranges'][c][0] <= r[c] <= fitted['ranges'][c][1] for c in columns)
        actual = r['fuel'] * (1 - synthetic_reduction)
        adjusted = float(_design([r], columns)[0] @ coef)
        days.append({'date': r['date'].isoformat(), 'actual': round(actual, 3), 'adjusted_baseline': round(adjusted, 3),
                     'saving': round(adjusted - actual, 3), 'in_domain': inside})
        if inside:
            in_domain.append(days[-1])
    running = 0.0
    for d in days:
        if d['in_domain']:
            running += d['saving']
        d['cumulative_saving'] = round(running, 3)
    rep_quality['days_out_of_domain'] = len(days) - len(in_domain)
    m = len(in_domain)
    if m < MIN_REPORTING_DAYS:
        out.update(verdict='insufficient_reporting_data', result=None, days=days)
        return out
    actual = sum(d['actual'] for d in in_domain)
    adjusted = sum(d['adjusted_baseline'] for d in in_domain)
    saving = adjusted - actual
    domain_rows = [r for r, d in zip(rep_rows, days) if d['in_domain']]
    half, n_eff, parameter = uncertainty(fitted, _design(domain_rows, columns))
    verdict = 'saving' if saving > half else 'increase' if saving < -half else 'indeterminate'
    coverage = m / len(days) * 100
    out.update(verdict=verdict, days=days, result={
        'days': m, 'actual_fuel': actual, 'adjusted_baseline_fuel': adjusted, 'saving': saving,
        'saving_pct': saving / adjusted * 100, 'uncertainty': half, 'uncertainty_pct': half / adjusted * 100,
        'effective_baseline_days': n_eff, 'parameter_share_of_variance': parameter / (m + parameter),
        'domain_coverage_pct': coverage, 'partial_coverage': coverage < MIN_DOMAIN_COVERAGE_PCT,
        # Smallest saving the data could separate from noise over this reporting window.
        'detectable_saving_pct': half / adjusted * 100})
    return out


def load_example():
    payload = json.loads(EXAMPLE_FILE.read_text(encoding='utf-8'))
    return validate_rows(payload['rows']), payload['metadata']


def example(baseline=None, reporting=None, model='service_outdoor', min_valid_hours=22, synthetic_reduction=0.0):
    rows, metadata = load_example()
    return evaluate(rows, baseline or EXAMPLE_WINDOWS['baseline'], reporting or EXAMPLE_WINDOWS['reporting'], model,
                    min_valid_hours, synthetic_reduction, metadata)
