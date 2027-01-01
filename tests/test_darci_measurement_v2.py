from __future__ import annotations

import math
import pytest

from backend.app.physics.darci_measurement_v2 import (
    EvidenceReference,
    JohnsonCookParameters,
    MaterialModel,
    Measurement,
    average_work_equivalent_force_n,
    average_work_equivalent_force_result,
    johnson_cook_flow_stress_mpa,
    johnson_cook_flow_stress_result,
    mechanics_result,
    nominal_stress_mpa,
    nominal_stress_result,
    two_body_relative_kinetic_energy_j,
    two_body_relative_kinetic_energy_result,
    vehicle_kinetic_energy_j,
    vehicle_kinetic_energy_result,
    yield_ratio,
    yield_ratio_result,
    yield_ratio_for_component,
)


@pytest.fixture
def source():
    return EvidenceReference(
        artifact_id="artifact-001",
        sha256="a" * 64,
        source_type="oem_material_specification",
        description="Example source fixture",
    )


def test_vehicle_kinetic_energy_is_reference_frame_quantity():
    assert vehicle_kinetic_energy_j(1500.0, 10.0) == pytest.approx(75_000.0)


def test_two_body_relative_energy_uses_reduced_mass():
    assert two_body_relative_kinetic_energy_j(1500.0, 1500.0, 10.0) == pytest.approx(37_500.0)


def test_work_energy_force_is_average_work_equivalent_force():
    assert average_work_equivalent_force_n(75_000.0, 0.5) == pytest.approx(150_000.0)


def test_stress_conversion_is_newtons_per_square_metre_to_mpa():
    assert nominal_stress_mpa(150_000.0, 0.01) == pytest.approx(15.0)


def test_yield_ratio_is_dimensionless_and_not_probability():
    assert yield_ratio(15.0, 300.0) == pytest.approx(0.05)


def test_measurement_requires_provenance(source):
    measurement = Measurement(
        value=15.0, unit="MPa", method_id="nominal-stress-v2",
        sources=(source,), standard_uncertainty=1.2,
    )
    assert measurement.sources[0].artifact_id == "artifact-001"
    with pytest.raises(ValueError):
        Measurement(value=15.0, unit="MPa", method_id="m", sources=(), standard_uncertainty=0.0)


def test_material_model_requires_component_and_source(source):
    model = MaterialModel(
        component_id="front-rail-left", material_grade="example-grade",
        yield_strength_mpa=300.0, yield_strength_standard_uncertainty_mpa=5.0,
        source=source, temperature_c=20.0,
        loading_direction="longitudinal",
    )
    assert model.yield_strength_mpa == 300.0


def test_johnson_cook_requires_physical_strain_rate_and_explicit_parameters(source):
    params = JohnsonCookParameters(
        A_mpa=250.0, B_mpa=300.0, n=0.3, C=0.02, m=0.8,
        reference_strain_rate_s_inv=1.0, source=source,
    )
    result = johnson_cook_flow_stress_mpa(
        parameters=params, plastic_strain=0.1, strain_rate_s_inv=10.0,
        temperature_homologous=0.2,
    )
    assert result > 0
    with pytest.raises(ValueError):
        johnson_cook_flow_stress_mpa(
            parameters=params, plastic_strain=0.1, strain_rate_s_inv=0.0,
            temperature_homologous=0.2,
        )


def test_mechanics_result_preserves_source_lineage(source):
    result = mechanics_result(
        value=15.0, unit="MPa", quantity="nominal_average_stress",
        method_id="nominal-stress-v2", sources=(source,), standard_uncertainty=0.5,
        assumptions=("uniform nominal load over defined area",),
    )
    assert result.sources[0].artifact_id == "artifact-001"
    assert result.sources[0].sha256 == "a" * 64
    assert result.standard_uncertainty == 0.5
    assert result.assumptions


