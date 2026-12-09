"""DARCI mechanics kernel v2: provenance-bound, unit-explicit calculations.

This module intentionally computes mechanics quantities only when their required
physical inputs are explicit. It does not infer collision energy absorbed by a
vehicle, peak force, peak acceleration, fracture probability, or total-loss
probability from roadside speed and photographs.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Tuple


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _finite_positive(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and greater than zero")
    return value


def _finite_nonnegative(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return value


@dataclass(frozen=True)
class EvidenceReference:
    """Traceable source for a measured or externally supplied input."""
    artifact_id: str
    sha256: str
    source_type: str
    description: str

    def __post_init__(self) -> None:
        if not self.artifact_id.strip():
            raise ValueError("artifact_id is required")
        if not _SHA256_RE.fullmatch(self.sha256):
            raise ValueError("sha256 must be 64 lowercase hexadecimal characters")
        if not self.source_type.strip() or not self.description.strip():
            raise ValueError("source_type and description are required")


@dataclass(frozen=True)
class Measurement:
    """Scalar measurement with units, method, source lineage and uncertainty."""
    value: float
    unit: str
    method_id: str
    sources: Tuple[EvidenceReference, ...]
    standard_uncertainty: float
    component_id: str | None = None
    reference_frame: str | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(float(self.value)):
            raise ValueError("measurement value must be finite")
        if not self.unit.strip() or not self.method_id.strip():
            raise ValueError("unit and method_id are required")
        if not self.sources:
            raise ValueError("at least one evidence source is required")
        _finite_nonnegative("standard_uncertainty", self.standard_uncertainty)


@dataclass(frozen=True)
class MaterialModel:
    """Component-specific material property record; values require provenance."""
    component_id: str
    material_grade: str
    yield_strength_mpa: float
    yield_strength_standard_uncertainty_mpa: float
    source: EvidenceReference
    temperature_c: float
    loading_direction: str

    def __post_init__(self) -> None:
        if not self.component_id.strip() or not self.material_grade.strip():
            raise ValueError("component_id and material_grade are required")
        _finite_positive("yield_strength_mpa", self.yield_strength_mpa)
        _finite_nonnegative("yield_strength_standard_uncertainty_mpa", self.yield_strength_standard_uncertainty_mpa)
        if not math.isfinite(float(self.temperature_c)):
            raise ValueError("temperature_c must be finite")
        if not self.loading_direction.strip():
            raise ValueError("loading_direction is required")


@dataclass(frozen=True)
class JohnsonCookParameters:
    """Material-specific Johnson–Cook parameters with explicit strain conditions."""
    A_mpa: float
    B_mpa: float
    n: float
    C: float
    m: float
    reference_strain_rate_s_inv: float
    source: EvidenceReference

    def __post_init__(self) -> None:
        _finite_positive("A_mpa", self.A_mpa)
        _finite_nonnegative("B_mpa", self.B_mpa)
        _finite_positive("n", self.n)
        _finite_nonnegative("C", self.C)
        _finite_positive("m", self.m)
        _finite_positive("reference_strain_rate_s_inv", self.reference_strain_rate_s_inv)


@dataclass(frozen=True)
class MechanicsResult:
    value: float
    unit: str
    quantity: str
    method_id: str
    sources: Tuple[EvidenceReference, ...]
    standard_uncertainty: float
    assumptions: Tuple[str, ...] = ()


def vehicle_kinetic_energy_j(mass_kg: float, speed_mps: float) -> float:
    """Translational kinetic energy in the stated reference frame; not absorbed energy."""
    mass = _finite_positive("mass_kg", mass_kg)
    speed = _finite_nonnegative("speed_mps", speed_mps)
    return 0.5 * mass * speed * speed


def two_body_relative_kinetic_energy_j(
    mass_1_kg: float, mass_2_kg: float, closing_speed_mps: float
) -> float:
    """Relative translational energy in the two-body center-of-mass frame.

    closing_speed_mps is scalar relative speed along the modeled collision axis.
    This reduced-mass model omits tangential, rotational and multi-contact effects.
    It is not energy absorbed by either vehicle or any particular crush zone.
    """
    m1 = _finite_positive("mass_1_kg", mass_1_kg)
    m2 = _finite_positive("mass_2_kg", mass_2_kg)
    speed = _finite_nonnegative("closing_speed_mps", closing_speed_mps)
    reduced_mass = (m1 * m2) / (m1 + m2)
    return 0.5 * reduced_mass * speed * speed


def average_work_equivalent_force_n(
    work_energy_j: float, deformation_distance_m: float
) -> float:
    """Average work-equivalent force W/d, not peak impact force.

    work_energy_j must already represent work allocated to the specified
    deformation mode/component; total vehicle kinetic energy is not a valid
    substitute without a supported energy-allocation model.
    """
    work = _finite_nonnegative("work_energy_j", work_energy_j)
    distance = _finite_positive("deformation_distance_m", deformation_distance_m)
    return work / distance


def nominal_stress_mpa(force_n: float, loaded_area_m2: float) -> float:
    """Nominal average stress F/A in MPa; not local continuum stress."""
    force = _finite_nonnegative("force_n", force_n)
    area = _finite_positive("loaded_area_m2", loaded_area_m2)
    return force / area / 1_000_000.0


def yield_ratio(nominal_stress_mpa_value: float, yield_strength_mpa: float) -> float:
    """Nominal stress / sourced component yield strength; not a failure probability."""
    stress = _finite_nonnegative("nominal_stress_mpa", nominal_stress_mpa_value)
    strength = _finite_positive("yield_strength_mpa", yield_strength_mpa)
    return stress / strength


def johnson_cook_flow_stress_mpa(
    *,
    parameters: JohnsonCookParameters,
    plastic_strain: float,
    strain_rate_s_inv: float,
    temperature_homologous: float,
) -> float:
    """Evaluate Johnson–Cook flow stress with explicit, dimensionally valid inputs.

    The caller remains responsible for establishing that the material parameters
    and constitutive model apply to the component and loading regime.
    """
    eps = _finite_nonnegative("plastic_strain", plastic_strain)
    rate = _finite_positive("strain_rate_s_inv", strain_rate_s_inv)
    t_star = float(temperature_homologous)
    if not math.isfinite(t_star) or not 0.0 <= t_star <= 1.0:
        raise ValueError("temperature_homologous must be finite and in [0, 1]")
    p = parameters
    strain_term = p.A_mpa + p.B_mpa * (eps ** p.n)
    rate_term = 1.0 + p.C * math.log(rate / p.reference_strain_rate_s_inv)
    thermal_term = 1.0 - (t_star ** p.m)
    result = strain_term * rate_term * thermal_term
    if not math.isfinite(result) or result < 0:
        raise ValueError("Johnson–Cook result is outside the supported physical domain")
    return result


def mechanics_result(
    *,
    value: float,
    unit: str,
    quantity: str,
    method_id: str,
    sources: Tuple[EvidenceReference, ...],
    standard_uncertainty: float,
    assumptions: Tuple[str, ...] = (),
) -> MechanicsResult:
    """Build a result envelope preserving input lineage and explicit assumptions."""
    if not sources:
        raise ValueError("at least one evidence source is required")
    if not math.isfinite(float(value)):
        raise ValueError("result value must be finite")
    if not all((unit.strip(), quantity.strip(), method_id.strip())):
        raise ValueError("unit, quantity and method_id are required")
    uncertainty = _finite_nonnegative('standard_uncertainty', standard_uncertainty)
    return MechanicsResult(
        value=float(value), unit=unit, quantity=quantity, method_id=method_id,
        sources=tuple(sources), standard_uncertainty=uncertainty,
        assumptions=tuple(assumptions),
    )


def _require_unit(measurement: Measurement, expected: str, name: str) -> None:
    if measurement.unit != expected:
        raise ValueError(f"{name} must use unit {expected!r}; received {measurement.unit!r}")


def _merge_sources(*measurements: Measurement) -> Tuple[EvidenceReference, ...]:
    merged = {}
    for measurement in measurements:
        for source in measurement.sources:
            merged[(source.artifact_id, source.sha256)] = source
    return tuple(merged.values())


def vehicle_kinetic_energy_result(mass: Measurement, speed: Measurement) -> MechanicsResult:
    """Provenance-preserving E_k result; first-order uncertainty assumes independent inputs."""
    _require_unit(mass, "kg", "mass")
    _require_unit(speed, "m/s", "speed")
    if not speed.reference_frame or not speed.reference_frame.strip():
        raise ValueError("speed measurement must declare its reference_frame")
    value = vehicle_kinetic_energy_j(mass.value, speed.value)
    uncertainty = math.sqrt(
        (0.5 * speed.value * speed.value * mass.standard_uncertainty) ** 2
        + (mass.value * speed.value * speed.standard_uncertainty) ** 2
    )
    return mechanics_result(
        value=value, unit="J", quantity="vehicle_translational_kinetic_energy",
        method_id="darci-ke-v2", sources=_merge_sources(mass, speed),
        standard_uncertainty=uncertainty,
        assumptions=(f"reference_frame={speed.reference_frame}",
                     "input uncertainties treated as independent"),
    )


def average_work_equivalent_force_result(
    work_energy: Measurement, deformation_distance: Measurement
) -> MechanicsResult:
    """Provenance-preserving F_avg; work must already be allocated to a component."""
    _require_unit(work_energy, "J", "work_energy")
    _require_unit(deformation_distance, "m", "deformation_distance")
    if not work_energy.component_id or work_energy.component_id != deformation_distance.component_id:
        raise ValueError("component work and deformation distance must identify the same component")
    w, d = work_energy.value, deformation_distance.value
    value = average_work_equivalent_force_n(w, d)
    uncertainty = math.sqrt(
        (work_energy.standard_uncertainty / d) ** 2
        + (w * deformation_distance.standard_uncertainty / (d * d)) ** 2
    )
    return mechanics_result(
        value=value, unit="N", quantity="average_work_equivalent_force",
        method_id="darci-work-force-v2", sources=_merge_sources(work_energy, deformation_distance),
        standard_uncertainty=uncertainty,
        assumptions=("work input is already allocated to the defined component/deformation mode",
                     "input uncertainties treated as independent"),
    )


def nominal_stress_result(force: Measurement, loaded_area: Measurement) -> MechanicsResult:
    """Provenance-preserving nominal stress; not local continuum stress."""
    _require_unit(force, "N", "force")
    _require_unit(loaded_area, "m^2", "loaded_area")
    if not force.component_id or force.component_id != loaded_area.component_id:
        raise ValueError("force and loaded area must identify the same component")
    f, a = force.value, loaded_area.value
    value = nominal_stress_mpa(f, a)
    scale = 1_000_000.0
    uncertainty = math.sqrt(
        (force.standard_uncertainty / a / scale) ** 2
        + (f * loaded_area.standard_uncertainty / (a * a) / scale) ** 2
    )
    return mechanics_result(
        value=value, unit="MPa", quantity="nominal_average_stress",
        method_id="darci-nominal-stress-v2", sources=_merge_sources(force, loaded_area),
        standard_uncertainty=uncertainty,
        assumptions=("uniform nominal force over the defined loaded area",
                     "input uncertainties treated as independent"),
    )


def yield_ratio_result(stress: Measurement, yield_strength: Measurement) -> MechanicsResult:
    """Provenance-preserving dimensionless yield comparison."""
    _require_unit(stress, "MPa", "nominal_stress")
    _require_unit(yield_strength, "MPa", "yield_strength")
    if not stress.component_id or stress.component_id != yield_strength.component_id:
        raise ValueError("stress and yield strength must identify the same component")
    s, y = stress.value, yield_strength.value
    value = yield_ratio(s, y)
    uncertainty = math.sqrt(
        (stress.standard_uncertainty / y) ** 2
        + (s * yield_strength.standard_uncertainty / (y * y)) ** 2
    )
    return mechanics_result(
        value=value, unit="1", quantity="nominal_yield_ratio",
        method_id="darci-yield-ratio-v2", sources=_merge_sources(stress, yield_strength),
        standard_uncertainty=uncertainty,
        assumptions=("stress and yield strength refer to the same component and applicable condition",
                     "input uncertainties treated as independent"),
    )



def yield_ratio_for_component(stress: Measurement, material: MaterialModel) -> MechanicsResult:
    """Compare nominal stress with sourced yield strength for the same component."""
    _require_unit(stress, "MPa", "nominal_stress")
    if not stress.component_id or stress.component_id != material.component_id:
        raise ValueError("stress and material record must identify the same component")
    value = yield_ratio(stress.value, material.yield_strength_mpa)
    sy = material.yield_strength_mpa
    uncertainty = math.sqrt(
        (stress.standard_uncertainty / sy) ** 2
        + (stress.value * material.yield_strength_standard_uncertainty_mpa / (sy * sy)) ** 2
    )
    source_map = {(item.artifact_id, item.sha256): item for item in (*stress.sources, material.source)}
    sources = tuple(source_map.values())
    return mechanics_result(
        value=value, unit="1", quantity="component_nominal_yield_ratio",
        method_id="darci-component-yield-ratio-v2", sources=sources,
        standard_uncertainty=uncertainty,
        assumptions=(f"component_id={material.component_id}",
                     f"material_grade={material.material_grade}",
                     f"loading_direction={material.loading_direction}",
                     "temperature and material condition must be applicable to the event"),
    )


def two_body_relative_kinetic_energy_result(
    mass_1: Measurement,
    mass_2: Measurement,
    closing_speed: Measurement,
) -> MechanicsResult:
    """Provenance-preserving two-body relative energy with first-order uncertainty."""
    _require_unit(mass_1, "kg", "mass_1")
    _require_unit(mass_2, "kg", "mass_2")
    _require_unit(closing_speed, "m/s", "closing_speed")
    if not closing_speed.reference_frame or not closing_speed.reference_frame.strip():
        raise ValueError("closing speed measurement must declare its reference_frame")
    m1, m2, v = mass_1.value, mass_2.value, closing_speed.value
    value = two_body_relative_kinetic_energy_j(m1, m2, v)
    denominator = (m1 + m2) ** 2
    d_e_dm1 = 0.5 * v * v * (m2 * m2 / denominator)
    d_e_dm2 = 0.5 * v * v * (m1 * m1 / denominator)
    reduced_mass = (m1 * m2) / (m1 + m2)
    d_e_dv = reduced_mass * v
    uncertainty = math.sqrt(
        (d_e_dm1 * mass_1.standard_uncertainty) ** 2
        + (d_e_dm2 * mass_2.standard_uncertainty) ** 2
        + (d_e_dv * closing_speed.standard_uncertainty) ** 2
    )
    return mechanics_result(
        value=value, unit="J", quantity="two_body_relative_translational_kinetic_energy",
        method_id="darci-two-body-relative-ke-v2",
        sources=_merge_sources(mass_1, mass_2, closing_speed),
        standard_uncertainty=uncertainty,
        assumptions=(
            f"closing_speed_reference_frame={closing_speed.reference_frame}",
            "one-dimensional scalar closing speed along the modeled collision axis",
            "reduced-mass center-of-mass frame; no allocation to either vehicle or crush zone",
            "input uncertainties treated as independent",
        ),
    )


def johnson_cook_flow_stress_result(
    *,
    parameters: JohnsonCookParameters,
    plastic_strain: Measurement,
    strain_rate: Measurement,
    temperature_homologous: Measurement,
    combined_standard_uncertainty_mpa: float,
    uncertainty_source: EvidenceReference,
) -> MechanicsResult:
    """Provenance-bearing Johnson–Cook result with externally substantiated uncertainty.

    The caller supplies the combined output uncertainty because constitutive
    parameter covariance and parameter uncertainty are material-test specific;
    this function does not invent them or assume they are zero.
    """
    _require_unit(plastic_strain, "1", "plastic_strain")
    _require_unit(strain_rate, "1/s", "strain_rate")
    _require_unit(temperature_homologous, "1", "temperature_homologous")
    value = johnson_cook_flow_stress_mpa(
        parameters=parameters,
        plastic_strain=plastic_strain.value,
        strain_rate_s_inv=strain_rate.value,
        temperature_homologous=temperature_homologous.value,
    )
    sources = _merge_sources(plastic_strain, strain_rate, temperature_homologous)
    source_map = {(item.artifact_id, item.sha256): item for item in (*sources, parameters.source, uncertainty_source)}
    return mechanics_result(
        value=value, unit="MPa", quantity="johnson_cook_flow_stress",
        method_id="darci-johnson-cook-flow-stress-v2",
        sources=tuple(source_map.values()),
        standard_uncertainty=combined_standard_uncertainty_mpa,
        assumptions=(
            f"combined output uncertainty source={uncertainty_source.artifact_id}",
            "combined output uncertainty is supplied by a material-test-specific uncertainty analysis",
            "Johnson-Cook parameter covariance and model applicability must be substantiated by the caller",
            "equation evaluation alone is not a component failure prediction",
        ),
    )
