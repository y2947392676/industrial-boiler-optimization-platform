"""Part-load efficiency curves with their uncertainty.

Two sources: points read from a boiler test report (load, efficiency), or
plant measurements (steam heat output and fuel energy input of one boiler).
Either way the result is eta(u) = c0 + c1 u + c2 u^2 on a stated load range,
with the parameter covariance so a confidence band can be drawn. Nothing here
claims the curve holds outside the load range it was fitted on.
"""
import math

import numpy as np

MIN_BIN_SAMPLES = 20
BIN_WIDTH = 0.05


def _design(load):
    load = np.asarray(load, dtype=float)
    return np.column_stack([np.ones_like(load), load, load ** 2])


def band(fit, load, z=1.96):
    """Mean and +-z standard-error band of the fitted mean curve at the given loads."""
    x = _design(load)
    mean = x @ np.asarray(fit['coefficients'])
    cov = np.asarray(fit['covariance'])
    se = np.sqrt(np.maximum(np.einsum('ij,jk,ik->i', x, cov, x), 0))
    return mean, mean - z * se, mean + z * se


def _fit(load, eta, weights, stated_sigma, source, extra):
    load, eta, weights = (np.asarray(v, dtype=float) for v in (load, eta, weights))
    warnings = []
    distinct = len(np.unique(np.round(load, 3)))
    if distinct < 3:
        raise ValueError('at least three distinct load levels are needed for a quadratic curve')
    x = _design(load)
    w = np.sqrt(weights)
    coef, *_ = np.linalg.lstsq(x * w[:, None], eta * w, rcond=None)
    residual = eta - x @ coef
    dof = len(eta) - 3
    if dof > 0:
        sigma = float(math.sqrt(float(np.sum(weights * residual ** 2)) / dof / (np.mean(weights) or 1)))
    else:
        sigma = None
    if stated_sigma is not None:
        # A report states its measurement uncertainty; keep the larger of stated and residual scatter.
        sigma = max(stated_sigma, sigma or 0.0)
    if sigma is None:
        warnings.append('exactly three points: the curve passes through them and no uncertainty can be estimated')
        cov = np.zeros((3, 3))
    else:
        info = (x * weights[:, None]).T @ x / (np.mean(weights) or 1)
        cov = sigma ** 2 * np.linalg.pinv(info)
    low, high = float(load.min()), float(load.max())
    if coef[2] > 0:
        warnings.append('efficiency curve is convex (rises at both ends); check the points')
    peak = -coef[1] / (2 * coef[2]) if coef[2] < 0 else None
    if peak is not None and not low <= peak <= high:
        warnings.append('the best-efficiency load lies outside the fitted range')
    if high - low < 0.4:
        warnings.append('fitted load range is narrow (%.0f%%-%.0f%%); results outside it are extrapolated' % (100 * low, 100 * high))
    if eta.min() < 0.5 or eta.max() > 1.0:
        warnings.append('some efficiencies are outside 50-100 %; check units of fuel and steam')
    fit = {'coefficients': [float(c) for c in coef], 'covariance': cov.tolist(), 'sigma': sigma,
           'valid_load': [round(low, 4), round(high, 4)], 'source': source, 'points': int(len(eta)),
           'residual_rmse': float(math.sqrt(float(np.mean(residual ** 2)))), 'peak_load': None if peak is None else float(peak),
           'warnings': warnings, **extra}
    grid = np.linspace(low, high, 11)
    mean, lo, hi = band(fit, grid)
    fit['band'] = [{'load': round(float(u), 4), 'mean': round(float(m), 5), 'low': round(float(a), 5), 'high': round(float(b), 5)}
                   for u, m, a, b in zip(grid, mean, lo, hi)]
    return fit


def fit_from_points(points, stated_sigma=None, reference=''):
    """Points from a test report: [{'load': fraction, 'efficiency': fraction}, ...]."""
    if not isinstance(points, list) or not 3 <= len(points) <= 50:
        raise ValueError('3-50 points are needed')
    load, eta = [], []
    for point in points:
        u, e = (point or {}).get('load'), (point or {}).get('efficiency')
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (u, e)) \
                or not 0 < u <= 1.2 or not 0 < e < 1.2:
            raise ValueError('each point needs load (0-1.2) and efficiency (0-1.2) as fractions')
        load.append(u)
        eta.append(e)
    if stated_sigma is not None and not (isinstance(stated_sigma, (int, float)) and 0 <= stated_sigma <= 0.2):
        raise ValueError('stated_sigma must be an absolute efficiency fraction 0-0.2')
    return _fit(load, eta, np.ones(len(eta)), stated_sigma, 'test_report', {'reference': str(reference)[:200]})


def fit_from_measurements(load, eta, bin_width=BIN_WIDTH, min_samples=MIN_BIN_SAMPLES):
    """Plant samples of load fraction and measured efficiency for one boiler.

    Samples are grouped into load bins; each bin with enough samples contributes
    its median, weighted by sample count, so a long period at one load does not
    dominate and isolated transients do not set the curve.
    """
    load, eta = np.asarray(load, dtype=float), np.asarray(eta, dtype=float)
    keep = np.isfinite(load) & np.isfinite(eta) & (load > 0.02) & (eta > 0.3) & (eta < 1.2)
    load, eta = load[keep], eta[keep]
    edges = np.arange(0, 1.2 + bin_width, bin_width)
    centres, medians, counts, spreads = [], [], [], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        inside = (load >= lo) & (load < hi)
        if inside.sum() >= min_samples:
            centres.append(float(np.median(load[inside])))
            medians.append(float(np.median(eta[inside])))
            counts.append(int(inside.sum()))
            spreads.append(float(np.std(eta[inside])))
    if len(centres) < 3:
        raise ValueError('need at least three load bins with %d or more valid samples each' % min_samples)
    extra = {'bins': [{'load': round(c, 4), 'median': round(m, 5), 'samples': n, 'spread': round(s, 5)}
                      for c, m, n, s in zip(centres, medians, counts, spreads)],
             'samples_used': int(sum(counts)), 'samples_dropped': int((~keep).sum())}
    return _fit(centres, medians, np.array(counts, dtype=float), None, 'fitted_from_data', extra)


def to_config_curve(fit):
    """The subset of a fit that a plant configuration stores."""
    return {'coefficients': fit['coefficients'], 'valid_load': fit['valid_load'], 'sigma': fit['sigma'],
            'source': fit['source'], 'reference': fit.get('reference', ''), 'covariance': fit['covariance']}
