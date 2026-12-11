"""Conservative, explicitly assumed teaching process; not a calibrated boiler.

Each boiler has one useful-heat storage state. A feedwater inner loop replaces
exactly the generated steam mass. A lumped, isothermal superheated-steam header
has a mass inventory and ideal-gas pressure. The heat exchange required by the
isothermal assumption is accounted for, rather than silently deleting energy.
The effective header volume is an assumed storage/compliance parameter, not a
dimension for the 3-D geometry. No drum level, combustion chemistry or two-phase
water dynamics are represented.
"""
from copy import deepcopy
import numpy as np

ENGINE_VERSION = "conservative-teaching-2.0"
CAPACITY = np.array([24.0, 21.0, 18.0])  # nominal t/h
PEAK = np.array([.925, .902, .875])
DEFAULT_PARAMETERS = {
    "boiler_tau_s": [264., 378., 300.],
    "tau_load_coefficient": .28,
    "efficiency_multiplier": [1., 1., 1.],
    "header_effective_volume_m3": 1200.,
    "steam_temperature_k": 493.15,
    "steam_gas_constant_j_kg_k": 461.5,
    "steam_enthalpy_j_kg": 2_900_000.,
    "feedwater_enthalpy_j_kg": 500_000.,
    "fuel_lhv_j_kg": 50_000_000.,
    "nominal_pressure_bar_abs": 10.,
    "downstream_pressure_bar_abs": 2.,
    "relief_pressure_bar_abs": 12.,
    "operating_pressure_bar_abs": [8.5, 11.5],
    "model_pressure_domain_bar_abs": [2., 14.],
    "step_seconds": 60.,
}
PREDICTOR_PARAMETERS = {**DEFAULT_PARAMETERS, "boiler_tau_s": [228., 330., 258.], "tau_load_coefficient": 0.}


def parameters(overrides=None):
    result = deepcopy(DEFAULT_PARAMETERS)
    if overrides:
        unknown = set(overrides) - set(result)
        if unknown:
            raise ValueError(f"Unknown process parameters: {sorted(unknown)}")
        result.update(deepcopy(overrides))
    return result


def efficiency(load):
    return PEAK - np.array([.17, .19, .21]) * (np.asarray(load) - .78) ** 2


def fuel_rate(load, available=None):
    """Nominal firing command in kg/h; actual heat transfer is in step()."""
    availability = np.ones(3) if available is None else np.asarray(available, dtype=float)
    delta_h = DEFAULT_PARAMETERS["steam_enthalpy_j_kg"] - DEFAULT_PARAMETERS["feedwater_enthalpy_j_kg"]
    return CAPACITY * availability * np.asarray(load) * 1000 * delta_h / (DEFAULT_PARAMETERS["fuel_lhv_j_kg"] * efficiency(load))


def thermal_terms(action, availability, params):
    fuel_kg_s = fuel_rate(action, availability) / 3600
    eta = efficiency(action) * np.asarray(params["efficiency_multiplier"])
    useful_w = fuel_kg_s * params["fuel_lhv_j_kg"] * eta
    tau = np.asarray(params["boiler_tau_s"]) * (1 + params["tau_load_coefficient"] * (np.asarray(action) - .65) ** 2)
    return fuel_kg_s, eta, useful_w, tau


def pressure(state, params):
    return float(state["header_mass_kg"] * params["steam_gas_constant_j_kg_k"] * params["steam_temperature_k"] / params["header_effective_volume_m3"] / 1e5)


def initial_state(loads, params=None, availability=None):
    params = parameters() if params is None else params
    availability = np.ones(3) if availability is None else np.asarray(availability)
    _, _, useful_w, tau = thermal_terms(np.asarray(loads), availability, params)
    mass = params["nominal_pressure_bar_abs"] * 1e5 * params["header_effective_volume_m3"] / (params["steam_gas_constant_j_kg_k"] * params["steam_temperature_k"])
    return {"boiler_energy_j": useful_w * tau, "header_mass_kg": float(mass)}


def copy_state(state):
    return {"boiler_energy_j": np.asarray(state["boiler_energy_j"], dtype=float).copy(), "header_mass_kg": float(state["header_mass_kg"])}


