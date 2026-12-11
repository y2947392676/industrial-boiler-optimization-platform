"""Data-driven dynamic models with explicit inputs (U), disturbances (D) and outputs (Y).

Model classes, all fitted on the training block only:
- persistence: y(t) = y(t-1), the floor any model must beat;
- ARX: linear in past outputs and inputs, per output, ridge least squares;
- NARX: small tanh network on the same regressors, predicting the change of y;
- grey box: few-parameter balance equations (drum energy storage, steam-valve
  flow, combustion oxygen, drum level), the "physics" reference.

Every class is judged on free-running multi-step prediction (the model feeds
its own predictions back), which is what model predictive control relies on;
one-step accuracy alone is not enough. Models serialize to plain JSON.
"""
import json
import math
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
STEAMGEN = ROOT / 'data' / 'processed' / 'steamgen.json'
O2_AIR = 20.9


def load_steamgen(path=STEAMGEN):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    meta = data['metadata']
    inputs, outputs = list(meta['inputs']), list(meta['outputs'])
    rows = data['rows']
    u = np.array([[row[k] for k in inputs] for row in rows], dtype=float)
    y = np.array([[row[k] for k in outputs] for row in rows], dtype=float)
    n = len(rows)
    return {'u': u, 'y': y, 'inputs': inputs, 'outputs': outputs, 'dt_s': float(meta['sampling_interval_s']),
            'units': meta.get('units', {}), 'source_id': meta['source_id'], 'title': meta['title'], 'kind': meta['kind'],
            'split': {'train_end': int(0.7 * n), 'validation_end': int(0.85 * n), 'rows': n},
            'roles': {'manipulated': ['fuel', 'air'], 'setpoint': ['level_ref'], 'disturbance': ['load'], 'outputs': outputs}}


class Scaler:
    def __init__(self, mean, std):
        self.mean, self.std = np.asarray(mean, dtype=float), np.asarray(std, dtype=float)

    @classmethod
    def fit(cls, values):
        std = values.std(axis=0)
        return cls(values.mean(axis=0), np.where(std > 1e-12, std, 1.0))

    def to_json(self):
        return {'mean': self.mean.tolist(), 'std': self.std.tolist()}


class Model:
    """Common interface: order = number of past samples needed; next() maps histories to y(t)."""
    kind = 'base'
    order = 1
    outputs = None  # indices this model predicts; None = all

    def next(self, yh, uh):
        """yh: (S, order, p) past outputs, oldest first; uh: (S, order, m) past inputs. Returns (S, p)."""
        raise NotImplementedError


class Persistence(Model):
    kind = 'persistence'

    def next(self, yh, uh):
        return yh[:, -1, :].copy()


def _regressors(yh, uh, na, nb, ys, us):
    """Normalized lagged outputs and inputs, newest first, plus a constant."""
    s = yh.shape[0]
    yn = (yh[:, -na:, :] - ys.mean) / ys.std
    un = (uh[:, -nb:, :] - us.mean) / us.std
    return np.concatenate([yn[:, ::-1, :].reshape(s, -1), un[:, ::-1, :].reshape(s, -1), np.ones((s, 1))], axis=1)


def _windows(y, u, lo, hi, order):
    """All training windows ending just before t, for t in [lo + order, hi)."""
    idx = np.arange(lo + order, hi)
    steps = np.arange(-order, 0)
    return y[idx[:, None] + steps], u[idx[:, None] + steps], y[idx]


class ARX(Model):
    kind = 'arx'

    def __init__(self, na, nb, theta=None, ys=None, us=None, ridge=1e-6):
        self.na, self.nb, self.theta, self.ys, self.us, self.ridge = na, nb, theta, ys, us, ridge
        self.order = max(na, nb)

    def fit(self, y, u, lo, hi):
        self.ys, self.us = Scaler.fit(y[lo:hi]), Scaler.fit(u[lo:hi])
        yh, uh, target = _windows(y, u, lo, hi, self.order)
        x = _regressors(yh, uh, self.na, self.nb, self.ys, self.us)
        t = (target - self.ys.mean) / self.ys.std
        self.theta = np.linalg.solve(x.T @ x + self.ridge * len(x) * np.eye(x.shape[1]), x.T @ t)
        return self

    def next(self, yh, uh):
        return (_regressors(yh, uh, self.na, self.nb, self.ys, self.us) @ self.theta) * self.ys.std + self.ys.mean

    def to_json(self):
        return {'kind': self.kind, 'na': self.na, 'nb': self.nb, 'theta': self.theta.tolist(), 'ys': self.ys.to_json(), 'us': self.us.to_json()}


