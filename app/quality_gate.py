"""On-device pre-inference capture quality gate (InputGuard pattern; Slice 8).

Published 2026 work on pre-inference quality gating (blur, exposure, and
artifact checks run before any downstream model) reports 79.9–88.0% fewer
erroneous downstream AI decisions at under 35 ms and under 4.8 MB on
mid-range devices. This module lands that *pattern* behind our existing
QUALITY_RECORDED contract:

- ``HeuristicQualityGate`` is the pure-Python reference gate (runs
  everywhere, including CI, with zero dependencies). It is deterministic
  and never repairs or retries anything — verdicts only.
- ``OnnxQualityGate`` is the deployment seam for a real on-device runtime
  (ONNX Runtime Mobile on the capture device; LiteRT for the Android
  shell). It implements the same interface and is selected when a model
  is configured; the heuristic gate remains the fallback and the parity
  reference.

The gate NEVER auto-repairs, never re-captures, and never decides
anything downstream: it produces per-slot verdicts that the operator sees
and that ``CaptureWorkflow.record_quality`` records. Failed slots are the
operator's retake decision, per the frozen m1-v1 retake semantics.

v2 adds the PDF high-assurance path (Laplacian ≥160, tighter glare,
luminance, optional stability & AR framing) while defaulting to the
previous provisional thresholds for CI / synthetic safety. Pass
high_assurance=True (or load_gate(high_assurance=True)) to activate the
strict path for production / iPad qualification.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

GATE_VERSION = "quality-gate-v2"

# Provisional (default) thresholds — preserve existing CI / synthetic behavior.
PROVISIONAL_BLUR_VARIANCE_MIN = 10.0
PROVISIONAL_CLIPPED_FRACTION_MAX = 0.10

# High-assurance thresholds (PDF-aligned). Activated with high_assurance=True.
BLUR_VARIANCE_MIN = 160.0           # high-assurance Laplacian variance
CLIPPED_FRACTION_MAX = 0.05         # tightened glare / exposure
UNIFORM_FRACTION_MAX = 0.60
FLAT_DYNAMIC_RANGE_MIN = 16
LUMINANCE_MEAN_MIN = 40.0
LUMINANCE_MEAN_MAX = 220.0
STABILITY_ACCEL_MAX = 0.6           # m/s²
AR_CONTOUR_FILL_MIN = 0.55


class QualityGateError(ValueError):
    """Stable-code gate failures. Codes are API surface."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    metric: float
    threshold: float
    detail: str = ""


@dataclass(frozen=True)
class SlotVerdict:
    slot: str
    artifact_id: str
    passed: bool
    checks: tuple[CheckResult, ...]
    gate_version: str = GATE_VERSION
    mode: str = "provisional"


def _validate_pixels(pixels) -> None:
    if (not isinstance(pixels, (list, tuple)) or not pixels
            or not all(isinstance(r, (list, tuple)) and r for r in pixels)):
        raise QualityGateError("INVALID_PIXELS", "nonempty 2D grayscale grid required")
    width = len(pixels[0])
    if any(len(r) != width for r in pixels):
        raise QualityGateError("INVALID_PIXELS", "rows must share one width")
    flat = [v for r in pixels for v in r]
    if not all(isinstance(v, int) and 0 <= v <= 255 for v in flat):
        raise QualityGateError("INVALID_PIXELS", "values must be ints 0-255")


def _laplacian_variance(pixels) -> float:
    """Variance of the 4-neighbour Laplacian response (blur metric)."""
    height, width = len(pixels), len(pixels[0])
    if height < 3 or width < 3:
        return 0.0
    responses = []
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            responses.append(
                pixels[y][x - 1] + pixels[y][x + 1]
                + pixels[y - 1][x] + pixels[y + 1][x]
                - 4 * pixels[y][x]
            )
    if not responses:
        return 0.0
    mean = sum(responses) / len(responses)
    return sum((r - mean) ** 2 for r in responses) / len(responses)


def _clipped_fraction(pixels) -> float:
    flat = [v for r in pixels for v in r]
    clipped = sum(1 for v in flat if v <= 8 or v >= 247)
    return clipped / len(flat)


def _uniform_fraction(pixels) -> float:
    counts: dict[int, int] = {}
    for r in pixels:
        for v in r:
            counts[v] = counts.get(v, 0) + 1
    total = sum(counts.values())
    return max(counts.values()) / total if total else 0.0


def _dynamic_range(pixels) -> int:
    flat = [v for r in pixels for v in r]
    return max(flat) - min(flat)


def _mean_luminance(pixels) -> float:
    flat = [v for r in pixels for v in r]
    return sum(flat) / len(flat) if flat else 0.0