def energy_scale():
    delta_h = DEFAULT_PARAMETERS["steam_enthalpy_j_kg"] - DEFAULT_PARAMETERS["feedwater_enthalpy_j_kg"]
    return CAPACITY * 1000 / 3600 * delta_h * np.asarray(DEFAULT_PARAMETERS["boiler_tau_s"])


def features(state, action, availability, demand, params=None):
    params = PREDICTOR_PARAMETERS if params is None else params
    return np.r_[np.asarray(state["boiler_energy_j"]) / energy_scale(), action, availability,
                 pressure(state, params) / 10, float(demand) / 63]


def step(state, action, availability, demand_tph, params=None, energy_override=None, detailed=True):
    """Advance one minute with exact boiler heat integration and mass accounting.

    An optional learned next-energy estimate is projected into the interval
    [0, old energy + incoming heat]. Steam generation then follows the energy
    balance, so a learned correction cannot create steam energy from nothing.
    This numerical projection is recorded and is not a plant safety guarantee.
    """
    params = DEFAULT_PARAMETERS if params is None else params
    action = np.asarray(action, dtype=float)
    availability = np.asarray(availability, dtype=float)
    old_energy = np.asarray(state["boiler_energy_j"], dtype=float)
    old_mass = float(state["header_mass_kg"])
    if (action.shape != (3,) or availability.shape != (3,) or old_energy.shape != (3,)
            or not np.all(np.isfinite(np.r_[action, availability, old_energy, old_mass, demand_tph]))
            or np.any(old_energy < 0) or old_mass <= 0 or demand_tph < 0):
        raise ValueError("Process state/action/disturbance is outside the numeric model domain")
    if np.any(action < .12-1e-8) or np.any(action > 1+1e-8) or np.any(availability < 0) or np.any(availability > 1):
        raise ValueError("Process actuator/availability bounds exceeded")
    dt = params["step_seconds"]
    fuel_kg_s, eta, useful_w, tau = thermal_terms(action, availability, params)
    incoming_heat = useful_w * dt
    decay = np.exp(-dt / tau)
    next_energy = old_energy * decay + useful_w * tau * (1 - decay)
    guard = False
    if energy_override is not None:
        proposed = np.asarray(energy_override, dtype=float)
        if proposed.shape != (3,) or not np.all(np.isfinite(proposed)):
            raise ValueError("Invalid learned energy estimate")
        next_energy = np.clip(proposed, 0, old_energy + incoming_heat)
        guard = bool(np.any(abs(next_energy - proposed) > 1e-6))
    steam_heat = old_energy + incoming_heat - next_energy
    delta_h = params["steam_enthalpy_j_kg"] - params["feedwater_enthalpy_j_kg"]
    generated_kg = steam_heat / delta_h
    rt = params["steam_gas_constant_j_kg_k"] * params["steam_temperature_k"]
    p_before = pressure(state, params)
    downstream = params["downstream_pressure_bar_abs"]
    nominal = params["nominal_pressure_bar_abs"]
    pressure_delivery_factor = min(1., np.sqrt(max(p_before - downstream, 0.) / (nominal - downstream)))
    requested_kg = float(demand_tph) * 1000 / 3600 * dt
    minimum_mass = downstream * 1e5 * params["header_effective_volume_m3"] / rt
    removable_kg = max(0., old_mass + float(generated_kg.sum()) - minimum_mass)
    flow_request_kg = requested_kg * pressure_delivery_factor
    delivered_kg = min(flow_request_kg, removable_kg)
    inventory_limited = delivered_kg + 1e-8 < flow_request_kg
    before_relief_mass = old_mass + float(generated_kg.sum()) - delivered_kg
    relief_mass = params["relief_pressure_bar_abs"] * 1e5 * params["header_effective_volume_m3"] / rt
    vented_kg = max(0., before_relief_mass - relief_mass)
    next_mass = before_relief_mass - vented_kg
    next_state = {"boiler_energy_j": next_energy, "header_mass_kg": next_mass}
    p_after = pressure(next_state, params)
    factor = 3600 / dt / 1000
    if not detailed:
        return next_state, {"supply": float(generated_kg.sum()) * factor,
                            "delivered": delivered_kg * factor, "pressure": p_after,
                            "unserved": (requested_kg-delivered_kg)*factor, "guard_applied": guard}
    specific_u = params["steam_enthalpy_j_kg"] - rt
    header_delta_u = (next_mass - old_mass) * specific_u
    # Heat necessary to maintain the stated constant header temperature.
    header_heat_exchange = -rt * (next_mass - old_mass)
    fuel_energy = float(fuel_kg_s.sum()) * dt * params["fuel_lhv_j_kg"]
    boiler_loss = fuel_energy - float(incoming_heat.sum())
    feedwater_energy = float(generated_kg.sum()) * params["feedwater_enthalpy_j_kg"]
    outlet_energy = (delivered_kg + vented_kg) * params["steam_enthalpy_j_kg"]
    stored_delta = float((next_energy - old_energy).sum()) + header_delta_u
    mass_residual = next_mass - old_mass - (float(generated_kg.sum()) - delivered_kg - vented_kg)
    energy_residual = fuel_energy + feedwater_energy + header_heat_exchange - boiler_loss - outlet_energy - stored_delta
    events = []
    low, high = params["operating_pressure_bar_abs"]
    domain_low, domain_high = params["model_pressure_domain_bar_abs"]
    if p_after < low: events.append("pressure_low")
    if p_after > high: events.append("pressure_high")
    actual_capacity = float(CAPACITY @ (availability * np.asarray(params["efficiency_multiplier"])))
    if demand_tph > actual_capacity + 1e-6: events.append("demand_over_capacity")
    if requested_kg - delivered_kg > .001: events.append("delivery_shortfall")
    if inventory_limited: events.append("inventory_limited")
    if vented_kg > 1e-6: events.append("relief_venting")
    invalid = not (domain_low-1e-8 <= p_after <= domain_high+1e-8 and domain_low-1e-8 <= p_before <= domain_high+1e-8)
    if invalid: events.append("model_out_of_domain")
    if guard: events.append("predictor_guard")
    status = "model_invalid" if invalid else "outside_operating_range" if p_after < low or p_after > high else "constrained" if events else "normal"
    return next_state, {
        "supply": float(generated_kg.sum()) * factor,
        "steam_by_boiler": generated_kg * factor,
        "delivered": delivered_kg * factor,
        "unserved": (requested_kg - delivered_kg) * factor,
        "pressure": p_after,
        "fuel": float(fuel_kg_s.sum()) * 3600,
        "fuel_by_boiler": fuel_kg_s * 3600,
        "efficiency_by_boiler": eta,
        "efficiency": float(incoming_heat.sum()) / max(fuel_energy, 1e-9),
        "status": status, "events": events, "guard_applied": guard,
        "balance": {
            "header_mass_kg": next_mass, "header_energy_mj": next_mass * specific_u / 1e6,
            "boiler_storage_mj": (next_energy / 1e6).tolist(),
            "generated_kg": float(generated_kg.sum()), "delivered_kg": delivered_kg,
            "requested_kg": requested_kg, "unserved_kg": requested_kg - delivered_kg,
            "vented_kg": vented_kg, "header_heat_exchange_mj": header_heat_exchange / 1e6,
            "fuel_energy_mj": fuel_energy / 1e6, "boiler_heat_loss_mj": boiler_loss / 1e6,
            "feedwater_enthalpy_mj": feedwater_energy / 1e6,
            "mass_residual_kg": mass_residual, "energy_residual_mj": energy_residual / 1e6,
        },
    }


def assumptions():
    return [
        "Synthetic three-boiler teaching process; no calibrated plant parameters or industrial savings evidence.",
        "Each boiler stores useful heat; a perfect inner feedwater loop replaces generated steam mass. Drum level and two-phase dynamics are not represented.",
        "Header uses a constant 493.15 K superheated-steam ideal-gas approximation. Pressure is absolute bar.",
        "Header effective volume is an assumed compliance/storage parameter, not a geometry dimension or measured pipe volume.",
        "Heat exchange required to maintain the isothermal header is explicitly included in the energy balance.",
        "Delivery decreases with header/downstream pressure difference and is limited by removable steam inventory; unmet demand is never deleted.",
        "An ideal relief outlet removes and records surplus mass above the assumed relief pressure; it does not represent certified equipment protection.",
        "Boiler response parameters, enthalpies, efficiencies, heat losses, downstream pressure and valve relation are teaching assumptions.",
    ]
