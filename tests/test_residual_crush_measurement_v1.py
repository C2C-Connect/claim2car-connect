import pytest

from backend.app.physics.darci_measurement_v2 import EvidenceReference
from backend.app.physics.residual_crush_measurement_v1 import (
    MeasurementInterval,
    ResidualCrushCalibrationEnvelope,
    SurfaceObservation,
    compute_residual_crush,
)


def source(name, char):
    return EvidenceReference(
        artifact_id=name,
        sha256=char * 64,
        source_type="calibration_or_capture_artifact",
        description=name,
    )


def setup_case(status="validated", density=0.9):
    damaged = SurfaceObservation(
        MeasurementInterval(0.118, 0.122), "vehicle-front-normal-1",
        "positive_inward_along_local_normal", source("damaged", "a"),
    )
    reference = SurfaceObservation(
        MeasurementInterval(0.018, 0.022), "vehicle-front-normal-1",
        "positive_inward_along_local_normal", source("reference", "b"),
    )
    calibration = ResidualCrushCalibrationEnvelope(
        envelope_id="CAL-TEST-001",
        device_sku="iPad-Pro-11-M5",
        surface_finish_class="glossy_white",
        lighting_class="shade",
        standoff_range_m=MeasurementInterval(0.3, 0.8),
        max_abs_error_m=0.004,
        minimum_confidence_map_density=0.75,
        calibration_status=status,
        source=source("calibration", "c"),
    )
    kwargs = dict(
        damaged_surface=damaged,
        reference_surface=reference,
        reference_strategy="local_boundary_plane",
        depth_sensor="lidar_dtof",
        confidence_map_density=density,
        device_sku="iPad-Pro-11-M5",
        surface_finish_class="glossy_white",
        lighting_class="shade",
        standoff_m=MeasurementInterval(0.4, 0.6),
        calibration=calibration,
    )
    return kwargs


def test_computes_signed_interval_and_expands_by_calibration_bound():
    result = compute_residual_crush(**setup_case())
    assert result.residual_crush_m.minimum == pytest.approx(0.092)
    assert result.residual_crush_m.maximum == pytest.approx(0.108)
    assert result.calibration_envelope_declared_validated is True
    assert result.metric_eligible is False
    assert result.measurement_status == "ENVELOPE_BOUND_NOT_FIELD_QUALIFIED"
    assert len(result.source_artifacts) == 3


def test_experimental_envelope_never_marks_result_metric_eligible():
    result = compute_residual_crush(**setup_case(status="experimental"))
    assert result.calibration_envelope_declared_validated is False
    assert result.metric_eligible is False
    assert result.measurement_status == "EXPERIMENTAL_ONLY"


def test_rejects_low_depth_confidence():
    with pytest.raises(ValueError, match="DEPTH_CONFIDENCE_BELOW_CALIBRATION_FLOOR"):
        compute_residual_crush(**setup_case(density=0.5))


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("device_sku", "different-device", "CALIBRATION_DEVICE_MISMATCH"),
        ("surface_finish_class", "chrome", "CALIBRATION_SURFACE_FINISH_MISMATCH"),
        ("lighting_class", "sun_direct", "CALIBRATION_LIGHTING_MISMATCH"),
    ],
)
def test_rejects_calibration_condition_mismatch(field, value, error):
    kwargs = setup_case()
    kwargs[field] = value
    with pytest.raises(ValueError, match=error):
        compute_residual_crush(**kwargs)


def test_rejects_standoff_outside_calibration_envelope():
    kwargs = setup_case()
    kwargs["standoff_m"] = MeasurementInterval(0.7, 0.9)
    with pytest.raises(ValueError, match="CALIBRATION_STANDOFF_OUT_OF_RANGE"):
        compute_residual_crush(**kwargs)


def test_rejects_surface_coordinates_from_different_frames():
    kwargs = setup_case()
    kwargs["reference_surface"] = SurfaceObservation(
        MeasurementInterval(0.018, 0.022), "different-frame",
        "positive_inward_along_local_normal", source("reference", "b"),
    )
    with pytest.raises(ValueError, match="SURFACE_COORDINATE_FRAME_MISMATCH"):
        compute_residual_crush(**kwargs)


def test_rejects_invalid_interval():
    with pytest.raises(ValueError, match="interval endpoints"):
        MeasurementInterval(0.2, 0.1)


def test_rejects_mesh_prior_in_calibrated_sensor_path():
    kwargs = setup_case()
    kwargs["reference_strategy"] = "parametric_body_class_mesh"
    with pytest.raises(ValueError, match="UNSUPPORTED_REFERENCE_STRATEGY"):
        compute_residual_crush(**kwargs)



def test_component_is_exported_from_physics_package():
    from backend.app.physics import compute_residual_crush as exported_compute
    assert exported_compute is compute_residual_crush


def test_rejects_unknown_calibration_status():
    kwargs = setup_case()
    with pytest.raises(ValueError, match="calibration_status must be experimental or validated"):
        kwargs["calibration"] = ResidualCrushCalibrationEnvelope(
            envelope_id="CAL-TEST-002",
            device_sku="iPad-Pro-11-M5",
            surface_finish_class="glossy_white",
            lighting_class="shade",
            standoff_range_m=MeasurementInterval(0.3, 0.8),
            max_abs_error_m=0.004,
            minimum_confidence_map_density=0.75,
            calibration_status="approved",
            source=source("calibration-invalid", "d"),
        )
        compute_residual_crush(**kwargs)
