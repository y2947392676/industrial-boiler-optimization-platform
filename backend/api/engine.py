"""Conservative teaching station and causal, comparable control experiments.

The process assumptions and balances live in plant.py. Optional small learned
predictors use that same synthetic object; historical benchmark models remain
separate. No simulation result is evidence of industrial savings.
"""
import time
import hashlib
import json
from pathlib import Path
from datetime import datetime, timedelta
from functools import lru_cache
import numpy as np
from scipy.optimize import minimize, differential_evolution
from . import data, plant, predictors
from .predictors import predictor_info, control_model_report

CAPACITY = np.array([24.0, 21.0, 18.0])
PEAK = np.array([0.925, 0.902, 0.875])
PLANT_TAU = np.array([4.4, 6.3, 5.0])
PREDICTOR_TAU = np.array([3.8, 5.5, 4.3])
NAMES = ["Boiler 01", "Boiler 02", "Boiler 03"]
UNITS = {"time": "min", "demand": "t/h", "steam": "t/h", "supply": "t/h", "delivered": "t/h", "unserved": "t/h", "pressure": "bar absolute", "fuel": "kg/h", "efficiency": "fraction", "load": "fraction", "fuel_kg": "kg", "steam_t": "t", "delivered_t": "t", "unserved_t": "t"}
STRATEGIES = {"balanced": (1.0, 3.0, 34.0), "economy": (3.0, 2.4, 28.0), "tracking": (0.35, 8.0, 55.0)}
ENGINE_VERSION = plant.ENGINE_VERSION
PI_GAINS = {"kp_tph_per_bar": 3., "ki_tph_per_bar_min": .2, "integral_limit_bar_min": 12.}
# Baseline PI for the standard comparison (2026-10-14). Gains and setpoint were grid-searched on
# demand scales 0.9 and 1.1 (all three scenarios) with the same cost used for the MPC, then judged
# on scale 1.0. A stronger baseline makes the comparison stricter. advanced_control keeps PI_GAINS.
PI_BASELINE = {"kp_tph_per_bar": 12., "ki_tph_per_bar_min": .8, "integral_limit_bar_min": 12., "setpoint_bar_abs": 10.4}
# Economic blocked MPC (2026-10-14). Delivery falls short only when header pressure is below
# nominal (plant.step), so the controller keeps a pressure reserve and prices fuel and undelivered
# steam directly. Weights were tuned on the same demand scales as PI_BASELINE.
CONTROLLER_VERSION = "economic-blocked-mpc-1.0"
MPC_BLOCKS = (2, 2, 4)
MPC_SETTINGS = {
    "balanced": {"unserved_kg_fuel_per_t": 500., "reserve_bar_abs": 10.8, "reserve_weight": 1500., "soft_high_bar_abs": 11.3,
                 "soft_high_weight": 200., "bound_weight": 3000., "move_weight": 10.},
    "economy": {"unserved_kg_fuel_per_t": 250., "reserve_bar_abs": 10.5, "reserve_weight": 1500., "soft_high_bar_abs": 11.3,
                "soft_high_weight": 200., "bound_weight": 3000., "move_weight": 10.},
    "tracking": {"unserved_kg_fuel_per_t": 1000., "reserve_bar_abs": 10.8, "reserve_weight": 1500., "soft_high_bar_abs": 11.3,
                 "soft_high_weight": 200., "bound_weight": 3000., "move_weight": 10.},
}
USEFUL_HEAT_MJ_PER_KG_FUEL = 45.  # fuel equivalent of stored energy: 50 MJ/kg LHV x ~0.9 efficiency


def efficiency(load):
    # Assumed part-load curves, not fitted industrial measurements.
    return PEAK - np.array([0.17, 0.19, 0.21]) * (np.asarray(load) - 0.78) ** 2


def fuel_rate(load, available=None):
    availability = np.ones(3) if available is None else np.asarray(available)
    # Assumed steam enthalpy rise 2.4 MJ/kg and fuel LHV 50 MJ/kg.
    return CAPACITY * availability * np.asarray(load) * 1000 * 2.4 / (50 * efficiency(load))


def allocations(load, available=None):
    availability = np.ones(3) if available is None else np.asarray(available)
    steam = CAPACITY * availability * np.asarray(load)
    fuel = fuel_rate(load, availability)
    eta = efficiency(load)
    return [{"id": f"B{i+1}", "name": NAMES[i], "load": float(load[i]), "steam": float(steam[i]), "fuel": float(fuel[i]), "efficiency": float(eta[i])} for i in range(3)]


# ---------------------------------------------------------------------------
# Static economic dispatch: several independent algorithms on the same model.
# F(u) = sum_i F_i(u_i) is non-convex at low load (the assumed efficiency curve
# rises with load), so a local gradient method can stop at a local optimum.
# Dynamic programming on a 0.01 t/h steam lattice is globally optimal on that
# lattice; SLSQP then refines it continuously. Differential evolution is an
# independent global check. All use the same assumed teaching curves.
# ---------------------------------------------------------------------------
DP_GRID_TPH = 0.01
LOAD_BOUNDS = (0.12, 1.0)


def _unit_fuel(i, load):
    load = np.asarray(load, dtype=float)
    eta = PEAK[i] - np.array([0.17, 0.19, 0.21])[i] * (load - 0.78) ** 2
    return CAPACITY[i] * load * 1000 * 2.4 / (50 * eta)


@lru_cache(maxsize=1)
def _dp_tables():
    """Min-plus convolution of the three unit fuel curves on a steam lattice."""
    steps = []
    for i in range(3):
        lo, hi = int(np.ceil(CAPACITY[i] * LOAD_BOUNDS[0] / DP_GRID_TPH - 1e-9)), int(np.floor(CAPACITY[i] * LOAD_BOUNDS[1] / DP_GRID_TPH + 1e-9))
        index = np.arange(lo, hi + 1)
        steps.append((index, _unit_fuel(i, index * DP_GRID_TPH / CAPACITY[i])))

    def convolve(a, b):
        ia, fa = a
        ib, fb = b
        start, size = ia[0] + ib[0], ia[-1] + ib[-1] - ia[0] - ib[0] + 1
        best, choice = np.full(size, np.inf), np.zeros(size, dtype=int)
        for k, (idx, value) in enumerate(zip(ia, fa)):
            total = value + fb
            position = idx + ib - start
            better = total < best[position]
            best[position[better]] = total[better]
            choice[position[better]] = k
        return (np.arange(start, start + size), best), choice

    pair, pair_choice = convolve(steps[0], steps[1])
    triple, triple_choice = convolve(pair, steps[2])
    return steps, pair, pair_choice, triple, triple_choice


