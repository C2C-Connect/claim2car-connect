"""Unit tests for forensic Integrity Score S_i."""
from __future__ import annotations

import pytest

from app.integrity_score import (
    GATE_THRESHOLD,
    SCORE_VERSION,
    compute_integrity_score,
    score_from_seal_and_context,
    score_gps,
    score_hash,
    score_meta,
)


class TestGpsComponent:
    def test_tiers(self):
        assert score_gps(3.0).value == 1.0
        assert score_gps(10.0).value == 0.7
        assert score_gps(30.0).value == 0.3
        assert score_gps(100.0).value == 0.0
        assert score_gps(None, has_fix=False).value == 0.0


class TestHashComponent:
    def test_full_valid(self):
        c = score_hash(
            chain_valid=True,
            master_hash_present=True,
            expected_slots=12,
            present_slots=12,
            unique_artifact_ids=12,
        )
        assert c.value == 1.0

    def test_geometric_trap_on_zero_coverage(self):
        c = score_hash(
            chain_valid=True,
            master_hash_present=True,
            expected_slots=12,
            present_slots=0,
            unique_artifact_ids=0,
        )
        assert c.value == 0.0
        assert "trap" in c.detail

    def test_invalid_chain(self):
        c = score_hash(
            chain_valid=False,
            master_hash_present=True,
            expected_slots=12,
            present_slots=12,
            unique_artifact_ids=12,
        )
        assert c.value == 0.0


class TestMetaComponent:
    def test_full_meta(self):
        c = score_meta(
            has_consent=True,
            has_disclosure=True,
            has_protocol=True,
            has_actor=True,
            has_server_timestamp=True,
        )
        assert c.value == 1.0

    def test_partial_meta(self):
        c = score_meta(
            has_consent=True,
            has_disclosure=True,
            has_protocol=False,
            has_actor=True,
            has_server_timestamp=False,
        )
        assert 0.0 < c.value < 1.0


class TestFullScore:
    def test_high_score_passes_gate(self):
        result = compute_integrity_score(
            "sess-1",
            gps_accuracy_m=4.0,
            has_gps_fix=True,
            chain_valid=True,
            master_hash_present=True,
            expected_slots=12,
            present_slots=12,
            unique_artifact_ids=12,
            has_consent=True,
            has_disclosure=True,
            has_protocol=True,
            has_actor=True,
            has_server_timestamp=True,
        )
        assert result.score_version == SCORE_VERSION
        assert result.s_i >= GATE_THRESHOLD
        assert result.gate_passed is True
        assert result.geometric_trap_triggered is False

    def test_trap_drives_score_down(self):
        result = compute_integrity_score(
            "sess-2",
            gps_accuracy_m=4.0,
            chain_valid=True,
            master_hash_present=True,
            expected_slots=12,
            present_slots=0,
            unique_artifact_ids=0,
            has_consent=True,
            has_disclosure=True,
            has_protocol=True,
            has_actor=True,
            has_server_timestamp=True,
        )
        assert result.geometric_trap_triggered is True
        assert result.s_i < GATE_THRESHOLD
        assert result.gate_passed is False

    def test_from_seal_wrapper(self):
        seal_result = {
            "valid": True,
            "master_hash": "a" * 64,
            "entry_count": 12,
        }
        result = score_from_seal_and_context(
            "sess-3",
            seal_result,
            expected_slots=12,
            gps_accuracy_m=5.0,
            has_consent=True,
            has_disclosure=True,
            has_protocol=True,
            has_actor=True,
            has_server_timestamp=True,
        )
        assert result.gate_passed is True
