"""Unit tests for sequential SHA-256 artifact chaining and Master Session seal."""
from __future__ import annotations

import pytest

from app.sequential_seal import (
    SEAL_VERSION,
    MasterSessionSeal,
    SequentialSealError,
    build_sequential_chain,
    edge_hash,
    genesis_hash,
    master_hash_from_sequential_digests,
    sequential_link,
    verify_sequential_chain,
)


def _photo(n: int = 64, seed: int = 1) -> bytes:
    return bytes((seed + i) % 256 for i in range(n))


class TestEdgeAndLink:
    def test_edge_hash_deterministic(self):
        data = _photo(128, 7)
        assert edge_hash(data) == edge_hash(data)
        assert len(edge_hash(data)) == 64

    def test_edge_hash_rejects_empty(self):
        with pytest.raises(SequentialSealError, match="INVALID_PHOTO_BYTES"):
            edge_hash(b"")

    def test_sequential_link_chains(self):
        g = genesis_hash("sess-1", "claims2car-12-v1")
        h1 = sequential_link(_photo(32, 1), g)
        h2 = sequential_link(_photo(32, 2), h1)
        assert h1 != h2
        assert h1 != g

    def test_sequential_link_rejects_bad_prev(self):
        with pytest.raises(SequentialSealError, match="INVALID_HASH"):
            sequential_link(_photo(), "not-a-hash")


class TestBuildAndVerify:
    def test_full_chain_roundtrip(self):
        session = "session-abc"
        protocol = "claims2car-12-v1"
        slots = ["front", "rear", "left", "right"]
        photos = {f"art-{s}": _photo(64, i + 1) for i, s in enumerate(slots)}
        artifacts = {
            s: {"artifact_id": f"art-{s}", "sha256_hex": edge_hash(photos[f"art-{s}"])}
            for s in slots
        }

        seal = build_sequential_chain(session, protocol, slots, artifacts, photos)
        assert isinstance(seal, MasterSessionSeal)
        assert seal.seal_version == SEAL_VERSION
        assert len(seal.entries) == 4
        assert seal.entries[0].previous_hash == seal.genesis

        result = verify_sequential_chain(seal, photos, expected_slots=slots)
        assert result["valid"] is True
        assert result["master_hash"] == seal.master_hash

    def test_tamper_detected(self):
        session = "session-xyz"
        protocol = "claims2car-12-v1"
        slots = ["a", "b"]
        photos = {"art-a": _photo(32, 1), "art-b": _photo(32, 2)}
        artifacts = {
            "a": {"artifact_id": "art-a", "sha256_hex": edge_hash(photos["art-a"])},
            "b": {"artifact_id": "art-b", "sha256_hex": edge_hash(photos["art-b"])},
        }
        seal = build_sequential_chain(session, protocol, slots, artifacts, photos)

        # Tamper one photo
        tampered = dict(photos)
        tampered["art-b"] = _photo(32, 99)
        result = verify_sequential_chain(seal, tampered)
        assert result["valid"] is False

    def test_master_hash_helper(self):
        digests = [
            "a" * 64,
            "b" * 64,
        ]
        # Just exercise the helper; values are synthetic
        h = master_hash_from_sequential_digests(digests)
        assert len(h) == 64

    def test_missing_slot_fails(self):
        with pytest.raises(SequentialSealError, match="MISSING_SLOT"):
            build_sequential_chain(
                "s", "p", ["front", "rear"],
                {"front": {"artifact_id": "a1", "sha256_hex": "a" * 64}},
                {"a1": _photo()},
            )