@pytest.mark.parametrize(
    "fn,args",
    [
        (vehicle_kinetic_energy_j, (0.0, 10.0)),
        (vehicle_kinetic_energy_j, (1500.0, math.inf)),
        (two_body_relative_kinetic_energy_j, (1500.0, 0.0, 10.0)),
        (average_work_equivalent_force_n, (1000.0, 0.0)),
        (nominal_stress_mpa, (1000.0, 0.0)),
        (yield_ratio, (10.0, 0.0)),
    ],
)
def test_invalid_physical_inputs_are_rejected(fn, args):
    with pytest.raises(ValueError):
        fn(*args)


def test_provenance_result_propagates_uncertainty_and_all_sources(source):
    mass = Measurement(1500.0, "kg", "scale-v1", (source,), 2.0)
    speed = Measurement(10.0, "m/s", "speed-reconstruction-v1", (source,), 0.2, reference_frame="ground-frame")
    result = vehicle_kinetic_energy_result(mass, speed)
    assert result.value == pytest.approx(75_000.0)
    assert result.unit == "J"
    assert result.sources[0].sha256 == source.sha256
    assert result.standard_uncertainty > 0
    assert "independent" in " ".join(result.assumptions)


def test_provenance_stress_and_yield_results_keep_input_lineage(source):
    force = Measurement(150_000.0, "N", "force-method-v1", (source,), 100.0, "front-rail-left")
    area = Measurement(0.01, "m^2", "area-method-v1", (source,), 0.0001, "front-rail-left")
    stress = nominal_stress_result(force, area)
    assert stress.value == pytest.approx(15.0)
    strength = Measurement(300.0, "MPa", "material-test-v1", (source,), 5.0, "front-rail-left")
    ratio = yield_ratio_result(
        Measurement(stress.value, "MPa", "nominal-stress-v2", stress.sources,
                    stress.standard_uncertainty, "front-rail-left"),
        strength,
    )
    assert ratio.value == pytest.approx(0.05)
    assert ratio.sources[0].sha256 == source.sha256


def test_provenance_work_force_requires_component_work_and_units(source):
    work = Measurement(75_000.0, "J", "component-work-balance-v1", (source,), 500.0, "front-rail-left")
    distance = Measurement(0.5, "m", "crush-measurement-v1", (source,), 0.005, "front-rail-left")
    result = average_work_equivalent_force_result(work, distance)
    assert result.value == pytest.approx(150_000.0)
    assert "allocated" in " ".join(result.assumptions)
    wrong_unit = Measurement(50.0, "cm", "crush-measurement-v1", (source,), 1.0, "front-rail-left")
    with pytest.raises(ValueError):
        average_work_equivalent_force_result(work, wrong_unit)


def test_component_yield_comparison_requires_same_component_and_sourced_material(source):
    material = MaterialModel(
        component_id="front-rail-left", material_grade="example-grade",
        yield_strength_mpa=300.0, yield_strength_standard_uncertainty_mpa=5.0,
        source=source, temperature_c=20.0, loading_direction="longitudinal",
    )
    stress = Measurement(
        value=150.0, unit="MPa", method_id="stress-v2", sources=(source,),
        standard_uncertainty=2.0, component_id="front-rail-left",
    )
    result = yield_ratio_for_component(stress, material)
    assert result.value == pytest.approx(0.5)
    assert result.standard_uncertainty > 0
    assert len(result.sources) == 1
    mismatched = Measurement(
        value=150.0, unit="MPa", method_id="stress-v2", sources=(source,),
        standard_uncertainty=2.0, component_id="rear-rail",
    )
    with pytest.raises(ValueError):
        yield_ratio_for_component(mismatched, material)


def test_vehicle_energy_result_rejects_undeclared_reference_frame(source):
    mass = Measurement(1500.0, "kg", "scale-v1", (source,), 2.0)
    speed = Measurement(10.0, "m/s", "speed-v1", (source,), 0.2)
    with pytest.raises(ValueError):
        vehicle_kinetic_energy_result(mass, speed)


