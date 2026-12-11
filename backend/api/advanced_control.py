"""Isolated causal observation/sequence-MPC experiment on the existing process.

This module is not a field controller. Nominal physics and observer settings are
frozen assumptions; no parameter fitting or industrial validation is implied.
The legacy engine is called for its single-move comparator, never modified.
"""
from copy import deepcopy
from pathlib import Path
import hashlib
import time

import numpy as np
from scipy.optimize import minimize

from . import engine, plant


ENGINE_VERSION = "observed-sequence-experiment-1.0"
BLOCK_LENGTHS = (2, 2, 4)
CONTROLLERS = ("blocked_mpc", "single_mpc", "pi")
SENSOR_PROFILES = {
    "nominal": {"pressure_std_bar": .015, "steam_std_tph": .12,
                "delay_steps": 0, "drop_probability": 0., "burst_missing_steps": []},
    "degraded": {"pressure_std_bar": .04, "steam_std_tph": .25,
                 "delay_steps": 1, "drop_probability": .12,
                 "burst_missing_steps": list(range(12, 18))},
}
SETTINGS = {
    "pressure_bounds_bar_abs": [8.5, 11.5], "load_bounds": [.12, 1.],
    "max_load_change_per_step": .14, "stale_after_steps": 3,
    "pressure_slack_weight": 300., "terminal_inventory_weight": 5.,
    "terminal_inventory_scale_mj": 1000., "slsqp_maxiter": 35,
    "slsqp_ftol": 1e-5,
    "observer_process_std_normalized": [.008, .008, .008, .003],
    "observer_initial_std_normalized": [.15, .15, .15, .03],
}


def _snapshot(state, loads, params):
    return {"loads": np.asarray(loads).tolist(),
            "boiler_energy_j": np.asarray(state["boiler_energy_j"]).tolist(),
            "header_mass_kg": float(state["header_mass_kg"]),
            "pressure_bar_abs": plant.pressure(state, params)}


def _stored_energy_mj(state, params):
    specific_u = params["steam_enthalpy_j_kg"] - params["steam_gas_constant_j_kg_k"] * params["steam_temperature_k"]
    return float((np.sum(state["boiler_energy_j"]) + state["header_mass_kg"] * specific_u) / 1e6)


def _pack(state):
    return np.r_[np.asarray(state["boiler_energy_j"]) / plant.energy_scale(), state["header_mass_kg"] / 5000.]


def _unpack(vector):
    return {"boiler_energy_j": np.maximum(np.asarray(vector[:3]), 0.) * plant.energy_scale(),
            "header_mass_kg": float(max(vector[3], .01) * 5000.)}


