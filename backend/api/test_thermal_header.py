"""Research-model checks; skip property-dependent checks if isolated DLL is absent."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from .research.thermal_header import (
    Boundary, FluxLedger, HeaderParameters, HeaderState, ThermalDependencyError,
    ThermalDomainError, ThermalHeader,
)


class ThermalParameterTests(unittest.TestCase):
    def test_invalid_parameters_and_boundaries_are_rejected(self):
        for changes in [{"effective_volume_m3": 0}, {"heat_transfer_ua_w_k": -1},
                        {"nominal_pressure_pa": 1e5}, {"ambient_temperature_k": float("nan")}]:
            with self.subTest(changes=changes), self.assertRaises(ThermalDomainError):
                HeaderParameters(**changes)
        for boundary in [Boundary(-1, 2.9e6, 1), Boundary(1, 2.9e6, -1), Boundary(1, float("inf"), 1)]:
            with self.assertRaises(ThermalDomainError):
                boundary.validate()

    def test_missing_dependency_does_not_fall_back_to_ideal_gas(self):
        with patch("api.research.thermal_header.import_module", side_effect=ImportError("not installed")):
            with self.assertRaisesRegex(ThermalDependencyError, "unavailable"):
                ThermalHeader()


class ThermalHeaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        target = Path(__file__).resolve().parents[2] / "tmp/research-coolprop-8.0.0"
        if not target.is_dir():
            raise unittest.SkipTest("Optional isolated CoolProp 8.0.0 research target is unavailable")
        sys.path.insert(0, str(target))
        try:
            import CoolProp
            if CoolProp.__version__ != "8.0.0" or not Path(CoolProp.__file__).resolve().is_relative_to(target):
                raise unittest.SkipTest("Pinned research CoolProp target is not the imported module")
            cls.cp = CoolProp
        finally:
            sys.path.remove(str(target))

    def test_heos_rho_u_round_trip_across_superheated_grid(self):
        model = ThermalHeader()
        for pressure in [2.1e5, 8.5e5, 1e6, 1.4e6, 1.9e6]:
            for temperature in [493.15, 553.15, 613.15]:
                prop = model.properties(model.initial_state(pressure, temperature))
                self.assertAlmostEqual(prop.pressure_pa / pressure, 1, places=8)
                self.assertAlmostEqual(prop.temperature_k / temperature, 1, places=8)

    def test_closed_adiabatic_header_is_constant(self):
        model = ThermalHeader(HeaderParameters(heat_transfer_ua_w_k=0))
        initial = model.initial_state()
        state = initial
        for _ in range(120):
            state = model.step(state, Boundary(0, 2.9e6, 0), 5).state
        self.assertEqual(state, initial)

    def test_closed_cooling_removes_energy_and_preserves_mass(self):
        model = ThermalHeader()
        initial = state = model.initial_state()
        ledger = FluxLedger()
        for _ in range(60):
            step = model.step(state, Boundary(0, 2.9e6, 0), 5)
            state, ledger = step.state, ledger + step.ledger
        self.assertEqual(state.mass_kg, initial.mass_kg)
        self.assertLess(model.properties(state).temperature_k, 493.15)
        self.assertLess(ledger.heat_to_fluid_j, 0)
        self.assertLess(abs(ledger.residuals(initial, state)["energy_j"]), 1e-3)

    def test_adiabatic_blowdown_preserves_specific_entropy(self):
        model = ThermalHeader(HeaderParameters(heat_transfer_ua_w_k=0))
        initial = state = model.initial_state()
        entropy = model.properties(initial).specific_entropy_j_kg_k
        for _ in range(12):
            state = model.step(state, Boundary(0, 2.9e6, 8), 5).state
        self.assertLess(abs(model.properties(state).specific_entropy_j_kg_k / entropy - 1), 1e-8)
        self.assertLess(model.properties(state).temperature_k, 493.15)

    def test_finite_delivery_and_relief_preserve_mass_and_energy(self):
        model = ThermalHeader()
        initial = state = model.initial_state(1.5e6, 553.15)
        ledger = FluxLedger()
        for _ in range(36):
            step = model.step(state, Boundary(12, 2.95e6, 40), 5)
            self.assertLessEqual(step.ledger.delivered_mass_kg, 20 * 5)
            self.assertLessEqual(step.ledger.vented_mass_kg, 8 * 5)
            state, ledger = step.state, ledger + step.ledger
        residual = ledger.residuals(initial, state)
        self.assertGreater(ledger.vented_mass_kg, 0)
        self.assertLess(ledger.delivered_mass_kg, ledger.requested_mass_kg)
        self.assertLess(abs(residual["mass_kg"]), 1e-8)
        self.assertLess(abs(residual["energy_j"]), 1e-3)

    def test_phase_domain_and_invalid_intermediate_states_are_rejected(self):
        model = ThermalHeader()
        fluid = self.cp.AbstractState("HEOS", "Water")
        fluid.update(self.cp.PQ_INPUTS, 1e6, .5)
        mass = fluid.rhomass() * model.parameters.effective_volume_m3
        two_phase = HeaderState(mass, mass * fluid.umass())
        with self.assertRaisesRegex(ThermalDomainError, "phase"):
            model.properties(two_phase)
        for state in [HeaderState(0, 1e9), HeaderState(-1, 1e9), HeaderState(1, float("nan"))]:
            with self.assertRaises(ThermalDomainError):
                model.properties(state)
        with self.assertRaisesRegex(ThermalDomainError, "domain"):
            model.initial_state(2.1e6, 553.15)
        with self.assertRaises(ThermalDomainError):
            model.initial_state(1e6, 300)
        with self.assertRaises(ThermalDomainError):
            model.step(model.initial_state(), Boundary(100_000, 2.9e6, 0), 5)
        with self.assertRaises(ThermalDomainError):
            model.step(model.initial_state(), Boundary(0, 2.9e6, 0), 60)

    def test_one_and_five_second_integration_agree_with_relief_switching(self):
        def integrate(dt):
            model = ThermalHeader()
            state = model.initial_state()
            prop = model.properties(state)
            inlet_h = prop.specific_enthalpy_j_kg + 750 * (prop.temperature_k - 298.15) / 12
            ledger, samples = FluxLedger(), {}
            for t in range(0, 600, dt):
                demand = 4 if 120 <= t < 360 else 12
                step = model.step(state, Boundary(12, inlet_h, demand), dt)
                state, ledger = step.state, ledger + step.ledger
                if (t + dt) % 5 == 0:
                    samples[t + dt] = (step.properties.pressure_pa, ledger.delivered_mass_kg)
            return samples
        one, five = integrate(1), integrate(5)
        self.assertLess(max(abs(five[t][0] / one[t][0] - 1) for t in five), .01)
        self.assertLess(max(abs(five[t][1] / one[t][1] - 1) for t in five), .01)
