"""Model-mismatch watchdog for the data-driven MPC (2026-11-08).

The MPC keeps its own model driven by the applied inputs; the gap between measurement and that
model (the 'disturbance' it holds over the horizon) changes slowly when the model fits the plant.
When the plant reacts later or stronger than the model, the gap jumps from step to step. The
watchdog tracks an EWMA of the squared step-to-step change of that gap, normalised by the
measurement noise, for pressure and O2. If it stays above a threshold calibrated on the tuning
plants for `hold` consecutive steps, control passes to the PI baseline with a bumpless transfer and
stays there (latched) until an operator resets it. The switch is recorded with its step.

Simulation on a public benchmark only; nothing is written to a control system.
"""
import numpy as np

from . import mpc

WATCH = (mpc.P, mpc.O2)
ALPHA = 0.1      # EWMA weight of the newest mismatch sample
HOLD = 5         # consecutive steps above threshold before the fallback
MARGIN = 1.5     # threshold = margin x largest statistic seen on the tuning plants


class Supervised:
    name = 'mpc_supervised'

    def __init__(self, mpc_controller, pi_controller, threshold, alpha=ALPHA, hold=HOLD):
        self.mpc, self.pi = mpc_controller, pi_controller
        self.threshold, self.alpha, self.hold = float(threshold), alpha, hold

    def reset(self, u0, y0):
        self.mpc.reset(u0, y0)
        self.pi.reset(u0, y0)
        self.statistic, self.previous, self.count = None, None, 0
        self.fallback_step, self.peak = None, 0.0

    def _watch(self, k, y, u_prev, sp):
        gap = np.asarray(y, dtype=float)[list(WATCH)] - self.mpc.y_model[-1][list(WATCH)]
        if self.previous is not None:
            change = (gap - self.previous) / (np.asarray(mpc.NOISE)[list(WATCH)] * np.sqrt(2))
            sample = float(np.mean(change ** 2))
            self.statistic = sample if self.statistic is None else self.alpha * sample + (1 - self.alpha) * self.statistic
            self.peak = max(self.peak, self.statistic)
            self.count = self.count + 1 if self.statistic > self.threshold else 0
            if self.count >= self.hold:
                self.fallback_step = k
                self._bumpless(y, u_prev, sp)
        self.previous = gap

    def _bumpless(self, y, u_prev, sp):
        """Start the PI exactly at the inputs in use: integrators set so that the first PI output equals u_prev."""
        pi = self.pi
        e_p, e_o = sp['pressure'] - y[mpc.P], sp['o2'] - y[mpc.O2]
        pi.fuel_bias, pi.i_p = u_prev[mpc.FUEL], -e_p * pi.ti_p
        pi.trim_bias, pi.i_o = u_prev[mpc.AIR] - pi.ratio * u_prev[mpc.FUEL], -e_o * pi.ti_o

    def act(self, k, y, u_prev, sp, plan_load):
        if self.fallback_step is None:
            self._watch(k, y, u_prev, sp)
        if self.fallback_step is not None:
            return self.pi.act(k, y, u_prev, sp, plan_load)
        return self.mpc.act(k, y, u_prev, sp, plan_load)

    def applied(self, u):
        # The MPC's model keeps following the applied inputs so the watchdog statistic stays meaningful.
        self.mpc.applied(u)


def calibrate(model, settings, pi_gains, plants, sc, seeds=(7, 8, 9), margin=MARGIN):
    """Threshold from runs on the tuning plants only: margin x the largest watchdog statistic seen there."""
    peak = 0.0
    for plant, start in mpc._starts(plants, sc):
        for seed in seeds:
            watcher = Supervised(mpc.MPC(model, settings), mpc.PI(**pi_gains), np.inf)
            mpc.closed_loop(plant, watcher, sc, seed=seed, start=start)
            peak = max(peak, watcher.peak)
    return margin * peak, peak