class MeasurementObserver:
    """Diagonal constrained observer with timestamp-aware fixed-lag correction.

    An interval steam measurement is an affine observation of END-interval
    boiler heat under the nominal first-order model. Delayed packets correct
    that timestamp, then replay only previously applied inputs to the present.
    The plant's true state and true response constants are not accepted here.
    """

    def __init__(self, initial_loads, initial_availability, sensor_profile="nominal"):
        self.params = plant.parameters(plant.PREDICTOR_PARAMETERS)
        self.sensor = deepcopy(SENSOR_PROFILES[sensor_profile])
        initial = plant.initial_state(initial_loads, self.params, initial_availability)
        self.estimates = {0: _pack(initial)}
        self.variances = {0: np.square(SETTINGS["observer_initial_std_normalized"])}
        self.inputs = {}
        self.last_sources = np.full(4, -1, dtype=int)
        self.current_step = 0
        self.accepted_packets = 0
        self.rejected_packets = 0

    def _predict(self, vector, variance, action, availability, demand):
        state, _ = plant.step(_unpack(vector), action, availability, demand, self.params, detailed=False)
        _, _, _, tau = plant.thermal_terms(action, availability, self.params)
        # A diagonal covariance approximation; header/boiler cross-covariance is
        # intentionally omitted, so this is not claimed to be a full EKF.
        decay = np.r_[np.exp(-self.params["step_seconds"] / tau), 1.]
        next_variance = variance * decay ** 2 + np.square(SETTINGS["observer_process_std_normalized"])
        return _pack(state), next_variance

    def advance(self, action, availability, observed_demand):
        k = self.current_step
        self.inputs[k] = (np.asarray(action).copy(), np.asarray(availability).copy(), float(observed_demand))
        self.estimates[k+1], self.variances[k+1] = self._predict(self.estimates[k], self.variances[k], *self.inputs[k])
        self.current_step += 1

    def update(self, packet):
        source = packet["source_step"]
        if (packet.get("quality") != "good" or not isinstance(source, int)
                or source < 0 or source > self.current_step
                or self.current_step-source > SETTINGS["stale_after_steps"]):
            self.rejected_packets += 1
            return False
        # This synthetic transport preserves packet order. Duplicate/older
        # sensor values must not be treated as new observations.
        if source <= int(self.last_sources[3]):
            self.rejected_packets += 1
            return False
        pressure = packet.get("pressure_bar_abs")
        if pressure is None or not np.isfinite(pressure) or not 2 <= pressure <= 14:
            self.rejected_packets += 1
            return False
        vector, variance = self.estimates[source].copy(), self.variances[source].copy()
        p = self.params
        mass_per_bar = p["header_effective_volume_m3"] * 1e5 / (p["steam_gas_constant_j_kg_k"] * p["steam_temperature_k"])
        observations = [(3, pressure * mass_per_bar / 5000., (self.sensor["pressure_std_bar"] * mass_per_bar / 5000.)**2)]
        steam = packet.get("steam_by_boiler_tph")
        if source > 0 and steam is not None:
            steam = np.asarray(steam, dtype=float)
            if steam.shape == (3,) and np.all(np.isfinite(steam)) and np.all(steam >= 0):
                action, availability, _ = self.inputs[source-1]
                _, _, useful, tau = plant.thermal_terms(action, availability, p)
                dt = p["step_seconds"]
                decay = np.exp(-dt/tau)
                energy_per_tph = dt * 1000 / 3600 * (p["steam_enthalpy_j_kg"]-p["feedwater_enthalpy_j_kg"])
                # y = H E_end + offset, derived from the integrated energy balance.
                h = (1-decay)/decay
                offset = useful * (dt - tau*(1-decay)/decay)
                heat_observation = (steam*energy_per_tph-offset)/h/plant.energy_scale()
                std = self.sensor["steam_std_tph"]*energy_per_tph/h/plant.energy_scale()
                observations.extend((i, heat_observation[i], std[i]**2) for i in range(3))
        for index, observed, noise_variance in observations:
            gain = variance[index] / max(variance[index] + noise_variance, 1e-12)
            vector[index] += gain*(observed-vector[index])
            variance[index] *= 1-gain
            self.last_sources[index] = source
        self.estimates[source] = _pack(_unpack(vector))
        self.variances[source] = variance
        for k in range(source, self.current_step):
            self.estimates[k+1], self.variances[k+1] = self._predict(self.estimates[k], self.variances[k], *self.inputs[k])
        self.accepted_packets += 1
        return True

    def state(self):
        return _unpack(self.estimates[self.current_step])

    def quality(self):
        ages = [self.current_step-int(x) if x >= 0 else None for x in self.last_sources]
        # The initial condition has a pressure sample; interval flows do not
        # exist until the first transition. Allow only the declared start grace.
        stale = any((age is None and self.current_step > SETTINGS["stale_after_steps"])
                    or (age is not None and age > SETTINGS["stale_after_steps"]) for age in ages)
        return {"quality": "stale" if stale else "estimated", "stale": stale,
                "source_age_steps": ages, "source_age_seconds": [None if a is None else a*60 for a in ages],
                "sensor_order": ["B1.steam", "B2.steam", "B3.steam", "header.pressure"],
                "accepted_packets": self.accepted_packets, "rejected_packets": self.rejected_packets}