class NARX(Model):
    kind = 'narx'

    def __init__(self, na, nb, hidden=(32, 16), seed=0, weights=None, biases=None, ys=None, us=None):
        self.na, self.nb, self.hidden, self.seed = na, nb, tuple(hidden), seed
        self.weights, self.biases, self.ys, self.us = weights, biases, ys, us
        self.order = max(na, nb)

    def fit(self, y, u, lo, hi):
        import warnings
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.neural_network import MLPRegressor
        from threadpoolctl import threadpool_limits
        self.ys, self.us = Scaler.fit(y[lo:hi]), Scaler.fit(u[lo:hi])
        yh, uh, target = _windows(y, u, lo, hi, self.order)
        x = _regressors(yh, uh, self.na, self.nb, self.ys, self.us)[:, :-1]
        change = (target - yh[:, -1, :]) / self.ys.std
        with warnings.catch_warnings(), threadpool_limits(1):
            warnings.simplefilter('ignore', ConvergenceWarning)
            net = MLPRegressor(hidden_layer_sizes=self.hidden, activation='tanh', alpha=1e-4, learning_rate_init=3e-3,
                               batch_size=128, max_iter=400, random_state=self.seed).fit(x, change)
        self.weights = [w.copy() for w in net.coefs_]
        self.biases = [b.copy() for b in net.intercepts_]
        self.iterations = int(net.n_iter_)
        return self

    def next(self, yh, uh):
        h = _regressors(yh, uh, self.na, self.nb, self.ys, self.us)[:, :-1]
        for k, (w, b) in enumerate(zip(self.weights, self.biases)):
            h = h @ w + b
            if k < len(self.weights) - 1:
                h = np.tanh(h)
        return yh[:, -1, :] + h * self.ys.std

    def to_json(self):
        return {'kind': self.kind, 'na': self.na, 'nb': self.nb, 'hidden': list(self.hidden), 'seed': self.seed,
                'weights': [w.tolist() for w in self.weights], 'biases': [b.tolist() for b in self.biases],
                'ys': self.ys.to_json(), 'us': self.us.to_json()}