def dp_dispatch(target):
    """Globally optimal allocation on the DP lattice, or None outside the range."""
    steps, pair, pair_choice, triple, triple_choice = _dp_tables()
    index = int(round(float(target) / DP_GRID_TPH)) - int(triple[0][0])
    if index < 0 or index >= len(triple[0]) or not np.isfinite(triple[1][index]):
        return None
    k_pair = triple_choice[index]
    q_pair = pair[0][k_pair] * DP_GRID_TPH
    q3 = float(target) - q_pair
    q1 = steps[0][0][pair_choice[k_pair]] * DP_GRID_TPH
    q2 = q_pair - q1
    return np.clip(np.array([q1, q2, q3]) / CAPACITY, *LOAD_BOUNDS)


def _slsqp(target, start, available=None):
    availability = np.ones(3) if available is None else np.asarray(available)
    result = minimize(lambda u: float(fuel_rate(u, availability).sum() / 1000), np.clip(start, *LOAD_BOUNDS),
                      method="SLSQP", bounds=[LOAD_BOUNDS] * 3,
                      constraints=[{"type": "eq", "fun": lambda u: float((CAPACITY * availability) @ u - target)}],
                      options={"maxiter": 200, "ftol": 1e-10})
    valid = bool(result.success) and abs(float((CAPACITY * availability) @ result.x - target)) < 1e-4
    return np.clip(result.x, *LOAD_BOUNDS), valid


def global_dispatch(target, warm_start=None):
    """DP lattice optimum refined by SLSQP; the better feasible candidate wins."""
    candidates = []
    seed = dp_dispatch(target)
    for start in [seed, warm_start]:
        if start is None:
            continue
        u, valid = _slsqp(target, start)
        if valid:
            candidates.append(u)
    if seed is not None and abs(float(CAPACITY @ seed - target)) < 1e-6:
        candidates.append(seed)
    if not candidates:
        return None
    return min(candidates, key=lambda u: float(fuel_rate(u).sum()))


def incremental_costs(load):
    """dF_i/dq_i in kg fuel per t steam (central difference) and bound status."""
    rows = []
    for i in range(3):
        u = float(load[i])
        h = 1e-5
        lo, hi = max(LOAD_BOUNDS[0], u - h), min(LOAD_BOUNDS[1], u + h)
        slope = float((_unit_fuel(i, hi) - _unit_fuel(i, lo)) / ((hi - lo) * CAPACITY[i]))
        at = "lower" if u <= LOAD_BOUNDS[0] + 1e-4 else "upper" if u >= LOAD_BOUNDS[1] - 1e-4 else "free"
        rows.append({"id": f"B{i+1}", "load": u, "incremental_kg_per_t": slope, "bound": at})
    free = [row["incremental_kg_per_t"] for row in rows if row["bound"] == "free"]
    lam = float(np.mean(free)) if free else None
    spread = float(max(free) - min(free)) if len(free) > 1 else 0.0
    return {"units": rows, "lambda_kg_per_t": lam, "free_unit_spread_kg_per_t": spread,
            "satisfied": bool(lam is None or spread < 0.05 and all(
                (row["bound"] == "lower" and row["incremental_kg_per_t"] >= lam - 0.05) or
                (row["bound"] == "upper" and row["incremental_kg_per_t"] <= lam + 0.05) or row["bound"] == "free" for row in rows))}


def compare_dispatch(target, multistart=16):
    """Run independent dispatch algorithms on one production target."""
    target = float(min(max(target, CAPACITY.sum() * LOAD_BOUNDS[0]), CAPACITY.sum()))
    rows = []

    def record(key, family, load, started, extra=None):
        load = np.clip(np.asarray(load, dtype=float), *LOAD_BOUNDS)
        steam = float(CAPACITY @ load)
        rows.append({"key": key, "family": family, "loads": [float(x) for x in load],
                     "fuel": float(fuel_rate(load).sum()), "steam": steam, "steam_error": steam - target,
                     "feasible": abs(steam - target) < 1e-3, "computation_ms": (time.perf_counter() - started) * 1000, **(extra or {})})

    started = time.perf_counter()
    record("proportional", "baseline", np.full(3, target / CAPACITY.sum()), started)
    started = time.perf_counter()
    u, valid = _slsqp(target, np.full(3, target / CAPACITY.sum()))
    record("slsqp", "local", u, started, {"solver_success": valid})
    started = time.perf_counter()
    rng = np.random.default_rng(2026)
    finals = []
    for _ in range(int(multistart)):
        u, valid = _slsqp(target, rng.uniform(*LOAD_BOUNDS, 3))
        if valid:
            finals.append((float(fuel_rate(u).sum()), u))
    finals.sort(key=lambda item: item[0])
    if finals:
        best_fuel = finals[0][0]
        distinct = sorted({round(value, 1) for value, _ in finals})
        record("slsqp_multistart", "local", finals[0][1], started, {
            "starts": int(multistart), "converged": len(finals), "distinct_optima": len(distinct),
            "worst_fuel": finals[-1][0], "stuck_starts": sum(1 for value, _ in finals if value > best_fuel + 0.05)})
    started = time.perf_counter()
    lattice = dp_dispatch(target)
    if lattice is not None:
        record("dynamic_programming", "global", lattice, started, {"grid_tph": DP_GRID_TPH})
    started = time.perf_counter()
    refined = global_dispatch(target)
    if refined is not None:
        record("dp_slsqp", "global", refined, started)
    started = time.perf_counter()

    def penalised(x):
        u3 = (target - CAPACITY[0] * x[0] - CAPACITY[1] * x[1]) / CAPACITY[2]
        clipped = float(np.clip(u3, *LOAD_BOUNDS))
        return float(fuel_rate(np.array([x[0], x[1], clipped])).sum()) + 1e5 * abs(u3 - clipped)
    evolved = differential_evolution(penalised, [LOAD_BOUNDS] * 2, seed=7, tol=1e-10, maxiter=300, polish=True)
    u3 = (target - CAPACITY[0] * evolved.x[0] - CAPACITY[1] * evolved.x[1]) / CAPACITY[2]
    record("differential_evolution", "global", np.array([evolved.x[0], evolved.x[1], u3]), started,
           {"generations": int(evolved.nit), "evaluations": int(evolved.nfev)})
    feasible = [row for row in rows if row["feasible"]]
    best = min(feasible, key=lambda row: row["fuel"])
    baseline = rows[0]
    for row in rows:
        row["gap_to_best"] = row["fuel"] - best["fuel"]
        row["saving_vs_proportional"] = baseline["fuel"] - row["fuel"] if baseline["feasible"] else None
        row["saving_vs_proportional_pct"] = 100 * (baseline["fuel"] - row["fuel"]) / baseline["fuel"] if baseline["feasible"] else None
        row["reached_best"] = row["feasible"] and row["fuel"] <= best["fuel"] + 0.05
    return {"target": target, "best_key": best["key"], "best_fuel": best["fuel"], "methods": rows,
            "optimality": incremental_costs(np.asarray(best["loads"])),
            "model": "F_i(u_i)=C_i u_i (h_s-h_fw) / (H_f eta_i(u_i)); eta_i assumed quadratic part-load curve",
            "notes": ["All algorithms use the same assumed teaching curves; savings are model results, not measured plant savings.",
                      "Dynamic programming is exact on a 0.01 t/h steam lattice; dp_slsqp refines that lattice point continuously.",
                      "Multistart SLSQP uses 16 seeded random starting points to expose local optima of the non-convex fuel curve."]}