class SyntheticSensors:
    """Seeded noise/drop schedule shared across controller comparisons."""

    def __init__(self, profile, seed, horizon):
        self.settings = deepcopy(SENSOR_PROFILES[profile])
        noise_seed, missing_seed = np.random.SeedSequence(seed).spawn(2)
        self.noise = np.random.default_rng(noise_seed).normal(size=(horizon+1, 4))
        self.missing = np.random.default_rng(missing_seed).random(horizon+1) < self.settings["drop_probability"]
        self.missing[0] = False
        self.pending = []

    def sample(self, source_step, pressure, steam=None):
        s = self.settings
        missing = bool(self.missing[source_step]) or source_step in s["burst_missing_steps"]
        packet = {"source_step": source_step,
                  "arrival_step": source_step + (s["delay_steps"] if source_step else 0),
                  "quality": "missing" if missing else "good",
                  "pressure_bar_abs": None if missing else float(pressure+self.noise[source_step, 3]*s["pressure_std_bar"]),
                  "steam_by_boiler_tph": None if missing or steam is None else np.maximum(0, np.asarray(steam)+self.noise[source_step, :3]*s["steam_std_tph"]).tolist()}
        self.pending.append(packet)

    def receive(self, now):
        delivered = [p for p in self.pending if p["arrival_step"] <= now]
        self.pending = [p for p in self.pending if p["arrival_step"] > now]
        return delivered


def _sequence_rollout(state, blocks, availability, forecast):
    current = plant.copy_state(state)
    outputs = []
    actions = np.repeat(np.asarray(blocks).reshape(3, 3), BLOCK_LENGTHS, axis=0)
    for action, demand in zip(actions, forecast):
        current, output = plant.step(current, action, availability, float(demand), plant.PREDICTOR_PARAMETERS, detailed=False)
        outputs.append(output)
    return outputs, current, actions


def blocked_mpc_action(state, previous, availability, forecast, strategy="balanced"):
    """Nine decision variables; positive pressure slack analytically eliminated.

    For each predicted p, the minimum nonnegative slack satisfying the soft
    bound is max(8.5-p,0), max(p-11.5,0). These are optimized through the exact
    quadratic penalty and returned explicitly, never presented as hard limits.
    """
    fw, tw, pw = engine.STRATEGIES[strategy]
    previous = np.asarray(previous)
    initial_energy = _stored_energy_mj(state, plant.PREDICTOR_PARAMETERS)
    cache = {}

    def evaluate(flat):
        key = np.asarray(flat).tobytes()
        if key not in cache:
            outputs, final, actions = _sequence_rollout(state, flat, availability, forecast)
            delivered = np.array([r["delivered"] for r in outputs])
            supply = np.array([r["supply"] for r in outputs])
            pressures = np.array([r["pressure"] for r in outputs])
            slack = np.c_[np.maximum(8.5-pressures, 0), np.maximum(pressures-11.5, 0)]
            inventory_delta = _stored_energy_mj(final, plant.PREDICTOR_PARAMETERS)-initial_energy
            fuel = np.mean([plant.fuel_rate(u, availability).sum() for u in actions])
            changes = np.diff(np.vstack([previous, actions]), axis=0)
            value = (tw*np.mean((delivered-forecast)**2) + .2*tw*np.mean((supply-forecast)**2)
                     + pw*np.mean((pressures-10)**2) + fw*fuel/70 + 7*np.sum(changes**2)
                     + SETTINGS["pressure_slack_weight"]*np.sum(slack**2)
                     + SETTINGS["terminal_inventory_weight"]*(inventory_delta/SETTINGS["terminal_inventory_scale_mj"])**2)
            cache[key] = (float(value), pressures, slack, inventory_delta, actions)
        return cache[key]

    def rate_margin(flat):
        blocks = np.asarray(flat).reshape(3, 3)
        changes = np.diff(np.vstack([previous, blocks]), axis=0)
        return np.r_[(.14-changes).ravel(), (.14+changes).ravel()]

    initial = np.tile(previous, 3)
    result = minimize(lambda x: evaluate(x)[0], initial, method="SLSQP", bounds=[(.12, 1.)]*9,
                      constraints=[{"type": "ineq", "fun": rate_margin}],
                      options={"maxiter": SETTINGS["slsqp_maxiter"], "ftol": SETTINGS["slsqp_ftol"]})
    finite = np.shape(result.x) == (9,) and np.all(np.isfinite(result.x))
    feasible = finite and np.min(rate_margin(result.x)) >= -1e-6 and np.min(result.x) >= .12-1e-6 and np.max(result.x) <= 1+1e-6
    success = bool(result.success and feasible)
    if success:
        # Remove floating-point bound tolerance from the physically applied move.
        action = np.clip(result.x[:3], np.maximum(.12, previous-.14), np.minimum(1., previous+.14))
        plan = np.asarray(result.x).reshape(3, 3)
        reason = None
    else:
        action = engine.dispatch(forecast[0]+(10-plant.pressure(state, plant.PREDICTOR_PARAMETERS))*3, previous, availability)
        plan = np.tile(action, (3, 1))
        reason = "solver_failed" if not result.success else "actuator_infeasible"
    value, pressures, slack, inventory_delta, actions = evaluate(plan.ravel())
    return action, {"solver_success": success, "solver_status": int(result.status),
                    "solver_iterations": int(getattr(result, "nit", 0)), "fallback_reason": reason,
                    "objective": value, "planned_loads": actions.tolist(), "block_lengths": list(BLOCK_LENGTHS),
                    "predicted_pressure_bar_abs": pressures.tolist(), "pressure_slack_bar": slack.tolist(),
                    "max_pressure_slack_bar": float(slack.max()), "terminal_inventory_delta_mj": float(inventory_delta)}