class GreyBox(Model):
    """Balance-equation model for the SteamGen variable layout (U: fuel, air, level_ref, load; Y: P, O2, level, steam).

    steam(t)  = a_s steam(t-1) + b_s P(t-1) load(t-1) + c_s P(t-1) + d_s load(t-1) + e_s   (valve flow ~ opening x pressure)
    P(t)      = P(t-1) + k_f fuel(t-d_p) - k_s steam(t-1) + c_p                            (drum energy storage)
    O2(t)     = a_o O2(t-1) + (1-a_o) clip(20.9 (1 - r fuel(t-d_o) / air(t-d_o)), 0, 20.9)  (combustion balance)
    level(t)  = a_l level(t-1) + b_l ref(t-d_l) + c_l (steam(t-1) - steam(t-2)) + e_l       (level loop with swell)
    """
    kind = 'grey_box'

    def __init__(self, params=None):
        self.params = params or {}
        self.order = 10

    def fit(self, y, u, lo, hi, validation=None):
        P, O, L, S = y[:, 0], y[:, 1], y[:, 2], y[:, 3]
        fuel, air, ref, load = u[:, 0], u[:, 1], u[:, 2], u[:, 3]
        t = np.arange(lo + self.order, hi)
        xs = np.column_stack([S[t - 1], P[t - 1] * load[t - 1], P[t - 1], load[t - 1], np.ones(len(t))])
        steam = np.linalg.lstsq(xs, S[t], rcond=None)[0]
        best = None
        for d in range(1, 9):
            xp = np.column_stack([fuel[t - d], -S[t - 1], np.ones(len(t))])
            coef, res, *_ = np.linalg.lstsq(xp, P[t] - P[t - 1], rcond=None)
            err = float(np.mean((xp @ coef - (P[t] - P[t - 1])) ** 2))
            if best is None or err < best[0]:
                best = (err, d, coef)
        _, dp, pressure = best
        best = None
        for d in range(1, 7):
            ratio = fuel[t - d] / np.maximum(air[t - d], 0.02)
            for r in np.linspace(0.6, 1.4, 41):
                target = np.clip(O2_AIR * (1 - r * ratio), 0, O2_AIR)
                # O2(t) - target = a (O2(t-1) - target): one-parameter least squares for a.
                prev = O[t - 1] - target
                a = float(np.clip(np.dot(prev, O[t] - target) / max(np.dot(prev, prev), 1e-9), 0, 0.99))
                err = float(np.mean((target + a * prev - O[t]) ** 2))
                if best is None or err < best[0]:
                    best = (err, d, float(r), a)
        _, do, ro, ao = best
        best = None
        for d in range(1, 9):
            xl = np.column_stack([L[t - 1], ref[t - d], S[t - 1] - S[t - 2], np.ones(len(t))])
            coef = np.linalg.lstsq(xl, L[t], rcond=None)[0]
            err = float(np.mean((xl @ coef - L[t]) ** 2))
            if best is None or err < best[0]:
                best = (err, d, coef)
        _, dl, level = best
        self.params = {'steam': steam.tolist(), 'pressure': pressure.tolist(), 'pressure_delay': dp,
                       'o2': {'ratio': ro, 'lag': ao, 'delay': do}, 'level': level.tolist(), 'level_delay': dl}
        return self

    def next(self, yh, uh):
        p = self.params
        P1, O1, L1, S1, S2 = yh[:, -1, 0], yh[:, -1, 1], yh[:, -1, 2], yh[:, -1, 3], yh[:, -2, 3]
        load1 = uh[:, -1, 3]
        a_s, b_s, c_s, d_s, e_s = p['steam']
        steam = a_s * S1 + b_s * P1 * load1 + c_s * P1 + d_s * load1 + e_s
        k_f, k_s, c_p = p['pressure']
        pressure = P1 + k_f * uh[:, -p['pressure_delay'], 0] - k_s * S1 + c_p
        o = p['o2']
        ratio = uh[:, -o['delay'], 0] / np.maximum(uh[:, -o['delay'], 1], 0.02)
        target = np.clip(O2_AIR * (1 - o['ratio'] * ratio), 0, O2_AIR)
        oxygen = target + o['lag'] * (O1 - target)
        a_l, b_l, c_l, e_l = p['level']
        level = a_l * L1 + b_l * uh[:, -p['level_delay'], 2] + c_l * (S1 - S2) + e_l
        return np.column_stack([pressure, oxygen, level, steam])

    def to_json(self):
        return {'kind': self.kind, 'params': self.params}


class Composite(Model):
    """Per output, the sub-model that predicted it best on the validation block."""
    kind = 'composite'

    def __init__(self, members, choice):
        self.members, self.choice = members, list(choice)
        self.order = max(m.order for m in members)

    def next(self, yh, uh):
        out = np.empty((yh.shape[0], yh.shape[2]))
        cache = {}
        for j, k in enumerate(self.choice):
            if k not in cache:
                m = self.members[k]
                cache[k] = m.next(yh[:, -m.order:, :], uh[:, -m.order:, :])
            out[:, j] = cache[k][:, j]
        return out

    def to_json(self):
        return {'kind': self.kind, 'choice': self.choice, 'members': [m.to_json() for m in self.members]}


