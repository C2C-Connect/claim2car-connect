"""Authoritative high-assurance quality evaluation for production 12-v1.

Used by CaptureEvidenceService.record_high_assurance_quality.
Evaluates retained original bytes; never trusts client Booleans or fabricated gate metadata.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional
from uuid import UUID

from app.artifact_storage import (
    ArtifactIntegrityError,
    ArtifactKey,
    ArtifactNotFound,
    ArtifactStorageUnavailable,
    OriginalByteStore,
)
from app.media_metadata import resolve_media_type
from app.quality_gate import (
    GATE_VERSION,
    HeuristicQualityGate,
    QualityGateError,
    production_high_assurance_gate,
)


class HighAssuranceQualityError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code
        self.detail = detail


def evaluate_session_from_store(
    *,
    byte_store: OriginalByteStore,
    tenant_id,
    session_id: str,
    protocol_slots: tuple,
    artifact_records: Mapping[str, dict],
    metrics_map: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> dict:
    """Retrieve originals, evaluate high-assurance, return payload for QUALITY_RECORDED.

    artifact_records maps slot -> registration payload with artifact_id, sha256, byte_length, mime_type, etc.
    Raises HighAssuranceQualityError on any failure (fail closed).
    """
    metrics_map = metrics_map or {}
    originals = {}
    artifact_meta = {}
    for slot in protocol_slots:
        record = artifact_records[slot]
        artifact_id = record["artifact_id"]
        expected_sha = record["sha256"]
        expected_len = record["byte_length"]
        key = ArtifactKey(tenant_id, UUID(session_id), UUID(artifact_id))
        try:
            original = byte_store.get(key, expected_sha256=expected_sha)
        except ArtifactIntegrityError as error:
            raise HighAssuranceQualityError("ARTIFACT_HASH_MISMATCH", slot) from error
        except ArtifactNotFound as error:
            raise HighAssuranceQualityError("ARTIFACT_MISSING", slot) from error
        except ArtifactStorageUnavailable as error:
            raise HighAssuranceQualityError("ARTIFACT_STORAGE_UNAVAILABLE", slot) from error
        if len(original) != expected_len:
            raise HighAssuranceQualityError("EVIDENCE_BYTE_LENGTH_MISMATCH", slot)
        if record.get("mime_type_signature_verified"):
            try:
                detected, verified = resolve_media_type(original, record["mime_type"])
            except ValueError as error:
                raise HighAssuranceQualityError("ARTIFACT_MIME_TYPE_MISMATCH", slot) from error
            if not verified or detected != record["mime_type"]:
                raise HighAssuranceQualityError("ARTIFACT_MIME_TYPE_MISMATCH", slot)
        originals[slot] = (artifact_id, original)
        artifact_meta[slot] = {
            "artifact_id": artifact_id,
            "sha256": expected_sha,
            "byte_length": expected_len,
        }

    gate = production_high_assurance_gate()
    try:
        verdicts_tuple = gate.evaluate_session_originals(originals, metrics_map)
    except QualityGateError as exc:
        raise HighAssuranceQualityError("QUALITY_EVALUATION_FAILED", f"{exc.code}: {exc.detail or ''}") from exc

    verdict_map = {v.slot: v.passed for v in verdicts_tuple}
    failed = sorted(s for s, passed in verdict_map.items() if not passed)
    gate_meta = HeuristicQualityGate.gate_metadata(verdicts_tuple)
    evaluated_at = datetime.now(timezone.utc).isoformat()

    if failed:
        failure_detail = {
            s: {
                c.name: {
                    "passed": c.passed,
                    "metric": c.metric,
                    "threshold": c.threshold,
                    "detail": c.detail,
                    "source": getattr(c, "source", "server"),
                }
                for c in next(v for v in verdicts_tuple if v.slot == s).checks
            }
            for s in failed
        }
        raise HighAssuranceQualityError(
            "QUALITY_GATE_FAILED",
            __import__("json").dumps(
                {"failed_slots": failed, "checks": failure_detail, "gate": gate_meta},
                separators=(",", ":"),
            ),
        )

    return {
        "verdicts": {s: True for s in protocol_slots},
        "failed_slots": [],
        "gate": gate_meta,
        "mode": "high_assurance",
        "gate_version": GATE_VERSION,
        "artifacts": artifact_meta,
        "evaluation_source": "server_original_bytes",
        "evaluated_at": evaluated_at,
    }
