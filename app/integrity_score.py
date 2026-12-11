"""Forensic Integrity Score S_i.

S_i = 0.30 * C_gps + 0.45 * C_hash + 0.25 * C_meta

with an all-or-nothing geometric-mean trap on chain coverage/uniqueness.

- C_gps   : GPS accuracy tier (1.0 / 0.7 / 0.3 / 0.0)
- C_hash  : sequential chain + master-hash validity and coverage
- C_meta  : consent / disclosure / protocol / actor / timestamp completeness

Gate: S_i >= 0.65 for STP / payout eligibility (and reviewer highlighting).

This is a measurable, recomputable moat. It does not prove scene authenticity,
ownership, fault, or legal self-authentication by itself. Server recomputes
from stored primitives; client-supplied scores are ignored.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence

SCORE_VERSION = "integrity-score-v1"
GATE_THRESHOLD = 0.65

# Weights (must sum to 1.0)
W_GPS = 0.30
W_HASH = 0.45
W_META = 0.25


class IntegrityScoreError(ValueError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ComponentScore:
    name: str
    value: float          # 0.0 .. 1.0
    weight: float
    detail: str = ""


@dataclass(frozen=True)
class IntegrityScoreResult:
    session_id: str
    score_version: str
    s_i: float
    gate_passed: bool
    gate_threshold: float
    components: tuple[ComponentScore, ...]
    geometric_trap_triggered: bool
    notes: tuple[str, ...] = ()


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def score_gps(accuracy_m: Optional[float], *, has_fix: bool = True) -> ComponentScore:
    """GPS accuracy tiers.

    <= 5 m  -> 1.0
    <= 15 m -> 0.7
    <= 50 m -> 0.3
    else / missing -> 0.0
    """
    if not has_fix or accuracy_m is None:
        return ComponentScore("gps", 0.0, W_GPS, "no GPS fix or accuracy unavailable")
    try:
        acc = float(accuracy_m)
    except (TypeError, ValueError):
        return ComponentScore("gps", 0.0, W_GPS, "invalid GPS accuracy value")
    if acc < 0:
        return ComponentScore("gps", 0.0, W_GPS, "negative GPS accuracy")
    if acc <= 5.0:
        return ComponentScore("gps", 1.0, W_GPS, f"high accuracy ({acc:.1f} m)")
    if acc <= 15.0:
        return ComponentScore("gps", 0.7, W_GPS, f"medium accuracy ({acc:.1f} m)")
    if acc <= 50.0:
        return ComponentScore("gps", 0.3, W_GPS, f"low accuracy ({acc:.1f} m)")
    return ComponentScore("gps", 0.0, W_GPS, f"poor accuracy ({acc:.1f} m)")


def score_hash(
    *,
    chain_valid: bool,
    master_hash_present: bool,
    expected_slots: int,
    present_slots: int,
    unique_artifact_ids: int,
) -> ComponentScore:
    """Hash / sequential-seal component.

    Base = 1.0 if chain_valid and master_hash_present else 0.0
    Coverage = present_slots / expected_slots (clamped)
    Uniqueness = 1.0 if unique_artifact_ids == present_slots else 0.0

    Geometric-mean trap: if coverage or uniqueness is 0, C_hash becomes 0.
    """
    if expected_slots <= 0:
        return ComponentScore("hash", 0.0, W_HASH, "no expected slots")

    base = 1.0 if (chain_valid and master_hash_present) else 0.0
    coverage = _clamp01(present_slots / expected_slots)
    uniqueness = 1.0 if (present_slots > 0 and unique_artifact_ids == present_slots) else 0.0

    # Geometric-mean trap (all-or-nothing on coverage & uniqueness)
    if coverage <= 0.0 or uniqueness <= 0.0:
        trap = True
        value = 0.0
        detail = f"geometric trap (coverage={coverage:.2f}, uniqueness={uniqueness:.2f})"
    else:
        trap = False
        # Mild geometric influence so partial coverage still hurts
        geo = math.sqrt(coverage * uniqueness)
        value = _clamp01(base * geo)
        detail = (
            f"chain_valid={chain_valid}, master={master_hash_present}, "
            f"coverage={coverage:.2f}, uniqueness={uniqueness:.2f}"
        )

    return ComponentScore("hash", value, W_HASH, detail)


def score_meta(
    *,
    has_consent: bool,
    has_disclosure: bool,
    has_protocol: bool,
    has_actor: bool,
    has_server_timestamp: bool,
    extra_complete: float = 1.0,
) -> ComponentScore:
    """Metadata / consent completeness (0..1)."""
    flags = [has_consent, has_disclosure, has_protocol, has_actor, has_server_timestamp]
    base = sum(1 for f in flags if f) / len(flags)
    value = _clamp01(base * _clamp01(extra_complete))
    missing = []
    if not has_consent:
        missing.append("consent")
    if not has_disclosure:
        missing.append("disclosure")
    if not has_protocol:
        missing.append("protocol")
    if not has_actor:
        missing.append("actor")
    if not has_server_timestamp:
        missing.append("server_timestamp")
    detail = "complete" if not missing else "missing: " + ",".join(missing)
    return ComponentScore("meta", value, W_META, detail)


def compute_integrity_score(
    session_id: str,
    *,
    gps_accuracy_m: Optional[float] = None,
    has_gps_fix: bool = True,
    chain_valid: bool = False,
    master_hash_present: bool = False,
    expected_slots: int = 12,
    present_slots: int = 0,
    unique_artifact_ids: int = 0,
    has_consent: bool = False,
    has_disclosure: bool = False,
    has_protocol: bool = False,
    has_actor: bool = False,
    has_server_timestamp: bool = False,
    meta_extra_complete: float = 1.0,
) -> IntegrityScoreResult:
    """Server-side recomputation of S_i from stored primitives."""
    if not isinstance(session_id, str) or not session_id.strip():
        raise IntegrityScoreError("INVALID_SESSION_ID")

    c_gps = score_gps(gps_accuracy_m, has_fix=has_gps_fix)
    c_hash = score_hash(
        chain_valid=chain_valid,
        master_hash_present=master_hash_present,
        expected_slots=expected_slots,
        present_slots=present_slots,
        unique_artifact_ids=unique_artifact_ids,
    )
    c_meta = score_meta(
        has_consent=has_consent,
        has_disclosure=has_disclosure,
        has_protocol=has_protocol,
        has_actor=has_actor,
        has_server_timestamp=has_server_timestamp,
        extra_complete=meta_extra_complete,
    )

    components = (c_gps, c_hash, c_meta)
    s_i = _clamp01(
        c_gps.value * c_gps.weight
        + c_hash.value * c_hash.weight
        + c_meta.value * c_meta.weight
    )

    trap = "geometric trap" in c_hash.detail
    notes = []
    if trap:
        notes.append("hash geometric-mean trap triggered (coverage or uniqueness zero)")
    if s_i < GATE_THRESHOLD:
        notes.append(f"below gate threshold {GATE_THRESHOLD}")

    return IntegrityScoreResult(
        session_id=session_id.strip(),
        score_version=SCORE_VERSION,
        s_i=round(s_i, 4),
        gate_passed=s_i >= GATE_THRESHOLD,
        gate_threshold=GATE_THRESHOLD,
        components=components,
        geometric_trap_triggered=trap,
        notes=tuple(notes),
    )


def score_from_seal_and_context(
    session_id: str,
    seal_verification: Mapping[str, Any],
    *,
    expected_slots: int = 12,
    present_slots: Optional[int] = None,
    unique_artifact_ids: Optional[int] = None,
    gps_accuracy_m: Optional[float] = None,
    has_gps_fix: bool = True,
    has_consent: bool = False,
    has_disclosure: bool = False,
    has_protocol: bool = False,
    has_actor: bool = False,
    has_server_timestamp: bool = False,
) -> IntegrityScoreResult:
    """Convenience wrapper that consumes verify_sequential_chain() output."""
    chain_valid = bool(seal_verification.get("valid"))
    master_present = bool(seal_verification.get("master_hash"))
    entry_count = int(seal_verification.get("entry_count") or 0)

    if present_slots is None:
        present_slots = entry_count
    if unique_artifact_ids is None:
        unique_artifact_ids = entry_count

    return compute_integrity_score(
        session_id,
        gps_accuracy_m=gps_accuracy_m,
        has_gps_fix=has_gps_fix,
        chain_valid=chain_valid,
        master_hash_present=master_present,
        expected_slots=expected_slots,
        present_slots=present_slots,
        unique_artifact_ids=unique_artifact_ids,
        has_consent=has_consent,
        has_disclosure=has_disclosure,
        has_protocol=has_protocol,
        has_actor=has_actor,
        has_server_timestamp=has_server_timestamp,
    )