def from_json(data):
    kind = data['kind']
    if kind == 'arx':
        return ARX(data['na'], data['nb'], np.array(data['theta']), Scaler(**data['ys']), Scaler(**data['us']))
    if kind == 'narx':
        return NARX(data['na'], data['nb'], data['hidden'], data['seed'], [np.array(w) for w in data['weights']],
                    [np.array(b) for b in data['biases']], Scaler(**data['ys']), Scaler(**data['us']))
    if kind == 'grey_box':
        return GreyBox(data['params'])
    if kind == 'persistence':
        return Persistence()
    if kind == 'composite':
        return Composite([from_json(m) for m in data['members']], data['choice'])
    raise ValueError('unknown model kind')


def simulate(model, y_past, u_seq):
    """Free-run from a single history: y_past (order, p), u_seq (order + H - 1, m) covering past and future inputs.

    Returns (H, p); u_seq[order - 1 + h] is the input applied at step h.
    """
    order = model.order
    H = u_seq.shape[0] - order + 1
    yh = np.array(y_past[-order:], dtype=float)[None]
    out = np.empty((H, yh.shape[2]))
    for h in range(H):
        nxt = model.next(yh, u_seq[None, h:h + order, :])
        out[h] = nxt[0]
        yh = np.concatenate([yh[:, 1:, :], nxt[:, None, :]], axis=1)
    return out


def simulate_batch(model, y_past, u_seqs):
    """simulate() for S input sequences at once from one shared history: u_seqs (S, order + H - 1, m) -> (S, H, p)."""
    order = model.order
    S, length, _ = u_seqs.shape
    H = length - order + 1
    yh = np.repeat(np.array(y_past[-order:], dtype=float)[None], S, axis=0)
    out = np.empty((S, H, yh.shape[2]))
    for h in range(H):
        nxt = model.next(yh, u_seqs[:, h:h + order, :])
        out[:, h] = nxt
        yh = np.concatenate([yh[:, 1:, :], nxt[:, None, :]], axis=1)
    return out


def multistep_rmse(model, y, u, lo, hi, horizon, stride=5, order=10):
    """Free-running H-step RMSE per lead time and output, from origins spaced `stride` apart in [lo, hi)."""
    origins = np.arange(lo + order, hi - horizon, stride)
    yh = y[origins[:, None] + np.arange(-model.order, 0)]
    errors = np.zeros((horizon, y.shape[1]))
    for h in range(horizon):
        uh = u[(origins + h)[:, None] + np.arange(-model.order, 0)]
        nxt = model.next(yh, uh)
        errors[h] = np.mean((nxt - y[origins + h]) ** 2, axis=0)
        yh = np.concatenate([yh[:, 1:, :], nxt[:, None, :]], axis=1)
    return np.sqrt(errors), len(origins)


def free_run_fit(model, y, u, lo, hi):
    """Simulate the whole block from its first history; NRMSE fit in % per output (100 = perfect, 0 = mean)."""
    order = model.order
    pred = simulate(model, y[lo:lo + order], u[lo:hi - 1])
    actual = y[lo + order:hi]
    pred = pred[:len(actual)]
    fit = 100 * (1 - np.linalg.norm(actual - pred, axis=0) / np.maximum(np.linalg.norm(actual - actual.mean(axis=0), axis=0), 1e-12))
    return fit, pred


def steady_gains(model, u0, step=0.05, settle=300, inputs=(0, 1)):
    """Change of each output after a step in each listed input, from a constant-input steady state."""
    order = model.order
    u0 = np.asarray(u0, dtype=float)
    seq = np.tile(u0, (order + settle - 1, 1))
    y0 = simulate(model, _initial(model, u0), seq)[-1]
    gains = {}
    for j in inputs:
        moved = u0.copy()
        moved[j] += step
        y1 = simulate(model, np.tile(y0, (order, 1)), np.tile(moved, (order + settle - 1, 1)))[-1]
        gains[j] = ((y1 - y0) / step).tolist()
    return y0.tolist(), gains


def _initial(model, u0, guess=None):
    """A consistent starting history: iterate the model at constant input from a plausible output."""
    guess = np.array([330.0, 4.0, 0.0, 15.0]) if guess is None else np.asarray(guess, dtype=float)
    hist = np.tile(guess, (model.order, 1))
    out = simulate(model, hist, np.tile(u0, (model.order + 600 - 1, 1)))
    return np.tile(out[-1], (model.order, 1))