def run_controller(demand, availability, strategy="balanced", controller="blocked_mpc",
                   measurement_mode="estimated", sensor_profile="nominal", seed=42,
                   selected_loads=None, process_parameters=None, predictor="physics"):
    demand, availability = np.asarray(demand, dtype=float), np.asarray(availability, dtype=float)
    if (demand.ndim != 1 or len(demand) == 0 or availability.shape != (len(demand), 3)
            or not np.all(np.isfinite(demand)) or np.any(demand < 0)
            or not np.all(np.isfinite(availability)) or np.any(availability < 0) or np.any(availability > 1)):
        raise ValueError("Finite nonnegative demand and n x 3 availability in 0..1 are required")
    if controller not in CONTROLLERS or measurement_mode not in ("estimated", "ideal") or sensor_profile not in SENSOR_PROFILES:
        raise ValueError("Unknown controller, information mode or sensor profile")
    if strategy not in engine.STRATEGIES or predictor not in ("physics", "auto"):
        raise ValueError("Advanced experiment uses a fixed nominal physics predictor")
    params = plant.parameters(process_parameters)
    u = np.full(3, np.clip(demand[0]/plant.CAPACITY.sum(), .12, 1.)) if selected_loads is None else np.asarray(selected_loads, dtype=float).copy()
    if u.shape != (3,) or not np.all(np.isfinite(u)) or np.any(u < .12) or np.any(u > 1):
        raise ValueError("Three initial loads in 0.12..1.00 are required")
    state = plant.initial_state(u, params, availability[0])
    initial = _snapshot(state, u, params)
    initial_energy = _stored_energy_mj(state, params)
    observer = MeasurementObserver(u, availability[0], sensor_profile)
    sensors = SyntheticSensors(sensor_profile, seed, len(demand))
    sensors.sample(0, plant.pressure(state, params))
    rows, solve_ms, estimate_errors = [], [], []
    integral = 0.
    started = time.perf_counter()
    for t, d in enumerate(demand):
        received = sensors.receive(t)
        for packet in received:
            observer.update(packet)
        observed = observer.state()
        quality = observer.quality()
        # True state is used only in the explicitly labelled information-bound
        # comparator, and for offline error scoring AFTER selecting information.
        information = plant.copy_state(state) if measurement_mode == "ideal" else observed
        estimate_errors.append(np.r_[(np.asarray(observed["boiler_energy_j"])-state["boiler_energy_j"])/1e6,
                                     plant.pressure(observed, plant.PREDICTOR_PARAMETERS)-plant.pressure(state, params)])
        stale = measurement_mode == "estimated" and quality["stale"]
        slope = 0. if t < 3 else float(np.clip((demand[t]-demand[t-3])/3, -.4, .4))
        forecast = np.clip(d+slope*np.arange(8), 0, 110)
        diagnostic = {"solver_success": True, "fallback_reason": None, "max_pressure_slack_bar": None}
        solve_start = time.perf_counter()
        if stale:
            # Holding the last command is a reproducible degraded-mode policy,
            # not a certified safe action or replacement for plant interlocks.
            diagnostic.update(solver_success=False, fallback_reason="stale_measurement_hold")
        elif controller == "blocked_mpc":
            u, diagnostic = blocked_mpc_action(information, u, availability[t], forecast, strategy)
        elif controller == "single_mpc":
            u, success, _ = engine.mpc_action(information, u, availability[t], forecast, strategy, "physics")
            diagnostic.update(solver_success=bool(success), fallback_reason=None if success else "solver_failed")
        else:
            error = 10-plant.pressure(information, plant.PREDICTOR_PARAMETERS)
            gains = engine.PI_GAINS
            integral = float(np.clip(integral+error, -gains["integral_limit_bar_min"], gains["integral_limit_bar_min"]))
            u = engine.dispatch(d+gains["kp_tph_per_bar"]*error+gains["ki_tph_per_bar_min"]*integral, u, availability[t])
        solve_ms.append((time.perf_counter()-solve_start)*1000)
        observer.advance(u, availability[t], float(d))
        state, output = plant.step(state, u, availability[t], float(d), params)
        sensors.sample(t+1, output["pressure"], output["steam_by_boiler"])
        events = list(output["events"])
        if stale: events.append("measurement_stale")
        elif not diagnostic["solver_success"]: events.append("solver_fallback")
        machines = [{"id": f"B{i+1}", "name": engine.NAMES[i], "load": float(u[i]), "control": float(u[i]),
                     "steam": float(output["steam_by_boiler"][i]), "fuel": float(output["fuel_by_boiler"][i]),
                     "efficiency": float(output["efficiency_by_boiler"][i]), "pressure": output["pressure"],
                     "available": float(availability[t, i]), "stored_heat_mj": float(state["boiler_energy_j"][i]/1e6)} for i in range(3)]
        rows.append({"t": t, "minute": t+1, "demand": float(d),
                     **{key: output[key] for key in ("supply", "delivered", "unserved", "pressure", "fuel", "efficiency", "status", "balance")},
                     "events": events, "boilers": machines, "control_diagnostics": diagnostic,
                     "measurement": {**quality, "received_packets": received,
                                     "information_used": "true_state_ideal_comparator" if measurement_mode == "ideal" else "measurement_observer",
                                     "control_state_step": t, "output_state_step": t+1},
                     "observer": {"pressure_bar_abs": plant.pressure(observed, plant.PREDICTOR_PARAMETERS),
                                  "boiler_storage_mj": (np.asarray(observed["boiler_energy_j"])/1e6).tolist(),
                                  "header_mass_kg": observed["header_mass_kg"]}})
    pressure = np.array([r["pressure"] for r in rows])
    errors = np.array([r["delivered"]-r["demand"] for r in rows])
    controls = np.array([initial["loads"]]+[[b["control"] for b in r["boilers"]] for r in rows])
    estimate_errors = np.asarray(estimate_errors)
    final_energy = _stored_energy_mj(state, params)
    kpis = {"fuel_kg": float(sum(r["fuel"] for r in rows)/60), "steam_t": float(sum(r["supply"] for r in rows)/60),
            "delivered_t": float(sum(r["delivered"] for r in rows)/60), "demand_t": float(demand.sum()/60),
            "unserved_t": float(sum(r["unserved"] for r in rows)/60), "tracking_mae": float(np.mean(abs(errors))),
            "tracking_rmse": float(np.sqrt(np.mean(errors**2))),
            "production_tracking_mae": float(np.mean([abs(r["supply"]-r["demand"]) for r in rows])),
            "pressure_min": float(pressure.min()), "pressure_max": float(pressure.max()),
            "constraint_violations": int(np.sum((pressure < 8.5)|(pressure > 11.5))),
            "pressure_violation_integral_bar_min": float(np.sum(np.maximum(8.5-pressure, 0)+np.maximum(pressure-11.5, 0))),
            "max_predicted_pressure_slack_bar": max((r["control_diagnostics"]["max_pressure_slack_bar"] or 0.) for r in rows) if controller == "blocked_mpc" else None,
            "model_invalid_steps": sum(r["status"] == "model_invalid" for r in rows),
            "capacity_shortfall_steps": sum("demand_over_capacity" in r["events"] for r in rows),
            "vented_kg": float(sum(r["balance"]["vented_kg"] for r in rows)),
            "mass_balance_max_abs_kg": float(max(abs(r["balance"]["mass_residual_kg"]) for r in rows)),
            "energy_balance_max_abs_mj": float(max(abs(r["balance"]["energy_residual_mj"]) for r in rows)),
            "header_heat_exchange_mj": float(sum(r["balance"]["header_heat_exchange_mj"] for r in rows)),
            "mean_efficiency": float(np.mean([r["efficiency"] for r in rows])),
            "computation_ms": (time.perf_counter()-started)*1000,
            "action_computation_p95_ms": float(np.percentile(solve_ms, 95)), "action_computation_max_ms": float(max(solve_ms)),
            "solver_fallbacks": sum(r["control_diagnostics"]["fallback_reason"] in ("solver_failed", "actuator_infeasible") for r in rows),
            "measurement_fallback_steps": sum("measurement_stale" in r["events"] for r in rows),
            "predictor_fallback_steps": 0, "predictor_guard_steps": 0, "actual_predictor": "physics" if controller != "pi" else None,
            "artifact_load_fallback": False, "control_total_variation": float(np.abs(np.diff(controls, axis=0)).sum()),
            "max_control_step": float(np.abs(np.diff(controls, axis=0)).max()),
            "observer_pressure_mae_bar": float(np.mean(abs(estimate_errors[:, 3]))),
            "observer_storage_mae_mj": np.mean(abs(estimate_errors[:, :3]), axis=0).tolist(),
            "observer_storage_rmse_mj": np.sqrt(np.mean(estimate_errors[:, :3]**2, axis=0)).tolist(),
            "initial_state": initial, "final_state": _snapshot(state, u, params),
            "initial_stored_energy_mj": initial_energy, "final_stored_energy_mj": final_energy,
            "stored_energy_change_mj": final_energy-initial_energy}
    return rows, kpis


