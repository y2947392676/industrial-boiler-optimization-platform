"""Model predictive control of drum pressure and flue-gas oxygen with an identified model.

Manipulated: fuel, air (0-1, with a rate limit). Measured disturbance: load.
Controlled: drum pressure (setpoint) and excess O2 (setpoint, with a soft lower
limit against incomplete combustion). The controller keeps its own copy of the
model driven by the applied inputs (internal-model structure); the difference
between measurement and model is held over the horizon, which removes steady
offset when the plant and the model differ.

The baseline is the usual practice: pressure PI on fuel, air on a fixed
air/fuel ratio with an O2-trim PI. Both act on the same surrogate plant with
the same actuator limits and measurement noise. The surrogate plant is another
identified model of the same benchmark, never the controller's own model.
Results are simulation on a public benchmark, not plant results, and nothing
is written to a control system.
"""
import time

import numpy as np
from scipy.optimize import minimize

from . import sysid

FUEL, AIR, REF, LOAD = range(4)
P, O2, LEVEL, STEAM = range(4)
U_BOUNDS = (0.0, 1.0)
RATE = 0.03          # largest change of fuel or air per 3 s step (both controllers)
O2_MIN = 1.0         # soft lower limit, % O2
NOISE = (0.3, 0.08, 0.05, 0.05)  # measurement noise standard deviation per output
SETTINGS = {'blocks': (2, 3, 5, 10), 'w_pressure': 1.0, 'w_o2': 0.6, 'w_low_o2': 20.0, 'w_move': 0.02, 'w_fuel': 0.0,
            'pressure_scale': 5.0, 'o2_scale': 1.0, 'sqp_iterations': 2}


def scenario(kind='test', steps=600):
    """Load, setpoint and O2 setpoint profiles for one closed-loop run (3 s per step)."""
    t = np.arange(steps)
    if kind == 'test':
        load = np.where(t < 60, 0.005, np.where(t < 360, 0.015, -0.005))
        pressure = np.where(t < 240, 330.0, 340.0)
        oxygen = np.where(t < 480, 3.0, 2.5)
    elif kind == 'tuning':
        load = np.where(t < 100, 0.005, np.where(t < 400, -0.005, 0.012))
        pressure = np.where(t < 250, 330.0, 322.0)
        oxygen = np.where(t < 450, 3.0, 3.5)
    else:
        raise ValueError('unknown scenario')
    return {'kind': kind, 'steps': steps, 'dt_s': 3.0, 'load': load.astype(float), 'pressure_sp': pressure.astype(float),
            'o2_sp': oxygen.astype(float), 'level_ref': 0.0}


def operating_point(model, pressure=330.0, oxygen=3.0, load=0.005):
    """Constant fuel and air that hold the model at the requested pressure and O2 (Newton on steady state)."""
    u = np.array([0.5, 0.65, 0.0, load])
    for _ in range(12):
        y0 = sysid._initial(model, u)[-1]
        error = np.array([y0[P] - pressure, y0[O2] - oxygen])
        if np.all(np.abs(error) < [0.05, 0.01]):
            break
        jac = np.zeros((2, 2))
        for j, k in enumerate((FUEL, AIR)):
            moved = u.copy()
            moved[k] += 0.01
            y1 = sysid._initial(model, moved)[-1]
            jac[:, j] = [(y1[P] - y0[P]) / 0.01, (y1[O2] - y0[O2]) / 0.01]
        u[[FUEL, AIR]] = np.clip(u[[FUEL, AIR]] - np.linalg.lstsq(jac, error, rcond=None)[0], 0.05, 0.95)
    return u, sysid._initial(model, u)