# ---------------------------------------------------------------------------
# Three-objective allocation (2026-11-13). Cost: fuel (min). Quantity: delivered steam (max, up to demand).
# Quality: fast reserve, the extra steam the three boilers could add within RESERVE_WINDOW_S if all were
# fired to full at once, using the first-order response and time constants of the simulated plant
# (plant.DEFAULT_PARAMETERS). A larger fast reserve holds header pressure better after a sudden demand
# rise. Same assumed teaching efficiency curves as above: model results, not plant measurements.
# ---------------------------------------------------------------------------
RESERVE_WINDOW_S = 120.0  # pressure dips after a demand step develop within about two minutes
TRI_STEAM_LEVELS = 7
TRI_RESERVE_LEVELS = 8
TRI_MIN_SHARE = 0.9  # quantity axis spans 90-100 % of demand, so the reserve trade-off stays visible


LIMIT_TEXT = ("Efficiency curves, capacities and time constants are teaching assumptions of the simulated plant.",
              "Fast reserve assumes every boiler can be fired to full at once; real ramp limits and controls would reduce it.",
              "All three boilers stay online; start-ups are handled by unit commitment, not here.")


def reserve_terms(load):
    """Fast reserve per boiler, t/h, within RESERVE_WINDOW_S."""
    load = np.asarray(load, dtype=float)
    params = plant.DEFAULT_PARAMETERS
    tau = np.asarray(params["boiler_tau_s"]) * (1 + params["tau_load_coefficient"] * (load - .65) ** 2)
    return CAPACITY * (1 - load) * (1 - np.exp(-RESERVE_WINDOW_S / tau))


def fast_reserve(load):
    return float(reserve_terms(load).sum())


def _tri_solve(target, floor, starts):
    """min fuel s.t. steam = target, fast reserve >= floor (None: no reserve constraint)."""
    cons = [{"type": "eq", "fun": lambda u: float(CAPACITY @ u - target)}]
    if floor is not None:
        cons.append({"type": "ineq", "fun": lambda u: fast_reserve(u) - floor})
    best = None
    for start in starts:
        if start is None:
            continue
        r = minimize(lambda u: float(fuel_rate(u).sum() / 1000), np.clip(start, *LOAD_BOUNDS), method="SLSQP",
                     bounds=[LOAD_BOUNDS] * 3, constraints=cons, options={"maxiter": 300, "ftol": 1e-11})
        u = np.clip(r.x, *LOAD_BOUNDS)
        ok = abs(float(CAPACITY @ u - target)) < 1e-4 and (floor is None or fast_reserve(u) >= floor - 1e-4)
        if ok and (best is None or fuel_rate(u).sum() < fuel_rate(best).sum()):
            best = u
    return best


def _max_reserve(target, starts):
    best = None
    for start in starts:
        if start is None:
            continue
        r = minimize(lambda u: -fast_reserve(u), np.clip(start, *LOAD_BOUNDS), method="SLSQP", bounds=[LOAD_BOUNDS] * 3,
                     constraints=[{"type": "eq", "fun": lambda u: float(CAPACITY @ u - target)}], options={"maxiter": 300, "ftol": 1e-11})
        u = np.clip(r.x, *LOAD_BOUNDS)
        if abs(float(CAPACITY @ u - target)) < 1e-4 and (best is None or fast_reserve(u) > fast_reserve(best)):
            best = u
    return best


def _nondominated(points):
    """Keep points not dominated on (fuel min, steam max, reserve max)."""
    keep = []
    for p in points:
        dominated = any(q is not p and q["fuel"] <= p["fuel"] + 1e-6 and q["steam"] >= p["steam"] - 1e-6
                        and q["reserve"] >= p["reserve"] - 1e-6 and (q["fuel"] < p["fuel"] - 1e-3 or q["steam"] > p["steam"] + 1e-3
                                                                       or q["reserve"] > p["reserve"] + 1e-3) for q in points)
        if not dominated:
            keep.append(p)
    return keep


