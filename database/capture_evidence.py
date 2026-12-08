"""Tenant-authorized consent, VIN reference and original-byte registration.

Metadata is committed to the existing RLS-protected append-only event journal.
Original media is written to the administrator-provisioned POSIX byte store;
no raw VIN is persisted, and consent withdrawal durably queues each registered
original for deletion with a per-artifact completion receipt.
"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import hmac
import json
import re
from pathlib import Path
from uuid import UUID, uuid5

import psycopg

from app.artifact_storage import (
    ArtifactIntegrityError, ArtifactKey, ArtifactNotFound, ArtifactStorageUnavailable, OriginalByteStore,
)
from app.domain_events import canonical_event_payload
from app.evidence_manifest import ManifestEntry, build_manifest
from app.capture_protocols import DEFAULT_CAPTURE_PROTOCOL, require_implemented_protocol
from app.vin_guard import validate_vin
from app.media_metadata import resolve_media_type
from database.readback import locked_verified_journal_in_transaction
from database.capture_sessions import (
    CaptureAuthorizationError,
    CaptureSessionConflict,
    CaptureSessionNotFound,
    CaptureSessionStore,
)

MAX_EVIDENCE_BYTES = 25 * 1024 * 1024


class _EvidenceArtifactIntegrityFailure(Exception):
    def __init__(self, artifact_id, slot, expected_sha256, failure_code):
        self.artifact_id = artifact_id
        self.slot = slot
        self.expected_sha256 = expected_sha256
        self.failure_code = failure_code
        super().__init__(failure_code)


class OriginalArtifactDeletionPending(OSError):
    """Consent is revoked and deletion is durably queued for a same-owner retry."""

    def __init__(self, detail):
        super().__init__(str(detail))

DISCLOSURE_VERSION = "disclosure-v1"
DISCLOSURE_CONTRACT_PATH = Path(__file__).resolve().parents[1] / "contracts" / "disclosure-v1.json"


def load_disclosure_contract():
    """Return the immutable capture disclosure and its exact source-byte digest."""
    try:
        raw = DISCLOSURE_CONTRACT_PATH.read_bytes()
        document = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise ValueError("DISCLOSURE_CONTRACT_UNAVAILABLE") from None
    if (type(document) is not dict
            or document.get("disclosure_version") != DISCLOSURE_VERSION
            or document.get("requires_explicit_acceptance") is not True
            or type(document.get("sections")) is not list
            or not document["sections"]
            or any(not isinstance(section, str) or not section.strip() for section in document["sections"])):
        raise ValueError("DISCLOSURE_CONTRACT_INVALID")
    return document, hashlib.sha256(raw).hexdigest()


OPERATOR_BODY_CLASSES = frozenset({
    "SEDAN", "SUV_CROSSOVER", "PICKUP", "VAN_MINIVAN", "COUPE",
    "HATCHBACK", "WAGON", "MOTORCYCLE", "COMMERCIAL_OTHER",
})


class CaptureEvidenceService:
    def __init__(self, sessions: CaptureSessionStore, byte_store: OriginalByteStore, vin_pepper: str):
        if not isinstance(sessions, CaptureSessionStore) or not isinstance(byte_store, OriginalByteStore):
            raise ValueError("INVALID_EVIDENCE_CONFIGURATION")
        if not isinstance(vin_pepper, str) or not vin_pepper.isascii() or len(vin_pepper) < 32:
            raise ValueError("VIN_HMAC_PEPPER_CONFIGURATION_REQUIRED")
        self.sessions = sessions
        self.byte_store = byte_store
        self._vin_pepper = vin_pepper.encode("ascii")

    @staticmethod
    def _session_id(value):
        try:
            return str(UUID(str(value)))
        except (TypeError, ValueError, AttributeError):
            raise ValueError("INVALID_CAPTURE_SESSION_ID") from None

    @staticmethod
    def _request_id(value):
        try:
            return str(UUID(str(value)))
        except (TypeError, ValueError, AttributeError):
            raise ValueError("INVALID_REQUEST_ID") from None

    def _history(self, conn, actor, session_id, *, creator_required):
        session = self.sessions._read(conn, actor, session_id)
        if creator_required and session.created_by != actor.actor_id:
            raise CaptureAuthorizationError("CAPTURE_AUTHORITY_DENIED")
        try:
            journal = locked_verified_journal_in_transaction(conn, actor.tenant_id, session_id)
        except ValueError as error:
            raise CaptureSessionConflict("CAPTURE_HISTORY_CHAIN_INVALID") from error
        events = journal.events
        if not events or len(events) > 1000:
            raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_HISTORY")
        try:
            history = [(event.kind, event.actor, json.loads(event.payload_json), event.event_id)
                       for event in events]
        except (ValueError, TypeError):
            raise CaptureSessionConflict("INVALID_CAPTURE_HISTORY") from None
        return session, history

    @staticmethod
    def _append(conn, actor, session_id, history, *, event_id, kind, reason, payload):
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        result = conn.execute(
            "SELECT faos.append_event(%s::uuid,%s::text,%s::text,%s::bigint,%s::text,%s::text,%s::text,%s::text,%s::text,%s::text)",
            (actor.tenant_id, session_id, event_id, len(history) + 1, kind, actor.actor_id,
             datetime.now(timezone.utc).isoformat(), reason, canonical, "0.1"),
        ).fetchone()[0]
        if result != "ACCEPTED":
            raise CaptureSessionConflict("CAPTURE_EVENT_NOT_ACCEPTED")

    @staticmethod
    def _consent_state(history):
        consents = [(actor, payload) for kind, actor, payload, _ in history if kind == "CONSENT_RECORDED"]
        if not consents:
            return None
        actor, latest = consents[-1]
        legacy_fields = {"accepted", "owner_actor_id", "disclosure_version", "scope", "request_id"}
        bound_fields = legacy_fields | {"capture_protocol_version", "disclosure_sha256", "disclosure_acknowledgement"}
        if (type(latest) is not dict or set(latest) not in (legacy_fields, bound_fields)
                or type(latest.get("accepted")) is not bool or latest.get("owner_actor_id") != actor):
            raise CaptureSessionConflict("UNSUPPORTED_CONSENT_HISTORY")
        if latest["disclosure_version"] != DISCLOSURE_VERSION or latest["scope"] != "capture_review":
            raise CaptureSessionConflict("UNSUPPORTED_CONSENT_HISTORY")
        if set(latest) == bound_fields:
            try:
                _document, expected_digest = load_disclosure_contract()
            except ValueError:
                raise CaptureSessionConflict("DISCLOSURE_CONTRACT_UNAVAILABLE") from None
            if (not isinstance(latest["capture_protocol_version"], str)
                    or not latest["capture_protocol_version"]
                    or not isinstance(latest["disclosure_sha256"], str)
                    or latest["disclosure_sha256"] != expected_digest
                    or latest["disclosure_acknowledgement"] not in ("CLIENT_ACKNOWLEDGED", "SERVER_BOUND_UNCONFIRMED")):
                raise CaptureSessionConflict("CONSENT_DISCLOSURE_BINDING_MISMATCH")
        return (actor, latest) if latest["accepted"] is True else None

    @staticmethod
    def _claim_case_consent_binding_valid(session, consent):
        if session.scope != "persistent-claim-case":
            return True
        if consent is None:
            return False
        payload = consent[1]
        return (
            payload.get("capture_protocol_version") == session.capture_protocol_version
            and payload.get("disclosure_acknowledgement") == "CLIENT_ACKNOWLEDGED"
            and isinstance(payload.get("disclosure_sha256"), str)
        )

    @classmethod
    def _require_claim_case_consent_binding(cls, session, consent):
        if session.scope != "persistent-claim-case":
            return
        if consent is None:
            raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
        if consent[1].get("capture_protocol_version") != session.capture_protocol_version:
            raise CaptureSessionConflict("CONSENT_CAPTURE_PROTOCOL_BINDING_REQUIRED")
        if (consent[1].get("disclosure_acknowledgement") != "CLIENT_ACKNOWLEDGED"
                or not isinstance(consent[1].get("disclosure_sha256"), str)):
            raise CaptureSessionConflict("CAPTURE_DISCLOSURE_ACKNOWLEDGEMENT_REQUIRED")

    @staticmethod
    def _vehicle_record_payload_valid(payload):
        if type(payload) is not dict:
            return False
        legacy_shape = {"request_id", "vin_hmac_sha256", "disclosure_version", "recorded_by_role"}
        current_v1_shape = legacy_shape | {
            "vin", "vin_validation_status", "vin_checksum_status",
            "vin_validation_scope", "vin_provenance",
        }
        current_v2_shape = current_v1_shape | {
            "vin_checksum_applicability", "vin_applicability_source",
        }
        operator_shape = current_v2_shape | {"operator_body_class", "vehicle_class_source"}
        if set(payload) not in (legacy_shape, current_v1_shape, current_v2_shape, operator_shape):
            return False
        if (payload.get("disclosure_version") != DISCLOSURE_VERSION
                or payload.get("recorded_by_role") not in ("operator", "supervisor")
                or not isinstance(payload.get("vin_hmac_sha256"), str)
                or re.fullmatch(r"[0-9a-f]{64}", payload["vin_hmac_sha256"]) is None):
            return False
        try:
            UUID(payload["request_id"])
        except (ValueError, TypeError, AttributeError, KeyError):
            return False
        if set(payload) == legacy_shape:
            return True
        vin = payload.get("vin")
        if not isinstance(vin, str) or re.fullmatch(r"[A-HJ-NPR-Z0-9]{5,17}", vin) is None:
            return False
        if payload.get("vin_provenance") != "OPERATOR_CAPTURE_ENTRY":
            return False
        applicability = payload.get("vin_checksum_applicability", "AUTO")
        if applicability not in ("AUTO", "PRE_1981"):
            return False
        try:
            validity = validate_vin(vin, checksum_applicability=applicability)
        except (TypeError, ValueError):
            return False
        if (not validity.ok or validity.normalization_changed or validity.vin != vin
                or payload.get("vin_validation_status") != validity.validation_status
                or payload.get("vin_checksum_status") != validity.checksum_status
                or payload.get("vin_validation_scope") != validity.scope):
            return False
        if set(payload) in (current_v2_shape, operator_shape):
            if payload.get("vin_applicability_source") != validity.applicability_source:
                return False
        elif applicability != "AUTO" or validity.applicability_source != "AUTO_NA_WMI":
            return False
        if set(payload) == operator_shape:
            selected = payload.get("operator_body_class")
            source = payload.get("vehicle_class_source")
            if not ((selected is None and source == "NOT_SELECTED")
                    or (selected in OPERATOR_BODY_CLASSES and source == "OPERATOR_SELECTED")):
                return False
        return True

    @staticmethod
    def _has_valid_vehicle_reference(history, consent):
        if consent is None:
            return False
        consent_id = "consent:" + consent[1]["request_id"]
        consent_index = next((i for i, item in enumerate(history) if item[3] == consent_id), -1)
        return any(
            index > consent_index and kind == "VEHICLE_RECORDED"
            and CaptureEvidenceService._vehicle_record_payload_valid(payload)
            for index, (kind, _actor, payload, _event_id) in enumerate(history)
        )

    @staticmethod
    def _vehicle_identity(history, consent):
        if consent is None:
            return None
        consent_id = "consent:" + consent[1]["request_id"]
        consent_index = next((i for i, item in enumerate(history) if item[3] == consent_id), -1)
        for index in range(len(history) - 1, consent_index, -1):
            kind, _actor, payload, event_id = history[index]
            if kind != "VEHICLE_RECORDED" or not CaptureEvidenceService._vehicle_record_payload_valid(payload):
                continue
            if "vin" not in payload:
                continue
            return {
                "vin": payload["vin"],
                "vin_validation_status": payload["vin_validation_status"],
                "vin_checksum_status": payload["vin_checksum_status"],
                "vin_validation_scope": payload["vin_validation_scope"],
                "vin_checksum_applicability": payload.get("vin_checksum_applicability", "AUTO"),
                "vin_applicability_source": payload.get("vin_applicability_source", "AUTO_NA_WMI"),
                "vin_provenance": payload["vin_provenance"],
                "operator_body_class": payload.get("operator_body_class"),
                "vehicle_class_source": payload.get("vehicle_class_source", "NOT_SELECTED"),
                "vin_hmac_sha256": payload["vin_hmac_sha256"],
                "source_event_id": event_id,
                "recorded_by_role": payload.get("recorded_by_role"),
            }
        return None

    @staticmethod
    def _last_capture_event(history):
        # Workflow/review events do not supersede the immutable capture seal.
        # This keeps reviewer context resolvable after review, report creation,
        # exception handling, and consented incident/vehicle sidecars.
        sidecar = {
            "VEHICLE_DECODE_CONSENT_RECORDED", "VEHICLE_PROFILE_DECODED", "VEHICLE_RECALLS_ENRICHED", "ARTIFACT_QUALITY_ANALYZED",
            "REVIEW_RECORDED", "EVIDENCE_SPINE_SEALED", "EVIDENCE_SPINE_REVIEW_RECORDED",
            "DAMAGE_ASSESSMENT_REPORT_GENERATED",
            "CAPTURE_EXCEPTION_RECORDED", "CAPTURE_EXCEPTION_RESOLVED",
            "CAPTURE_SESSION_PAUSED", "CAPTURE_SESSION_RESUMED",
            "INCIDENT_INTAKE_CONSENT_RECORDED", "INCIDENT_INTAKE_RECORDED",
            "ARTIFACT_INTEGRITY_FAILURE_RECORDED",
        }
        return next((item for item in reversed(history) if item[0] not in sidecar), None)

    def evidence_readiness(self, authorization, session_id):
        """Return the server-authoritative consent/VIN gate before local evidence is queued."""
        session_id = self._session_id(session_id)
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            consent = self._consent_state(history)
            consent_binding_valid = self._claim_case_consent_binding_valid(_session, consent)
            vehicle_present = self._has_valid_vehicle_reference(history, consent)
            protocol = require_implemented_protocol(_session.capture_protocol_version)
            paused = self._capture_paused(history)
            exceptions = list(self._active_capture_exceptions(history).values())
            slots = tuple(protocol.slots)
            latest_artifacts = {}
            quality_results = {}
            quality_recorded = False
            sealed = False
            review_recorded = False
            for kind, _event_actor, payload, _event_id in history:
                if kind == "ARTIFACT_REGISTERED":
                    required = {"request_id", "artifact_id", "slot", "sha256", "byte_length", "recorded_by_role"}
                    current_required = required | {"mime_type", "mime_type_signature_verified"}
                    if type(payload) is not dict or set(payload) not in (required, current_required):
                        raise CaptureSessionConflict("UNSUPPORTED_ARTIFACT_HISTORY")
                    if set(payload) == required:
                        payload = {**payload, "mime_type": "application/octet-stream", "mime_type_signature_verified": False}
                    if (payload.get("slot") not in slots or not isinstance(payload.get("artifact_id"), str)
                            or not isinstance(payload.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", payload["sha256"])
                            or type(payload.get("byte_length")) is not int or payload["byte_length"] <= 0
                            or not isinstance(payload.get("mime_type"), str)
                            or type(payload.get("mime_type_signature_verified")) is not bool
                            or (payload["mime_type_signature_verified"] and payload["mime_type"] == "application/octet-stream")
                            or (not payload["mime_type_signature_verified"] and payload["mime_type"] != "application/octet-stream")):
                        raise CaptureSessionConflict("UNSUPPORTED_ARTIFACT_HISTORY")
                    latest_artifacts[payload["slot"]] = {
                        "artifact_id": payload["artifact_id"], "slot": payload["slot"],
                        "sha256": payload["sha256"], "byte_length": payload["byte_length"],
                        "mime_type": payload["mime_type"],
                        "mime_type_signature_verified": payload["mime_type_signature_verified"],
                    }
                elif kind == "QUALITY_RECORDED":
                    if (type(payload) is not dict or set(payload) != {"request_id", "results", "advisory_only"}
                            or payload.get("advisory_only") is not True or type(payload.get("results")) is not dict
                            or set(payload["results"]) != set(slots)
                            or any(type(value) is not bool for value in payload["results"].values())):
                        raise CaptureSessionConflict("UNSUPPORTED_QUALITY_HISTORY")
                    quality_recorded = True
                    quality_results = payload["results"]
                elif kind == "MANIFEST_SEALED":
                    sealed = True
                elif kind in ("REVIEW_RECORDED", "EVIDENCE_SPINE_REVIEW_RECORDED"):
                    review_recorded = True
            return {
                "session_id": session_id,
                "capture_protocol_version": _session.capture_protocol_version,
                "capture_protocol_status": "implemented",
                "consent_active": consent is not None and consent_binding_valid,
                "consent_binding_valid": consent_binding_valid,
                "vehicle_reference_present": vehicle_present,
                "capture_allowed": consent is not None and consent_binding_valid and vehicle_present and not paused,
                "capture_paused": paused,
                "active_capture_exceptions": exceptions,
                "registered_artifacts": [latest_artifacts[slot] for slot in slots if slot in latest_artifacts],
                "quality_recorded": quality_recorded,
                "quality_results": quality_results,
                "sealed": sealed,
                "review_recorded": review_recorded,
            }


    @staticmethod
    def _capture_paused(history):
        paused = False
        for kind, _actor, payload, _event_id in history:
            if kind not in ("CAPTURE_SESSION_PAUSED", "CAPTURE_SESSION_RESUMED"):
                continue
            if type(payload) is not dict or set(payload) != {"request_id", "reason"}:
                raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_PAUSE_HISTORY")
            try:
                UUID(payload["request_id"])
            except (ValueError, TypeError, AttributeError):
                raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_PAUSE_HISTORY") from None
            if not isinstance(payload["reason"], str) or not payload["reason"].strip() or len(payload["reason"]) > 500:
                raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_PAUSE_HISTORY")
            if kind == "CAPTURE_SESSION_PAUSED":
                if paused:
                    raise CaptureSessionConflict("INVALID_CAPTURE_PAUSE_HISTORY")
                paused = True
            else:
                if not paused:
                    raise CaptureSessionConflict("INVALID_CAPTURE_PAUSE_HISTORY")
                paused = False
        return paused

    @staticmethod
    def _active_capture_exceptions(history):
        active = {}
        reason_codes = {"UNSAFE_TO_APPROACH", "ACCESS_RESTRICTED", "VEHICLE_IN_MOTION",
                        "WEATHER_HAZARD", "OWNER_DECLINED", "EQUIPMENT_FAILURE", "OTHER"}
        resolution_codes = {"CAPTURED_AFTER_RETRY", "NO_LONGER_APPLICABLE", "SUPERVISOR_REVIEWED"}
        for kind, actor, payload, event_id in history:
            if kind == "CAPTURE_EXCEPTION_RECORDED":
                required = {"request_id", "slot", "reason_code", "explanation"}
                if type(payload) is not dict or set(payload) != required:
                    raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_EXCEPTION_HISTORY")
                try:
                    UUID(payload["request_id"])
                except (ValueError, TypeError, AttributeError):
                    raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_EXCEPTION_HISTORY") from None
                if (not isinstance(payload["slot"], str) or not payload["slot"]
                        or payload["reason_code"] not in reason_codes
                        or not isinstance(payload["explanation"], str)
                        or not payload["explanation"].strip() or len(payload["explanation"]) > 500):
                    raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_EXCEPTION_HISTORY")
                if payload["slot"] in active:
                    raise CaptureSessionConflict("INVALID_CAPTURE_EXCEPTION_HISTORY")
                active[payload["slot"]] = {"slot": payload["slot"], "reason_code": payload["reason_code"],
                    "explanation": payload["explanation"], "recorded_by": actor, "event_id": event_id}
            elif kind == "CAPTURE_EXCEPTION_RESOLVED":
                required = {"request_id", "slot", "exception_event_id", "resolution_code", "explanation"}
                if type(payload) is not dict or set(payload) != required:
                    raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_EXCEPTION_HISTORY")
                try:
                    UUID(payload["request_id"])
                except (ValueError, TypeError, AttributeError):
                    raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_EXCEPTION_HISTORY") from None
                if (not isinstance(payload["slot"], str) or not payload["slot"]
                        or payload["resolution_code"] not in resolution_codes
                        or not isinstance(payload["exception_event_id"], str)
                        or not isinstance(payload["explanation"], str)
                        or not payload["explanation"].strip() or len(payload["explanation"]) > 500):
                    raise CaptureSessionConflict("UNSUPPORTED_CAPTURE_EXCEPTION_HISTORY")
                current = active.get(payload["slot"])
                if current is None or current["event_id"] != payload["exception_event_id"]:
                    raise CaptureSessionConflict("INVALID_CAPTURE_EXCEPTION_HISTORY")
                del active[payload["slot"]]
        return active

    def record_capture_exception(self, authorization, session_id, *, request_id, slot, reason_code, explanation):
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        allowed = {"UNSAFE_TO_APPROACH", "ACCESS_RESTRICTED", "VEHICLE_IN_MOTION",
                   "WEATHER_HAZARD", "OWNER_DECLINED", "EQUIPMENT_FAILURE", "OTHER"}
        if not isinstance(reason_code, str) or reason_code not in allowed or not isinstance(explanation, str) or not explanation.strip() or len(explanation) > 500:
            raise ValueError("INVALID_CAPTURE_EXCEPTION")
        event_id = "capture-exception:" + request_id
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            session, history = self._history(conn, actor, session_id, creator_required=True)
            slots = frozenset(require_implemented_protocol(session.capture_protocol_version).slots)
            if not isinstance(slot, str) or slot not in slots:
                raise ValueError("INVALID_CAPTURE_SLOT")
            payload = {"request_id": request_id, "slot": slot, "reason_code": reason_code,
                       "explanation": explanation.strip()}
            for kind, _who, old, old_id in history:
                if old_id == event_id:
                    if kind == "CAPTURE_EXCEPTION_RECORDED" and old == payload:
                        return {"session_id": session_id, **payload, "replayed": True}
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
            if self._capture_paused(history):
                raise CaptureSessionConflict("CAPTURE_SESSION_PAUSED")
            if any(kind in ("QUALITY_RECORDED", "MANIFEST_SEALED", "REVIEW_RECORDED") for kind, *_ in history):
                raise CaptureSessionConflict("CAPTURE_SET_ALREADY_QUALITY_CHECKED")
            consent = self._consent_state(history)
            if consent is None:
                raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
            if not self._has_valid_vehicle_reference(history, consent):
                raise CaptureSessionConflict("VEHICLE_REFERENCE_REQUIRED")
            artifacts = {item[2].get("slot") for item in history if item[0] == "ARTIFACT_REGISTERED" and type(item[2]) is dict}
            if slot in artifacts:
                raise CaptureSessionConflict("CAPTURE_SLOT_ALREADY_REGISTERED")
            if slot in self._active_capture_exceptions(history):
                raise CaptureSessionConflict("CAPTURE_EXCEPTION_ALREADY_OPEN")
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind="CAPTURE_EXCEPTION_RECORDED", reason="capture exception recorded", payload=payload)
        return {"session_id": session_id, **payload, "replayed": False}

    def resolve_capture_exception(self, authorization, session_id, *, request_id, slot, resolution_code, explanation):
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        if resolution_code not in {"CAPTURED_AFTER_RETRY", "NO_LONGER_APPLICABLE", "SUPERVISOR_REVIEWED"}:
            raise ValueError("INVALID_CAPTURE_EXCEPTION_RESOLUTION")
        if not isinstance(explanation, str) or not explanation.strip() or len(explanation) > 500:
            raise ValueError("INVALID_CAPTURE_EXCEPTION_RESOLUTION")
        event_id = "capture-exception-resolved:" + request_id
        payload = None
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            for kind, _who, old, old_id in history:
                if old_id == event_id:
                    if kind == "CAPTURE_EXCEPTION_RESOLVED" and type(old) is dict:
                        return {"session_id": session_id, **old, "replayed": True}
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
            if self._capture_paused(history):
                raise CaptureSessionConflict("CAPTURE_SESSION_PAUSED")
            if any(kind in ("QUALITY_RECORDED", "MANIFEST_SEALED", "REVIEW_RECORDED") for kind, *_ in history):
                raise CaptureSessionConflict("CAPTURE_SET_ALREADY_QUALITY_CHECKED")
            if resolution_code == "SUPERVISOR_REVIEWED" and actor.actor_role != "supervisor":
                raise CaptureAuthorizationError("SUPERVISOR_IDENTITY_REQUIRED")
            current = self._active_capture_exceptions(history).get(slot)
            if current is None:
                raise CaptureSessionConflict("ACTIVE_CAPTURE_EXCEPTION_REQUIRED")
            artifacts = {item[2].get("slot") for item in history if item[0] == "ARTIFACT_REGISTERED" and type(item[2]) is dict}
            if resolution_code == "CAPTURED_AFTER_RETRY" and slot not in artifacts:
                raise CaptureSessionConflict("CAPTURE_ARTIFACT_REQUIRED_TO_RESOLVE_EXCEPTION")
            payload = {"request_id": request_id, "slot": slot, "exception_event_id": current["event_id"],
                       "resolution_code": resolution_code, "explanation": explanation.strip()}
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind="CAPTURE_EXCEPTION_RESOLVED", reason="capture exception resolution recorded", payload=payload)
        return {"session_id": session_id, **payload, "replayed": False}

    def pause_capture_session(self, authorization, session_id, *, request_id, reason):
        return self._set_capture_pause(authorization, session_id, request_id=request_id, reason=reason, pause=True)

    def resume_capture_session(self, authorization, session_id, *, request_id, reason):
        return self._set_capture_pause(authorization, session_id, request_id=request_id, reason=reason, pause=False)

    def _set_capture_pause(self, authorization, session_id, *, request_id, reason, pause):
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
            raise ValueError("INVALID_CAPTURE_PAUSE_REASON")
        kind = "CAPTURE_SESSION_PAUSED" if pause else "CAPTURE_SESSION_RESUMED"
        prefix = "capture-pause:" if pause else "capture-resume:"
        event_id = prefix + request_id
        payload = {"request_id": request_id, "reason": reason.strip()}
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            for old_kind, _who, old, old_id in history:
                if old_id == event_id:
                    if old_kind == kind and old == payload:
                        return {"session_id": session_id, "paused": pause, "replayed": True}
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
            paused = self._capture_paused(history)
            if paused == pause:
                raise CaptureSessionConflict("CAPTURE_SESSION_ALREADY_PAUSED" if pause else "CAPTURE_SESSION_NOT_PAUSED")
            if any(old_kind in ("QUALITY_RECORDED", "MANIFEST_SEALED", "REVIEW_RECORDED") for old_kind, *_ in history):
                raise CaptureSessionConflict("CAPTURE_SET_ALREADY_QUALITY_CHECKED")
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind=kind, reason="capture session " + ("paused" if pause else "resumed"), payload=payload)
        return {"session_id": session_id, "paused": pause, "replayed": False}

    def get_consent_context(self, authorization, session_id):
        session_id = self._session_id(session_id)
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role != "owner":
                raise CaptureAuthorizationError("OWNER_IDENTITY_REQUIRED")
            session, _history = self._history(conn, actor, session_id, creator_required=False)
            document, disclosure_sha256 = load_disclosure_contract()
            return {
                "session_id": session_id,
                "scope": "capture_review",
                "capture_protocol_version": session.capture_protocol_version,
                "disclosure_version": document["disclosure_version"],
                "disclosure_sha256": disclosure_sha256,
            }

    def record_consent(self, authorization, session_id, *, request_id, accepted, scope,
                       capture_protocol_version=None, disclosure_version=None, disclosure_sha256=None):
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        if type(accepted) is not bool or scope != "capture_review":
            raise ValueError("INVALID_CONSENT")
        incident_documents_queued = 0
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role != "owner":
                raise CaptureAuthorizationError("OWNER_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=False)
            document, expected_disclosure_sha256 = load_disclosure_contract()
            client_acknowledged = all(value is not None for value in (
                capture_protocol_version, disclosure_version, disclosure_sha256,
            ))
            capture_protocol_version = capture_protocol_version or _session.capture_protocol_version
            disclosure_version = disclosure_version or document["disclosure_version"]
            disclosure_sha256 = disclosure_sha256 or expected_disclosure_sha256
            if (capture_protocol_version != _session.capture_protocol_version
                    or disclosure_version != document["disclosure_version"]
                    or disclosure_sha256 != expected_disclosure_sha256):
                raise ValueError("CONSENT_BINDING_MISMATCH")
            if _session.scope == "persistent-claim-case":
                binding = conn.execute(
                    "SELECT faos.bind_claim_case_owner(%s::uuid,%s::text,%s::text)",
                    (actor.tenant_id, session_id, actor.actor_id),
                ).fetchone()[0]
                if binding != "BOUND":
                    raise CaptureAuthorizationError("CLAIM_CASE_OWNER_BINDING_DENIED")
            event_id = "consent:" + request_id
            payload = {
                "accepted": accepted,
                "owner_actor_id": actor.actor_id,
                "disclosure_version": disclosure_version,
                "disclosure_sha256": disclosure_sha256,
                "capture_protocol_version": capture_protocol_version,
                "disclosure_acknowledgement": (
                    "CLIENT_ACKNOWLEDGED" if client_acknowledged else "SERVER_BOUND_UNCONFIRMED"
                ),
                "scope": scope,
                "request_id": request_id,
            }
            replayed = False
            for kind, _event_actor, old, old_id in history:
                if old_id == event_id:
                    if kind == "CONSENT_RECORDED" and old == payload:
                        replayed = True
                        break
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
            if not replayed:
                consent_events = [(who, data) for kind, who, data, _ in history if kind == "CONSENT_RECORDED"]
                if accepted:
                    if consent_events:
                        raise CaptureSessionConflict("CONSENT_ALREADY_RECORDED")
                    if any(kind in ("VEHICLE_RECORDED", "ARTIFACT_REGISTERED", "QUALITY_RECORDED", "MANIFEST_SEALED", "REVIEW_RECORDED") for kind, *_ in history):
                        raise CaptureSessionConflict("CONSENT_ORDER_VIOLATION")
                elif consent_events:
                    # A withdrawal may need to be retried after the journal commit if
                    # object-store deletion was interrupted. Bind every retry to the
                    # owner who originally granted/declined consent, not to the
                    # currently active-consent projection (which is None after revoke).
                    original_owner = consent_events[0][1].get("owner_actor_id")
                    if original_owner != actor.actor_id:
                        raise CaptureAuthorizationError("CONSENT_OWNER_REQUIRED")
                self._append(conn, actor, session_id, history, event_id=event_id,
                             kind="CONSENT_RECORDED", reason="owner consent state recorded", payload=payload)
                history.append(("CONSENT_RECORDED", actor.actor_id, payload, event_id))
            if not accepted:
                conn.execute(
                    "SELECT faos.enqueue_original_artifact_deletions("
                    "%s::uuid,%s::text,%s::text,%s::text)",
                    (actor.tenant_id, session_id, actor.actor_id, event_id),
                ).fetchone()
                conn.execute(
                    "SELECT faos.enqueue_derived_artifact_deletions("
                    "%s::uuid,%s::text,%s::text,%s::text)",
                    (actor.tenant_id, session_id, actor.actor_id, event_id),
                ).fetchone()
                if _session.scope == "persistent-claim-case" and _session.claim_id:
                    incident_documents_queued = conn.execute(
                        "SELECT faos.enqueue_incident_document_deletions(%s::uuid,%s::text,%s::text,%s::text)",
                        (actor.tenant_id, session_id, actor.actor_id, event_id),
                    ).fetchone()[0]
                    conn.execute(
                        "SELECT faos.revoke_collision_vehicle_source(%s::uuid,%s::text,%s::text)",
                        (actor.tenant_id, session_id, actor.actor_id),
                    )
                    conn.execute(
                        "SELECT faos.withdraw_claim_case_incident(%s::uuid,%s::uuid,%s::text)",
                        (actor.tenant_id, _session.claim_id, actor.actor_id),
                    )
                    conn.execute(
                        "SELECT faos.revoke_vehicle_decode_profiles(%s::uuid,%s::text,%s::text)",
                        (actor.tenant_id, session_id, actor.actor_id),
                    )
            consent_time_row = conn.execute(
                "SELECT occurred_at FROM faos.events WHERE tenant_id=%s AND session_id=%s AND event_id=%s",
                (actor.tenant_id, session_id, event_id),
            ).fetchone()
            consented_at_value = consent_time_row[0] if consent_time_row else None
            consented_at = (
                consented_at_value.isoformat() if hasattr(consented_at_value, "isoformat")
                else consented_at_value
            )
        if accepted:
            deleted = pending = derived_deleted = derived_pending = 0
        else:
            first_failure = None
            try:
                deleted, pending = self._process_pending_original_deletions(authorization, session_id)
            except OriginalArtifactDeletionPending as error:
                deleted, pending, first_failure = 0, 1, error
            try:
                derived_deleted, derived_pending = self._process_pending_derived_artifact_deletions(
                    authorization, session_id,
                )
            except OriginalArtifactDeletionPending as error:
                derived_deleted, derived_pending = 0, 1
                if first_failure is None:
                    first_failure = error
            if first_failure is not None:
                raise OriginalArtifactDeletionPending(first_failure) from None
        return {
                "session_id": session_id, "accepted": accepted, "replayed": replayed,
                "consent_event_id": event_id, "consented_at": consented_at,
                "owner_actor_id": actor.actor_id,
                "capture_protocol_version": capture_protocol_version,
                "disclosure_version": disclosure_version,
                "disclosure_sha256": disclosure_sha256,
                "disclosure_acknowledgement": payload["disclosure_acknowledgement"],
                "deleted_original_artifacts": deleted,
                "pending_original_artifacts": pending,
                "original_artifact_deletion_status": "NOT_REQUESTED" if accepted else "COMPLETE",
                "incident_documents_queued_for_deletion": incident_documents_queued,
                "incident_document_deletion_status": "NOT_REQUESTED" if accepted else "QUEUED_FOR_BACKGROUND_WORKER",
                "deleted_derived_artifacts": derived_deleted,
                "pending_derived_artifacts": derived_pending,
                "derived_artifact_deletion_status": "NOT_REQUESTED" if accepted else "COMPLETE"
        }

    def record_consent_queue_purge_report(
        self, authorization, session_id, *, request_id, browser_instance_id,
        purged_item_count, remaining_item_count,
    ):
        """Append a client-reported local queue purge after consent becomes inactive.

        The event records an authenticated actor's report for one browser
        instance. It does not prove that disconnected devices, other browser
        profiles, or evicted storage have been erased.
        """
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        try:
            browser_instance_id = str(UUID(str(browser_instance_id)))
        except (TypeError, ValueError, AttributeError):
            raise ValueError("INVALID_BROWSER_INSTANCE_ID") from None
        if (type(purged_item_count) is not int or not 0 <= purged_item_count <= 100000
                or type(remaining_item_count) is not int or remaining_item_count != 0):
            raise ValueError("INVALID_CONSENT_QUEUE_PURGE_REPORT")

        event_id = "consent-queue-purge:" + request_id
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role == "owner":
                session, history = self._history(conn, actor, session_id, creator_required=False)
            elif actor.actor_role in ("operator", "supervisor"):
                session, history = self._history(conn, actor, session_id, creator_required=True)
            else:
                raise CaptureAuthorizationError("OWNER_OR_CAPTURE_OPERATOR_REQUIRED")

            # Validate the complete consent contract before accepting a local purge report.
            self._consent_state(history)
            latest_consent = next(
                (item for item in reversed(history) if item[0] == "CONSENT_RECORDED"),
                None,
            )
            if latest_consent is None:
                raise CaptureSessionConflict("CONSENT_INACTIVE_REQUIRED")
            consent_actor, consent_payload, withdrawal_event_id = (
                latest_consent[1], latest_consent[2], latest_consent[3]
            )
            if (type(consent_payload) is not dict
                    or consent_payload.get("accepted") is not False
                    or consent_payload.get("owner_actor_id") != consent_actor):
                raise CaptureSessionConflict("CONSENT_INACTIVE_REQUIRED")
            if actor.actor_role == "owner" and actor.actor_id != consent_actor:
                raise CaptureAuthorizationError("CONSENT_OWNER_REQUIRED")
            if actor.actor_role in ("operator", "supervisor") and session.created_by != actor.actor_id:
                raise CaptureAuthorizationError("CAPTURE_AUTHORITY_DENIED")

            payload = {
                "request_id": request_id,
                "browser_instance_id": browser_instance_id,
                "purged_item_count": purged_item_count,
                "remaining_item_count": 0,
                "withdrawal_event_id": withdrawal_event_id,
                "report_type": "CLIENT_REPORTED",
            }
            for kind, _event_actor, previous, previous_id in history:
                if previous_id == event_id:
                    if kind == "CONSENT_INACTIVE_QUEUE_PURGE_REPORTED" and previous == payload:
                        return {
                            "session_id": session_id,
                            "browser_instance_id": browser_instance_id,
                            "purged_item_count": purged_item_count,
                            "remaining_item_count": 0,
                            "acknowledgement_status": "CLIENT_REPORTED",
                            "verified": False,
                            "replayed": True,
                        }
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")

            self._append(
                conn, actor, session_id, history,
                event_id=event_id,
                kind="CONSENT_INACTIVE_QUEUE_PURGE_REPORTED",
                reason="browser instance reported local evidence queue purge after consent withdrawal",
                payload=payload,
            )

        return {
            "session_id": session_id,
            "browser_instance_id": browser_instance_id,
            "purged_item_count": purged_item_count,
            "remaining_item_count": 0,
            "acknowledgement_status": "CLIENT_REPORTED",
            "verified": False,
            "replayed": False,
        }

    def _process_pending_original_deletions(self, authorization, session_id):
        """Claim and attempt owner-scoped deletions with a lease.

        Each database phase uses its own authorized transaction. Original-byte
        storage I/O happens only after the claim transaction has committed and
        before a fresh completion transaction begins.
        """
        deleted = 0
        first_failure = None

        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role != "owner":
                raise CaptureAuthorizationError("OWNER_IDENTITY_REQUIRED")
            jobs = conn.execute(
                "SELECT artifact_id,attempt_count,lease_token "
                "FROM faos.claim_original_artifact_deletions_for_owner("
                "%s::uuid,%s::text,%s::text,%s::integer,%s::integer)",
                (actor.tenant_id, session_id, actor.actor_id, 100, 180),
            ).fetchall() or []

        for artifact_id, attempt_count, lease_token in jobs:
            artifact_id = str(artifact_id)
            try:
                removed = self.byte_store.delete(
                    ArtifactKey(actor.tenant_id, UUID(session_id), UUID(artifact_id))
                )
                outcome = "DELETED" if removed else "ALREADY_ABSENT"
                error_code = None
                deleted += int(bool(removed))
            except Exception as error:
                outcome = "FAILED"
                error_code = (
                    "ARTIFACT_STORAGE_UNAVAILABLE"
                    if isinstance(error, ArtifactStorageUnavailable)
                    else "DELETION_ATTEMPT_FAILED"
                )
                if first_failure is None:
                    first_failure = error

            with self.sessions._authorized(authorization) as (conn, completion_actor):
                if completion_actor.actor_role != "owner" or completion_actor.actor_id != actor.actor_id:
                    raise CaptureAuthorizationError("CONSENT_OWNER_REQUIRED")
                result = conn.execute(
                    "SELECT status,next_attempt_at,attention_required "
                    "FROM faos.complete_original_artifact_deletion_attempt("
                    "%s::uuid,%s::text,%s::uuid,%s::uuid,%s::text,%s::text)",
                    (completion_actor.tenant_id, session_id, artifact_id, lease_token, outcome, error_code),
                ).fetchone()
                if result is None:
                    raise RuntimeError("DELETION_COMPLETION_RESULT_MISSING")
                status, next_attempt_at, attention_required = result
                attempt_payload = {
                    "artifact_id": artifact_id,
                    "attempt_count": int(attempt_count),
                    "error_code": error_code,
                    "execution_mode": "OWNER_RETRY",
                    "outcome": outcome,
                }
                conn.execute(
                    "SELECT faos.append_consent_deletion_event("
                    "%s::uuid,%s::text,%s::text,%s::text,%s::text,%s::text)",
                    (completion_actor.tenant_id, session_id,
                     f"consent-deletion-attempt:{artifact_id}:{attempt_count}",
                     "CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED",
                     "consent withdrawal artifact deletion attempt recorded",
                     canonical_event_payload(attempt_payload)),
                )
                if status in ("DELETED", "ALREADY_ABSENT"):
                    result_payload = {
                        "artifact_id": artifact_id,
                        "attempt_count": int(attempt_count),
                        "status": status,
                    }
                    event_id = f"consent-deletion-completed:{artifact_id}"
                    event_kind = "CONSENT_ARTIFACT_DELETION_COMPLETED"
                    reason = "consent withdrawal artifact deletion completed"
                else:
                    result_payload = {
                        "artifact_id": artifact_id,
                        "attempt_count": int(attempt_count),
                        "error_code": error_code,
                        "next_attempt_at": next_attempt_at.isoformat() if next_attempt_at else None,
                    }
                    event_id = f"consent-deletion-retry:{artifact_id}:{attempt_count}"
                    event_kind = "CONSENT_ARTIFACT_DELETION_RETRY_SCHEDULED"
                    reason = "consent withdrawal artifact deletion retry scheduled"
                conn.execute(
                    "SELECT faos.append_consent_deletion_event("
                    "%s::uuid,%s::text,%s::text,%s::text,%s::text,%s::text)",
                    (completion_actor.tenant_id, session_id, event_id, event_kind, reason,
                     canonical_event_payload(result_payload)),
                )
                if attention_required:
                    attention_payload = {
                        "artifact_id": artifact_id,
                        "attempt_count": int(attempt_count),
                        "error_code": error_code,
                    }
                    conn.execute(
                        "SELECT faos.append_consent_deletion_event("
                        "%s::uuid,%s::text,%s::text,%s::text,%s::text,%s::text)",
                        (completion_actor.tenant_id, session_id,
                         f"consent-deletion-attention:{artifact_id}",
                         "CONSENT_ARTIFACT_DELETION_ATTENTION_REQUIRED",
                         "consent withdrawal artifact deletion requires operator attention",
                         canonical_event_payload(attention_payload)),
                    )

        with self.sessions._authorized(authorization) as (conn, final_actor):
            if final_actor.actor_role != "owner" or final_actor.actor_id != actor.actor_id:
                raise CaptureAuthorizationError("CONSENT_OWNER_REQUIRED")
            remaining = conn.execute(
                "SELECT artifact_id FROM faos.pending_original_artifact_deletions("
                "%s::uuid,%s::text,%s::text)",
                (final_actor.tenant_id, session_id, final_actor.actor_id),
            ).fetchall() or []

        pending = len(remaining)
        if first_failure is not None or pending:
            raise OriginalArtifactDeletionPending(
                first_failure or "ORIGINAL_ARTIFACT_DELETION_PENDING"
            ) from first_failure
        return deleted, pending

    def _process_pending_derived_artifact_deletions(self, authorization, session_id):
        """Delete report PDF/JSON carriers from the durable consent outbox."""
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role != "owner":
                raise CaptureAuthorizationError("OWNER_IDENTITY_REQUIRED")
            jobs = conn.execute(
                "SELECT artifact_id,artifact_kind,attempt_count "
                "FROM faos.pending_derived_artifact_deletions(%s::uuid,%s::text,%s::text)",
                (actor.tenant_id, session_id, actor.actor_id),
            ).fetchall() or []

        outcomes = []
        deleted = 0
        pending = 0
        first_failure = None
        for artifact_id, artifact_kind, _attempt_count in jobs:
            try:
                removed = self.byte_store.delete(ArtifactKey(
                    actor.tenant_id, UUID(session_id), UUID(str(artifact_id)),
                    artifact_kind=artifact_kind,
                ))
                outcome = "DELETED" if removed else "ALREADY_ABSENT"
                error_code = None
                deleted += int(bool(removed))
            except Exception as error:
                outcome = "FAILED"
                error_code = (
                    "ARTIFACT_STORAGE_UNAVAILABLE"
                    if isinstance(error, ArtifactStorageUnavailable)
                    else "DELETION_ATTEMPT_FAILED"
                )
                if first_failure is None:
                    first_failure = error
            outcomes.append((str(artifact_id), artifact_kind, outcome, error_code))

        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role != "owner":
                raise CaptureAuthorizationError("OWNER_IDENTITY_REQUIRED")
            for artifact_id, artifact_kind, outcome, error_code in outcomes:
                result = conn.execute(
                    "SELECT faos.record_derived_artifact_deletion_attempt("
                    "%s::uuid,%s::text,%s::uuid,%s::text,%s::text,%s::text,%s::text)",
                    (actor.tenant_id, session_id, artifact_id, artifact_kind,
                     actor.actor_id, outcome, error_code),
                ).fetchone()
                status = result[0] if result is not None else outcome
                pending += int(status == "PENDING")
        if first_failure is not None or pending:
            raise OriginalArtifactDeletionPending(
                first_failure or "DERIVED_ARTIFACT_DELETION_PENDING"
            ) from None
        return deleted, pending

    def preview_vehicle_profile(self, authorization, *, vin, decoder, checksum_applicability="AUTO", operator_body_class=None):
        """Decode public manufacturer specifications before owner incident consent.

        This is a non-persisting lookup. The operator must be authenticated,
        the VIN must pass strict validation, and the returned attributes remain
        provider-reported. The VIN/profile are persisted to the incident only
        after the owner accepts the ordinary capture disclosure.
        """
        from app.vehicle_intelligence.vpic import VpicDecodeError

        if not isinstance(vin, str) or not vin.isascii():
            raise ValueError("INVALID_VIN")
        if operator_body_class is not None and operator_body_class not in OPERATOR_BODY_CLASSES:
            raise ValueError("INVALID_OPERATOR_BODY_CLASS")
        validity = validate_vin(vin, checksum_applicability=checksum_applicability)
        if not validity.ok or validity.normalization_changed or validity.vin != vin:
            raise ValueError("VIN_VALIDATION_FAILED")
        with self.sessions._authorized(authorization) as (_conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
        try:
            if len(vin) < 17:
                raise VpicDecodeError("VIN_LENGTH_NOT_SUPPORTED_BY_VPIC")
            profile = (
                decoder.decode(vin, checksum_applicability=checksum_applicability)
                if checksum_applicability == "PRE_1981" else decoder.decode(vin)
            )
            result = profile.to_dict()
        except VpicDecodeError as error:
            result = {
                "status": "ERROR", "enrichment_status": "UNAVAILABLE",
                "provider": "NHTSA_VPIC",
                "provider_api": "DecodeVinValuesExtended",
                "requested_at": datetime.now(timezone.utc).isoformat(),
                "response_sha256": None, "decode_error_code": error.code,
                "attributes": {}, "physics_input_eligibility": "NOT_ESTABLISHED",
            }
        if operator_body_class is not None:
            result["operator_selected_body_class"] = {
                "value": operator_body_class, "source": "OPERATOR_SELECTED",
                "assertion_type": "OPERATOR_OBSERVATION", "status": "OPERATOR_SELECTED",
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
            }
            if not (result.get("attributes") or {}).get("body_class", {}).get("value"):
                result.setdefault("attributes", {})["body_class"] = {
                    "value": operator_body_class, "status": "OPERATOR_SELECTED",
                    "source": "OPERATOR_SELECTED", "assertion_type": "OPERATOR_OBSERVATION",
                    "source_field": None, "source_dataset_version": None,
                    "retrieved_at": result.get("requested_at"),
                    "unit": None,
                }
                if result.get("enrichment_status") == "UNAVAILABLE":
                    result["enrichment_status"] = "OPERATOR_SELECTED"
        return {
            **result,
            "vin_validation_status": validity.validation_status,
            "vin_checksum_status": validity.checksum_status,
            "vin_validation_scope": validity.scope,
            "vin_checksum_applicability": checksum_applicability,
            "vin_applicability_source": validity.applicability_source,
            "vin_provenance": "OPERATOR_CAPTURE_ENTRY",
            "persisted_to_incident": False,
        }

    def decode_vehicle_profile(self, authorization, session_id, *, request_id, vin, decoder, checksum_applicability="AUTO", operator_body_class=None):
        """Persist public NHTSA manufacturer specifications against the consented incident VIN."""
        from app.vehicle_intelligence.vpic import VpicDecodeError

        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        if not isinstance(vin, str) or not vin.isascii():
            raise ValueError("INVALID_VIN")
        if operator_body_class is not None and operator_body_class not in OPERATOR_BODY_CLASSES:
            raise ValueError("INVALID_OPERATOR_BODY_CLASS")
        validity = validate_vin(vin, checksum_applicability=checksum_applicability)
        if not validity.ok or validity.normalization_changed or validity.vin != vin:
            raise ValueError("VIN_VALIDATION_FAILED")
        vin_digest = hmac.new(self._vin_pepper, vin.upper().encode("ascii"), hashlib.sha256).hexdigest()
        event_id = "vehicle-profile:" + request_id

        def authorized_vehicle(history):
            consent = self._consent_state(history)
            if consent is None:
                raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            self._require_claim_case_consent_binding(_session, consent)
            identity = self._vehicle_identity(history, consent)
            if identity is None or identity["vin"] != vin or identity["vin_hmac_sha256"] != vin_digest:
                raise CaptureSessionConflict("ACTIVE_CAPTURE_VEHICLE_IDENTITY_REQUIRED")
            if identity["vin_checksum_applicability"] != checksum_applicability:
                raise CaptureSessionConflict("VIN_CHECKSUM_APPLICABILITY_MISMATCH")
            if identity.get("operator_body_class") != operator_body_class:
                raise CaptureSessionConflict("OPERATOR_BODY_CLASS_MISMATCH")
            return identity

        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            identity = authorized_vehicle(history)
            for kind, _event_actor, old, old_id in history:
                if old_id == event_id:
                    if kind != "VEHICLE_PROFILE_DECODED" or type(old) is not dict:
                        raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                    if old.get("vin_hmac_sha256") != vin_digest:
                        raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                    return {
                        "session_id": session_id,
                        "status": old.get("decode_status"),
                        "enrichment_status": old.get("enrichment_status", "UNAVAILABLE"),
                        "provider": old.get("provider"),
                        "provider_api": old.get("provider_api"),
                        "requested_at": old.get("requested_at"),
                        "response_sha256": old.get("response_sha256"),
                        "decode_error_code": old.get("decode_error_code"),
                        "attributes": old.get("attributes") or {},
                        "physics_input_eligibility": "NOT_ESTABLISHED",
                        "vin_validation_status": identity["vin_validation_status"],
                        "vin_checksum_status": identity["vin_checksum_status"],
                        "vin_validation_scope": identity["vin_validation_scope"],
                        "vin_checksum_applicability": identity["vin_checksum_applicability"],
                        "vin_applicability_source": identity["vin_applicability_source"],
                        "vin_provenance": identity["vin_provenance"],
                        "operator_body_class": identity.get("operator_body_class"),
                        "vehicle_class_source": identity.get("vehicle_class_source"),
                        "persisted_to_incident": True,
                        "replayed": True,
                    }

        try:
            if len(vin) < 17:
                raise VpicDecodeError("VIN_LENGTH_NOT_SUPPORTED_BY_VPIC")
            profile = (
                decoder.decode(vin, checksum_applicability=checksum_applicability)
                if checksum_applicability == "PRE_1981" else decoder.decode(vin)
            )
            profile_data = profile.to_dict()
        except VpicDecodeError as error:
            profile_data = {
                "status": "ERROR", "enrichment_status": "UNAVAILABLE",
                "provider": "NHTSA_VPIC",
                "provider_api": "DecodeVinValuesExtended",
                "requested_at": datetime.now(timezone.utc).isoformat(),
                "response_sha256": None, "decode_error_code": error.code,
                "attributes": {},
                "physics_input_eligibility": "NOT_ESTABLISHED",
            }

        if operator_body_class is not None:
            profile_data["operator_selected_body_class"] = {
                "value": operator_body_class, "source": "OPERATOR_SELECTED",
                "assertion_type": "OPERATOR_OBSERVATION", "status": "OPERATOR_SELECTED",
                "retrieved_at": profile_data.get("requested_at"),
            }
            if not (profile_data.get("attributes") or {}).get("body_class", {}).get("value"):
                profile_data.setdefault("attributes", {})["body_class"] = {
                    "value": operator_body_class, "status": "OPERATOR_SELECTED",
                    "source": "OPERATOR_SELECTED", "assertion_type": "OPERATOR_OBSERVATION",
                    "source_field": None, "source_dataset_version": None,
                    "retrieved_at": profile_data.get("requested_at"),
                    "unit": None,
                }
                if profile_data.get("enrichment_status") == "UNAVAILABLE":
                    profile_data["enrichment_status"] = "OPERATOR_SELECTED"
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            current_identity = authorized_vehicle(history)
            if current_identity["source_event_id"] != identity["source_event_id"]:
                raise CaptureSessionConflict("VEHICLE_IDENTITY_CHANGED_DURING_DECODE")
            payload = {
                "request_id": request_id,
                "vin_hmac_sha256": vin_digest,
                "vin_validation_status": current_identity["vin_validation_status"],
                "vin_checksum_status": current_identity["vin_checksum_status"],
                "vin_validation_scope": current_identity["vin_validation_scope"],
                "vin_checksum_applicability": current_identity["vin_checksum_applicability"],
                "vin_applicability_source": current_identity["vin_applicability_source"],
                "vin_provenance": current_identity["vin_provenance"],
                "lookup_basis": "PUBLIC_MANUFACTURER_SPECIFICATIONS",
                "provider": profile_data["provider"],
                "provider_api": profile_data["provider_api"],
                "requested_at": profile_data["requested_at"],
                "decode_status": profile_data["status"],
                "enrichment_status": profile_data.get("enrichment_status", "UNAVAILABLE"),
                "response_sha256": profile_data.get("response_sha256"),
                "decode_error_code": profile_data.get("decode_error_code"),
                "attributes": profile_data.get("attributes") or {},
                "operator_selected_body_class": profile_data.get("operator_selected_body_class"),
                "physics_input_eligibility": "NOT_ESTABLISHED",
            }
            self._append(
                conn, actor, session_id, history, event_id=event_id,
                kind="VEHICLE_PROFILE_DECODED",
                reason="public NHTSA vPIC manufacturer specification result recorded",
                payload=payload,
            )
        return {
            "session_id": session_id,
            **profile_data,
            "vin_validation_status": current_identity["vin_validation_status"],
            "vin_checksum_status": current_identity["vin_checksum_status"],
            "vin_validation_scope": current_identity["vin_validation_scope"],
            "vin_checksum_applicability": current_identity["vin_checksum_applicability"],
            "vin_applicability_source": current_identity["vin_applicability_source"],
            "vin_provenance": current_identity["vin_provenance"],
            "persisted_to_incident": True,
            "replayed": False,
        }

    def get_vehicle_intelligence(self, authorization, session_id):
        """Read current vPIC and recall enrichments from the canonical incident journal."""
        session_id = self._session_id(session_id)
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            consent = self._consent_state(history)
            identity = self._vehicle_identity(history, consent)
            if identity is None:
                raise CaptureSessionConflict("VEHICLE_REFERENCE_REQUIRED")
            profile_event = next((
                item for item in reversed(history)
                if item[0] == "VEHICLE_PROFILE_DECODED"
                and type(item[2]) is dict
                and item[2].get("vin_hmac_sha256") == identity["vin_hmac_sha256"]
            ), None)
            if profile_event is None:
                return {
                    "session_id": session_id, "vin_hmac_sha256": identity["vin_hmac_sha256"],
                    "vehicle_profile_status": "NOT_DECODED", "vehicle_profile": None,
                    "recall_status": "NOT_LOOKED_UP", "recalls": [],
                }
            profile_payload = profile_event[2]
            recall_event = next((
                item for item in reversed(history)
                if item[0] == "VEHICLE_RECALLS_ENRICHED"
                and type(item[2]) is dict
                and item[2].get("vin_hmac_sha256") == identity["vin_hmac_sha256"]
                and item[2].get("source_vpic_response_sha256") == profile_payload.get("response_sha256")
            ), None)
            recall_payload = recall_event[2] if recall_event else None
            return {
                "session_id": session_id,
                "vin_hmac_sha256": identity["vin_hmac_sha256"],
                "vehicle_profile_status": profile_payload.get("enrichment_status", "UNAVAILABLE"),
                "vehicle_profile": {
                    "provider": profile_payload.get("provider"),
                    "provider_api": profile_payload.get("provider_api"),
                    "requested_at": profile_payload.get("requested_at"),
                    "response_sha256": profile_payload.get("response_sha256"),
                    "attributes": profile_payload.get("attributes") or {},
                    "physics_input_eligibility": "NOT_ESTABLISHED",
                },
                "recall_status": recall_payload.get("status", "NOT_LOOKED_UP") if recall_payload else "NOT_LOOKED_UP",
                "recall_provider": recall_payload.get("provider") if recall_payload else None,
                "recall_requested_at": recall_payload.get("requested_at") if recall_payload else None,
                "recall_response_sha256": recall_payload.get("response_sha256") if recall_payload else None,
                "recalls": recall_payload.get("campaigns", []) if recall_payload else [],
                "recall_limitation": recall_payload.get("limitation") if recall_payload else (
                    "No recall lookup has been recorded for the current server-verified vehicle profile."
                ),
            }

    def enrich_vehicle_recalls(self, authorization, session_id, *, request_id, client):
        """Persist NHTSA recall context against the current server-verified vPIC profile."""
        from app.vehicle_intelligence.recalls import RecallLookupError

        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        if client is None or not callable(getattr(client, "lookup", None)):
            raise ValueError("RECALL_PROVIDER_CONFIGURATION_REQUIRED")
        event_id = "vehicle-recalls:" + request_id
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            consent = self._consent_state(history)
            if consent is None:
                raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            self._require_claim_case_consent_binding(_session, consent)
            identity = self._vehicle_identity(history, consent)
            if identity is None:
                raise CaptureSessionConflict("VEHICLE_REFERENCE_REQUIRED")
            profile_event = next((
                item for item in reversed(history)
                if item[0] == "VEHICLE_PROFILE_DECODED"
                and type(item[2]) is dict
                and item[2].get("vin_hmac_sha256") == identity["vin_hmac_sha256"]
            ), None)
            if profile_event is None:
                raise CaptureSessionConflict("SERVER_VPIC_PROFILE_REQUIRED")
            profile_payload = profile_event[2]
            for old_kind, _old_actor, old, old_id in history:
                if old_id == event_id:
                    if old_kind != "VEHICLE_RECALLS_ENRICHED" or type(old) is not dict:
                        raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                    if (old.get("vin_hmac_sha256") != identity["vin_hmac_sha256"]
                            or old.get("source_vpic_response_sha256") != profile_payload.get("response_sha256")):
                        raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                    return {
                        "session_id": session_id, "status": old.get("status"),
                        "provider": old.get("provider"), "requested_at": old.get("requested_at"),
                        "response_sha256": old.get("response_sha256"),
                        "campaigns": old.get("campaigns", []),
                        "limitation": old.get("limitation"), "persisted_to_incident": True,
                        "replayed": True,
                    }

            attributes = profile_payload.get("attributes") or {}
            make = (attributes.get("make") or {}).get("value")
            model = (attributes.get("model") or {}).get("value")
            model_year = (attributes.get("model_year") or {}).get("value")
            if (profile_payload.get("enrichment_status") != "DECODED_LIVE"
                    or not isinstance(make, str) or not make.strip()
                    or not isinstance(model, str) or not model.strip()
                    or type(model_year) is not int):
                raise CaptureSessionConflict("SERVER_VPIC_VEHICLE_ATTRIBUTES_UNAVAILABLE")
            source_vpic_event_id = profile_event[3]
            source_vpic_response_sha256 = profile_payload.get("response_sha256")

        try:
            result = client.lookup(model_year=model_year, make=make, model=model)
            payload = {
                "request_id": request_id,
                "vin_hmac_sha256": identity["vin_hmac_sha256"],
                "source_vpic_event_id": source_vpic_event_id,
                "source_vpic_response_sha256": source_vpic_response_sha256,
                "provider": result.get("provider"),
                "requested_at": result.get("requested_at"),
                "status": result.get("status"),
                "response_sha256": result.get("response_sha256"),
                "query": result.get("query"),
                "campaigns": result.get("campaigns", []),
                "limitation": result.get("limitation"),
                "error_code": None,
            }
        except RecallLookupError as error:
            payload = {
                "request_id": request_id,
                "vin_hmac_sha256": identity["vin_hmac_sha256"],
                "source_vpic_event_id": source_vpic_event_id,
                "source_vpic_response_sha256": source_vpic_response_sha256,
                "provider": "NHTSA_RECALLS_BY_VEHICLE",
                "requested_at": datetime.now(timezone.utc).isoformat(),
                "status": "UNAVAILABLE",
                "response_sha256": None,
                "query": {"model_year": model_year, "make": make, "model": model},
                "campaigns": [],
                "limitation": "Recall provider result unavailable; no conclusion about recall existence or applicability can be drawn.",
                "error_code": error.code,
            }

        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            current_consent = self._consent_state(history)
            if current_consent is None:
                raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            self._require_claim_case_consent_binding(_session, current_consent)
            current_identity = self._vehicle_identity(history, current_consent)
            if (current_identity is None
                    or current_identity["vin_hmac_sha256"] != identity["vin_hmac_sha256"]):
                raise CaptureSessionConflict("VEHICLE_IDENTITY_CHANGED_DURING_RECALL_LOOKUP")
            current_profile = next((
                item for item in reversed(history)
                if item[0] == "VEHICLE_PROFILE_DECODED"
                and type(item[2]) is dict
                and item[2].get("vin_hmac_sha256") == identity["vin_hmac_sha256"]
            ), None)
            if current_profile is None or current_profile[3] != source_vpic_event_id:
                raise CaptureSessionConflict("VEHICLE_PROFILE_CHANGED_DURING_RECALL_LOOKUP")
            self._append(
                conn, actor, session_id, history, event_id=event_id,
                kind="VEHICLE_RECALLS_ENRICHED",
                reason="public NHTSA model-level recall context recorded against verified vPIC profile",
                payload=payload,
            )
        return {
            "session_id": session_id, "status": payload["status"],
            "provider": payload["provider"], "requested_at": payload["requested_at"],
            "response_sha256": payload["response_sha256"],
            "campaigns": payload["campaigns"], "limitation": payload["limitation"],
            "error_code": payload["error_code"], "persisted_to_incident": True,
            "replayed": False,
        }

    def analyze_registered_artifact_quality(self, authorization, session_id, *, request_id, artifact_id):
        """Analyze a registered original image and append descriptive metrics to its incident journal."""
        from app.vision.opencv_quality import analyze_image_quality

        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        artifact_id = self._request_id(artifact_id)
        event_id = "artifact-quality:" + request_id
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            session, history = self._history(conn, actor, session_id, creator_required=True)
            consent = self._consent_state(history)
            if consent is None:
                raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            self._require_claim_case_consent_binding(session, consent)
            if self._vehicle_identity(history, consent) is None:
                raise CaptureSessionConflict("VEHICLE_REFERENCE_REQUIRED")
            artifact_event = next((
                item for item in history
                if item[0] == "ARTIFACT_REGISTERED"
                and type(item[2]) is dict
                and item[2].get("artifact_id") == artifact_id
            ), None)
            if artifact_event is None:
                raise CaptureSessionConflict("REGISTERED_ORIGINAL_ARTIFACT_REQUIRED")
            artifact = artifact_event[2]
            if artifact.get("mime_type") not in ("image/jpeg", "image/png", "image/webp"):
                raise CaptureSessionConflict("SUPPORTED_IMAGE_ARTIFACT_REQUIRED")
            for old_kind, _old_actor, old, old_id in history:
                if old_id == event_id:
                    if old_kind != "ARTIFACT_QUALITY_ANALYZED" or type(old) is not dict:
                        raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                    if old.get("artifact_id") != artifact_id or old.get("source_sha256") != artifact.get("sha256"):
                        raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                    return {**old, "persisted_to_incident": True, "replayed": True}
            tenant_id = actor.tenant_id
            source_sha256 = artifact["sha256"]
            source_slot = artifact["slot"]
            source_event_id = artifact_event[3]

        raw = self.byte_store.get(
            ArtifactKey(tenant_id, UUID(session_id), UUID(artifact_id)),
            expected_sha256=source_sha256,
        )
        analysis = analyze_image_quality(raw)
        payload = {
            "request_id": request_id,
            "artifact_id": artifact_id,
            "source_artifact_event_id": source_event_id,
            "source_slot": source_slot,
            "source_sha256": source_sha256,
            "source_byte_length": len(raw),
            "method": analysis["method"],
            "engine": "OpenCV",
            "engine_version": analysis.get("engine_version"),
            "processed_at": datetime.now(timezone.utc).isoformat(),
            "image": {
                "width": analysis["image"]["width"],
                "height": analysis["image"]["height"],
            },
            "metrics": analysis["metrics"],
            "interpretation": analysis["interpretation"],
            "physical_measurements": False,
            "damage_confirmation": False,
            "original_bytes_modified": False,
        }
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            session, history = self._history(conn, actor, session_id, creator_required=True)
            consent = self._consent_state(history)
            if consent is None:
                raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            self._require_claim_case_consent_binding(session, consent)
            current_artifact = next((
                item for item in history
                if item[0] == "ARTIFACT_REGISTERED"
                and type(item[2]) is dict
                and item[2].get("artifact_id") == artifact_id
            ), None)
            if (current_artifact is None or current_artifact[3] != source_event_id
                    or current_artifact[2].get("sha256") != source_sha256):
                raise CaptureSessionConflict("SOURCE_ARTIFACT_CHANGED_DURING_ANALYSIS")
            self._append(
                conn, actor, session_id, history, event_id=event_id,
                kind="ARTIFACT_QUALITY_ANALYZED",
                reason="descriptive image-space quality metrics linked to immutable original artifact",
                payload=payload,
            )
        return {**payload, "persisted_to_incident": True, "replayed": False}

    def record_vehicle(self, authorization, session_id, *, request_id, vin, checksum_applicability="AUTO", operator_body_class=None):
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        if not isinstance(vin, str) or not vin.isascii():
            raise ValueError("INVALID_VIN")
        if operator_body_class is not None and operator_body_class not in OPERATOR_BODY_CLASSES:
            raise ValueError("INVALID_OPERATOR_BODY_CLASS")
        validity = validate_vin(vin, checksum_applicability=checksum_applicability)
        if not validity.ok or validity.normalization_changed or validity.vin != vin:
            raise ValueError("VIN_VALIDATION_FAILED")
        vin_digest = hmac.new(self._vin_pepper, vin.upper().encode("ascii"), hashlib.sha256).hexdigest()
        event_id = "vehicle:" + request_id
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            consent = self._consent_state(history)
            self._require_claim_case_consent_binding(_session, consent)
            if consent is None:
                raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
            payload = {
                "request_id": request_id,
                "vin": vin,
                "vin_hmac_sha256": vin_digest,
                "vin_validation_status": validity.validation_status,
                "vin_checksum_status": validity.checksum_status,
                "vin_validation_scope": validity.scope,
                "vin_checksum_applicability": checksum_applicability,
                "vin_applicability_source": validity.applicability_source,
                "vin_provenance": "OPERATOR_CAPTURE_ENTRY",
                "operator_body_class": operator_body_class,
                "vehicle_class_source": "OPERATOR_SELECTED" if operator_body_class is not None else "NOT_SELECTED",
                "disclosure_version": DISCLOSURE_VERSION,
                "recorded_by_role": actor.actor_role,
            }
            if any(kind == "ARTIFACT_REGISTERED" for kind, *_ in history):
                raise CaptureSessionConflict("VEHICLE_ORDER_VIOLATION")
            for kind, _event_actor, old, old_id in history:
                if old_id == event_id:
                    if kind == "VEHICLE_RECORDED" and old == payload:
                        return {
                            "session_id": session_id, "vin": vin,
                            "vin_validation_status": validity.validation_status,
                            "vin_checksum_status": validity.checksum_status,
                            "vin_validation_scope": validity.scope,
                            "vin_checksum_applicability": checksum_applicability,
                            "vin_applicability_source": validity.applicability_source,
                            "vin_provenance": "OPERATOR_CAPTURE_ENTRY",
                            "operator_body_class": operator_body_class,
                            "vehicle_class_source": "OPERATOR_SELECTED" if operator_body_class is not None else "NOT_SELECTED",
                            "vin_hmac_sha256": vin_digest, "replayed": True,
                        }
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
            if any(kind == "VEHICLE_RECORDED" for kind, *_ in history):
                raise CaptureSessionConflict("VEHICLE_REFERENCE_ALREADY_RECORDED")
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind="VEHICLE_RECORDED", reason="validated VIN and keyed vehicle reference recorded", payload=payload)
        return {
            "session_id": session_id, "vin": vin,
            "vin_validation_status": validity.validation_status,
            "vin_checksum_status": validity.checksum_status,
            "vin_validation_scope": validity.scope,
            "vin_checksum_applicability": checksum_applicability,
            "vin_applicability_source": validity.applicability_source,
            "vin_provenance": "OPERATOR_CAPTURE_ENTRY",
            "operator_body_class": operator_body_class,
            "vehicle_class_source": "OPERATOR_SELECTED" if operator_body_class is not None else "NOT_SELECTED",
            "vin_hmac_sha256": vin_digest, "replayed": False,
        }

    def register_artifact(self, authorization, session_id, *, request_id, artifact_id, slot,
                          payload_base64, sha256_hex, mime_type=None):
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        artifact_id = self._request_id(artifact_id)
        if not isinstance(slot, str) or not slot:
            raise ValueError("INVALID_CAPTURE_SLOT")
        if not isinstance(sha256_hex, str) or re.fullmatch("[0-9a-f]{64}", sha256_hex) is None:
            raise ValueError("INVALID_SHA256")
        if not isinstance(payload_base64, str) or len(payload_base64) > ((MAX_EVIDENCE_BYTES + 2) // 3) * 4:
            raise ValueError("ARTIFACT_TOO_LARGE")
        try:
            raw = base64.b64decode(payload_base64, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("INVALID_ARTIFACT_ENCODING") from None
        if not raw or len(raw) > MAX_EVIDENCE_BYTES:
            raise ValueError("INVALID_ARTIFACT_SIZE")
        if hashlib.sha256(raw).hexdigest() != sha256_hex:
            raise ValueError("ARTIFACT_HASH_MISMATCH")
        detected_mime_type, mime_type_signature_verified = resolve_media_type(raw, mime_type)
        event_id = "artifact:" + request_id
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            slots = frozenset(require_implemented_protocol(_session.capture_protocol_version).slots)
            if slot not in slots:
                raise ValueError("INVALID_CAPTURE_SLOT")
            if self._capture_paused(history):
                raise CaptureSessionConflict("CAPTURE_SESSION_PAUSED")
            consent = self._consent_state(history)
            if consent is None:
                raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
            self._require_claim_case_consent_binding(_session, consent)
            if not self._has_valid_vehicle_reference(history, consent):
                raise CaptureSessionConflict("VEHICLE_REFERENCE_REQUIRED")
            if any(kind in ("QUALITY_RECORDED", "MANIFEST_SEALED", "REVIEW_RECORDED")
                   for kind, *_ in history):
                raise CaptureSessionConflict("CAPTURE_SET_ALREADY_QUALITY_CHECKED")
            payload = {"request_id": request_id, "artifact_id": artifact_id, "slot": slot,
                       "sha256": sha256_hex, "byte_length": len(raw), "recorded_by_role": actor.actor_role,
                       "mime_type": detected_mime_type, "mime_type_signature_verified": mime_type_signature_verified}
            for kind, _event_actor, old, old_id in history:
                if old_id == event_id:
                    if kind == "ARTIFACT_REGISTERED" and old == payload:
                        self.byte_store.put(ArtifactKey(actor.tenant_id, UUID(session_id), UUID(artifact_id)),
                                            raw, expected_sha256=sha256_hex)
                        return {**payload, "replayed": True}
                    legacy_fields = {"request_id", "artifact_id", "slot", "sha256", "byte_length", "recorded_by_role"}
                    if (kind == "ARTIFACT_REGISTERED" and type(old) is dict and set(old) == legacy_fields
                            and all(old.get(key) == payload[key] for key in legacy_fields)):
                        self.byte_store.put(ArtifactKey(actor.tenant_id, UUID(session_id), UUID(artifact_id)),
                                            raw, expected_sha256=sha256_hex)
                        return {**old, "mime_type": "application/octet-stream",
                                "mime_type_signature_verified": False, "replayed": True}
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
            if any(kind == "ARTIFACT_REGISTERED" and type(old) is dict
                   and old.get("artifact_id") == artifact_id for kind, _, old, _ in history):
                raise CaptureSessionConflict("ARTIFACT_ID_ALREADY_REGISTERED")
            key = ArtifactKey(actor.tenant_id, UUID(session_id), UUID(artifact_id))
            self.byte_store.put(key, raw, expected_sha256=sha256_hex)
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind="ARTIFACT_REGISTERED", reason="original evidence bytes registered", payload=payload)
        return {**payload, "replayed": False}

    @staticmethod
    def _artifact_set(history, protocol_version=DEFAULT_CAPTURE_PROTOCOL):
        slots = frozenset(require_implemented_protocol(protocol_version).slots)
        legacy_fields = {"request_id", "artifact_id", "slot", "sha256", "byte_length", "recorded_by_role"}
        current_fields = legacy_fields | {"mime_type", "mime_type_signature_verified"}
        latest = {}
        for kind, actor, payload, _event_id in history:
            if kind != "ARTIFACT_REGISTERED":
                continue
            if type(payload) is not dict or set(payload) not in (legacy_fields, current_fields):
                raise CaptureSessionConflict("UNSUPPORTED_ARTIFACT_HISTORY")
            if set(payload) == legacy_fields:
                payload = {**payload, "mime_type": "application/octet-stream", "mime_type_signature_verified": False}
            if (not isinstance(payload["slot"], str) or payload["slot"] not in slots
                    or not isinstance(payload["sha256"], str) or re.fullmatch(r"[0-9a-f]{64}", payload["sha256"]) is None
                    or type(payload["byte_length"]) is not int or payload["byte_length"] <= 0
                    or payload["recorded_by_role"] not in ("operator", "supervisor")
                    or not isinstance(payload["mime_type"], str)
                    or type(payload["mime_type_signature_verified"]) is not bool
                    or (payload["mime_type_signature_verified"] and payload["mime_type"] == "application/octet-stream")
                    or (not payload["mime_type_signature_verified"] and payload["mime_type"] != "application/octet-stream")):
                raise CaptureSessionConflict("UNSUPPORTED_ARTIFACT_HISTORY")
            try:
                UUID(payload["artifact_id"])
                UUID(payload["request_id"])
            except (ValueError, TypeError, AttributeError):
                raise CaptureSessionConflict("UNSUPPORTED_ARTIFACT_HISTORY") from None
            latest[payload["slot"]] = (actor, payload)
        if set(latest) != slots:
            raise CaptureSessionConflict("CAPTURE_SET_INCOMPLETE")
        return latest

    def _verified_manifest(self, actor, session_id, history, protocol_version=DEFAULT_CAPTURE_PROTOCOL):
        latest = self._artifact_set(history, protocol_version)
        manifest = build_manifest(
            session_id,
            tuple(ManifestEntry(data["artifact_id"], slot, data["sha256"])
                  for slot, (_actor, data) in latest.items()),
            protocol_version=protocol_version,
        )
        for entry in manifest.entries:
            record = latest[entry.slot][1]
            try:
                original = self.byte_store.get(
                    ArtifactKey(actor.tenant_id, UUID(session_id), UUID(entry.artifact_id)),
                    expected_sha256=entry.sha256_hex,
                )
            except ArtifactIntegrityError as error:
                raise _EvidenceArtifactIntegrityFailure(
                    entry.artifact_id, entry.slot, entry.sha256_hex, "ARTIFACT_HASH_MISMATCH"
                ) from error
            except ArtifactNotFound as error:
                raise _EvidenceArtifactIntegrityFailure(
                    entry.artifact_id, entry.slot, entry.sha256_hex, "ARTIFACT_MISSING"
                ) from error
            if len(original) != record["byte_length"]:
                raise CaptureSessionConflict("EVIDENCE_BYTE_LENGTH_MISMATCH")
            if record["mime_type_signature_verified"]:
                try:
                    detected_mime_type, verified = resolve_media_type(original, record["mime_type"])
                except ValueError:
                    raise _EvidenceArtifactIntegrityFailure(
                        entry.artifact_id, entry.slot, entry.sha256_hex, "ARTIFACT_MIME_TYPE_MISMATCH"
                    ) from None
                if not verified or detected_mime_type != record["mime_type"]:
                    raise _EvidenceArtifactIntegrityFailure(
                        entry.artifact_id, entry.slot, entry.sha256_hex, "ARTIFACT_MIME_TYPE_MISMATCH"
                    )
        return manifest

    def record_quality(self, authorization, session_id, *, request_id, results):
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        if type(results) is not dict or any(type(value) is not bool for value in results.values()):
            raise ValueError("INVALID_ADVISORY_QUALITY_RESULTS")
        event_id = "quality:" + request_id
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            slots = frozenset(require_implemented_protocol(_session.capture_protocol_version).slots)
            if set(results) != slots:
                raise ValueError("INVALID_ADVISORY_QUALITY_RESULTS")
            if self._capture_paused(history):
                raise CaptureSessionConflict("CAPTURE_SESSION_PAUSED")
            if self._active_capture_exceptions(history):
                raise CaptureSessionConflict("UNRESOLVED_CAPTURE_EXCEPTIONS")
            consent = self._consent_state(history)
            if consent is None:
                raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
            self._require_claim_case_consent_binding(_session, consent)
            if not self._has_valid_vehicle_reference(history, consent):
                raise CaptureSessionConflict("VEHICLE_REFERENCE_REQUIRED")
            for kind, _who, old, old_id in history:
                if old_id == event_id:
                    if kind == "QUALITY_RECORDED" and old == {
                        "request_id": request_id, "results": results, "advisory_only": True,
                    }:
                        return {"session_id": session_id, "advisory_only": True, "replayed": True}
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
            if any(kind in ("QUALITY_RECORDED", "MANIFEST_SEALED", "REVIEW_RECORDED")
                   for kind, *_ in history):
                raise CaptureSessionConflict("QUALITY_ALREADY_RECORDED")
            self._verified_manifest(actor, session_id, history, _session.capture_protocol_version)
            payload = {"request_id": request_id, "results": results, "advisory_only": True}
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind="QUALITY_RECORDED", reason="advisory image quality recorded", payload=payload)
        return {"session_id": session_id, "advisory_only": True, "replayed": False}

    @staticmethod
    def _register_manifest_root(conn, actor, session_id, seal_event_id, request_id, payload, *, seal_actor=None):
        try:
            status = conn.execute(
                "SELECT faos.register_manifest_root_from_capture("
                "%s::uuid,%s::text,%s::text,%s::text,%s::text,%s::text,%s::uuid)",
                (actor.tenant_id, session_id, seal_event_id, payload["manifest_digest"],
                 payload["shot_list_version"], seal_actor or actor.actor_id, request_id),
            ).fetchone()[0]
        except psycopg.errors.RaiseException as error:
            code = error.diag.message_primary or "MANIFEST_ROOT_REGISTRATION_FAILED"
            if code in {
                "TENANT_CONTEXT_MISMATCH", "SESSION_NOT_FOUND",
                "ROOT_PROTOCOL_SESSION_MISMATCH", "SEAL_EVENT_NOT_FOUND",
                "CAPTURE_SEAL_ACTOR_OR_KIND_MISMATCH", "ROOT_SEAL_MISMATCH",
                "QUALITY_REVIEW_REQUIRED_BEFORE_SEAL", "UNSUPPORTED_CAPTURE_PROTOCOL",
                "SEALED_ARTIFACT_SET_MISMATCH", "SEAL_NOT_CURRENT_EVENT",
                "MANIFEST_BINDING_CHAIN_INVALID", "MANIFEST_BINDING_SEAL_PREFIX_INVALID",
                "MANIFEST_BINDING_CHAIN_TAIL_INVALID", "ROOT_CONFLICT",
            }:
                raise CaptureSessionConflict(code) from None
            raise
        if status not in ("REGISTERED", "DUPLICATE"):
            raise CaptureSessionConflict("MANIFEST_ROOT_REGISTRATION_FAILED")
        verified = conn.execute(
            "SELECT faos.verify_manifest_root_binding(%s::uuid,%s::text,%s::text)",
            (actor.tenant_id, session_id, seal_event_id),
        ).fetchone()[0]
        if verified is not True:
            raise CaptureSessionConflict("MANIFEST_ROOT_BINDING_INVALID")
        return status

    def seal_capture(self, authorization, session_id, *, request_id):
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        event_id = "seal:" + request_id
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("operator", "supervisor"):
                raise CaptureAuthorizationError("OPERATOR_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=True)
            if self._capture_paused(history):
                raise CaptureSessionConflict("CAPTURE_SESSION_PAUSED")
            if self._active_capture_exceptions(history):
                raise CaptureSessionConflict("UNRESOLVED_CAPTURE_EXCEPTIONS")
            consent = self._consent_state(history)
            if consent is None:
                raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
            self._require_claim_case_consent_binding(_session, consent)
            for kind, seal_actor, old, old_id in history:
                if old_id == event_id:
                    if kind == "MANIFEST_SEALED" and type(old) is dict:
                        self._register_manifest_root(conn, actor, session_id, event_id, request_id, old, seal_actor=seal_actor)
                        return {"session_id": session_id, **old, "root_registered": True, "replayed": True}
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
            last_capture_event = self._last_capture_event(history)
            if last_capture_event is None or last_capture_event[0] != "QUALITY_RECORDED":
                raise CaptureSessionConflict("QUALITY_REVIEW_REQUIRED_BEFORE_SEAL")
            manifest = self._verified_manifest(actor, session_id, history, _session.capture_protocol_version)
            vehicle_identity = self._vehicle_identity(history, self._consent_state(history))
            vehicle_profile_event = next((
                item for item in reversed(history)
                if item[0] == "VEHICLE_PROFILE_DECODED" and type(item[2]) is dict
            ), None)
            vehicle_profile = (
                {key: value for key, value in vehicle_profile_event[2].items() if key != "vin_hmac_sha256"}
                if vehicle_profile_event and type(vehicle_profile_event[2]) is dict else None
            )
            payload = {
                "schema_version": "0.1",
                "request_id": request_id,
                "manifest_digest": manifest.digest(),
                "shot_list_version": manifest.shot_list_version,
                "artifact_ids": [entry.artifact_id for entry in manifest.entries],
                "vehicle_identity": vehicle_identity,
                "vehicle_profile": vehicle_profile,
            }
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind="MANIFEST_SEALED", reason="verified original-byte manifest sealed", payload=payload)
            self._register_manifest_root(conn, actor, session_id, event_id, request_id, payload)
        return {"session_id": session_id, **payload, "root_registered": True, "replayed": False}

    def record_review(self, authorization, session_id, *, request_id, disposition, reason):
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        if disposition not in ("NOTE_ONLY", "HUMAN_QC_REQUIRED"):
            raise ValueError("INVALID_REVIEW_DISPOSITION")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError("INVALID_REVIEW_REASON")
        event_id = "review:" + request_id
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("reviewer", "supervisor"):
                raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
            session, history = self._history(conn, actor, session_id, creator_required=False)
            if actor.actor_id == session.created_by:
                raise CaptureAuthorizationError("INDEPENDENT_REVIEWER_REQUIRED")
            consent = self._consent_state(history)
            if consent is None:
                raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
            prior_seal = next((item for item in reversed(history) if item[0] == "MANIFEST_SEALED"), None)
            if prior_seal is None or type(prior_seal[2]) is not dict:
                raise CaptureSessionConflict("SEALED_SESSION_REQUIRED_FOR_REVIEW")
            self._register_manifest_root(
                conn, actor, session_id, prior_seal[3],
                prior_seal[2]["request_id"], prior_seal[2], seal_actor=prior_seal[1],
            )
            for kind, _who, old, old_id in history:
                if old_id == event_id:
                    if kind == "REVIEW_RECORDED" and type(old) is dict and old.get("disposition") == disposition and old.get("reason") == reason:
                        return {"session_id": session_id, **old, "replayed": True}
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
            last_capture_event = self._last_capture_event(history)
            if last_capture_event is None or last_capture_event[0] != "MANIFEST_SEALED":
                raise CaptureSessionConflict("SEALED_SESSION_REQUIRED_FOR_REVIEW")
            manifest = self._verified_manifest(actor, session_id, history, session.capture_protocol_version)
            seal = last_capture_event[2]
            if seal.get("manifest_digest") != manifest.digest():
                raise CaptureSessionConflict("SEALED_MANIFEST_MISMATCH")
            self._register_manifest_root(
                conn, actor, session_id, last_capture_event[3],
                seal["request_id"], seal, seal_actor=last_capture_event[1],
            )
            payload = {
                "request_id": request_id,
                "manifest_digest": manifest.digest(),
                "disposition": disposition,
                "reason": reason.strip(),
                "artifact_ids": [entry.artifact_id for entry in manifest.entries],
            }
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind="REVIEW_RECORDED", reason="independent human review recorded", payload=payload)
        return {"session_id": session_id, **payload, "replayed": False}

    def list_review_queue(self, authorization, *, limit=100):
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("INVALID_REVIEW_QUEUE_LIMIT")
        queued = []
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("reviewer", "supervisor"):
                raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
            rows = conn.execute(
                "SELECT s.session_id FROM faos.sessions s "
                "JOIN LATERAL (SELECT kind,occurred_at FROM faos.events e "
                "WHERE e.tenant_id=s.tenant_id AND e.session_id=s.session_id "
                "AND e.kind NOT IN ('VEHICLE_DECODE_CONSENT_RECORDED','VEHICLE_PROFILE_DECODED') "
                "ORDER BY sequence DESC LIMIT 1) last_event ON last_event.kind='MANIFEST_SEALED' "
                "WHERE s.tenant_id=%s ORDER BY last_event.occurred_at,s.session_id LIMIT %s",
                (actor.tenant_id, limit),
            ).fetchall()
            for (session_id,) in rows:
                session_id = self._session_id(session_id)
                _session, history = self._history(conn, actor, session_id, creator_required=False)
                last_capture_event = self._last_capture_event(history)
                if last_capture_event is None or last_capture_event[0] != "MANIFEST_SEALED" or self._consent_state(history) is None:
                    continue
                seal_payload = last_capture_event[2]
                legacy_seal_fields = {"schema_version", "request_id", "manifest_digest", "shot_list_version", "artifact_ids"}
                enriched_seal_fields = legacy_seal_fields | {"vehicle_identity", "vehicle_profile"}
                if (type(seal_payload) is not dict
                        or set(seal_payload) not in (legacy_seal_fields, enriched_seal_fields)
                        or not isinstance(seal_payload.get("manifest_digest"), str)):
                    raise CaptureSessionConflict("UNSUPPORTED_SEAL_HISTORY")
                if set(seal_payload) == enriched_seal_fields:
                    expected_identity = self._vehicle_identity(history, self._consent_state(history))
                    expected_profile_event = next((
                        item for item in reversed(history)
                        if item[0] == "VEHICLE_PROFILE_DECODED" and type(item[2]) is dict
                    ), None)
                    expected_profile = (
                        {key: value for key, value in expected_profile_event[2].items() if key != "vin_hmac_sha256"}
                        if expected_profile_event else None
                    )
                    if (seal_payload.get("vehicle_identity") != expected_identity
                            or seal_payload.get("vehicle_profile") != expected_profile):
                        raise CaptureSessionConflict("SEALED_VEHICLE_PROVENANCE_MISMATCH")
                # Verify the sealed originals before exposing reviewer-safe metadata.
                manifest = self._verified_manifest(actor, session_id, history, _session.capture_protocol_version)
                self._register_manifest_root(
                    conn, actor, session_id, last_capture_event[3],
                    seal_payload["request_id"], seal_payload, seal_actor=last_capture_event[1],
                )
                expected_artifact_ids = [entry.artifact_id for entry in manifest.entries]
                if (
                    manifest.digest() != seal_payload["manifest_digest"]
                    or seal_payload["shot_list_version"] != manifest.shot_list_version
                    or seal_payload["artifact_ids"] != expected_artifact_ids
                ):
                    raise CaptureSessionConflict("SEALED_MANIFEST_MISMATCH")
                latest = self._artifact_set(history, _session.capture_protocol_version)
                queued.append({
                    "session_id": session_id,
                    "manifest_digest": seal_payload["manifest_digest"],
                    "shot_list_version": seal_payload["shot_list_version"],
                    "artifact_count": len(seal_payload["artifact_ids"]),
                    "artifacts": [
                        {
                            "artifact_id": entry.artifact_id,
                            "slot": entry.slot,
                            "sha256": entry.sha256_hex,
                            "byte_length": latest[entry.slot][1]["byte_length"],
                            "mime_type": latest[entry.slot][1]["mime_type"],
                            "mime_type_signature_verified": latest[entry.slot][1]["mime_type_signature_verified"],
                        }
                        for entry in manifest.entries
                    ],
                    "reviewer_must_decide": True,
                })
                if len(queued) == limit:
                    break
        return queued

    def _record_integrity_failure(self, authorization, session_id, failure):
        """Commit an idempotent journal audit event after a failed original-byte read."""
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("reviewer", "supervisor"):
                raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
            _session, history = self._history(conn, actor, session_id, creator_required=False)
            idempotency_key = (
                "artifact-integrity-failure:" + failure.artifact_id + ":" + failure.expected_sha256[:16]
            )
            # One durable integrity incident is keyed to the artifact and the
            # expected digest. A later read can classify the same compromised
            # bytes differently (for example, hash mismatch then missing); that
            # must not create duplicate audit incidents for the same object.
            existing = next((
                item for item in history
                if item[0] == "ARTIFACT_INTEGRITY_FAILURE_RECORDED"
                and type(item[2]) is dict
                and item[2].get("artifact_id") == failure.artifact_id
                and item[2].get("expected_sha256") == failure.expected_sha256
            ), None)
            if existing is not None:
                if (existing[2].get("idempotency_key") != idempotency_key
                        or existing[2].get("slot") != failure.slot):
                    raise CaptureSessionConflict("INTEGRITY_AUDIT_IDEMPOTENCY_CONFLICT")
                return
            event_id = str(uuid5(
                UUID(failure.artifact_id),
                "integrity-failure:" + failure.expected_sha256,
            ))
            payload = {
                "idempotency_key": idempotency_key,
                "artifact_id": failure.artifact_id,
                "slot": failure.slot,
                "expected_sha256": failure.expected_sha256,
                "failure_code": failure.failure_code,
            }
            existing_id = next((item for item in history if item[3] == event_id), None)
            if existing_id is not None:
                if existing_id[0] != "ARTIFACT_INTEGRITY_FAILURE_RECORDED":
                    raise CaptureSessionConflict("INTEGRITY_AUDIT_IDEMPOTENCY_CONFLICT")
                return
            self._append(
                conn, actor, session_id, history, event_id=event_id,
                kind="ARTIFACT_INTEGRITY_FAILURE_RECORDED",
                reason="server detected original evidence integrity failure: " + failure.failure_code,
                payload=payload,
            )

    def get_review_details(self, authorization, session_id):
        """Return the verified sealed manifest and reviewer attribution."""
        session_id = self._session_id(session_id)
        try:
            return self._get_review_details(authorization, session_id)
        except _EvidenceArtifactIntegrityFailure as failure:
            self._record_integrity_failure(authorization, session_id, failure)
            raise CaptureSessionConflict("EVIDENCE_ARTIFACT_INTEGRITY_FAILURE") from None

    def _get_review_details(self, authorization, session_id):
        """Return a verified sealed manifest to an independent reviewer."""
        session_id = self._session_id(session_id)
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("reviewer", "supervisor"):
                raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
            session, history = self._history(conn, actor, session_id, creator_required=False)
            if actor.actor_id == session.created_by:
                raise CaptureAuthorizationError("INDEPENDENT_REVIEWER_REQUIRED")
            if self._consent_state(history) is None:
                raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
            last_capture_event = self._last_capture_event(history)
            if last_capture_event is None or last_capture_event[0] != "MANIFEST_SEALED":
                raise CaptureSessionConflict("SEALED_SESSION_REQUIRED_FOR_REVIEW")
            manifest = self._verified_manifest(actor, session_id, history, session.capture_protocol_version)
            self._register_manifest_root(
                conn, actor, session_id, last_capture_event[3],
                last_capture_event[2]["request_id"], last_capture_event[2],
                seal_actor=last_capture_event[1],
            )
            latest = self._artifact_set(history, session.capture_protocol_version)
            capture_times = {}
            for kind, _event_actor, event_payload, event_id in history:
                if kind == "ARTIFACT_REGISTERED" and type(event_payload) is dict:
                    occurred = conn.execute(
                        "SELECT occurred_at FROM faos.events WHERE tenant_id=%s AND session_id=%s AND event_id=%s",
                        (actor.tenant_id, session_id, event_id),
                    ).fetchone()
                    if occurred:
                        value = occurred[0]
                        capture_times[event_payload.get("artifact_id")] = value.isoformat() if hasattr(value, "isoformat") else str(value)
            review_event = next((
                item for item in reversed(history)
                if item[0] == "REVIEW_RECORDED" and item[1] == actor.actor_id
                and type(item[2]) is dict and item[2].get("manifest_digest") == manifest.digest()
            ), None)
            review_details = None
            if review_event is not None:
                review_time = conn.execute(
                    "SELECT occurred_at FROM faos.events WHERE tenant_id=%s AND session_id=%s AND event_id=%s",
                    (actor.tenant_id, session_id, review_event[3]),
                ).fetchone()
                review_details = {
                    "event_id": review_event[3],
                    "actor_id": review_event[1],
                    "disposition": review_event[2].get("disposition"),
                    "reason": review_event[2].get("reason"),
                    "reviewed_at": (
                        review_time[0].isoformat() if review_time and hasattr(review_time[0], "isoformat")
                        else str(review_time[0]) if review_time else None
                    ),
                }
            source_vehicle_identity = self._vehicle_identity(history, self._consent_state(history))
            vehicle_identity = None if source_vehicle_identity is None else {
                "vin_recorded": isinstance(source_vehicle_identity.get("vin"), str),
                "vin_validation_status": source_vehicle_identity.get("vin_validation_status"),
                "vin_checksum_status": source_vehicle_identity.get("vin_checksum_status"),
                "vin_validation_scope": source_vehicle_identity.get("vin_validation_scope"),
                "vin_checksum_applicability": source_vehicle_identity.get("vin_checksum_applicability"),
                "vin_applicability_source": source_vehicle_identity.get("vin_applicability_source"),
                "vin_provenance": source_vehicle_identity.get("vin_provenance"),
                "operator_body_class": source_vehicle_identity.get("operator_body_class"),
                "vehicle_class_source": source_vehicle_identity.get("vehicle_class_source"),
            }
            vehicle_profile_event = next((
                item for item in reversed(history)
                if item[0] == "VEHICLE_PROFILE_DECODED" and type(item[2]) is dict
            ), None)
            vehicle_profile = (
                {key: value for key, value in vehicle_profile_event[2].items() if key != "vin_hmac_sha256"}
                if vehicle_profile_event and type(vehicle_profile_event[2]) is dict else None
            )
            revisions = [
                item[2].get("report_revision", 0) for item in history
                if item[0] == "DAMAGE_ASSESSMENT_REPORT_GENERATED" and type(item[2]) is dict
            ]
            return {
                "session_id": session_id,
                "manifest_digest": manifest.digest(),
                "seal_event_id": last_capture_event[3],
                "shot_list_version": manifest.shot_list_version,
                "capture_protocol_version": session.capture_protocol_version,
                "consent_recorded": True,
                "vehicle_identity": vehicle_identity,
                "vehicle_profile": vehicle_profile,
                "review": review_details,
                "next_report_revision": max((value for value in revisions if type(value) is int), default=0) + 1,
                "artifacts": [
                    {
                        "artifact_id": entry.artifact_id,
                        "slot": entry.slot,
                        "sha256": entry.sha256_hex,
                        "byte_length": latest[entry.slot][1]["byte_length"],
                        "mime_type": latest[entry.slot][1]["mime_type"],
                        "mime_type_signature_verified": latest[entry.slot][1]["mime_type_signature_verified"],
                        "registered_at": capture_times.get(entry.artifact_id),
                        "storage_key": ArtifactKey(actor.tenant_id, UUID(session_id), UUID(entry.artifact_id)).storage_key,
                    }
                    for entry in manifest.entries
                ],
            }

    def record_damage_assessment_report(
        self, authorization, session_id, *, request_id, pdf_bytes, report_sha256,
        report_json_bytes, report_json_sha256, report_revision, finding_ids,
        estimate_total_cents, request_payload_sha256, report_schema_version="damage-assessment-v1",
    ):
        """Persist PDF + JSON carrier objects and bind both to the reviewed manifest."""
        session_id = self._session_id(session_id)
        request_id = self._request_id(request_id)
        if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-") or len(pdf_bytes) > MAX_EVIDENCE_BYTES:
            raise ValueError("INVALID_DAMAGE_REPORT_PDF")
        if not isinstance(report_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", report_sha256) is None or hashlib.sha256(pdf_bytes).hexdigest() != report_sha256:
            raise ValueError("DAMAGE_REPORT_HASH_MISMATCH")
        if not isinstance(report_json_bytes, bytes) or not report_json_bytes or len(report_json_bytes) > 2 * 1024 * 1024:
            raise ValueError("INVALID_DAMAGE_REPORT_JSON")
        if not isinstance(report_json_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", report_json_sha256) is None or hashlib.sha256(report_json_bytes).hexdigest() != report_json_sha256:
            raise ValueError("DAMAGE_REPORT_JSON_HASH_MISMATCH")
        try:
            carrier = json.loads(report_json_bytes)
        except (ValueError, TypeError):
            raise ValueError("INVALID_DAMAGE_REPORT_JSON") from None
        canonical_json = json.dumps(
            carrier, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")
        if canonical_json != report_json_bytes:
            raise ValueError("NONCANONICAL_DAMAGE_REPORT_JSON")
        if (type(carrier) is not dict
                or carrier.get("schema_version") != "damage-assessment-carrier-v1"
                or carrier.get("currency") != "USD"):
            raise ValueError("INVALID_DAMAGE_REPORT_JSON_SCHEMA")
        if type(report_revision) is not int or report_revision < 1 or type(estimate_total_cents) is not int or estimate_total_cents < 0:
            raise ValueError("INVALID_DAMAGE_REPORT_REVISION_OR_ESTIMATE")
        if not isinstance(request_payload_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", request_payload_sha256) is None:
            raise ValueError("INVALID_DAMAGE_REPORT_REQUEST_SHA256")
        if not isinstance(report_schema_version, str) or not report_schema_version.strip() or len(report_schema_version) > 64:
            raise ValueError("INVALID_DAMAGE_REPORT_SCHEMA_VERSION")
        if not isinstance(finding_ids, (list, tuple)) or len(finding_ids) > 256:
            raise ValueError("INVALID_DAMAGE_REPORT_FINDINGS")
        if any(not isinstance(item, str) for item in finding_ids):
            raise ValueError("INVALID_DAMAGE_REPORT_FINDINGS")
        normalized_findings = list(finding_ids)
        if any(not item.strip() or len(item) > 64 for item in normalized_findings) or len(set(normalized_findings)) != len(normalized_findings):
            raise ValueError("INVALID_DAMAGE_REPORT_FINDINGS")
        artifact_id = request_id
        json_artifact_id = str(uuid5(UUID(request_id), "claim2car-damage-assessment-json-v1"))
        event_id = "damage-report:" + request_id
        stored_keys = []
        try:
            with self.sessions._authorized(authorization) as (conn, actor):
                if actor.actor_role not in ("reviewer", "supervisor"):
                    raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
                session, history = self._history(conn, actor, session_id, creator_required=False)
                if actor.actor_id == session.created_by:
                    raise CaptureAuthorizationError("INDEPENDENT_REVIEWER_REQUIRED")
                if self._consent_state(history) is None:
                    raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
                seal = next((item for item in reversed(history) if item[0] == "MANIFEST_SEALED"), None)
                if seal is None or type(seal[2]) is not dict:
                    raise CaptureSessionConflict("SEALED_SESSION_REQUIRED_FOR_REVIEW")
                manifest = self._verified_manifest(actor, session_id, history, session.capture_protocol_version)
                if seal[2].get("manifest_digest") != manifest.digest():
                    raise CaptureSessionConflict("SEALED_MANIFEST_MISMATCH")
                context_mismatch = []
                if carrier.get("session_id") != session_id:
                    context_mismatch.append("SESSION_ID")
                if carrier.get("capture_protocol_version") != session.capture_protocol_version:
                    context_mismatch.append("CAPTURE_PROTOCOL_VERSION")
                if carrier.get("manifest_digest") != manifest.digest():
                    context_mismatch.append("MANIFEST_DIGEST")
                if carrier.get("seal_event_id") != seal[3]:
                    context_mismatch.append("SEAL_EVENT_ID")
                if type(carrier.get("report_revision")) is not int or carrier.get("report_revision") != report_revision:
                    context_mismatch.append("REPORT_REVISION")
                if type(carrier.get("estimate_total_cents")) is not int or carrier.get("estimate_total_cents") != estimate_total_cents:
                    context_mismatch.append("ESTIMATE_TOTAL_CENTS")
                if context_mismatch:
                    raise CaptureSessionConflict("DAMAGE_REPORT_CAPTURE_CONTEXT_MISMATCH")
                manifest_by_id = {entry.artifact_id: entry for entry in manifest.entries}
                carrier_images = carrier.get("evidence_images")
                if type(carrier_images) is not list:
                    raise CaptureSessionConflict("DAMAGE_REPORT_SOURCE_IMAGE_BINDING_INVALID")
                carrier_image_ids = set()
                for image in carrier_images:
                    if type(image) is not dict or not isinstance(image.get("artifact_id"), str):
                        raise CaptureSessionConflict("DAMAGE_REPORT_SOURCE_IMAGE_BINDING_INVALID")
                    image_id = image["artifact_id"]
                    try:
                        UUID(image_id)
                    except (ValueError, TypeError, AttributeError):
                        raise CaptureSessionConflict("DAMAGE_REPORT_SOURCE_IMAGE_BINDING_INVALID") from None
                    artifact_ref = manifest_by_id.get(image_id)
                    expected_key = ArtifactKey(actor.tenant_id, UUID(session_id), UUID(image_id)).storage_key
                    artifact_event = next((
                        item for item in history if item[0] == "ARTIFACT_REGISTERED"
                        and type(item[2]) is dict and item[2].get("artifact_id") == image_id
                    ), None)
                    if artifact_event is None:
                        raise CaptureSessionConflict("DAMAGE_REPORT_SOURCE_IMAGE_BINDING_INVALID")
                    registered_time_row = conn.execute(
                        "SELECT occurred_at FROM faos.events WHERE tenant_id=%s AND session_id=%s AND event_id=%s",
                        (actor.tenant_id, session_id, artifact_event[3]),
                    ).fetchone()
                    registered_at = (
                        registered_time_row[0].isoformat()
                        if registered_time_row and hasattr(registered_time_row[0], "isoformat")
                        else str(registered_time_row[0]) if registered_time_row else None
                    )
                    if (artifact_ref is None or image.get("sha256") != artifact_ref.sha256_hex
                            or image.get("storage_key") != expected_key
                            or image.get("slot_id") != artifact_ref.slot
                            or image.get("registered_at") != registered_at):
                        raise CaptureSessionConflict("DAMAGE_REPORT_SOURCE_IMAGE_BINDING_INVALID")
                    if image_id in carrier_image_ids:
                        raise CaptureSessionConflict("DAMAGE_REPORT_SOURCE_IMAGE_BINDING_INVALID")
                    carrier_image_ids.add(image_id)
                review = next((item for item in reversed(history) if item[0] == "REVIEW_RECORDED" and item[1] == actor.actor_id and type(item[2]) is dict and item[2].get("manifest_digest") == manifest.digest()), None)
                if review is None:
                    raise CaptureSessionConflict("INDEPENDENT_REVIEW_REQUIRED_BEFORE_REPORT")
                carrier_findings = carrier.get("findings")
                if (type(carrier_findings) is not list or len(carrier_findings) != len(normalized_findings)
                        or any(type(item) is not dict or not isinstance(item.get("finding_id"), str)
                               or item.get("status") not in (
                                   "CONFIRMED_BY_REVIEWER", "PROVISIONAL", "INCONCLUSIVE", "REJECTED"
                               ) for item in carrier_findings)
                        or {item["finding_id"] for item in carrier_findings} != set(normalized_findings)):
                    raise CaptureSessionConflict("DAMAGE_REPORT_FINDING_CARRIER_MISMATCH")
                disclosures = carrier.get("disclosures")
                required_disclosure = (
                    "A bounding box is a suspect-region identifier only. It is not a measured dimension, "
                    "calibrated geometry, or a structural-severity claim."
                )
                if type(disclosures) is not list or required_disclosure not in disclosures:
                    raise CaptureSessionConflict("DAMAGE_REPORT_FINDING_SOURCE_OR_DISCLOSURE_INVALID")
                review_time_row = conn.execute(
                    "SELECT occurred_at FROM faos.events WHERE tenant_id=%s AND session_id=%s AND event_id=%s",
                    (actor.tenant_id, session_id, review[3]),
                ).fetchone()
                reviewed_at = (
                    review_time_row[0].isoformat() if review_time_row and hasattr(review_time_row[0], "isoformat")
                    else str(review_time_row[0]) if review_time_row else None
                )
                if (carrier.get("reviewer_actor_id") != actor.actor_id
                        or carrier.get("reviewer_disposition") != review[2].get("disposition")
                        or carrier.get("reviewer_reason_code") != review[2].get("reason")
                        or carrier.get("reviewed_at") != reviewed_at):
                    raise CaptureSessionConflict("DAMAGE_REPORT_REVIEW_BINDING_INVALID")
                for finding in carrier_findings:
                    source = finding.get("source_image")
                    reviewer = finding.get("reviewer_attribution")
                    bbox = finding.get("bbox_normalized")
                    if (not isinstance(source, dict) or not isinstance(reviewer, dict) or not isinstance(bbox, dict)
                            or not isinstance(source.get("artifact_id"), str)):
                        raise CaptureSessionConflict("DAMAGE_REPORT_FINDING_CARRIER_INVALID")
                    source_id = source["artifact_id"]
                    try:
                        UUID(source_id)
                    except (ValueError, TypeError, AttributeError):
                        raise CaptureSessionConflict("DAMAGE_REPORT_FINDING_CARRIER_INVALID") from None
                    source_entry = manifest_by_id.get(source_id)
                    source_key = ArtifactKey(actor.tenant_id, UUID(session_id), UUID(source_id)).storage_key
                    if (source_entry is None or source_id not in carrier_image_ids
                            or source.get("sha256") != source_entry.sha256_hex
                            or source.get("storage_key") != source_key
                            or finding.get("slot_id") != source_entry.slot
                            or reviewer.get("actor_id") != actor.actor_id
                            or reviewer.get("reviewed_at") != reviewed_at):
                        raise CaptureSessionConflict("DAMAGE_REPORT_FINDING_SOURCE_OR_DISCLOSURE_INVALID")
                    if (set(bbox) != {"x_min", "y_min", "x_max", "y_max"}):
                        raise CaptureSessionConflict("DAMAGE_REPORT_BOUNDING_BOX_INVALID")
                    x0, y0, x1, y1 = (bbox[key] for key in ("x_min", "y_min", "x_max", "y_max"))
                    if (any(isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1
                            for value in (x0, y0, x1, y1)) or x1 <= x0 or y1 <= y0):
                        raise CaptureSessionConflict("DAMAGE_REPORT_BOUNDING_BOX_INVALID")
                estimate_lines = carrier.get("estimate_lines")
                if type(estimate_lines) is not list:
                    raise CaptureSessionConflict("DAMAGE_REPORT_ESTIMATE_CARRIER_INVALID")
                computed_estimate_total = 0
                estimate_line_ids = set()
                for line in estimate_lines:
                    if type(line) is not dict or not isinstance(line.get("line_id"), str) or not line["line_id"].strip():
                        raise CaptureSessionConflict("DAMAGE_REPORT_ESTIMATE_CARRIER_INVALID")
                    if line["line_id"] in estimate_line_ids:
                        raise CaptureSessionConflict("DAMAGE_REPORT_ESTIMATE_CARRIER_INVALID")
                    estimate_line_ids.add(line["line_id"])
                    if line.get("related_finding_id") is not None and line.get("related_finding_id") not in set(normalized_findings):
                        raise CaptureSessionConflict("DAMAGE_REPORT_ESTIMATE_CARRIER_INVALID")
                    try:
                        quantity = Decimal(str(line["quantity"]))
                        unit_price = line["unit_price_cents"]
                        amount = line["amount_cents"]
                        if (not quantity.is_finite() or quantity <= 0
                                or type(unit_price) is not int or unit_price < 0
                                or type(amount) is not int or amount < 0):
                            raise ValueError
                        computed = int((quantity * unit_price).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                    except (KeyError, InvalidOperation, TypeError, ValueError):
                        raise CaptureSessionConflict("DAMAGE_REPORT_ESTIMATE_CARRIER_INVALID") from None
                    if computed != amount:
                        raise CaptureSessionConflict("DAMAGE_REPORT_ESTIMATE_CARRIER_INVALID")
                    computed_estimate_total += amount
                if (computed_estimate_total != estimate_total_cents
                        or carrier.get("estimate_total_cents") != estimate_total_cents):
                    raise CaptureSessionConflict("DAMAGE_REPORT_ESTIMATE_TOTAL_MISMATCH")
                self._register_manifest_root(conn, actor, session_id, seal[3], seal[2]["request_id"], seal[2], seal_actor=seal[1])
                prior_revisions = [item[2].get("report_revision", 0) for item in history if item[0] == "DAMAGE_ASSESSMENT_REPORT_GENERATED" and type(item[2]) is dict]
                existing = next((item for item in history if item[3] == event_id), None)
                next_revision = max((value for value in prior_revisions if type(value) is int), default=0) + 1
                pdf_key = ArtifactKey(actor.tenant_id, UUID(session_id), UUID(artifact_id), artifact_kind="REPORT_PDF")
                json_key = ArtifactKey(actor.tenant_id, UUID(session_id), UUID(json_artifact_id), artifact_kind="REPORT_JSON")
                payload = {
                    "request_id": request_id, "report_artifact_id": artifact_id,
                    "report_sha256": report_sha256, "report_storage_key": pdf_key.storage_key,
                    "report_json_artifact_id": json_artifact_id, "report_json_sha256": report_json_sha256,
                    "report_json_storage_key": json_key.storage_key, "manifest_digest": manifest.digest(),
                    "seal_event_id": seal[3], "capture_protocol_version": session.capture_protocol_version,
                    "report_revision": report_revision, "report_schema_version": report_schema_version,
                    "request_payload_sha256": request_payload_sha256, "finding_ids": normalized_findings,
                    "estimate_total_cents": estimate_total_cents, "currency": "USD", "review_event_id": review[3],
                }
                if existing is not None:
                    if existing[0] != "DAMAGE_ASSESSMENT_REPORT_GENERATED" or existing[2] != payload:
                        raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                    for object_key, object_bytes, digest in (
                        (pdf_key, pdf_bytes, report_sha256), (json_key, report_json_bytes, report_json_sha256)
                    ):
                        receipt = self.byte_store.put(object_key, object_bytes, expected_sha256=digest)
                        if receipt.created:
                            stored_keys.append(object_key)
                    return {**payload, "replayed": True}
                if report_revision != next_revision:
                    raise CaptureSessionConflict("DAMAGE_REPORT_REVISION_CONFLICT")
                for object_key, object_bytes, digest in (
                    (pdf_key, pdf_bytes, report_sha256), (json_key, report_json_bytes, report_json_sha256)
                ):
                    receipt = self.byte_store.put(object_key, object_bytes, expected_sha256=digest)
                    if receipt.created:
                        stored_keys.append(object_key)
                self._append(conn, actor, session_id, history, event_id=event_id,
                    kind="DAMAGE_ASSESSMENT_REPORT_GENERATED",
                    reason="reviewer-generated PDF and JSON carrier bound to sealed manifest", payload=payload)
            return {**payload, "replayed": False}
        except Exception:
            for object_key in stored_keys:
                try:
                    self.byte_store.delete(object_key)
                except Exception:
                    pass
            raise

    def retrieve_damage_assessment_report(self, authorization, session_id, report_artifact_id):
        session_id = self._session_id(session_id)
        report_artifact_id = self._request_id(report_artifact_id)
        try:
            return self._retrieve_damage_assessment_report(authorization, session_id, report_artifact_id)
        except _EvidenceArtifactIntegrityFailure as failure:
            self._record_integrity_failure(authorization, session_id, failure)
            raise CaptureSessionConflict("EVIDENCE_ARTIFACT_INTEGRITY_FAILURE") from None

    def _retrieve_damage_assessment_report(self, authorization, session_id, report_artifact_id):
        """Read the durable report registry and both immutable carrier artifacts."""
        session_id = self._session_id(session_id)
        report_artifact_id = self._request_id(report_artifact_id)
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("reviewer", "supervisor"):
                raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
            session, history = self._history(conn, actor, session_id, creator_required=False)
            if actor.actor_id == session.created_by:
                raise CaptureAuthorizationError("INDEPENDENT_REVIEWER_REQUIRED")
            if self._consent_state(history) is None:
                raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
            seal = next((item for item in reversed(history) if item[0] == "MANIFEST_SEALED"), None)
            if seal is None or type(seal[2]) is not dict:
                raise CaptureSessionConflict("SEALED_SESSION_REQUIRED_FOR_REVIEW")
            manifest = self._verified_manifest(actor, session_id, history, session.capture_protocol_version)
            self._register_manifest_root(conn, actor, session_id, seal[3], seal[2]["request_id"], seal[2], seal_actor=seal[1])
            report = next((item for item in reversed(history) if item[0] == "DAMAGE_ASSESSMENT_REPORT_GENERATED" and type(item[2]) is dict and item[2].get("report_artifact_id") == report_artifact_id), None)
            if report is None:
                raise CaptureSessionNotFound("DAMAGE_REPORT_NOT_FOUND")
            metadata = report[2]
            pdf_key = ArtifactKey(
                actor.tenant_id, UUID(session_id), UUID(report_artifact_id), artifact_kind="REPORT_PDF",
            )
            if (metadata.get("manifest_digest") != manifest.digest()
                    or metadata.get("seal_event_id") != seal[3]
                    or metadata.get("capture_protocol_version") != session.capture_protocol_version):
                raise CaptureSessionConflict("DAMAGE_REPORT_MANIFEST_MISMATCH")
            if metadata.get("report_storage_key") != pdf_key.storage_key:
                raise CaptureSessionConflict("DAMAGE_REPORT_PDF_STORAGE_BINDING_INVALID")
            review = next((item for item in history if item[0] == "REVIEW_RECORDED" and item[3] == metadata.get("review_event_id") and item[1] == report[1] and type(item[2]) is dict and item[2].get("manifest_digest") == manifest.digest()), None)
            if review is None:
                raise CaptureSessionConflict("DAMAGE_REPORT_REVIEW_BINDING_INVALID")
            try:
                pdf_data = self.byte_store.get(
                    pdf_key,
                    expected_sha256=metadata["report_sha256"],
                )
            except ArtifactIntegrityError as error:
                raise _EvidenceArtifactIntegrityFailure(
                    report_artifact_id, "damage-assessment-pdf", metadata["report_sha256"], "ARTIFACT_HASH_MISMATCH"
                ) from error
            except ArtifactNotFound as error:
                raise _EvidenceArtifactIntegrityFailure(
                    report_artifact_id, "damage-assessment-pdf", metadata["report_sha256"], "ARTIFACT_MISSING"
                ) from error
            json_artifact_id = metadata["report_json_artifact_id"]
            json_key = ArtifactKey(
                actor.tenant_id, UUID(session_id), UUID(json_artifact_id), artifact_kind="REPORT_JSON",
            )
            if metadata.get("report_json_storage_key") != json_key.storage_key:
                raise CaptureSessionConflict("DAMAGE_REPORT_JSON_STORAGE_BINDING_INVALID")
            try:
                json_data = self.byte_store.get(
                    json_key,
                    expected_sha256=metadata["report_json_sha256"],
                )
            except ArtifactIntegrityError as error:
                raise _EvidenceArtifactIntegrityFailure(
                    json_artifact_id, "damage-assessment-json", metadata["report_json_sha256"], "ARTIFACT_HASH_MISMATCH"
                ) from error
            except ArtifactNotFound as error:
                raise _EvidenceArtifactIntegrityFailure(
                    json_artifact_id, "damage-assessment-json", metadata["report_json_sha256"], "ARTIFACT_MISSING"
                ) from error
            try:
                carrier = json.loads(json_data)
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise _EvidenceArtifactIntegrityFailure(
                    json_artifact_id, "damage-assessment-json", metadata["report_json_sha256"],
                    "ARTIFACT_JSON_INVALID",
                ) from None
            if (type(carrier) is not dict
                    or carrier.get("session_id") != session_id
                    or carrier.get("manifest_digest") != manifest.digest()
                    or carrier.get("seal_event_id") != seal[3]
                    or carrier.get("capture_protocol_version") != session.capture_protocol_version
                    or carrier.get("report_revision") != metadata.get("report_revision")
                    or carrier.get("reviewer_actor_id") != report[1]
                    or carrier.get("estimate_total_cents") != metadata.get("estimate_total_cents")
                    or carrier.get("currency") != metadata.get("currency")
                    or carrier.get("reviewer_disposition") != review[2].get("disposition")
                    or carrier.get("reviewer_reason_code") != review[2].get("reason")):
                raise CaptureSessionConflict("DAMAGE_REPORT_JSON_CONTEXT_MISMATCH")
            if carrier.get("manifest_digest") != manifest.digest() or carrier.get("capture_protocol_version") != session.capture_protocol_version:
                raise CaptureSessionConflict("DAMAGE_REPORT_JSON_CONTEXT_MISMATCH")
            return {"metadata": dict(metadata), "pdf_bytes": pdf_data, "json_bytes": json_data}


    def retrieve_for_review(self, authorization, session_id, artifact_id):
        session_id = self._session_id(session_id)
        artifact_id = self._request_id(artifact_id)
        try:
            with self.sessions._authorized(authorization) as (conn, actor):
                if actor.actor_role not in ("reviewer", "supervisor"):
                    raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
                _session, history = self._history(conn, actor, session_id, creator_required=False)
                if actor.actor_id == _session.created_by:
                    raise CaptureAuthorizationError("INDEPENDENT_REVIEWER_REQUIRED")
                if self._consent_state(history) is None:
                    raise CaptureSessionConflict("ACTIVE_OWNER_CONSENT_REQUIRED")
                last_capture_event = self._last_capture_event(history)
                if last_capture_event is None or last_capture_event[0] != "MANIFEST_SEALED":
                    raise CaptureSessionConflict("SEALED_SESSION_REQUIRED_FOR_REVIEW")
                manifest = self._verified_manifest(actor, session_id, history, _session.capture_protocol_version)
                self._register_manifest_root(
                    conn, actor, session_id, last_capture_event[3],
                    last_capture_event[2]["request_id"], last_capture_event[2],
                    seal_actor=last_capture_event[1],
                )
                entry = next((item for item in manifest.entries if item.artifact_id == artifact_id), None)
                if entry is None:
                    raise CaptureSessionConflict("ARTIFACT_NOT_IN_SEALED_MANIFEST")
                return self.byte_store.get(
                    ArtifactKey(actor.tenant_id, UUID(session_id), UUID(artifact_id)),
                    expected_sha256=entry.sha256_hex,
                )
        except _EvidenceArtifactIntegrityFailure as failure:
            self._record_integrity_failure(authorization, session_id, failure)
            raise CaptureSessionConflict("EVIDENCE_ARTIFACT_INTEGRITY_FAILURE") from None