class Perturbed(sysid.Model):
    """A plant that differs from an identified model in a stated way: fuel and air act later and stronger.

    fuel_eff(t) = f0 + gain (fuel(t - delay) - f0), likewise for air, with f0, a0 the nominal operating inputs.
    Used as a robustness test plant: the controller is not told about the change.
    """
    kind = 'perturbed'

    def __init__(self, base, nominal, fuel_gain=1.3, air_gain=1.0, delay=2):
        self.base, self.nominal = base, np.asarray(nominal, dtype=float)
        self.fuel_gain, self.air_gain, self.delay = fuel_gain, air_gain, int(delay)
        self.order = base.order + self.delay

    def next(self, yh, uh):
        shifted = uh[:, :uh.shape[1] - self.delay, :].copy() if self.delay else uh.copy()
        if self.delay:
            shifted[:, :, [REF, LOAD]] = uh[:, self.delay:, [REF, LOAD]]
        for k, gain in ((FUEL, self.fuel_gain), (AIR, self.air_gain)):
            shifted[:, :, k] = self.nominal[k] + gain * (shifted[:, :, k] - self.nominal[k])
        order = self.base.order
        return self.base.next(yh[:, -order:, :], shifted[:, -order:, :])


class PI:
    name = 'pi_ratio_o2_trim'

    def __init__(self, kp_p, ti_p, ratio, kp_o, ti_o, dt=3.0):
        self.kp_p, self.ti_p, self.ratio, self.kp_o, self.ti_o, self.dt = kp_p, ti_p, ratio, kp_o, ti_o, dt

    def reset(self, u0, y0):
        self.fuel_bias, self.trim_bias = u0[FUEL], u0[AIR] - self.ratio * u0[FUEL]
        self.i_p = self.i_o = 0.0

    def act(self, k, y, u_prev, sp, plan_load):
        e_p = sp['pressure'] - y[P]
        fuel = self.fuel_bias + self.kp_p * (e_p + self.i_p / self.ti_p)
        if U_BOUNDS[0] < fuel < U_BOUNDS[1]:  # conditional integration (anti-windup)
            self.i_p += e_p * self.dt
        e_o = sp['o2'] - y[O2]
        trim = self.trim_bias + self.kp_o * (e_o + self.i_o / self.ti_o)
        air = self.ratio * np.clip(fuel, *U_BOUNDS) + trim
        if U_BOUNDS[0] < air < U_BOUNDS[1]:
            self.i_o += e_o * self.dt
        return np.array([fuel, air]), {}