def tri_objective(demand):
    """Pareto set over fuel, delivered steam and fast reserve, by a two-parameter epsilon-constraint sweep."""
    demand = float(demand)
    minimum = float(CAPACITY.sum() * LOAD_BOUNDS[0])
    if demand < minimum - 1e-9:
        # 2026-11-18 (Codex review, task 08): with all three boilers online the plant cannot deliver less than the
        # sum of their minimum outputs. Report it instead of failing; switching units off belongs to unit commitment.
        return {"status": "below_minimum", "minimum_output": minimum, "points": [], "full_demand": None,
                "reserve_window_s": RESERVE_WINDOW_S, "limitations": [LIMIT_TEXT[2]]}
    upper = min(demand, CAPACITY.sum())
    lower = min(upper, max(minimum, demand * TRI_MIN_SHARE))
    rng = np.random.default_rng(2026)
    raw, frontier_rows = [], []
    for target in np.linspace(lower, upper, TRI_STEAM_LEVELS):
        even = np.full(3, target / CAPACITY.sum())
        random_starts = [rng.uniform(*LOAD_BOUNDS, 3) for _ in range(4)]
        cheapest = _tri_solve(target, None, [dp_dispatch(target), even, *random_starts])
        richest = _max_reserve(target, [even, cheapest, *random_starts])
        if cheapest is None or richest is None:
            continue
        r_lo, r_hi = fast_reserve(cheapest), fast_reserve(richest)
        previous = cheapest
        for k, floor in enumerate(np.linspace(r_lo, r_hi, TRI_RESERVE_LEVELS)):
            u = cheapest if k == 0 else _tri_solve(target, floor, [previous, richest, even])
            if u is None:
                continue
            previous = u
            raw.append({"steam": float(CAPACITY @ u), "fuel": float(fuel_rate(u).sum()), "reserve": fast_reserve(u), "loads": u})
        frontier_rows.append({"steam": float(target), "reserve_min_fuel": r_lo, "reserve_max": r_hi})
    points = sorted(_nondominated(raw), key=lambda p: (p["steam"], p["reserve"]))
    out = []
    for j, p in enumerate(points):
        u = p["loads"]
        out.append({"id": j, "steam": p["steam"], "fuel": p["fuel"], "fast_reserve": p["reserve"],
                    "reserve_by_boiler": [float(x) for x in reserve_terms(u)],
                    "unmet": max(0.0, demand - p["steam"]), "allocations": allocations(u)})
    if not out:
        return {"status": "no_solution", "minimum_output": minimum, "points": [], "full_demand": None,
                "reserve_window_s": RESERVE_WINDOW_S, "limitations": list(LIMIT_TEXT)}
    full = [p for p in out if p["unmet"] < 1e-4]
    meets = bool(full)
    # Codex re-review 2026-11-18: tell a physical capacity shortfall apart from a solver that missed the full-demand
    # level although the online boilers could deliver it.
    cause = None if meets else ("capacity" if demand > float(CAPACITY.sum()) + 1e-9 else "solver")
    if not meets:
        # Demand above what the online boilers can deliver: the points at the highest steam level are a shortfall
        # analysis, not a deliverable recommendation.
        top = max(p["steam"] for p in out)
        full = [p for p in out if p["steam"] >= top - 1e-6]
    full.sort(key=lambda p: p["fast_reserve"])
    cheapest, richest = full[0], full[-1]
    # Knee of the full-demand fuel/reserve curve: farthest from the straight line joining its two ends
    # (both axes scaled to 0..1), i.e. where extra reserve starts to cost clearly more fuel.
    span_f = max(richest["fuel"] - cheapest["fuel"], 1e-9)
    span_r = max(richest["fast_reserve"] - cheapest["fast_reserve"], 1e-9)
    def gap(p):
        x = (p["fast_reserve"] - cheapest["fast_reserve"]) / span_r
        y = (p["fuel"] - cheapest["fuel"]) / span_f
        return x - y
    recommended = max(full, key=gap) if len(full) > 2 else cheapest
    marginal = (richest["fuel"] - cheapest["fuel"]) / span_r if span_r > 1e-6 else None
    return {
        "objectives": {"fuel": "min, kg/h", "steam": "max up to demand, t/h", "fast_reserve": f"max, t/h within {int(RESERVE_WINDOW_S)} s"},
        "status": "ok" if meets else ("shortfall" if cause == "capacity" else "solver_incomplete"), "minimum_output": minimum,
        "reserve_window_s": RESERVE_WINDOW_S, "points": out,
        "full_demand": {"meets_demand": meets, "shortfall_cause": cause, "shortfall": 0.0 if meets else float(cheapest["unmet"]), "cheapest_id": cheapest["id"], "max_reserve_id": richest["id"], "recommended_id": recommended["id"],
                        "fuel_range": [cheapest["fuel"], richest["fuel"]], "reserve_range": [cheapest["fast_reserve"], richest["fast_reserve"]],
                        "marginal_fuel_kg_h_per_reserve_t_h": marginal},
        "method": (f"Two-parameter epsilon-constraint: {TRI_STEAM_LEVELS} delivered-steam levels x {TRI_RESERVE_LEVELS} fast-reserve floors; "
                   "each point minimises fuel with SciPy SLSQP from several starts (DP seed, even split, previous point, random); "
                   "dominated points removed"),
        "reserve_model": "R_i = C_i (1 - u_i) (1 - exp(-T / tau_i(u_i))), tau_i(u) = tau0_i (1 + 0.28 (u - 0.65)^2), simulated plant time constants",
        "recommendation_rule": ("Among points meeting demand: the knee of the fuel vs fast-reserve curve (largest scaled distance above the line joining the two ends)."
                                if meets else "No point meets demand: the knee among the highest-output points is marked for analysis only; it is not a recommendation."),
        "limitations": list(LIMIT_TEXT),
    }


def optimize(demand=46.0, strategy="balanced"):
    demand = float(demand)
    if not np.isfinite(demand) or not 1 <= demand <= 110:
        raise ValueError("demand must be finite and between 1 and 110 t/h")
    if strategy not in STRATEGIES:
        raise ValueError("unknown strategy")
    started = time.perf_counter()
    # Every sample has an explicit minimum service constraint, so this is a
    # fuel-versus-delivered-steam tradeoff, not arbitrary weighted dot plots.
    upper = min(demand, CAPACITY.sum())
    lower = min(upper, max(CAPACITY.sum() * 0.12, demand * 0.82))
    pareto = []
    initial = np.full(3, np.clip(upper / CAPACITY.sum(), .12, 1.0))
    for j, target in enumerate(np.linspace(lower, upper, 13)):
        # DP-initialised SLSQP (plus the previous point as a warm start) avoids
        # the local optima that a single gradient start can stop at.
        best = global_dispatch(target, warm_start=initial)
        valid = best is not None and abs(CAPACITY @ best - target) < 1e-4
        if not valid:
            # Below the minimum all-online output, enforce the physical minimum.
            u = np.full(3, .12) if target < .12 * CAPACITY.sum() else initial
        else:
            u = best
        initial = u
        fuel = float(fuel_rate(u).sum())
        steam = float(CAPACITY @ u)
        pareto.append({"id": j, "steam": steam, "fuel": fuel, "efficiency": steam * 1000 * 2.4 / (max(fuel, 1e-9) * 50),
                       "unmet": max(0.0, demand - steam), "oversupply": max(0.0, steam - demand),
                       "allocations": allocations(u), "solver_success": bool(valid)})
    # Static selection is identical for all strategies: minimize unmet demand,
    # then fuel. Strategy weights apply only to the dynamic controller.
    selected = min(pareto, key=lambda p: (round(p["unmet"], 5), p["fuel"]))
    return {"demand": demand, "strategy": strategy, "strategy_scope": "dynamic_control_only", "units": UNITS, "pareto": pareto,
            "allocations": selected["allocations"], "selected": selected,
            "method": "Epsilon-constraint fuel/steam frontier; each point: dynamic programming (0.01 t/h lattice) + SciPy SLSQP refinement; all three boilers online",
            "algorithm_comparison": compare_dispatch(selected["steam"]),
            "tri_objective": tri_objective(demand),
            "limitations": ["Efficiency curves and capacity are teaching assumptions.", "Low-delivery frontier samples are tradeoff illustrations, not feasible full-demand recommendations.", "No unit commitment, start-up cost, emissions, or physical equipment connection."],
            "computation_ms": (time.perf_counter() - started) * 1000}


PLAN_PERIOD_MINUTES = (15, 30, 60)


