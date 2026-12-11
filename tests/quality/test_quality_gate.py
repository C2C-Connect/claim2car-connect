"""On-device pre-inference quality gate tests (Slice 8 / quality-gate-v2).

Default mode is provisional (CI-safe). High-assurance path is tested explicitly.
"""
from __future__ import annotations

import pytest

from app.quality_gate import (
    AR_CONTOUR_FILL_MIN,
    BLUR_VARIANCE_MIN,
    CLIPPED_FRACTION_MAX,
    FLAT_DYNAMIC_RANGE_MIN,
    GATE_VERSION,
    LUMINANCE_MEAN_MAX,
    LUMINANCE_MEAN_MIN,
    PROVISIONAL_BLUR_VARIANCE_MIN,
    PROVISIONAL_CLIPPED_FRACTION_MAX,
    STABILITY_ACCEL_MAX,
    HeuristicQualityGate,
    OnnxQualityGate,
    QualityGateError,
    load_gate,
)

pytestmark = pytest.mark.subtests


def sharp_grid(size: int = 32, seed: int = 7) -> list[list[int]]:
    """High-frequency pattern that yields Laplacian variance >> 160."""
    grid = []
    for y in range(size):
        row = []
        for x in range(size):
            base = 40 if (x + y) % 2 == 0 else 220
            pert = ((x * 13 + y * 29 + seed) % 30) - 15
            row.append(max(0, min(255, base + pert)))
        grid.append(row)
    return grid


def blurry_grid(size: int = 24) -> list[list[int]]:
    return [[128 + int((x / max(size - 1, 1)) * 60) for x in range(size)] for y in range(size)]


def dark_grid(size: int = 24) -> list[list[int]]:
    return [[3] * size for _ in range(size)]


def occluded_grid(size: int = 24) -> list[list[int]]:
    grid = [[150] * size for _ in range(size)]
    for y in range(2, 6):
        for x in range(2, 6):
            grid[y][x] = 40 + ((x + y) % 30)
    return grid


def flat_grid(size: int = 24) -> list[list[int]]:
    return [[128] * size for _ in range(size)]


# Default gate = provisional (matches production default for CI safety)
gate = HeuristicQualityGate(high_assurance=False)
high_gate = HeuristicQualityGate(high_assurance=True)


class TestProvisionalMode:
    def test_sharp_passes(self):
        verdict = gate.evaluate("front-left-45", "art-1", sharp_grid())
        assert verdict.passed
        assert verdict.mode == "provisional"
        assert verdict.gate_version == GATE_VERSION

    def test_blurry_fails_blur(self):
        verdict = gate.evaluate("rear", "art-2", blurry_grid())
        blur = next(c for c in verdict.checks if c.name == "blur")
        assert not blur.passed
        assert not verdict.passed

    def test_dark_fails_exposure(self):
        verdict = gate.evaluate("dash", "art-3", dark_grid())
        assert not verdict.passed
        exposure = next(c for c in verdict.checks if c.name == "exposure")
        assert not exposure.passed

    def test_occluded_fails(self):
        verdict = gate.evaluate("damage", "art-4", occluded_grid())
        assert not verdict.passed

    def test_flat_fails(self):
        verdict = gate.evaluate("odo", "art-5", flat_grid())
        assert not verdict.passed

    def test_constants(self):
        assert PROVISIONAL_BLUR_VARIANCE_MIN == 10.0
        assert PROVISIONAL_CLIPPED_FRACTION_MAX == 0.10
        assert BLUR_VARIANCE_MIN == 160.0
        assert CLIPPED_FRACTION_MAX == 0.05


class TestHighAssuranceMode:
    def test_sharp_passes_high(self):
        verdict = high_gate.evaluate("front", "art", sharp_grid())
        assert verdict.passed, [(c.name, c.metric, c.passed) for c in verdict.checks]
        assert verdict.mode == "high_assurance"
        assert "luminance" in {c.name for c in verdict.checks}

    def test_blurry_fails_high(self):
        verdict = high_gate.evaluate("rear", "art", blurry_grid())
        assert not verdict.passed

    def test_optional_metrics(self):
        good = {"stability_accel_m_s2": 0.3, "ar_contour_fill": 0.72}
        verdict = high_gate.evaluate("front", "art", sharp_grid(), metrics=good)
        assert verdict.passed
        names = {c.name for c in verdict.checks}
        assert "stability" in names and "ar_framing" in names

        bad = {"stability_accel_m_s2": 1.2}
        verdict_bad = high_gate.evaluate("front", "art", sharp_grid(), metrics=bad)
        assert not verdict_bad.passed


class TestGateInterface:
    def test_invalid_slot(self):
        with pytest.raises(QualityGateError, match="INVALID_SLOT"):
            gate.evaluate("  ", "a", sharp_grid())

    def test_invalid_artifact(self):
        with pytest.raises(QualityGateError, match="INVALID_ARTIFACT_ID"):
            gate.evaluate("slot", "", sharp_grid())

    def test_invalid_pixels(self):
        for bad in (None, [], [1, 2], [[1, 2], [3]], [[1, 2], [3, 300]]):
            with pytest.raises(QualityGateError, match="INVALID_PIXELS"):
                gate.evaluate("s", "a", bad)

    def test_evaluate_all(self):
        verdicts = gate.evaluate_all({"a": ("art-a", sharp_grid()), "b": ("art-b", sharp_grid(seed=11))})
        assert {v.slot for v in verdicts} == {"a", "b"}
        assert all(v.passed for v in verdicts)

    def test_metadata(self):
        verdicts = gate.evaluate_all({"a": ("art-a", sharp_grid())})
        meta = HeuristicQualityGate.gate_metadata(verdicts)
        assert meta["gate_version"] == GATE_VERSION
        assert "mode" in meta

    def test_load_gate_defaults_provisional(self):
        g = load_gate()
        assert isinstance(g, HeuristicQualityGate)
        assert g.mode == "provisional"


class TestOnnxSeam:
    def test_onnx_requires_runtime(self):
        try:
            OnnxQualityGate("/nonexistent/model.onnx")
            assert False, "expected QualityGateError"
        except QualityGateError as exc:
            assert exc.code in {"ONNX_RUNTIME_UNAVAILABLE", "ONNX_MODEL_NOT_FOUND"}