def metadata():
    return {"engine_version": ENGINE_VERSION, "data_kind": "synthetic_same_process",
            "predictor": "fixed_nominal_physics", "block_lengths": list(BLOCK_LENGTHS),
            "settings": deepcopy(SETTINGS), "sensor_profiles": deepcopy(SENSOR_PROFILES),
            "nominal_predictor_parameters": plant.parameters(plant.PREDICTOR_PARAMETERS), "pi_gains": deepcopy(engine.PI_GAINS),
            "code_sha256": {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                            for name in ("advanced_control.py", "engine.py", "plant.py")},
            "limitations": [
                "Same-family synthetic plant and nominal observer; no independent industrial validation or savings claim.",
                "Pressure and per-boiler interval steam are measured with stated synthetic noise; boiler stored heat is never passed to estimated control.",
                "Current demand and current available capacity are assumed observed without noise; future demand/outages are hidden.",
                "Observer diagonal covariance omits cross-correlations; constraints project negative storage, without a safety guarantee.",
                "Ideal mode supplies true state as an information-rich comparator, not a mathematically guaranteed performance bound.",
                "Legacy single-move MPC and PI settings are frozen; sequence MPC additionally changes move penalty and terminal inventory cost. This is not a pure move-blocking ablation or globally tuned comparison.",
                "Stale measurements hold the previous command and freeze PI integration; solver failure uses economic dispatch. Neither fallback is a protection system.",
                "Time step and sensor delays are minutes; computational timings are local batch timings, not real-time guarantees."]}