def validate_plan(plan):
    """A unit-commitment plan handed to the dynamic check (stage 2, 2026-11-20; optimization/chain.py dynamic_plan).

    Only the teaching-3 configuration is represented by this dynamic plant, so the plan must carry its fingerprint.
    Each period gives the demand and which of the three boilers the plan keeps on; an off boiler is simulated as
    availability 0 (no start-up transient is modelled)."""
    if not isinstance(plan, dict):
        raise ValueError("plan must be an object")
    from optimization import plantconfig  # local import: optimization imports api elsewhere
    if plan.get("config_key") != "teaching-3" or plan.get("config_fingerprint") != plantconfig.fingerprint(plantconfig.preset("teaching-3")):
        raise ValueError("plan must come from the current teaching-3 configuration")
    minutes, demand, on = plan.get("period_minutes"), plan.get("demand_tph"), plan.get("on")
    if isinstance(minutes, bool) or minutes not in PLAN_PERIOD_MINUTES:
        raise ValueError("plan period_minutes must be 15, 30 or 60")
    if not isinstance(demand, list) or not isinstance(on, list) or not 1 <= len(demand) <= 16 or len(on) != len(demand):
        raise ValueError("plan needs equally long demand_tph and on lists")
    clean_demand, clean_on = [], []
    for d, flags in zip(demand, on):
        if isinstance(d, bool) or not isinstance(d, (int, float)) or not np.isfinite(d) or not 0 <= d <= 110:
            raise ValueError("plan demand_tph values must be 0..110")
        if not isinstance(flags, list) or len(flags) != 3 or any(f not in (0, 1) or isinstance(f, bool) for f in flags) or not any(flags):
            raise ValueError("plan on must list three 0/1 flags per period with at least one boiler on")
        clean_demand.append(float(d))
        clean_on.append([int(f) for f in flags])
    horizon = minutes * len(clean_demand)
    if not 30 <= horizon <= 240:
        raise ValueError("plan duration must be 30..240 minutes")
    valid_until = plan.get("valid_until")
    if valid_until is not None:
        try:
            expires = datetime.fromisoformat(str(valid_until))
        except ValueError:
            raise ValueError("plan valid_until must be an ISO time") from None
        if expires.tzinfo is None:
            raise ValueError("plan valid_until must carry a time zone")
        if expires <= datetime.now(expires.tzinfo):
            raise ValueError("plan has expired; recompute the unit commitment")
    return {"config_key": "teaching-3", "config_fingerprint": plan["config_fingerprint"], "period_minutes": minutes,
            "demand_tph": clean_demand, "on": clean_on, "valid_until": valid_until}


def validate_configuration(configuration):
    scenario = configuration.get("scenario", "surge")
    strategy = configuration.get("strategy", "balanced")
    if scenario not in {"steady", "surge", "derating", "plan"}:
        raise ValueError("scenario must be steady, surge, derating or plan")
    plan = validate_plan(configuration.get("plan")) if scenario == "plan" else None
    if scenario != "plan" and configuration.get("plan") is not None:
        raise ValueError("plan is only accepted with scenario plan")
    if strategy not in STRATEGIES:
        raise ValueError("strategy must be balanced, economy, or tracking")
    try:
        scale = float(configuration.get("demand_scale", 1))
        horizon = int(configuration.get("horizon", 120))
        seed = int(configuration.get("seed", 42))
    except (ValueError, TypeError, OverflowError):
        raise ValueError("invalid numeric configuration")
    if not np.isfinite(scale) or not .5 <= scale <= 1.5:
        raise ValueError("demand_scale must be between 0.5 and 1.5")
    if not 30 <= horizon <= 240:
        raise ValueError("horizon is simulation duration and must be 30..240 minutes")
    if not 0 <= seed <= 2**32 - 1:
        raise ValueError("seed out of range")
    requested_predictor = configuration.get("predictor", "auto")
    if requested_predictor not in predictors.CHOICES:
        raise ValueError("predictor must be auto, physics, linear or ann")
    initial_loads = configuration.get("selected_loads")
    if initial_loads is not None:
        try:
            initial_loads = np.asarray(initial_loads, dtype=float)
        except (ValueError, TypeError):
            raise ValueError("selected_loads must contain three finite normalized loads")
        first_on = plan["on"][0] if plan else [1, 1, 1]
        # With a plan, a boiler the plan keeps off in the first period starts at load 0 (simulated as unavailable).
        valid = initial_loads.shape == (3,) and np.all(np.isfinite(initial_loads)) and all(
            (.12 <= x <= 1) if flag else (x == 0) for x, flag in zip(initial_loads, first_on))
        if not valid:
            raise ValueError("selected_loads must contain three loads in 0.12..1.00 (0 for a boiler the plan keeps off)")
        initial_loads = initial_loads.tolist()
    context = configuration.get("selection_context")
    if context is not None:
        if not isinstance(context, dict):
            raise ValueError("selection_context must be an object")
        try:
            encoded = json.dumps(context, ensure_ascii=False, allow_nan=False)
        except (ValueError, TypeError, RecursionError):
            raise ValueError("selection_context must be finite JSON data")
        if len(encoded) > 4000:
            raise ValueError("selection_context exceeds 4000 characters")
        context = json.loads(encoded)
    if plan:
        # The plan fixes demand and duration; scaling and the free horizon do not apply.
        scale, horizon = 1.0, plan["period_minutes"] * len(plan["demand_tph"])
    return {"scenario": scenario, "strategy": strategy, "demand_scale": scale, "seed": seed, "horizon": horizon,
            "predictor": requested_predictor, "selected_loads": initial_loads, "selection_context": context, "plan": plan}


@lru_cache(maxsize=1)
def cogen_boundary():
    """Select by calendar/continuity only, never by control performance.

    The first midnight-aligned four-hour segment (17 quarter-hour samples)
    supplies all experiments. Segment-average normalization is an offline
    scenario-sizing assumption, not a future-demand feature in the controller.
    """
    ds = data.dataset("demand")
    rows = ds.get("rows", [])
    selected = None
    for start, row in enumerate(rows):
        timestamp = datetime.fromisoformat(row["time"])
        if (timestamp.hour, timestamp.minute, timestamp.second) != (0, 0, 0):
            continue
        candidate = rows[start:start+17]
        if len(candidate) != 17 or candidate[0]["segment_id"] != candidate[-1]["segment_id"]:
            continue
        if any((datetime.fromisoformat(b["time"]) - datetime.fromisoformat(a["time"])).total_seconds() != 900
               for a, b in zip(candidate, candidate[1:])):
            continue
        selected = candidate
        break
    if selected is None:
        raise ValueError("Cogen demand data needs a continuous midnight-aligned four-hour segment; run scripts/prepare_public_data.py")
    original = np.array([r["steam_klb_h"] for r in selected], dtype=float)
    if not np.all(np.isfinite(original)) or original.mean() <= 0:
        raise ValueError("Invalid Cogen target values in selected segment")
    unit_conversion = .45359237  # 1000 lb/h -> metric t/h
    station_scale = 43.0 / float(original.mean() * unit_conversion)
    scaled = original * unit_conversion * station_scale
    source_path = data.DATA_DIR / data.FILES["demand"]
    provenance = {
        "source_id": "demand", "original_source_id": ds["metadata"].get("source_id"),
        "source_kind": ds["metadata"].get("kind"), "source_url": ds["metadata"].get("landing_url"),
        "file": "data/processed/demand_history.json", "sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "selection_rule": "Earliest midnight-aligned continuous four-hour segment, 17 consecutive 15-minute observations; no controller-score-based selection.",
        "source_start": selected[0]["time"], "source_end": selected[-1]["time"],
        "source_start_index": start, "source_end_index": start+16, "source_segment_id": selected[0]["segment_id"],
        "source_samples": 17, "source_sampling_seconds": 900, "timezone": ds["metadata"].get("timezone"),
        "original_unit": "klb/h", "original_mean": float(original.mean()),
        "unit_conversion_tph_per_klb_h": unit_conversion, "station_capacity_scale": station_scale,
        "total_scale_tph_per_klb_h": unit_conversion * station_scale, "target_anchor_mean_tph": 43.0,
        "interpolation": "Linear interpolation on unchanged elapsed-time axis from 15-minute anchors to 1-minute boundaries; no smoothing or random noise.",
        "normalization_scope": "Fixed four-hour anchor mean, selected once for offline scenario sizing; not recalculated per horizon or controller.",
        "limitations": ["Historical process-steam operating targets, not independently verified metered consumption.",
                        "Scaled to a different teaching station; no claim that source plant and simulated boilers are the same equipment.",
                        "Surge and derating are additional synthetic teaching disturbances.",
                        "Interpolated minute points are boundary assumptions, not new measurements."],
    }
    return scaled, provenance