class MPC:
    name = 'mpc'

    def __init__(self, model, settings=None, label='data_driven'):
        self.model, self.s, self.label = model, {**SETTINGS, **(settings or {})}, label
        self.blocks = np.array(self.s['blocks'])
        self.H = int(self.blocks.sum())
        self.expand = np.repeat(np.arange(len(self.blocks)), self.blocks)

    def reset(self, u0, y0):
        order = self.model.order
        self.y_model = np.tile(np.asarray(y0[-1], dtype=float), (order, 1))
        self.u_hist = np.tile(np.asarray(u0, dtype=float), (order, 1))
        self.plan = np.tile(u0[[FUEL, AIR]], (len(self.blocks), 1))
        self.solve_ms = []

    def _predict(self, plans, base_u):
        """Predicted outputs for several candidate plans at once: plans (S, n) -> (S, H, p)."""
        plans = np.atleast_2d(plans)
        seqs = np.empty((len(plans), self.model.order - 1 + self.H, base_u.size))
        seqs[:, :self.model.order - 1] = self.u_hist[1:]
        seqs[:, self.model.order - 1:] = base_u
        seqs[:, self.model.order - 1:, [FUEL, AIR]] = plans.reshape(len(plans), len(self.blocks), 2)[:, self.expand]
        return sysid.simulate_batch(self.model, self.y_model, seqs)

    def act(self, k, y, u_prev, sp, plan_load):
        started = time.perf_counter()
        s = self.s
        disturbance = np.asarray(y) - self.y_model[-1]  # held constant over the horizon
        base_u = np.array([u_prev[FUEL], u_prev[AIR], u_prev[REF], plan_load])
        v0 = np.vstack([self.plan[1:], self.plan[-1:]]).ravel()
        lo, hi = U_BOUNDS
        n = v0.size
        # Rate limits between consecutive blocks and from the last applied input.
        rows = []
        for b in range(len(self.blocks)):
            for j in range(2):
                row = np.zeros(n)
                row[2 * b + j] = 1
                if b:
                    row[2 * (b - 1) + j] = -1
                rows.append(row)
        A = np.array(rows)
        offset = np.r_[[u_prev[FUEL], u_prev[AIR]], np.zeros(n - 2)]
        cons = [{'type': 'ineq', 'fun': lambda v: RATE - (A @ v - offset), 'jac': lambda v: -A},
                {'type': 'ineq', 'fun': lambda v: RATE + (A @ v - offset), 'jac': lambda v: A}]
        target = np.column_stack([np.full(self.H, sp['pressure']), np.full(self.H, sp['o2'])])
        scale = np.array([s['pressure_scale'], s['o2_scale']])
        weight = np.array([s['w_pressure'], s['w_o2']])
        v = v0.copy()
        for _ in range(s['sqp_iterations']):
            # Finite-difference linearization around the current plan, all candidates in one batch.
            pred = self._predict(np.vstack([v, v + 0.01 * np.eye(n)]), base_u)[:, :, [P, O2]]
            base = pred[0] + disturbance[[P, O2]]
            jac = np.moveaxis((pred[1:] - pred[0]) / 0.01, 0, -1)
            anchor = v.copy()

            def cost(z):
                pred = base + jac @ (z - anchor)
                err = (pred - target) / scale
                low = np.maximum(O2_MIN - pred[:, 1], 0)
                moves = (A @ z - offset) / RATE
                value = np.sum(weight * err ** 2) + s['w_low_o2'] * np.sum(low ** 2) + s['w_move'] * np.sum(moves ** 2) \
                    + s['w_fuel'] * np.sum(self.blocks * z.reshape(-1, 2)[:, 0])
                grad = 2 * np.einsum('hk,hkc->c', weight * err / scale, jac) \
                    - 2 * s['w_low_o2'] * np.einsum('h,hc->c', low, jac[:, 1, :]) + 2 * s['w_move'] * (A.T @ moves) / RATE
                grad[0::2] += s['w_fuel'] * self.blocks
                return value, grad
            result = minimize(cost, v, jac=True, method='SLSQP', bounds=[(lo, hi)] * n, constraints=cons,
                              options={'maxiter': 60, 'ftol': 1e-9})
            v = np.clip(result.x, lo, hi)
        self.plan = v.reshape(len(self.blocks), 2)
        self.solve_ms.append((time.perf_counter() - started) * 1000)
        return self.plan[0].copy(), {'predicted': None}

    def applied(self, u):
        """Advance the internal model with the input actually applied."""
        self.u_hist = np.vstack([self.u_hist[1:], u])
        nxt = self.model.next(self.y_model[None], self.u_hist[None])[0]
        self.y_model = np.vstack([self.y_model[1:], nxt])


