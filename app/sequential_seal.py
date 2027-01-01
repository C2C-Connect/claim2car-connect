"""Sequential SHA-256 artifact chaining and Master Session sealing.

Formalizes the capture → outbox → seal integrity path requested for the
12-v1 evidence spine:

- Edge hash: SHA-256 of original photo bytes at registration time.
- Sequential link: hash_k = SHA-256( photo_bytes_k || prev_hash_{k-1} )
  where || is unambiguous length-prefixed concatenation.
- Master Session: deterministic hash-of-hashes (or simple Merkle root of the
  ordered sequential heads) over the complete ordered slot set.

This is tamper-evidence relative to a trusted server journal. It does not
claim camera authenticity, trusted timestamping, or external notarization.
Original bytes remain authoritative; the server recomputes everything.

Compatible with existing evidence_manifest.py digests and
database/event_hash_chain.py. Designed to feed the forensic Integrity Score.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional, Sequence

_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
SEAL_VERSION = "sequential-seal-v1"
GENESIS = "C2C_SEQUENTIAL_SEAL_GENESIS_V1"


class SequentialSealError(ValueError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _require_hash(value: str, label: str = "hash") -> str:
    if not isinstance(value, str) or not _HASH_RE.fullmatch(value):
        raise SequentialSealError("INVALID_HASH", label)
    return value


def edge_hash(photo_bytes: bytes) -> str:
    """SHA-256 of original capture bytes. Server recomputes; client may propose."""
    if type(photo_bytes) is not bytes or not photo_bytes:
        raise SequentialSealError("INVALID_PHOTO_BYTES")
    return hashlib.sha256(photo_bytes).hexdigest()


def _length_prefixed(data: bytes) -> bytes:
    """Unambiguous concatenation helper: 8-byte big-endian length + data."""
    return len(data).to_bytes(8, "big") + data


def sequential_link(photo_bytes: bytes, previous_hash: str) -> str:
    """hash_k = SHA-256( length_prefixed(photo_bytes) || previous_hash_bytes ).

    previous_hash is the hex digest of the prior link (or genesis).
    """
    if type(photo_bytes) is not bytes or not photo_bytes:
        raise SequentialSealError("INVALID_PHOTO_BYTES")
    prev = _require_hash(previous_hash, "previous_hash")
    material = _length_prefixed(photo_bytes) + bytes.fromhex(prev)
    return hashlib.sha256(material).hexdigest()


def genesis_hash(session_id: str, protocol_version: str) -> str:
    """Deterministic session genesis for the sequential chain."""
    if not isinstance(session_id, str) or not session_id.strip():
        raise SequentialSealError("INVALID_SESSION_ID")
    if not isinstance(protocol_version, str) or not protocol_version.strip():
        raise SequentialSealError("INVALID_PROTOCOL_VERSION")
    material = f"{GENESIS}\n{session_id.strip()}\n{protocol_version.strip()}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


@dataclass(frozen=True)
class SequentialEntry:
    slot: str
    artifact_id: str
    edge_sha256: str          # plain SHA-256 of original bytes
    sequential_sha256: str    # chained hash
    previous_hash: str


@dataclass(frozen=True)
class MasterSessionSeal:
    session_id: str
    protocol_version: str
    seal_version: str
    genesis: str
    entries: tuple[SequentialEntry, ...]
    master_hash: str          # hash-of-hashes over ordered sequential digests

    def verify_structure(self) -> bool:
        if self.seal_version != SEAL_VERSION:
            return False
        if not _HASH_RE.fullmatch(self.genesis) or not _HASH_RE.fullmatch(self.master_hash):
            return False
        if not self.entries:
            return False
        return True


def build_sequential_chain(
    session_id: str,
    protocol_version: str,
    ordered_slots: Sequence[str],
    artifacts: Mapping[str, Mapping],
    photo_bytes_by_artifact: Mapping[str, bytes],
) -> MasterSessionSeal:
    """Build the full sequential chain and Master Session digest.

    artifacts: slot -> {"artifact_id": str, "sha256_hex": str, ...}
    photo_bytes_by_artifact: artifact_id -> original bytes
    ordered_slots: canonical protocol order (required for determinism)
    """
    if not ordered_slots:
        raise SequentialSealError("EMPTY_SLOT_LIST")
    genesis = genesis_hash(session_id, protocol_version)
    prev = genesis
    entries: list[SequentialEntry] = []

    for slot in ordered_slots:
        if slot not in artifacts:
            raise SequentialSealError("MISSING_SLOT", slot)
        meta = artifacts[slot]
        artifact_id = meta.get("artifact_id") or meta.get("id")
        if not isinstance(artifact_id, str) or not artifact_id.strip():
            raise SequentialSealError("INVALID_ARTIFACT_ID", slot)
        data = photo_bytes_by_artifact.get(artifact_id)
        if type(data) is not bytes or not data:
            raise SequentialSealError("MISSING_PHOTO_BYTES", artifact_id)
        edge = edge_hash(data)
        # Optional consistency check against client-supplied digest
        supplied = meta.get("sha256_hex")
        if isinstance(supplied, str) and _HASH_RE.fullmatch(supplied):
            if not hmac.compare_digest(edge, supplied):
                raise SequentialSealError("EDGE_HASH_MISMATCH", artifact_id)
        seq = sequential_link(data, prev)
        entries.append(SequentialEntry(
            slot=slot,
            artifact_id=artifact_id,
            edge_sha256=edge,
            sequential_sha256=seq,
            previous_hash=prev,
        ))
        prev = seq

    # Master Session = SHA-256 of ordered sequential digests (hash-of-hashes)
    master_material = b"".join(bytes.fromhex(e.sequential_sha256) for e in entries)
    master = hashlib.sha256(b"C2C_MASTER_SESSION_V1\0" + master_material).hexdigest()

    return MasterSessionSeal(
        session_id=session_id,
        protocol_version=protocol_version,
        seal_version=SEAL_VERSION,
        genesis=genesis,
        entries=tuple(entries),
        master_hash=master,
    )


def verify_sequential_chain(
    seal: MasterSessionSeal,
    photo_bytes_by_artifact: Mapping[str, bytes],
    *,
    expected_slots: Optional[Sequence[str]] = None,
) -> dict:
    """Linear-time deterministic recompute. Returns structured result."""
    if not isinstance(seal, MasterSessionSeal) or not seal.verify_structure():
        return {"valid": False, "reason": "INVALID_SEAL_STRUCTURE"}

    if expected_slots is not None:
        if tuple(e.slot for e in seal.entries) != tuple(expected_slots):
            return {"valid": False, "reason": "SLOT_ORDER_MISMATCH"}

    try:
        recomputed = build_sequential_chain(
            seal.session_id,
            seal.protocol_version,
            [e.slot for e in seal.entries],
            {e.slot: {"artifact_id": e.artifact_id, "sha256_hex": e.edge_sha256} for e in seal.entries},
            photo_bytes_by_artifact,
        )
    except SequentialSealError as exc:
        return {"valid": False, "reason": exc.code, "detail": exc.detail}

    if not hmac.compare_digest(recomputed.master_hash, seal.master_hash):
        return {"valid": False, "reason": "MASTER_HASH_MISMATCH"}
    if not hmac.compare_digest(recomputed.genesis, seal.genesis):
        return {"valid": False, "reason": "GENESIS_MISMATCH"}

    for a, b in zip(recomputed.entries, seal.entries):
        if (a.slot != b.slot or a.artifact_id != b.artifact_id
                or not hmac.compare_digest(a.edge_sha256, b.edge_sha256)
                or not hmac.compare_digest(a.sequential_sha256, b.sequential_sha256)
                or not hmac.compare_digest(a.previous_hash, b.previous_hash)):
            return {"valid": False, "reason": "ENTRY_MISMATCH", "slot": a.slot}

    return {
        "valid": True,
        "reason": "CHAIN_VALID",
        "seal_version": SEAL_VERSION,
        "session_id": seal.session_id,
        "master_hash": seal.master_hash,
        "entry_count": len(seal.entries),
        "genesis": seal.genesis,
    }


def master_hash_from_sequential_digests(sequential_hex_digests: Iterable[str]) -> str:
    """Convenience: compute Master Session hash from an ordered list of sequential digests."""
    digests = list(sequential_hex_digests)
    if not digests:
        raise SequentialSealError("EMPTY_DIGEST_LIST")
    for d in digests:
        _require_hash(d)
    material = b"".join(bytes.fromhex(d) for d in digests)
    return hashlib.sha256(b"C2C_MASTER_SESSION_V1\0" + material).hexdigest()