def scenario_profile(configuration):
    n = configuration["horizon"]
    t = np.arange(n)
    if configuration["scenario"] == "plan":
        plan = configuration["plan"]
        per = plan["period_minutes"]
        demand = np.repeat(np.asarray(plan["demand_tph"], dtype=float), per)[:n]
        available = np.repeat(np.asarray(plan["on"], dtype=float), per, axis=0)[:n]
        return demand, available
    anchors, _ = cogen_boundary()
    # Public operating-target shape, independent of either controller. The
    # simulation loop reveals only current/past boundary values to the MPC.
    demand = np.interp(t, np.arange(17)*15, anchors)
    if configuration["scenario"] == "surge":
        demand += np.where((t >= n * .3) & (t < n * .7), 12.0, 0.0)
    available = np.ones((n, 3))
    if configuration["scenario"] == "derating":
        available[t >= n * .42, 2] = .5
        demand += np.where(t >= n * .55, 3.0, 0.0)
    return demand * configuration["demand_scale"], available


def dispatch(target, previous, availability):
    """Economic allocation with the same actuator/rate bounds as MPC."""
    lower, upper = np.maximum(.12, previous-.14), np.minimum(1., previous+.14)
    capacity = CAPACITY * availability
    target = float(np.clip(target, capacity @ lower, capacity @ upper))
    if capacity.sum() < 1e-8:
        return lower
    fraction = (target-capacity @ lower) / max(float(capacity @ (upper-lower)), 1e-12)
    initial = lower + fraction * (upper-lower)
    result = minimize(lambda u: float(fuel_rate(u, availability).sum()/1000), initial,
                      method="SLSQP", bounds=list(zip(lower, upper)),
                      constraints=[{"type": "eq", "fun": lambda u: float(capacity @ u-target)}],
                      options={"maxiter": 35, "ftol": 1e-8})
    return result.x if result.success and np.all(np.isfinite(result.x)) else initial


def predict(state, u, availability, demands, predictor="physics", packet=None):
    return predictors.rollout(state, u, availability, demands, predictor, packet)


def mpc_action(state, previous, availability, forecast, strategy, predictor="physics", packet=None):
    fw, tw, pw = STRATEGIES[strategy]
    bounds = [(max(.12, float(x)-.14), min(1., float(x)+.14)) for x in previous]

    def objective(u):
        outputs, _ = predict(state, u, availability, forecast, predictor, packet)
        delivered = np.array([r["delivered"] for r in outputs])
        production = np.array([r["supply"] for r in outputs])
        p = np.array([r["pressure"] for r in outputs])
        return float(tw*np.mean((delivered-forecast)**2) + .2*tw*np.mean((production-forecast)**2)
                     + pw*np.mean((p-10)**2) + fw*fuel_rate(u, availability).sum()/70
                     + 7*np.sum((u-previous)**2)
                     + 300*np.sum(np.maximum(8.5-p, 0)**2+np.maximum(p-11.5, 0)**2))

    result = minimize(objective, previous, method="SLSQP", bounds=bounds,
                      options={"maxiter": 28, "ftol": 1e-5})
    success = bool(result.success and np.all(np.isfinite(result.x)))
    u = result.x if success else dispatch(forecast[0]+(10-plant.pressure(state, plant.DEFAULT_PARAMETERS))*3, previous, availability)
    _, counts = predict(state, u, availability, forecast, predictor, packet)
    return u, success, counts


def _stored_mj(state, params):
    specific_u = params["steam_enthalpy_j_kg"]-params["steam_gas_constant_j_kg_k"]*params["steam_temperature_k"]
    return (float(np.sum(state["boiler_energy_j"]))+state["header_mass_kg"]*specific_u)/1e6


def economic_mpc_action(state, previous, availability, forecast, strategy, predictor="physics", packet=None, warm_plan=None):
    """Blocked economic MPC: 3 control blocks (2, 2 and 4 minutes) over an 8-minute horizon.

    Cost = fuel over the horizon corrected for the change in stored energy (kg fuel equivalent)
    + priced undelivered steam + a soft pressure reserve above nominal + soft operating bounds
    + a move penalty. The previous plan, shifted by one step, warm-starts the solver.
    """
    w = MPC_SETTINGS[strategy]
    previous = np.asarray(previous, dtype=float)
    lengths = np.asarray(MPC_BLOCKS)
    predictor_params = plant.PREDICTOR_PARAMETERS
    initial_mj = _stored_mj(state, predictor_params)
    lower, upper = np.maximum(.12, previous-.14), np.minimum(1., previous+.14)

    def actions_of(x):
        return np.repeat(np.asarray(x).reshape(3, 3), lengths, axis=0)

    def objective(x):
        actions = actions_of(x)
        current, outputs = plant.copy_state(state), []
        for k, d in enumerate(forecast):
            current, output, _ = predictors.step(current, actions[k], availability, float(d), predictor, packet)
            outputs.append(output)
        p = np.array([r["pressure"] for r in outputs])
        unserved = np.array([r["unserved"] for r in outputs])
        fuel_kg = sum(fuel_rate(a, availability).sum() for a in actions)/60
        fuel_equivalent = fuel_kg-(_stored_mj(current, predictor_params)-initial_mj)/USEFUL_HEAT_MJ_PER_KG_FUEL
        moves = np.diff(np.vstack([previous, np.asarray(x).reshape(3, 3)]), axis=0)
        return float(fuel_equivalent + w["unserved_kg_fuel_per_t"]*unserved.sum()/60
                     + w["reserve_weight"]*np.mean(np.maximum(w["reserve_bar_abs"]-p, 0)**2)
                     + w["soft_high_weight"]*np.mean(np.maximum(p-w["soft_high_bar_abs"], 0)**2)
                     + w["bound_weight"]*np.sum(np.maximum(8.5-p, 0)**2+np.maximum(p-11.5, 0)**2)
                     + w["move_weight"]*np.sum(moves**2))

    def rate_margin(x):
        changes = np.diff(np.vstack([previous, np.asarray(x).reshape(3, 3)]), axis=0).ravel()
        return np.r_[.14-changes, .14+changes]

    start = np.tile(previous, 3) if warm_plan is None else np.r_[np.asarray(warm_plan)[3:], np.asarray(warm_plan)[6:]]
    start = np.clip(start, np.tile(lower, 3), np.tile(upper, 3))
    result = minimize(objective, start, method="SLSQP", bounds=[(.12, 1.)]*9,
                      constraints=[{"type": "ineq", "fun": rate_margin}], options={"maxiter": 40, "ftol": 1e-6})
    success = bool(result.success and np.all(np.isfinite(result.x)) and rate_margin(result.x).min() >= -1e-6)
    if success:
        plan = np.asarray(result.x)
        u = np.clip(plan[:3], lower, upper)
    else:
        u = dispatch(forecast[0]+(10-plant.pressure(state, plant.DEFAULT_PARAMETERS))*3, previous, availability)
        plan = np.tile(u, 3)
    _, counts = predict(state, actions_of(plan), availability, forecast, predictor, packet)
    return u, success, counts, plan