def test_two_body_result_propagates_uncertainty_and_retains_distinct_sources(source):
    source_2 = EvidenceReference(
        artifact_id="artifact-002", sha256="b" * 64,
        source_type="vehicle_specification", description="Second vehicle mass record",
    )
    m1 = Measurement(1500.0, "kg", "weighing-v1", (source,), 2.0)
    m2 = Measurement(1500.0, "kg", "vehicle-spec-v1", (source_2,), 5.0)
    closing = Measurement(
        10.0, "m/s", "collision-reconstruction-v1", (source,), 0.2,
        reference_frame="ground-frame",
    )
    result = two_body_relative_kinetic_energy_result(m1, m2, closing)
    assert result.value == pytest.approx(37_500.0)
    assert result.unit == "J"
    assert result.standard_uncertainty > 0
    assert {item.artifact_id for item in result.sources} == {"artifact-001", "artifact-002"}
    assert "no allocation" in " ".join(result.assumptions)


def test_two_body_result_requires_closing_speed_reference_frame(source):
    m1 = Measurement(1500.0, "kg", "weighing-v1", (source,), 2.0)
    m2 = Measurement(1500.0, "kg", "weighing-v1", (source,), 2.0)
    closing = Measurement(10.0, "m/s", "reconstruction-v1", (source,), 0.2)
    with pytest.raises(ValueError):
        two_body_relative_kinetic_energy_result(m1, m2, closing)


def test_johnson_cook_result_preserves_parameter_and_measurement_sources(source):
    parameter_source = EvidenceReference(
        artifact_id="material-test-parameter-set", sha256="c" * 64,
        source_type="constitutive_material_test", description="Calibrated parameter set",
    )
    params = JohnsonCookParameters(
        A_mpa=250.0, B_mpa=300.0, n=0.3, C=0.02, m=0.8,
        reference_strain_rate_s_inv=1.0, source=parameter_source,
    )
    eps = Measurement(0.1, "1", "strain-measurement-v1", (source,), 0.002)
    rate = Measurement(10.0, "1/s", "strain-rate-reconstruction-v1", (source,), 0.1)
    temp = Measurement(0.2, "1", "homologous-temperature-v1", (source,), 0.01)
    uncertainty_source = EvidenceReference(
        artifact_id="jc-uncertainty-analysis", sha256="d" * 64,
        source_type="uncertainty_analysis", description="Combined flow-stress uncertainty budget",
    )
    result = johnson_cook_flow_stress_result(
        parameters=params, plastic_strain=eps, strain_rate=rate,
        temperature_homologous=temp, combined_standard_uncertainty_mpa=8.0,
        uncertainty_source=uncertainty_source,
    )
    assert result.value > 0
    assert result.unit == "MPa"
    assert result.standard_uncertainty == pytest.approx(8.0)
    assert {item.artifact_id for item in result.sources} == {
        "artifact-001", "material-test-parameter-set", "jc-uncertainty-analysis"
    }
    assert "covariance" in " ".join(result.assumptions)


def test_johnson_cook_result_rejects_wrong_measurement_units(source):
    params = JohnsonCookParameters(
        A_mpa=250.0, B_mpa=300.0, n=0.3, C=0.02, m=0.8,
        reference_strain_rate_s_inv=1.0, source=source,
    )
    with pytest.raises(ValueError):
        johnson_cook_flow_stress_result(
            parameters=params,
            plastic_strain=Measurement(0.1, "percent", "strain-v1", (source,), 0.01),
            strain_rate=Measurement(10.0, "1/s", "rate-v1", (source,), 0.1),
            temperature_homologous=Measurement(0.2, "1", "temp-v1", (source,), 0.01),
            combined_standard_uncertainty_mpa=8.0, uncertainty_source=source,
        )
