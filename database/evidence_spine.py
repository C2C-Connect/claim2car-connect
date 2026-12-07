"""M1-A single-artifact evidence spine over the canonical capture journal.

This is not a second capture application or a substitute for the complete
12-v1 manifest. It seals exactly one registered required slot as an explicitly
incomplete proof transaction, then permits an independent reviewer to retrieve
and decide on that sealed original.
"""
from __future__ import annotations

import hashlib
import json
from uuid import UUID

from app.artifact_storage import ArtifactIntegrityError, ArtifactKey, ArtifactNotFound
from app.capture_protocols import require_implemented_protocol
from app.media_metadata import resolve_media_type
from database.capture_evidence import _EvidenceArtifactIntegrityFailure
from database.capture_sessions import (
    CaptureAuthorizationError,
    CaptureSessionConflict,
    CaptureSessionNotFound,
)


class EvidenceSpineService:
    def __init__(self, evidence):
        if evidence is None:
            raise ValueError("CAPTURE_EVIDENCE_SERVICE_REQUIRED")
        self.evidence = evidence

    @staticmethod
    def _digest(session_id, protocol_version, consent_event_id, disclosure_version,
                disclosure_sha256, scope, artifact):
        binding = {
            "session_id": session_id,
            "capture_protocol_version": protocol_version,
            "consent_event_id": consent_event_id,
            "disclosure_version": disclosure_version,
            "disclosure_sha256": disclosure_sha256,
            "scope": scope,
            "artifact_id": artifact["artifact_id"],
            "slot": artifact["slot"],
            "sha256": artifact["sha256"],
            "byte_length": artifact["byte_length"],
            "mime_type": artifact["mime_type"],
            "mime_type_signature_verified": artifact["mime_type_signature_verified"],
        }
        canonical = json.dumps(
            binding, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    @staticmethod
    def _seal_event(history):
        return next((item for item in reversed(history) if item[0] == "EVIDENCE_SPINE_SEALED"), None)

    @staticmethod
    def _review_event(history, seal_event_id):
        return next((
            item for item in reversed(history)
            if item[0] == "EVIDENCE_SPINE_REVIEW_RECORDED"
            and type(item[2]) is dict
            and item[2].get("seal_event_id") == seal_event_id
        ), None)

    def has_spine_only(self, authorization, session_id):
        session_id = self.evidence._session_id(session_id)
        try:
            with self.evidence.sessions._authorized(authorization) as (conn, actor):
                _session, history = self.evidence._history(
                    conn, actor, session_id, creator_required=False,
                )
                full_manifest = any(kind == "MANIFEST_SEALED" for kind, *_ in history)
                return not full_manifest and self._seal_event(history) is not None
        except CaptureSessionNotFound:
            # Let the canonical capture service return its normal not-found
            # response. In particular, do not turn cross-tenant probes into 500s.
            return False

    def get_status(self, authorization, session_id):
        session_id = self.evidence._session_id(session_id)
        with self.evidence.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self.evidence._history(
                conn, actor, session_id, creator_required=True,
            )
            event = self._seal_event(history)
            if event is None:
                return {"session_id": session_id, "sealed": False, "full_manifest_complete": False}
            payload = event[2]
            return {
                "session_id": session_id,
                "sealed": True,
                "seal_event_id": event[3],
                "evidence_digest": payload.get("evidence_digest") if type(payload) is dict else None,
                "artifact_id": payload.get("artifact_id") if type(payload) is dict else None,
                "slot": payload.get("slot") if type(payload) is dict else None,
                "full_manifest_complete": False,
                "completeness": "ONE_REQUIRED_SLOT_OF_12",
            }

    def seal(self, authorization, session_id, *, request_id, artifact_id):
        session_id = self.evidence._session_id(session_id)
        request_id = self.evidence._request_id(request_id)
        artifact_id = self.evidence._request_id(artifact_id)
        event_id = "evidence-spine-seal:" + request_id
        try:
            with self.evidence.sessions._authorized(authorization) as (conn, actor):
                if actor.actor_role not in ("operator", "supervisor"):
                    raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
                session, history = self.evidence._history(
                    conn, actor, session_id, creator_required=True,
                )
                if session.scope != "persistent-claim-case":
                    raise CaptureAuthorizationError("PERSISTENT_CLAIM_CASE_REQUIRED")
                if self.evidence._capture_paused(history):
                    raise CaptureSessionConflict("CAPTURE_SESSION_PAUSED")
                if self.evidence._active_capture_exceptions(history):
                    raise CaptureSessionConflict("UNRESOLVED_CAPTURE_EXCEPTIONS")
                consent = self.evidence._consent_state(history)
                if consent is None:
                    raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
                consent_payload = consent[1]
                if consent_payload.get("capture_protocol_version") != session.capture_protocol_version:
                    raise CaptureSessionConflict("CONSENT_CAPTURE_PROTOCOL_BINDING_REQUIRED")
                if not isinstance(consent_payload.get("disclosure_sha256"), str):
                    raise CaptureSessionConflict("CONSENT_DISCLOSURE_HASH_BINDING_REQUIRED")
                if consent_payload.get("disclosure_acknowledgement") != "CLIENT_ACKNOWLEDGED":
                    raise CaptureSessionConflict("CAPTURE_DISCLOSURE_ACKNOWLEDGEMENT_REQUIRED")
                if not self.evidence._has_valid_vehicle_reference(history, consent):
                    raise CaptureSessionConflict("VEHICLE_REFERENCE_REQUIRED")

                protocol = require_implemented_protocol(session.capture_protocol_version)
                registered = [
                    item for item in history
                    if item[0] == "ARTIFACT_REGISTERED" and type(item[2]) is dict
                ]
                if len(registered) != 1:
                    raise CaptureSessionConflict("EVIDENCE_SPINE_REQUIRES_EXACTLY_ONE_ARTIFACT")
                artifact_event = registered[0]
                artifact = artifact_event[2]
                if artifact.get("artifact_id") != artifact_id:
                    raise CaptureSessionConflict("EVIDENCE_SPINE_ARTIFACT_NOT_REGISTERED")
                if artifact.get("slot") not in frozenset(protocol.slots):
                    raise CaptureSessionConflict("EVIDENCE_SPINE_SLOT_NOT_IN_PROTOCOL")

                existing = next((item for item in history if item[3] == event_id), None)
                if existing is not None:
                    if existing[0] == "EVIDENCE_SPINE_SEALED" and type(existing[2]) is dict:
                        return {
                            "session_id": session_id, **existing[2],
                            "seal_event_id": event_id, "server_sha256_verified": True,
                            "full_manifest_complete": False, "replayed": True,
                        }
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                if self._seal_event(history) is not None:
                    raise CaptureSessionConflict("EVIDENCE_SPINE_ALREADY_SEALED")

                key = ArtifactKey(actor.tenant_id, UUID(session_id), UUID(artifact_id))
                raw = self.evidence.byte_store.get(key, expected_sha256=artifact["sha256"])
                actual_sha256 = hashlib.sha256(raw).hexdigest()
                if actual_sha256 != artifact["sha256"] or len(raw) != artifact["byte_length"]:
                    raise _EvidenceArtifactIntegrityFailure(
                        artifact_id, artifact["slot"], artifact["sha256"], "ARTIFACT_HASH_OR_LENGTH_MISMATCH",
                    )
                if artifact.get("mime_type_signature_verified"):
                    detected, verified = resolve_media_type(raw, artifact["mime_type"])
                    if not verified or detected != artifact["mime_type"]:
                        raise _EvidenceArtifactIntegrityFailure(
                            artifact_id, artifact["slot"], artifact["sha256"], "ARTIFACT_MIME_TYPE_MISMATCH",
                        )

                consent_event_id = "consent:" + consent_payload["request_id"]
                disclosure_version = consent_payload["disclosure_version"]
                disclosure_sha256 = consent_payload["disclosure_sha256"]
                evidence_digest = self._digest(
                    session_id, session.capture_protocol_version, consent_event_id,
                    disclosure_version, disclosure_sha256, consent_payload["scope"], artifact,
                )
                payload = {
                    "schema_version": "evidence-spine-v1",
                    "request_id": request_id,
                    "capture_protocol_version": session.capture_protocol_version,
                    "consent_event_id": consent_event_id,
                    "disclosure_version": disclosure_version,
                    "disclosure_sha256": disclosure_sha256,
                    "scope": consent_payload["scope"],
                    "artifact_id": artifact_id,
                    "slot": artifact["slot"],
                    "sha256": actual_sha256,
                    "byte_length": len(raw),
                    "mime_type": artifact["mime_type"],
                    "mime_type_signature_verified": artifact["mime_type_signature_verified"],
                    "evidence_digest": evidence_digest,
                    "completeness": "ONE_REQUIRED_SLOT_OF_12",
                }
                self.evidence._append(
                    conn, actor, session_id, history, event_id=event_id,
                    kind="EVIDENCE_SPINE_SEALED",
                    reason="server independently verified and sealed one original evidence slot",
                    payload=payload,
                )
            return {
                "session_id": session_id, **payload, "seal_event_id": event_id,
                "server_sha256_verified": True, "full_manifest_complete": False,
                "replayed": False,
            }
        except _EvidenceArtifactIntegrityFailure as failure:
            self._record_integrity_failure_as_operator(authorization, session_id, failure)
            raise CaptureSessionConflict("EVIDENCE_ARTIFACT_INTEGRITY_FAILURE") from None

    def _record_integrity_failure_as_operator(self, authorization, session_id, failure):
        with self.evidence.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self.evidence._history(
                conn, actor, session_id, creator_required=True,
            )
            event_id = "spine-integrity-failure:" + failure.artifact_id + ":" + failure.expected_sha256[:16]
            if any(item[3] == event_id for item in history):
                return
            payload = {
                "idempotency_key": event_id,
                "artifact_id": failure.artifact_id,
                "slot": failure.slot,
                "expected_sha256": failure.expected_sha256,
                "failure_code": failure.failure_code,
            }
            self.evidence._append(
                conn, actor, session_id, history, event_id=event_id,
                kind="ARTIFACT_INTEGRITY_FAILURE_RECORDED",
                reason="server detected original evidence integrity failure during spine sealing",
                payload=payload,
            )

    def _verified_seal(self, conn, actor, session_id, session, history, seal_event):
        if seal_event is None or seal_event[0] != "EVIDENCE_SPINE_SEALED":
            raise CaptureSessionConflict("EVIDENCE_SPINE_SEAL_REQUIRED")
        payload = seal_event[2]
        required = {
            "schema_version", "request_id", "capture_protocol_version", "consent_event_id",
            "disclosure_version", "disclosure_sha256", "scope", "artifact_id", "slot",
            "sha256", "byte_length", "mime_type", "mime_type_signature_verified",
            "evidence_digest", "completeness",
        }
        if type(payload) is not dict or set(payload) != required:
            raise CaptureSessionConflict("UNSUPPORTED_EVIDENCE_SPINE_SEAL")
        if (payload["schema_version"] != "evidence-spine-v1"
                or payload["capture_protocol_version"] != session.capture_protocol_version
                or payload["scope"] != "capture_review"
                or payload["completeness"] != "ONE_REQUIRED_SLOT_OF_12"
                or type(payload["byte_length"]) is not int or payload["byte_length"] <= 0
                or type(payload["mime_type_signature_verified"]) is not bool):
            raise CaptureSessionConflict("UNSUPPORTED_EVIDENCE_SPINE_SEAL")
        try:
            UUID(payload["request_id"])
            UUID(payload["artifact_id"])
        except (ValueError, TypeError, AttributeError):
            raise CaptureSessionConflict("UNSUPPORTED_EVIDENCE_SPINE_SEAL") from None

        consent = self.evidence._consent_state(history)
        if consent is None:
            raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
        consent_payload = consent[1]
        expected_consent_event = "consent:" + consent_payload["request_id"]
        if (payload["consent_event_id"] != expected_consent_event
                or payload["disclosure_version"] != consent_payload.get("disclosure_version")
                or payload["disclosure_sha256"] != consent_payload.get("disclosure_sha256")
                or payload["capture_protocol_version"] != consent_payload.get("capture_protocol_version")
                or consent_payload.get("disclosure_acknowledgement") != "CLIENT_ACKNOWLEDGED"):
            raise CaptureSessionConflict("EVIDENCE_SPINE_CONSENT_BINDING_MISMATCH")

        artifact_event = next((
            item for item in reversed(history)
            if item[0] == "ARTIFACT_REGISTERED" and type(item[2]) is dict
            and item[2].get("artifact_id") == payload["artifact_id"]
        ), None)
        if artifact_event is None:
            raise CaptureSessionConflict("EVIDENCE_SPINE_ARTIFACT_NOT_REGISTERED")
        artifact = artifact_event[2]
        for key in ("slot", "sha256", "byte_length", "mime_type", "mime_type_signature_verified"):
            if artifact.get(key) != payload[key]:
                raise CaptureSessionConflict("EVIDENCE_SPINE_ARTIFACT_BINDING_MISMATCH")
        if payload["slot"] not in frozenset(require_implemented_protocol(session.capture_protocol_version).slots):
            raise CaptureSessionConflict("EVIDENCE_SPINE_SLOT_NOT_IN_PROTOCOL")

        key = ArtifactKey(actor.tenant_id, UUID(session_id), UUID(payload["artifact_id"]))
        try:
            raw = self.evidence.byte_store.get(key, expected_sha256=payload["sha256"])
        except (ArtifactIntegrityError, ArtifactNotFound):
            raise _EvidenceArtifactIntegrityFailure(
                payload["artifact_id"], payload["slot"], payload["sha256"], "ARTIFACT_MISSING_OR_HASH_MISMATCH",
            ) from None
        actual_sha256 = hashlib.sha256(raw).hexdigest()
        if actual_sha256 != payload["sha256"] or len(raw) != payload["byte_length"]:
            raise _EvidenceArtifactIntegrityFailure(
                payload["artifact_id"], payload["slot"], payload["sha256"], "ARTIFACT_HASH_OR_LENGTH_MISMATCH",
            )
        if payload["mime_type_signature_verified"]:
            detected, verified = resolve_media_type(raw, payload["mime_type"])
            if not verified or detected != payload["mime_type"]:
                raise _EvidenceArtifactIntegrityFailure(
                    payload["artifact_id"], payload["slot"], payload["sha256"], "ARTIFACT_MIME_TYPE_MISMATCH",
                )
        expected_digest = self._digest(
            session_id, session.capture_protocol_version, payload["consent_event_id"],
            payload["disclosure_version"], payload["disclosure_sha256"], payload["scope"], artifact,
        )
        if expected_digest != payload["evidence_digest"]:
            raise CaptureSessionConflict("EVIDENCE_SPINE_DIGEST_MISMATCH")
        return {**payload, "raw_bytes": raw, "artifact": artifact, "seal_event_id": seal_event[3]}

    def get_review_details(self, authorization, session_id):
        session_id = self.evidence._session_id(session_id)
        try:
            with self.evidence.sessions._authorized(authorization) as (conn, actor):
                if actor.actor_role not in ("reviewer", "supervisor"):
                    raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
                session, history = self.evidence._history(
                    conn, actor, session_id, creator_required=False,
                )
                if actor.actor_id == session.created_by:
                    raise CaptureAuthorizationError("INDEPENDENT_REVIEWER_REQUIRED")
                if session.scope != "persistent-claim-case":
                    raise CaptureAuthorizationError("PERSISTENT_CLAIM_CASE_REQUIRED")
                if any(kind == "MANIFEST_SEALED" for kind, *_ in history):
                    raise CaptureSessionConflict("FULL_MANIFEST_SEAL_PRESENT")
                seal_event = self._seal_event(history)
                verified = self._verified_seal(conn, actor, session_id, session, history, seal_event)
                artifact = verified["artifact"]
                registered_at = conn.execute(
                    "SELECT occurred_at FROM faos.events WHERE tenant_id=%s AND session_id=%s AND event_id=%s",
                    (actor.tenant_id, session_id, next(
                        item[3] for item in history
                        if item[0] == "ARTIFACT_REGISTERED" and type(item[2]) is dict
                        and item[2].get("artifact_id") == payload_artifact_id(verified)
                    )),
                ).fetchone()
                consent_time = conn.execute(
                    "SELECT occurred_at FROM faos.events WHERE tenant_id=%s AND session_id=%s AND event_id=%s",
                    (actor.tenant_id, session_id, verified["consent_event_id"]),
                ).fetchone()
                seal_time = conn.execute(
                    "SELECT occurred_at FROM faos.events WHERE tenant_id=%s AND session_id=%s AND event_id=%s",
                    (actor.tenant_id, session_id, verified["seal_event_id"]),
                ).fetchone()
                review_event = self._review_event(history, verified["seal_event_id"])
                review = None
                if review_event is not None:
                    review_time = conn.execute(
                        "SELECT occurred_at FROM faos.events WHERE tenant_id=%s AND session_id=%s AND event_id=%s",
                        (actor.tenant_id, session_id, review_event[3]),
                    ).fetchone()
                    occurred = review_time[0] if review_time else None
                    review = {
                        "event_id": review_event[3], "actor_id": review_event[1],
                        "disposition": review_event[2].get("disposition"),
                        "reason": review_event[2].get("reason"),
                        "reviewed_at": occurred.isoformat() if hasattr(occurred, "isoformat") else occurred,
                    }
                registered = registered_at[0] if registered_at else None
                consented = consent_time[0] if consent_time else None
                sealed = seal_time[0] if seal_time else None
                return {
                    "session_id": session_id,
                    "seal_type": "SINGLE_ARTIFACT",
                    "evidence_digest": verified["evidence_digest"],
                    "manifest_digest": None,
                    "seal_event_id": verified["seal_event_id"],
                    "sealed_at": sealed.isoformat() if hasattr(sealed, "isoformat") else sealed,
                    "consent_event_id": verified["consent_event_id"],
                    "consent_recorded_at": consented.isoformat() if hasattr(consented, "isoformat") else consented,
                    "disclosure_version": verified["disclosure_version"],
                    "disclosure_sha256": verified["disclosure_sha256"],
                    "consent_scope": verified["scope"],
                    "capture_protocol_version": session.capture_protocol_version,
                    "shot_list_version": session.capture_protocol_version,
                    "completeness": "ONE_REQUIRED_SLOT_OF_12",
                    "full_manifest_complete": False,
                    "consent_recorded": True,
                    "review": review,
                    "artifact_count": 1,
                    "artifacts": [{
                        "artifact_id": verified["artifact_id"],
                        "slot": verified["slot"],
                        "sha256": verified["sha256"],
                        "byte_length": verified["byte_length"],
                        "mime_type": verified["mime_type"],
                        "mime_type_signature_verified": verified["mime_type_signature_verified"],
                        "registered_at": registered.isoformat() if hasattr(registered, "isoformat") else registered,
                        "storage_key": ArtifactKey(
                            actor.tenant_id, UUID(session_id), UUID(verified["artifact_id"]),
                        ).storage_key,
                    }],
                }
        except _EvidenceArtifactIntegrityFailure as failure:
            self.evidence._record_integrity_failure(authorization, session_id, failure)
            raise CaptureSessionConflict("EVIDENCE_ARTIFACT_INTEGRITY_FAILURE") from None

    def record_review(self, authorization, session_id, *, request_id, disposition, reason):
        session_id = self.evidence._session_id(session_id)
        request_id = self.evidence._request_id(request_id)
        if disposition not in ("NOTE_ONLY", "HUMAN_QC_REQUIRED"):
            raise ValueError("INVALID_REVIEW_DISPOSITION")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError("INVALID_REVIEW_REASON")
        event_id = "evidence-spine-review:" + request_id
        try:
            with self.evidence.sessions._authorized(authorization) as (conn, actor):
                if actor.actor_role not in ("reviewer", "supervisor"):
                    raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
                session, history = self.evidence._history(
                    conn, actor, session_id, creator_required=False,
                )
                if actor.actor_id == session.created_by:
                    raise CaptureAuthorizationError("INDEPENDENT_REVIEWER_REQUIRED")
                if session.scope != "persistent-claim-case":
                    raise CaptureAuthorizationError("PERSISTENT_CLAIM_CASE_REQUIRED")
                if any(kind == "MANIFEST_SEALED" for kind, *_ in history):
                    raise CaptureSessionConflict("FULL_MANIFEST_SEAL_PRESENT")
                seal_event = self._seal_event(history)
                verified = self._verified_seal(conn, actor, session_id, session, history, seal_event)
                existing = next((item for item in history if item[3] == event_id), None)
                payload = {
                    "request_id": request_id,
                    "seal_event_id": verified["seal_event_id"],
                    "evidence_digest": verified["evidence_digest"],
                    "disposition": disposition,
                    "reason": reason.strip(),
                    "artifact_ids": [verified["artifact_id"]],
                }
                if existing is not None:
                    if existing[0] == "EVIDENCE_SPINE_REVIEW_RECORDED" and existing[2] == payload:
                        return {"session_id": session_id, **payload, "replayed": True}
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                prior_review = self._review_event(history, verified["seal_event_id"])
                if prior_review is not None:
                    raise CaptureSessionConflict("EVIDENCE_SPINE_REVIEW_ALREADY_RECORDED")
                self.evidence._append(
                    conn, actor, session_id, history, event_id=event_id,
                    kind="EVIDENCE_SPINE_REVIEW_RECORDED",
                    reason="independent human review of single-artifact evidence spine recorded",
                    payload=payload,
                )
            return {"session_id": session_id, **payload, "replayed": False}
        except _EvidenceArtifactIntegrityFailure as failure:
            self.evidence._record_integrity_failure(authorization, session_id, failure)
            raise CaptureSessionConflict("EVIDENCE_ARTIFACT_INTEGRITY_FAILURE") from None

    def retrieve_for_review(self, authorization, session_id, artifact_id):
        session_id = self.evidence._session_id(session_id)
        artifact_id = self.evidence._request_id(artifact_id)
        try:
            with self.evidence.sessions._authorized(authorization) as (conn, actor):
                if actor.actor_role not in ("reviewer", "supervisor"):
                    raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
                session, history = self.evidence._history(
                    conn, actor, session_id, creator_required=False,
                )
                if actor.actor_id == session.created_by:
                    raise CaptureAuthorizationError("INDEPENDENT_REVIEWER_REQUIRED")
                if session.scope != "persistent-claim-case":
                    raise CaptureAuthorizationError("PERSISTENT_CLAIM_CASE_REQUIRED")
                if any(kind == "MANIFEST_SEALED" for kind, *_ in history):
                    raise CaptureSessionConflict("FULL_MANIFEST_SEAL_PRESENT")
                verified = self._verified_seal(
                    conn, actor, session_id, session, history, self._seal_event(history),
                )
                if verified["artifact_id"] != artifact_id:
                    raise CaptureSessionConflict("ARTIFACT_NOT_IN_EVIDENCE_SPINE_SEAL")
                return verified["raw_bytes"]
        except _EvidenceArtifactIntegrityFailure as failure:
            self.evidence._record_integrity_failure(authorization, session_id, failure)
            raise CaptureSessionConflict("EVIDENCE_ARTIFACT_INTEGRITY_FAILURE") from None


def payload_artifact_id(verified):
    return verified["artifact_id"]