def run_controller(demand, availability, strategy, use_mpc, selected_loads=None, predictor="physics", process_parameters=None):
    demand, availability = np.asarray(demand, dtype=float), np.asarray(availability, dtype=float)
    params = plant.parameters(process_parameters)
    initial_load = float(np.clip(demand[0]/CAPACITY.sum(), .12, 1))
    u = np.full(3, initial_load) if selected_loads is None else np.maximum(np.asarray(selected_loads, dtype=float), .12)
    initial_controls = u.copy()
    state = plant.initial_state(u, params, availability[0])
    initial_snapshot = {"loads": u.tolist(), "boiler_energy_j": state["boiler_energy_j"].tolist(), "header_mass_kg": state["header_mass_kg"], "pressure_bar_abs": plant.pressure(state, params)}
    packet = None
    artifact_failure = False
    if use_mpc and predictor != "physics":
        try:
            packet = predictors.bundle()
        except Exception:
            # Also covers a file disappearing after resolve() checked it.
            predictor, artifact_failure = "physics", True
    integral, plan = 0., None
    rows, failures, forecast_fallbacks, forecast_guards = [], 0, 0, 0
    started = time.perf_counter()
    for t, d in enumerate(demand):
        avail = availability[t]
        p = plant.pressure(state, params)
        counts = {"fallbacks": 0, "guards": 0}
        success = True
        if use_mpc:
            # Only observed demand; no future scenario values or future outages.
            slope = 0 if t < 3 else np.clip((demand[t]-demand[t-3])/3, -.4, .4)
            forecast = np.clip(d+slope*np.arange(8), 0, 110)
            u, success, counts, plan = economic_mpc_action(state, u, avail, forecast, strategy, predictor, packet, plan)
            failures += int(not success)
            forecast_fallbacks += int(counts["fallbacks"] > 0)
            forecast_guards += int(counts["guards"] > 0)
        else:
            error = PI_BASELINE["setpoint_bar_abs"]-p
            limit = PI_BASELINE["integral_limit_bar_min"]
            integral = float(np.clip(integral+error, -limit, limit))
            desired = d+PI_BASELINE["kp_tph_per_bar"]*error+PI_BASELINE["ki_tph_per_bar_min"]*integral
            u = dispatch(desired, u, avail)
        state, output = plant.step(state, u, avail, float(d), params)
        events = list(output["events"])
        if artifact_failure: events.append("predictor_fallback")
        if not success: events.append("solver_fallback")
        if counts["fallbacks"]: events.append("predictor_fallback")
        if counts["guards"]: events.append("predictor_guard")
        machines = [{"id": f"B{i+1}", "name": NAMES[i], "load": float(u[i]), "control": float(u[i]),
                     "steam": float(output["steam_by_boiler"][i]), "fuel": float(output["fuel_by_boiler"][i]),
                     "efficiency": float(output["efficiency_by_boiler"][i]), "pressure": output["pressure"],
                     "available": float(avail[i]), "stored_heat_mj": float(state["boiler_energy_j"][i]/1e6)} for i in range(3)]
        rows.append({"t": t, "minute": t+1, "demand": float(d),
                     **{key: output[key] for key in ("supply", "delivered", "unserved", "pressure", "fuel", "efficiency", "status", "balance")},
                     "events": events, "boilers": machines})
    error = np.array([r["delivered"]-r["demand"] for r in rows])
    pressures = np.array([r["pressure"] for r in rows])
    controls = np.array([initial_controls]+[[b["control"] for b in r["boilers"]] for r in rows])
    final_snapshot = {"loads": u.tolist(), "boiler_energy_j": state["boiler_energy_j"].tolist(), "header_mass_kg": state["header_mass_kg"], "pressure_bar_abs": plant.pressure(state, params)}
    header_specific_u = params["steam_enthalpy_j_kg"]-params["steam_gas_constant_j_kg_k"]*params["steam_temperature_k"]
    initial_stored_mj = (sum(initial_snapshot["boiler_energy_j"])+initial_snapshot["header_mass_kg"]*header_specific_u)/1e6
    final_stored_mj = (sum(final_snapshot["boiler_energy_j"])+final_snapshot["header_mass_kg"]*header_specific_u)/1e6
    kpis = {"fuel_kg": float(sum(r["fuel"] for r in rows)/60), "steam_t": float(sum(r["supply"] for r in rows)/60),
            "delivered_t": float(sum(r["delivered"] for r in rows)/60), "demand_t": float(demand.sum()/60),
            "unserved_t": float(sum(r["unserved"] for r in rows)/60),
            "tracking_mae": float(np.mean(abs(error))), "tracking_rmse": float(np.sqrt(np.mean(error**2))),
            "production_tracking_mae": float(np.mean([abs(r["supply"]-r["demand"]) for r in rows])),
            "pressure_min": float(pressures.min()), "pressure_max": float(pressures.max()),
            "constraint_violations": int(np.sum((pressures<8.5)|(pressures>11.5))),
            "model_invalid_steps": sum(r["status"] == "model_invalid" for r in rows),
            "capacity_shortfall_steps": sum("demand_over_capacity" in r["events"] for r in rows),
            "vented_kg": float(sum(r["balance"]["vented_kg"] for r in rows)),
            "mass_balance_max_abs_kg": float(max(abs(r["balance"]["mass_residual_kg"]) for r in rows)),
            "energy_balance_max_abs_mj": float(max(abs(r["balance"]["energy_residual_mj"]) for r in rows)),
            "header_heat_exchange_mj": float(sum(r["balance"]["header_heat_exchange_mj"] for r in rows)),
            "mean_efficiency": float(np.mean([r["efficiency"] for r in rows])),
            "computation_ms": (time.perf_counter()-started)*1000, "solver_fallbacks": failures,
            "predictor_fallback_steps": len(rows) if artifact_failure else forecast_fallbacks, "predictor_guard_steps": forecast_guards,
            "actual_predictor": predictor if use_mpc else None, "artifact_load_fallback": artifact_failure,
            "control_total_variation": float(np.abs(np.diff(controls, axis=0)).sum()),
            "max_control_step": float(np.abs(np.diff(controls, axis=0)).max()),
            "initial_state": initial_snapshot, "final_state": final_snapshot,
            "initial_stored_energy_mj": initial_stored_mj, "final_stored_energy_mj": final_stored_mj,
            "stored_energy_change_mj": final_stored_mj-initial_stored_mj,
            # Fuel corrected for the change in stored energy, so neither controller gains by draining storage.
            "fuel_equivalent_kg": float(sum(r["fuel"] for r in rows)/60-(final_stored_mj-initial_stored_mj)/USEFUL_HEAT_MJ_PER_KG_FUEL),
            "fuel_equivalent_basis": f"fuel_kg - stored_energy_change_mj / {USEFUL_HEAT_MJ_PER_KG_FUEL:g} MJ per kg fuel"}
    return rows, kpis