def simulate(configuration=None):
    raw = configuration or {}
    config = engine.validate_configuration(raw)
    if config["predictor"] not in ("auto", "physics"):
        raise ValueError("estimated_sequence requires predictor='physics' or 'auto'; learned legacy models are not used")
    if config["horizon"] > 120:
        raise ValueError("Advanced experimental mode supports at most 120 one-minute steps")
    sensor_profile = raw.get("sensor_profile", "nominal")
    if sensor_profile not in SENSOR_PROFILES:
        raise ValueError("sensor_profile must be nominal or degraded")
    config.update(controller_mode="estimated_sequence", sensor_profile=sensor_profile)
    demand, availability = engine.scenario_profile(config)
    shared = {"strategy": config["strategy"], "measurement_mode": "estimated", "sensor_profile": sensor_profile,
              "seed": config["seed"], "selected_loads": config["selected_loads"]}
    rows, kpis = run_controller(demand, availability, controller="blocked_mpc", **shared)
    baseline_rows, baseline_kpis = run_controller(demand, availability, controller="pi", **shared)
    _, provenance = engine.cogen_boundary()
    selected = {"requested": config["predictor"], "actual": "physics", "fallback": False,
                "fallback_reason": None, "artifact_sha256": None, "report_sha256": None,
                "data_kind": "synthetic_same_process", "ann_in_control": False}
    experiment = metadata()
    return {"experiment_id": None, "configuration": config, "engine_version": ENGINE_VERSION,
            "metadata": {"kind": "synthetic_observer_control_experiment", "engine_version": ENGINE_VERSION,
                         "controller": "three_block_observed_mpc", "ann_in_control": False, "predictor": selected,
                         "response_model": "boiler_heat_storage_isothermal_steam_mass_inventory", "control_horizon_min": 8,
                         "move_blocking": [2, 2, 4], "measurement_mode": "estimated", "sensor_profile": sensor_profile,
                         "demand_forecast": "observed-demand bounded linear extrapolation; no future scenario access",
                         "demand_boundary": {**provenance, "user_demand_scale": config["demand_scale"]},
                         "units": engine.UNITS, "pressure_basis": "absolute", "pressure_bounds_bar": [8.5, 11.5],
                         "constraint_policy": "hard action/rate bounds; explicit soft pressure slack; no safety-controller claim",
                         "assumptions": plant.assumptions()+experiment["limitations"],
                         "parameters": {"plant": plant.parameters(), "nominal_predictor": experiment["nominal_predictor_parameters"],
                                        "strategy_weights": list(engine.STRATEGIES[config["strategy"]]), "pi": engine.PI_GAINS,
                                        "actuator_bounds": [.12, 1.], "max_load_change_per_min": .14},
                         "code_sha256": experiment["code_sha256"], "advanced_control": experiment,
                         "selection_context": config["selection_context"],
                         "initial_allocation_scope": "Identical initial loads and true inventory; observers independently initialize from nominal parameters.",
                         "comparison_policy": "Same plant, boundary, initial condition, measurement schedule, noise draws and actuator bounds. Frozen settings; no best-controller preselection."},
            "timesteps": rows, "boilers": [{"id": f"B{i+1}", "name": engine.NAMES[i], "capacity": float(plant.CAPACITY[i]),
                                             "min_load": .12, "max_load": 1., "time_constant": float(engine.PLANT_TAU[i]),
                                             "efficiency_peak": float(plant.PEAK[i])} for i in range(3)],
            "kpis": kpis, "baseline": {"strategy": "economic_dispatch_pi_observed", "timesteps": baseline_rows, "kpis": baseline_kpis},
            "status": "model_invalid" if kpis["model_invalid_steps"] else "outside_operating_range" if kpis["constraint_violations"] else "constrained" if kpis["unserved_t"] > 1e-6 else "normal",
            "comparison": {"fuel_saving_pct": 100*(1-kpis["fuel_kg"]/baseline_kpis["fuel_kg"]),
                           "tracking_improvement_pct": 100*(1-kpis["tracking_mae"]/baseline_kpis["tracking_mae"]) if baseline_kpis["tracking_mae"] > 1e-9 else None,
                           "steam_difference_t": kpis["steam_t"]-baseline_kpis["steam_t"],
                           "delivered_difference_t": kpis["delivered_t"]-baseline_kpis["delivered_t"], "not_real_plant_savings": True}}
