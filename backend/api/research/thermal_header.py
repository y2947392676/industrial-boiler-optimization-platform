"""A rigid, well-mixed, non-isothermal *single-phase* steam header experiment.

State: total mass M [kg], total internal energy U [J]. HEOS::Water recovers
P,T,h from rho=M/V and u=U/M without imposing a phase. This is not a boiler,
drum, calibrated pipe geometry, certified valve, or production control model.
CoolProp is deliberately optional and loaded only when constructing the model.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from importlib import import_module
import math


MODEL_VERSION = "thermal-header-heos-experiment-1.0"


class ThermalDomainError(ValueError):
    """Invalid numeric state, unsupported phase, or declared experiment domain."""


class ThermalDependencyError(RuntimeError):
    """Pinned research dependency is unavailable; never silently use ideal gas."""


@dataclass(frozen=True)
class HeaderParameters:
    # ALL values are uncalibrated experiment assumptions, not plant specifications.
    effective_volume_m3: float = 1200.0
    ambient_temperature_k: float = 298.15
    heat_transfer_ua_w_k: float = 750.0
    downstream_pressure_pa: float = 200_000.0
    nominal_pressure_pa: float = 1_000_000.0
    delivery_at_nominal_kg_s: float = 15.0
    delivery_max_kg_s: float = 20.0
    relief_open_pressure_pa: float = 1_200_000.0
    relief_reference_delta_pa: float = 100_000.0
    relief_at_reference_kg_s: float = 4.0
    relief_max_kg_s: float = 8.0
    pressure_min_pa: float = 200_000.0
    pressure_max_pa: float = 2_000_000.0
    temperature_min_k: float = 350.0
    temperature_max_k: float = 630.0
    max_step_seconds: float = 5.0

    def __post_init__(self):
        if not all(math.isfinite(v) for v in asdict(self).values()):
            raise ThermalDomainError("All parameters must be finite")
        positive = (self.effective_volume_m3, self.ambient_temperature_k,
                    self.relief_reference_delta_pa, self.max_step_seconds,
                    self.pressure_min_pa, self.temperature_min_k)
        nonnegative = (self.heat_transfer_ua_w_k, self.downstream_pressure_pa,
                       self.delivery_at_nominal_kg_s, self.delivery_max_kg_s,
                       self.relief_at_reference_kg_s, self.relief_max_kg_s)
        if min(positive) <= 0 or min(nonnegative) < 0:
            raise ThermalDomainError("Positive/nonnegative parameter requirement violated")
        if not (self.downstream_pressure_pa < self.nominal_pressure_pa
                < self.relief_open_pressure_pa < self.pressure_max_pa):
            raise ThermalDomainError("Require downstream < nominal < relief < maximum pressure")
        if self.pressure_min_pa >= self.pressure_max_pa or self.temperature_min_k >= self.temperature_max_k:
            raise ThermalDomainError("Invalid experiment domain bounds")


@dataclass(frozen=True)
class HeaderState:
    mass_kg: float
    internal_energy_j: float


@dataclass(frozen=True)
class Boundary:
    inlet_kg_s: float
    inlet_enthalpy_j_kg: float
    demand_kg_s: float

    def validate(self):
        if not all(math.isfinite(v) for v in asdict(self).values()):
            raise ThermalDomainError("Boundary inputs must be finite")
        if self.inlet_kg_s < 0 or self.demand_kg_s < 0 or self.inlet_enthalpy_j_kg <= 0:
            raise ThermalDomainError("Flows must be nonnegative and inlet enthalpy positive")


@dataclass(frozen=True)
class Properties:
    pressure_pa: float
    temperature_k: float
    density_kg_m3: float
    specific_internal_energy_j_kg: float
    specific_enthalpy_j_kg: float
    specific_entropy_j_kg_k: float
    phase: str = "gas"


@dataclass(frozen=True)
class FluxLedger:
    inlet_mass_kg: float = 0.0
    delivered_mass_kg: float = 0.0
    vented_mass_kg: float = 0.0
    inlet_enthalpy_j: float = 0.0
    delivered_enthalpy_j: float = 0.0
    vented_enthalpy_j: float = 0.0
    heat_to_fluid_j: float = 0.0
    requested_mass_kg: float = 0.0

    def __add__(self, other):
        return FluxLedger(**{k: v + getattr(other, k) for k, v in asdict(self).items()})

    def residuals(self, before: HeaderState, after: HeaderState):
        mass = after.mass_kg - before.mass_kg - (self.inlet_mass_kg - self.delivered_mass_kg - self.vented_mass_kg)
        energy = (after.internal_energy_j - before.internal_energy_j
                  - (self.inlet_enthalpy_j - self.delivered_enthalpy_j
                     - self.vented_enthalpy_j + self.heat_to_fluid_j))
        return {"mass_kg": mass, "energy_j": energy}


@dataclass(frozen=True)
class StepResult:
    state: HeaderState
    properties: Properties
    ledger: FluxLedger
    mass_residual_kg: float
    energy_residual_j: float


class ThermalHeader:
    """One mutable CoolProp workspace per model; do not share between threads."""

    def __init__(self, parameters: HeaderParameters | None = None):
        self.parameters = parameters or HeaderParameters()
        try:
            self.cp = import_module("CoolProp")
        except ImportError as exc:
            raise ThermalDependencyError("CoolProp 8.0.0 research target is unavailable") from exc
        if self.cp.__version__ != "8.0.0":
            raise ThermalDependencyError(f"Expected CoolProp 8.0.0, got {self.cp.__version__}")
        self._fluid = self.cp.AbstractState("HEOS", "Water")

    def _properties(self) -> Properties:
        # Never specify/force gas: detect a two-phase or liquid state and reject it.
        phase = self._fluid.phase()
        if phase != self.cp.iphase_gas:
            raise ThermalDomainError(f"Unsupported phase {phase}; require superheated single-phase gas")
        result = Properties(self._fluid.p(), self._fluid.T(), self._fluid.rhomass(),
                            self._fluid.umass(), self._fluid.hmass(), self._fluid.smass())
        p = self.parameters
        if not all(math.isfinite(v) for k, v in asdict(result).items() if k != "phase"):
            raise ThermalDomainError("HEOS returned a non-finite property")
        if not p.pressure_min_pa <= result.pressure_pa <= p.pressure_max_pa:
            raise ThermalDomainError(f"Pressure {result.pressure_pa} Pa outside declared experiment domain")
        if not p.temperature_min_k <= result.temperature_k <= p.temperature_max_k:
            raise ThermalDomainError(f"Temperature {result.temperature_k} K outside declared experiment domain")
        return result

    def initial_state(self, pressure_pa: float = 1e6, temperature_k: float = 493.15) -> HeaderState:
        if not all(math.isfinite(v) and v > 0 for v in [pressure_pa, temperature_k]):
            raise ThermalDomainError("Initial P/T must be finite and positive")
        try:
            self._fluid.update(self.cp.PT_INPUTS, pressure_pa, temperature_k)
            properties = self._properties()
        except ValueError as exc:
            raise ThermalDomainError(f"Initial state rejected: {exc}") from exc
        mass = properties.density_kg_m3 * self.parameters.effective_volume_m3
        return HeaderState(mass, mass * properties.specific_internal_energy_j_kg)

    def properties(self, state: HeaderState) -> Properties:
        if not (math.isfinite(state.mass_kg) and state.mass_kg > 0
                and math.isfinite(state.internal_energy_j) and state.internal_energy_j > 0):
            raise ThermalDomainError("Mass and internal energy must be finite and positive")
        try:
            self._fluid.update(self.cp.DmassUmass_INPUTS,
                               state.mass_kg / self.parameters.effective_volume_m3,
                               state.internal_energy_j / state.mass_kg)
            return self._properties()
        except ValueError as exc:
            raise ThermalDomainError(f"rho/u inversion rejected: {exc}") from exc

    def flux_rates(self, state: HeaderState, boundary: Boundary) -> FluxLedger:
        boundary.validate()
        prop, p = self.properties(state), self.parameters
        # Empirical finite valve hypotheses, NOT compressible-valve sizing laws.
        # These limits are constitutive flow constraints, never state clipping.
        delivery_capacity = min(p.delivery_max_kg_s, p.delivery_at_nominal_kg_s * math.sqrt(
            max(0.0, prop.pressure_pa - p.downstream_pressure_pa)
            / (p.nominal_pressure_pa - p.downstream_pressure_pa)))
        delivery = min(boundary.demand_kg_s, delivery_capacity)
        relief = min(p.relief_max_kg_s, p.relief_at_reference_kg_s * math.sqrt(
            max(0.0, prop.pressure_pa - p.relief_open_pressure_pa) / p.relief_reference_delta_pa))
        heat_to_fluid = p.heat_transfer_ua_w_k * (p.ambient_temperature_k - prop.temperature_k)
        return FluxLedger(boundary.inlet_kg_s, delivery, relief,
                          boundary.inlet_kg_s * boundary.inlet_enthalpy_j_kg,
                          delivery * prop.specific_enthalpy_j_kg,
                          relief * prop.specific_enthalpy_j_kg,
                          heat_to_fluid, boundary.demand_kg_s)

    def step(self, state: HeaderState, boundary: Boundary, dt_s: float) -> StepResult:
        if not math.isfinite(dt_s) or not 0 < dt_s <= self.parameters.max_step_seconds:
            raise ThermalDomainError(f"Step must be >0 and <= {self.parameters.max_step_seconds} s")
        boundary.validate()

        def advanced(start, rate, dt):
            return HeaderState(start.mass_kg + dt * (rate.inlet_mass_kg - rate.delivered_mass_kg - rate.vented_mass_kg),
                               start.internal_energy_j + dt * (rate.inlet_enthalpy_j - rate.delivered_enthalpy_j
                                                                - rate.vented_enthalpy_j + rate.heat_to_fluid_j))

        # RK4 and flux quadrature use identical stage weights, preserving the
        # mass/energy ledger. Every stage AND accepted result must remain valid.
        k1 = self.flux_rates(state, boundary)
        k2 = self.flux_rates(advanced(state, k1, dt_s / 2), boundary)
        k3 = self.flux_rates(advanced(state, k2, dt_s / 2), boundary)
        k4 = self.flux_rates(advanced(state, k3, dt_s), boundary)
        ledger = FluxLedger(**{k: dt_s / 6 * (v + 2 * getattr(k2, k) + 2 * getattr(k3, k) + getattr(k4, k))
                               for k, v in asdict(k1).items()})
        result = advanced(state, ledger, 1)
        properties = self.properties(result)
        residual = ledger.residuals(state, result)
        return StepResult(result, properties, ledger, residual["mass_kg"], residual["energy_j"])