def simulate(configuration=None):
    config = validate_configuration(configuration or {})
    demand, availability = scenario_profile(config)
    # The economic MPC was tuned and validated with the nominal physics predictor; in evaluation the
    # learned linear predictor drove pressure above 11.5 bar. "auto" therefore means physics here;
    # learned predictors remain available when requested explicitly.
    selected = predictors.resolve("physics" if config["predictor"] == "auto" else config["predictor"])
    selected["requested"] = config["predictor"]
    rows, kpis = run_controller(demand, availability, config["strategy"], True, config["selected_loads"], selected["actual"])
    baseline_rows, baseline_kpis = run_controller(demand, availability, config["strategy"], False, config["selected_loads"])
    _, provenance = cogen_boundary()
    if config["scenario"] == "plan":
        provenance = {"source_id": "unit_commitment_plan", "config_key": config["plan"]["config_key"],
                      "config_fingerprint": config["plan"]["config_fingerprint"], "period_minutes": config["plan"]["period_minutes"],
                      "periods": len(config["plan"]["demand_tph"]), "demand_tph": config["plan"]["demand_tph"], "on": config["plan"]["on"],
                      "plan_valid_until": config["plan"].get("valid_until"),
                      "limitations": ["Demand is held constant within each plan period (step changes at period boundaries).",
                                      "A boiler the plan keeps off is simulated as unavailable; start-up and shut-down transients are not modelled.",
                                      "Teaching-3 plant model; a model result, not a plant measurement."]}
    provenance = {**provenance, "user_demand_scale": config["demand_scale"],
                  "simulated_boundary_last": ((datetime.fromisoformat(provenance["source_start"])+timedelta(minutes=config["horizon"]-1)).isoformat()
                                              if "source_start" in provenance else None),
                  "seed_usage": "Reserved for scenario compatibility; public boundary is deterministic. Synthetic model-training episodes have separate recorded random seeds."}
    selected.update(runtime_fallback_steps=kpis["predictor_fallback_steps"], runtime_guard_steps=kpis["predictor_guard_steps"])
    if kpis["artifact_load_fallback"]:
        selected.update(actual="physics", fallback=True, fallback_reason="artifact_load_failed_after_validation", artifact_sha256=None, ann_in_control=False)
    code_hashes = {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in ("engine.py", "plant.py", "predictors.py")}
    return {"experiment_id": None, "configuration": config, "engine_version": ENGINE_VERSION,
            "metadata": {"kind": "teaching_simulation", "engine_version": ENGINE_VERSION,
                         "controller": "receding_horizon_slsqp", "controller_version": CONTROLLER_VERSION, "ann_in_control": selected["actual"] == "ann", "predictor": selected,
                         "response_model": "boiler_heat_storage_isothermal_steam_mass_inventory", "control_horizon_min": 8,
                         "move_blocking": "three control blocks of 2, 2 and 4 minutes over eight prediction steps; warm-started from the shifted previous plan",
                         "objective": "fuel over the horizon corrected for stored-energy change + priced undelivered steam + soft pressure reserve above nominal + soft operating bounds + move penalty",
                         "mpc_settings": MPC_SETTINGS[config["strategy"]],
                         "demand_forecast": "observed-demand bounded linear extrapolation; no future scenario access",
                         "demand_boundary": provenance, "units": UNITS, "pressure_basis": "absolute",
                         "pressure_bounds_bar": [8.5, 11.5], "constraint_policy": "hard actuator/rate and physical inventory bounds; soft operating-pressure bounds; actual delivery, shortfall, venting and violations reported",
                         "assumptions": plant.assumptions()+["All controller state variables are assumed available; no real sensor observer has been validated.", "Historical SteamGen/Cogen ANN models remain separate and are not deployed in this loop."],
                         "parameters": {"plant": plant.parameters(), "nominal_predictor": plant.parameters(plant.PREDICTOR_PARAMETERS), "strategy_weights": list(STRATEGIES[config["strategy"]]), "pi": PI_BASELINE, "actuator_bounds": [.12, 1.], "max_load_change_per_min": .14},
                         "code_sha256": code_hashes, "selection_context": config["selection_context"],
                         "initial_allocation_scope": "Initial loads only; controllers subsequently change them under identical limits.",
                         "comparison_policy": "Same measured state, observed demand, initial thermal/mass inventory, capacities and actuator limits; both methods have economic dispatch. PI gains and setpoint were grid-searched on demand scales 0.9 and 1.1 with the same cost as the MPC weights; neither is asserted globally optimal. Read fuel together with delivery, shortfall, initial/final stored energy and pressure."},
            "timesteps": rows, "boilers": [{"id": f"B{i+1}", "name": NAMES[i], "capacity": float(CAPACITY[i]), "min_load": .12, "max_load": 1., "time_constant": float(PLANT_TAU[i]), "efficiency_peak": float(PEAK[i])} for i in range(3)],
            "kpis": kpis, "baseline": {"strategy": "economic_dispatch_pi", "timesteps": baseline_rows, "kpis": baseline_kpis},
            "status": "model_invalid" if kpis["model_invalid_steps"] else "outside_operating_range" if kpis["constraint_violations"] else "constrained" if kpis["unserved_t"] > 1e-6 else "normal",
            "comparison": {"fuel_saving_pct": 100*(1-kpis["fuel_kg"]/baseline_kpis["fuel_kg"]),
                           "fuel_equivalent_saving_pct": 100*(1-kpis["fuel_equivalent_kg"]/baseline_kpis["fuel_equivalent_kg"]),
                           "tracking_improvement_pct": 100*(1-kpis["tracking_mae"]/baseline_kpis["tracking_mae"]) if baseline_kpis["tracking_mae"] > 1e-9 else None,
                           "steam_difference_t": kpis["steam_t"]-baseline_kpis["steam_t"],
                           "delivered_difference_t": kpis["delivered_t"]-baseline_kpis["delivered_t"], "not_real_plant_savings": True}}


@lru_cache(maxsize=2)
def _cached_default_simulation(model_file_signature):
    return simulate({"scenario": "surge", "strategy": "balanced", "seed": 42, "horizon": 120})


def default_simulation():
    # A newly trained report must not leave the bootstrap on an older model.
    signature = tuple((str(path), path.stat().st_mtime_ns if path.exists() else None)
                      for path in (predictors.ARTIFACT, predictors.REPORT))
    return _cached_default_simulation(signature)
