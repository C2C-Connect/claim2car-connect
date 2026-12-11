"""Reference-relative residual-crush measurement with calibration provenance.

This module computes a signed, interval-valued displacement:
    d_residual = z_damaged - z_reference

Both z values must be measured along the same local surface-normal coordinate,
with positive direction defined as inward. Raw sensor range is not residual
crush. Outputs remain experimental unless the supplied calibration envelope
is explicitly marked validated; this code does not validate that envelope.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal, Tuple

from backend.app.physics.darci_measurement_v2 import EvidenceReference


@dataclass(frozen=True)
class MeasurementInterval:
    """Closed finite interval in the stated SI unit."""
    minimum: float
    maximum: float

    def __post_init__(self) -> None:
        lo, hi = float(self.minimum), float(self.maximum)
        if not math.isfinite(lo) or not math.isfinite(hi) or lo > hi:
            raise ValueError("interval endpoints must be finite and minimum <= maximum")
        object.__setattr__(self, "minimum", lo)
        object.__setattr__(self, "maximum", hi)


@dataclass(frozen=True)
class SurfaceObservation:
    """A surface coordinate interval and its immutable source artifact."""
    z_m: MeasurementInterval
    coordinate_frame_id: str
    axis_convention: Literal["positive_inward_along_local_normal"]
    source: EvidenceReference

    def __post_init__(self) -> None:
        if not self.coordinate_frame_id.strip():
            raise ValueError("coordinate_frame_id is required")
        if self.axis_convention != "positive_inward_along_local_normal":
            raise ValueError("surface coordinate must use the positive-inward local-normal convention")


@dataclass(frozen=True)
class ResidualCrushCalibrationEnvelope:
    """Device- and condition-specific calibration envelope.

    max_abs_error_m is the validated bound for the *difference* measurement,
    not a per-sensor standard deviation. It is applied conservatively to both
    ends of the residual interval.
    """
    envelope_id: str
    device_sku: str
    surface_finish_class: str
    lighting_class: str
    standoff_range_m: MeasurementInterval
    max_abs_error_m: float
    minimum_confidence_map_density: float
    calibration_status: Literal["experimental", "validated"]
    source: EvidenceReference

    def __post_init__(self) -> None:
        if not all((self.envelope_id.strip(), self.device_sku.strip(),
                    self.surface_finish_class.strip(), self.lighting_class.strip())):
            raise ValueError("calibration identity and capture conditions are required")
        if self.calibration_status not in ("experimental", "validated"):
            raise ValueError("calibration_status must be experimental or validated")
        error = float(self.max_abs_error_m)
        density = float(self.minimum_confidence_map_density)
        if not math.isfinite(error) or error < 0:
            raise ValueError("max_abs_error_m must be finite and non-negative")
        if not math.isfinite(density) or not 0.0 <= density <= 1.0:
            raise ValueError("minimum_confidence_map_density must be in [0, 1]")
        object.__setattr__(self, "max_abs_error_m", error)
        object.__setattr__(self, "minimum_confidence_map_density", density)


@dataclass(frozen=True)
class ResidualCrushResult:
    version: str
    measurement_status: str
    calibration_envelope_declared_validated: bool
    metric_eligible: bool
    residual_crush_m: MeasurementInterval
    calibration_error_bound_m: float
    confidence_map_density: float
    reference_strategy: str
    depth_sensor: str
    calibration_envelope_id: str
    device_sku: str
    surface_finish_class: str
    lighting_class: str
    standoff_m: MeasurementInterval
    source_artifacts: Tuple[EvidenceReference, ...]
    limitations: Tuple[str, ...]


def compute_residual_crush(
    *,
    damaged_surface: SurfaceObservation,
    reference_surface: SurfaceObservation,
    reference_strategy: Literal["local_boundary_plane", "bilateral_symmetry_icp"],
    depth_sensor: Literal["lidar_dtof", "monocular_fused"],
    confidence_map_density: float,
    device_sku: str,
    surface_finish_class: str,
    lighting_class: str,
    standoff_m: MeasurementInterval,
    calibration: ResidualCrushCalibrationEnvelope,
) -> ResidualCrushResult:
    """Compute a conservative interval for reference-relative deformation.

    The calibration envelope must match the device, finish, lighting and
    standoff conditions. The confidence density gate is enforced before any
    metric-eligible result is returned. Tier-3 mesh priors and manual estimates
    are intentionally not accepted by this calibrated measurement function.
    """
    if damaged_surface.coordinate_frame_id != reference_surface.coordinate_frame_id:
        raise ValueError("SURFACE_COORDINATE_FRAME_MISMATCH")
    if damaged_surface.axis_convention != reference_surface.axis_convention:
        raise ValueError("SURFACE_AXIS_CONVENTION_MISMATCH")
    if reference_strategy not in ("local_boundary_plane", "bilateral_symmetry_icp"):
        raise ValueError("UNSUPPORTED_REFERENCE_STRATEGY")
    if depth_sensor not in ("lidar_dtof", "monocular_fused"):
        raise ValueError("UNSUPPORTED_DEPTH_SENSOR")

    density = float(confidence_map_density)
    if not math.isfinite(density) or not 0.0 <= density <= 1.0:
        raise ValueError("INVALID_CONFIDENCE_MAP_DENSITY")
    if density < calibration.minimum_confidence_map_density:
        raise ValueError("DEPTH_CONFIDENCE_BELOW_CALIBRATION_FLOOR")

    if device_sku != calibration.device_sku:
        raise ValueError("CALIBRATION_DEVICE_MISMATCH")
    if surface_finish_class != calibration.surface_finish_class:
        raise ValueError("CALIBRATION_SURFACE_FINISH_MISMATCH")
    if lighting_class != calibration.lighting_class:
        raise ValueError("CALIBRATION_LIGHTING_MISMATCH")
    if (standoff_m.minimum < calibration.standoff_range_m.minimum or
            standoff_m.maximum > calibration.standoff_range_m.maximum):
        raise ValueError("CALIBRATION_STANDOFF_OUT_OF_RANGE")

    # Interval subtraction: [a,b] - [c,d] = [a-d, b-c].
    raw_min = damaged_surface.z_m.minimum - reference_surface.z_m.maximum
    raw_max = damaged_surface.z_m.maximum - reference_surface.z_m.minimum

    # Conservative bounded-error expansion for the calibrated difference.
    residual = MeasurementInterval(
        raw_min - calibration.max_abs_error_m,
        raw_max + calibration.max_abs_error_m,
    )
    validated = calibration.calibration_status == "validated"
    return ResidualCrushResult(
        version="residual-crush-measurement-v1",
        measurement_status=("ENVELOPE_BOUND_NOT_FIELD_QUALIFIED" if validated else "EXPERIMENTAL_ONLY"),
        calibration_envelope_declared_validated=validated,
        # Field qualification requires device testing and independent acceptance;
        # a caller-supplied status string must never promote this output.
        metric_eligible=False,
        residual_crush_m=residual,
        calibration_error_bound_m=calibration.max_abs_error_m,
        confidence_map_density=density,
        reference_strategy=reference_strategy,
        depth_sensor=depth_sensor,
        calibration_envelope_id=calibration.envelope_id,
        device_sku=device_sku,
        surface_finish_class=surface_finish_class,
        lighting_class=lighting_class,
        standoff_m=standoff_m,
        source_artifacts=(
            damaged_surface.source,
            reference_surface.source,
            calibration.source,
        ),
        limitations=(
            "Result is signed reference-relative displacement, not raw sensor range.",
            "The calibration envelope's validity is externally established; this function does not validate it.",
            "No volumetric crush, absorbed energy, fracture probability, structural-failure verdict, or total-loss determination is inferred.",
            "Reference registration error is represented only to the extent included in the supplied calibration difference-error bound.",
        ),
    )