def closed_loop(plant, controller, sc, seed=7, start=None):
    """Run one scenario; returns trajectories and KPIs. Actuator limits are applied to every controller alike."""
    rng = np.random.default_rng(seed)
    u0, y_hist = start if start is not None else operating_point(plant, sc['pressure_sp'][0], sc['o2_sp'][0], sc['load'][0])
    order = plant.order
    u0 = u0.copy()
    u0[LOAD] = sc['load'][0]
    u_hist = np.tile(u0, (order, 1))
    y_hist = np.array(y_hist[-order:])
    controller.reset(u0, y_hist)
    ys, us, saturations = [], [], 0
    u_prev = u0.copy()
    for k in range(sc['steps']):
        measured = y_hist[-1] + rng.normal(0, NOISE)
        sp = {'pressure': sc['pressure_sp'][k], 'o2': sc['o2_sp'][k]}
        request, _ = controller.act(k, measured, u_prev, sp, sc['load'][k])
        limited = np.clip(request, u_prev[[FUEL, AIR]] - RATE, u_prev[[FUEL, AIR]] + RATE)
        limited = np.clip(limited, *U_BOUNDS)
        saturations += int(np.any(np.abs(limited - request) > 1e-6))
        u = np.array([limited[0], limited[1], sc['level_ref'], sc['load'][k]])
        if hasattr(controller, 'applied'):
            controller.applied(u)
        u_hist = np.vstack([u_hist[1:], u])
        nxt = plant.next(y_hist[None], u_hist[None])[0]
        nxt[O2] = np.clip(nxt[O2], 0.0, sysid.O2_AIR)
        y_hist = np.vstack([y_hist[1:], nxt])
        ys.append(measured)
        us.append(u)
        u_prev = u
    ys, us = np.array(ys), np.array(us)
    e_p = ys[:, P] - sc['pressure_sp']
    e_o = ys[:, O2] - sc['o2_sp']
    kpis = {'pressure_rmse_psi': float(np.sqrt(np.mean(e_p ** 2))), 'pressure_iae_psi_s': float(np.sum(np.abs(e_p)) * sc['dt_s']),
            'pressure_max_dev_psi': float(np.max(np.abs(e_p))), 'o2_rmse_pct': float(np.sqrt(np.mean(e_o ** 2))),
            'o2_below_min_s': float(np.sum(ys[:, O2] < O2_MIN) * sc['dt_s']), 'fuel_mean': float(np.mean(us[:, FUEL])),
            'input_travel': float(np.sum(np.abs(np.diff(us[:, [FUEL, AIR]], axis=0)))),
            'limited_steps': saturations}
    if isinstance(controller, MPC):
        kpis['solve_ms_median'] = float(np.median(controller.solve_ms))
        kpis['solve_ms_p95'] = float(np.percentile(controller.solve_ms, 95))
    return {'kpis': kpis, 'y': ys, 'u': us}


PI_GRID = {'kp_p': [0.005, 0.01, 0.02, 0.04, 0.08], 'ti_p': [5.0, 15.0, 40.0], 'kp_o': [0.005, 0.01, 0.02, 0.04], 'ti_o': [3.0, 10.0, 30.0]}
MPC_GRID = {'w_o2': [0.3, 0.6, 1.2], 'w_move': [0.02, 0.08, 0.3]}


def _starts(plants, sc):
    """Each plant with its own steady starting point at the scenario's first setpoints."""
    return [(plant, operating_point(plant, sc['pressure_sp'][0], sc['o2_sp'][0], sc['load'][0])) for plant in plants]


def tune_pi(plants, sc, grid=None):
    """Grid search of PI gains on the tuning scenario, mean score over the tuning plants (nominal and perturbed)."""
    grid = grid or PI_GRID
    starts = _starts(plants, sc)
    u0 = starts[0][1][0]
    ratio = float(u0[AIR] / u0[FUEL])
    best = None
    for kp_p in grid['kp_p']:
        for ti_p in grid['ti_p']:
            for kp_o in grid['kp_o']:
                for ti_o in grid['ti_o']:
                    gains = {'kp_p': kp_p, 'ti_p': ti_p, 'ratio': ratio, 'kp_o': kp_o, 'ti_o': ti_o}
                    score = float(np.mean([objective(closed_loop(plant, PI(**gains), sc, start=start)['kpis']) for plant, start in starts]))
                    if best is None or score < best[0]:
                        best = (score, gains)
    return best[1], best[0]


def tune_mpc(model, plants, sc, grid=None):
    """Same procedure for the MPC weights; the controller always predicts with `model`."""
    grid = grid or MPC_GRID
    starts = _starts(plants, sc)
    best = None
    for w_o2 in grid['w_o2']:
        for w_move in grid['w_move']:
            settings = {'w_o2': w_o2, 'w_move': w_move}
            score = float(np.mean([objective(closed_loop(plant, MPC(model, settings), sc, start=start)['kpis']) for plant, start in starts]))
            if best is None or score < best[0]:
                best = (score, settings)
    return best[1], best[0]


def objective(kpis):
    """Single score used to tune both controllers: weighted pressure and O2 tracking plus low-O2 time."""
    return (kpis['pressure_rmse_psi'] / SETTINGS['pressure_scale']) ** 2 + SETTINGS['w_o2'] * kpis['o2_rmse_pct'] ** 2 \
        + 0.01 * kpis['o2_below_min_s']