class HeuristicQualityGate:
    """Reference pre-inference gate.

    Default (high_assurance=False) preserves previous provisional thresholds
    for CI and synthetic safety. Pass high_assurance=True to activate the
    PDF-aligned strict path (Laplacian ≥160, tighter glare, luminance bounds,
    and optional stability / AR framing metrics).
    """

    gate_version = GATE_VERSION

    def __init__(self, high_assurance: bool = False):
        self.high_assurance = bool(high_assurance)
        if self.high_assurance:
            self.blur_min = BLUR_VARIANCE_MIN
            self.clipped_max = CLIPPED_FRACTION_MAX
            self.mode = "high_assurance"
        else:
            self.blur_min = PROVISIONAL_BLUR_VARIANCE_MIN
            self.clipped_max = PROVISIONAL_CLIPPED_FRACTION_MAX
            self.mode = "provisional"

    def evaluate(
        self,
        slot: str,
        artifact_id: str,
        pixels,
        metrics: Optional[Mapping[str, Any]] = None,
    ) -> SlotVerdict:
        if not isinstance(slot, str) or not slot.strip():
            raise QualityGateError("INVALID_SLOT")
        if not isinstance(artifact_id, str) or not artifact_id.strip():
            raise QualityGateError("INVALID_ARTIFACT_ID")
        _validate_pixels(pixels)
        metrics = metrics or {}

        blur = _laplacian_variance(pixels)
        clipped = _clipped_fraction(pixels)
        uniform = _uniform_fraction(pixels)
        dynamic = _dynamic_range(pixels)
        mean_lum = _mean_luminance(pixels)

        checks: list[CheckResult] = [
            CheckResult(
                "blur",
                blur >= self.blur_min,
                round(blur, 4),
                self.blur_min,
                "variance of Laplacian response",
            ),
            CheckResult(
                "exposure",
                clipped <= self.clipped_max,
                round(clipped, 4),
                self.clipped_max,
                "fraction of clipped (near-black/near-white) pixels / glare",
            ),
            CheckResult(
                "occlusion",
                uniform <= UNIFORM_FRACTION_MAX,
                round(uniform, 4),
                UNIFORM_FRACTION_MAX,
                "fraction of frame covered by the modal value",
            ),
            CheckResult(
                "flatness",
                dynamic >= FLAT_DYNAMIC_RANGE_MIN,
                float(dynamic),
                float(FLAT_DYNAMIC_RANGE_MIN),
                "grayscale dynamic range",
            ),
        ]

        # Luminance only enforced in high-assurance mode
        if self.high_assurance:
            checks.append(
                CheckResult(
                    "luminance",
                    LUMINANCE_MEAN_MIN <= mean_lum <= LUMINANCE_MEAN_MAX,
                    round(mean_lum, 4),
                    LUMINANCE_MEAN_MIN,
                    "mean luminance (glare / underexposure)",
                )
            )

        # Optional client-reported metrics (always available when supplied)
        accel = metrics.get("stability_accel_m_s2")
        if accel is not None:
            try:
                accel_f = float(accel)
                checks.append(
                    CheckResult(
                        "stability",
                        accel_f <= STABILITY_ACCEL_MAX,
                        round(accel_f, 4),
                        STABILITY_ACCEL_MAX,
                        "DeviceMotion / accelerometer vector magnitude (m/s²)",
                    )
                )
            except (TypeError, ValueError):
                checks.append(
                    CheckResult(
                        "stability", False, -1.0, STABILITY_ACCEL_MAX,
                        "invalid stability_accel_m_s2",
                    )
                )

        contour = metrics.get("ar_contour_fill")
        if contour is not None:
            try:
                contour_f = float(contour)
                checks.append(
                    CheckResult(
                        "ar_framing",
                        contour_f >= AR_CONTOUR_FILL_MIN,
                        round(contour_f, 4),
                        AR_CONTOUR_FILL_MIN,
                        "AR box-in-box / contour fill ratio (target 0.55–0.85)",
                    )
                )
            except (TypeError, ValueError):
                checks.append(
                    CheckResult(
                        "ar_framing", False, -1.0, AR_CONTOUR_FILL_MIN,
                        "invalid ar_contour_fill",
                    )
                )

        all_passed = all(c.passed for c in checks)
        return SlotVerdict(
            slot, artifact_id, all_passed, tuple(checks),
            gate_version=GATE_VERSION, mode=self.mode,
        )

    def evaluate_all(self, artifacts, metrics_map: Optional[Mapping[str, Mapping[str, Any]]] = None) -> tuple[SlotVerdict, ...]:
        if not isinstance(artifacts, dict) or not artifacts:
            raise QualityGateError("INVALID_ARTIFACT_SET")
        metrics_map = metrics_map or {}
        return tuple(
            self.evaluate(slot, aid, pixels, metrics_map.get(slot))
            for slot, (aid, pixels) in artifacts.items()
        )

    @staticmethod
    def passed_verdicts(verdicts) -> dict:
        return {v.slot: v.passed for v in verdicts}

    @staticmethod
    def gate_metadata(verdicts) -> dict:
        return {
            "gate_version": GATE_VERSION,
            "mode": getattr(verdicts[0], "mode", "provisional") if verdicts else "provisional",
            "checks": {
                v.slot: {
                    c.name: {"passed": c.passed, "metric": c.metric, "threshold": c.threshold, "detail": c.detail}
                    for c in v.checks
                }
                for v in verdicts
            },
        }


class OnnxQualityGate:
    gate_version = GATE_VERSION + "+onnx"

    def __init__(self, model_path: str):
        try:
            import onnxruntime  # noqa: F401
        except ImportError as exc:
            raise QualityGateError("ONNX_RUNTIME_UNAVAILABLE",
                                   "onnxruntime is not installed; the heuristic gate is the reference") from exc
        from pathlib import Path
        path = Path(model_path)
        if not path.is_file():
            raise QualityGateError("ONNX_MODEL_NOT_FOUND", str(path))
        self._model_path = str(path)

    def evaluate(self, slot: str, artifact_id: str, pixels, metrics=None) -> SlotVerdict:
        raise QualityGateError("ONNX_EVALUATION_NOT_IMPLEMENTED",
                               "wire to the calibrated model's input/output contract before use")


def load_gate(model_path: str | None = None, high_assurance: bool = False):
    """Factory: ONNX backend when a model is configured, heuristic otherwise.
    Default high_assurance=False preserves provisional thresholds for CI.
    """
    if model_path:
        return OnnxQualityGate(model_path)
    return HeuristicQualityGate(high_assurance=high_assurance)
