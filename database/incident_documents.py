"""Owner-consented incident document lifecycle and encrypted OCR persistence."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
import re
from pathlib import Path
from uuid import UUID, uuid4, uuid5
from urllib.parse import urlsplit

import httpx

from app.artifact_storage import ArtifactKey, ArtifactIntegrityError, ArtifactNotFound, OriginalByteStore
from app.document_crypto import DocumentCipher, DocumentKeyUnavailable
from app.document_field_extraction import extract_labeled_fields
from app.media_metadata import resolve_media_type
from database.capture_sessions import (
    CaptureAuthorizationError, CaptureSessionConflict, CaptureSessionNotFound, CaptureSessionStore,
)
from database.readback import locked_verified_journal_in_transaction

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
DOCUMENT_TYPES = frozenset({"insurance_card", "vehicle_registration", "drivers_license", "other"})
DOCUMENT_SIDES = frozenset({"front", "back", "single"})
DISCLOSURE_VERSION = "incident-documents-v1"
DISCLOSURE_PATH = Path(__file__).resolve().parents[1] / "contracts" / "incident-document-disclosure-v1.json"
FIELD_NAMES = frozenset({
    "policy_number", "insurer", "effective_date", "expiration_date", "member_id",
    "name", "date_of_birth", "license_number", "address", "vin", "plate_number",
    "vehicle_year", "vehicle_make", "vehicle_model", "state",
})


class IncidentDocumentOCRUnavailable(RuntimeError):
    pass


class IncidentDocumentService:
    def __init__(self, sessions: CaptureSessionStore, byte_store: OriginalByteStore):
        if not isinstance(sessions, CaptureSessionStore) or not isinstance(byte_store, OriginalByteStore):
            raise ValueError("INVALID_INCIDENT_DOCUMENT_CONFIGURATION")
        self.sessions = sessions
        self.byte_store = byte_store

    @staticmethod
    def _uuid(value, code):
        try:
            return str(UUID(str(value)))
        except (TypeError, ValueError, AttributeError):
            raise ValueError(code) from None

    @staticmethod
    def _load_disclosure():
        try:
            raw = DISCLOSURE_PATH.read_bytes()
            value = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            raise CaptureSessionConflict("INCIDENT_DOCUMENT_DISCLOSURE_UNAVAILABLE") from None
        if (type(value) is not dict or value.get("disclosure_version") != DISCLOSURE_VERSION
                or value.get("scope") != "incident_documents"
                or value.get("requires_explicit_acceptance") is not True):
            raise CaptureSessionConflict("INCIDENT_DOCUMENT_DISCLOSURE_INVALID")
        return value, hashlib.sha256(raw).hexdigest()

    def _history(self, conn, actor, session_id):
        session = self.sessions._read(conn, actor, session_id)
        if session.scope != "persistent-claim-case" or not session.claim_id:
            raise CaptureAuthorizationError("PERSISTENT_CLAIM_CASE_REQUIRED")
        try:
            journal = locked_verified_journal_in_transaction(conn, actor.tenant_id, session_id)
        except ValueError as error:
            raise CaptureSessionConflict("INCIDENT_DOCUMENT_HISTORY_CHAIN_INVALID") from error
        events = journal.events
        if not events or len(events) > 1000:
            raise CaptureSessionConflict("UNSUPPORTED_INCIDENT_DOCUMENT_HISTORY")
        try:
            history = [(event.kind, event.actor, json.loads(event.payload_json), event.event_id)
                       for event in events]
        except (ValueError, TypeError):
            raise CaptureSessionConflict("INVALID_INCIDENT_DOCUMENT_HISTORY") from None
        return session, history

    @staticmethod
    def _latest(history, kind):
        return next((item for item in reversed(history) if item[0] == kind), None)

    @classmethod
    def _require_capture_consent(cls, history, owner_id):
        item = cls._latest(history, "CONSENT_RECORDED")
        if (item is None or item[1] != owner_id or type(item[2]) is not dict
                or item[2].get("accepted") is not True
                or item[2].get("owner_actor_id") != owner_id):
            raise CaptureSessionConflict("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")

    @classmethod
    def _require_document_consent(cls, history, owner_id):
        item = cls._latest(history, "INCIDENT_DOCUMENT_CONSENT_RECORDED")
        if (item is None or item[1] != owner_id or type(item[2]) is not dict
                or item[2].get("accepted") is not True
                or item[2].get("owner_actor_id") != owner_id
                or item[2].get("scope") != "incident_documents"
                or item[2].get("disclosure_version") != DISCLOSURE_VERSION):
            raise CaptureSessionConflict("ACTIVE_INCIDENT_DOCUMENT_CONSENT_REQUIRED")

    @staticmethod
    def _require_upload_actor(session, actor):
        if actor.actor_role == "owner":
            if session.owner_actor_id != actor.actor_id:
                raise CaptureAuthorizationError("INCIDENT_DOCUMENT_OWNER_REQUIRED")
            return
        if actor.actor_role in ("operator", "supervisor") and session.created_by == actor.actor_id:
            return
        raise CaptureAuthorizationError("INCIDENT_DOCUMENT_UPLOAD_AUTHORITY_DENIED")

    @staticmethod
    def _append(conn, actor, session_id, history, *, event_id, kind, reason, payload):
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        result = conn.execute(
            "SELECT faos.append_event(%s::uuid,%s::text,%s::text,%s::bigint,%s::text,%s::text,%s::text,%s::text,%s::text,%s::text)",
            (actor.tenant_id, session_id, event_id, len(history) + 1, kind, actor.actor_id,
             datetime.now(timezone.utc).isoformat(), reason, canonical, "0.1"),
        ).fetchone()[0]
        if result != "ACCEPTED":
            raise CaptureSessionConflict("INCIDENT_DOCUMENT_EVENT_NOT_ACCEPTED")

    @staticmethod
    def _document_row(conn, actor, session_id, document_id):
        row = conn.execute(
            """SELECT document_id,claim_id,request_id,document_type,side,mime_type,
                      source_sha256,storage_sha256,byte_length,storage_key,
                      original_nonce,wrapped_data_key,wrap_nonce,encryption_key_id,
                      status,uploaded_by,created_at
                 FROM faos.incident_documents
                WHERE tenant_id=%s AND session_id=%s AND document_id=%s""",
            (actor.tenant_id, session_id, document_id),
        ).fetchone()
        if row is None:
            raise CaptureSessionNotFound("INCIDENT_DOCUMENT_NOT_FOUND")
        return row

    @staticmethod
    def _metadata(row):
        return {
            "document_id": str(row[0]), "claim_id": str(row[1]), "request_id": str(row[2]),
            "document_type": row[3], "side": row[4], "mime_type": row[5],
            "source_sha256": row[6], "byte_length": row[8], "status": row[14],
            "uploaded_by": row[15], "created_at": row[16].isoformat(),
        }

    def record_consent(self, authorization, session_id, *, request_id, accepted):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        request_id = self._uuid(request_id, "INVALID_REQUEST_ID")
        if type(accepted) is not bool:
            raise ValueError("INVALID_INCIDENT_DOCUMENT_CONSENT")
        _disclosure, digest = self._load_disclosure()
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            if actor.actor_role != "owner" or session.owner_actor_id != actor.actor_id:
                raise CaptureAuthorizationError("INCIDENT_DOCUMENT_OWNER_REQUIRED")
            self._require_capture_consent(history, actor.actor_id)
            event_id = "incident-document-consent:" + request_id
            payload = {
                "accepted": accepted, "owner_actor_id": actor.actor_id,
                "disclosure_version": DISCLOSURE_VERSION, "disclosure_sha256": digest,
                "scope": "incident_documents", "request_id": request_id,
            }
            previous = next((item for item in history if item[3] == event_id), None)
            if previous is not None:
                if previous[0] != "INCIDENT_DOCUMENT_CONSENT_RECORDED" or previous[1] != actor.actor_id or previous[2] != payload:
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                replayed = True
            else:
                self._append(conn, actor, session_id, history, event_id=event_id,
                             kind="INCIDENT_DOCUMENT_CONSENT_RECORDED",
                             reason="owner recorded separate incident document consent", payload=payload)
                replayed = False
                if not accepted:
                    queued_deletions = conn.execute(
                        "SELECT faos.enqueue_incident_document_deletions(%s::uuid,%s::text,%s::text,%s::text)",
                        (actor.tenant_id, session_id, actor.actor_id, event_id),
                    ).fetchone()[0]
            return {"session_id": session_id, "accepted": accepted,
                    "disclosure_version": DISCLOSURE_VERSION, "replayed": replayed,
                    "documents_queued_for_deletion": queued_deletions,
                    "deletion_status": "NOT_REQUESTED" if accepted else "QUEUED_FOR_BACKGROUND_WORKER"}

    def upload(self, authorization, session_id, *, request_id, document_id, document_type,
               side, mime_type, original_bytes, sha256_hex):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        request_id = self._uuid(request_id, "INVALID_REQUEST_ID")
        document_id = self._uuid(document_id, "INVALID_DOCUMENT_ID")
        if document_type not in DOCUMENT_TYPES or side not in DOCUMENT_SIDES:
            raise ValueError("INVALID_INCIDENT_DOCUMENT_CLASSIFICATION")
        if type(original_bytes) is not bytes or not original_bytes or len(original_bytes) > MAX_DOCUMENT_BYTES:
            raise ValueError("INCIDENT_DOCUMENT_SIZE_INVALID")
        if not isinstance(sha256_hex, str) or hashlib.sha256(original_bytes).hexdigest() != sha256_hex:
            raise ValueError("INCIDENT_DOCUMENT_SOURCE_DIGEST_MISMATCH")
        detected, _signature_verified = resolve_media_type(original_bytes, mime_type)
        if detected not in ("image/jpeg", "image/png", "image/webp", "image/heic"):
            raise ValueError("INCIDENT_DOCUMENT_MEDIA_TYPE_UNSUPPORTED")
        cipher = DocumentCipher.from_environment()
        return self._upload_authorized(
            authorization, session_id, request_id, document_id, document_type, side,
            detected, original_bytes, cipher,
        )

    def _upload_authorized(self, authorization, session_id, request_id, document_id, document_type,
                          side, mime_type, original_bytes, cipher):
        key = None
        receipt = None
        try:
            with self.sessions._authorized(authorization) as (conn, actor):
                session, history = self._history(conn, actor, session_id)
                self._require_upload_actor(session, actor)
                owner_id = session.owner_actor_id
                if not owner_id:
                    raise CaptureSessionConflict("INCIDENT_DOCUMENT_OWNER_NOT_BOUND")
                self._require_capture_consent(history, owner_id)
                self._require_document_consent(history, owner_id)
                source_sha = hashlib.sha256(original_bytes).hexdigest()
                existing = conn.execute(
                    "SELECT document_id,source_sha256,document_type,side,status FROM faos.incident_documents "
                    "WHERE tenant_id=%s AND session_id=%s AND request_id=%s",
                    (actor.tenant_id, session_id, request_id),
                ).fetchone()
                if existing is not None:
                    if (str(existing[0]) == document_id and existing[1] == source_sha
                            and existing[2] == document_type and existing[3] == side and existing[4] == "ACTIVE"):
                        return {"session_id": session_id, "document_id": document_id,
                                "source_sha256": source_sha, "status": "ACTIVE", "replayed": True}
                    raise CaptureSessionConflict("INCIDENT_DOCUMENT_IDEMPOTENCY_CONFLICT")
                encrypted = cipher.encrypt_original(actor.tenant_id, session_id, document_id, original_bytes)
                key = ArtifactKey(actor.tenant_id, UUID(session_id), UUID(document_id))
                receipt = self.byte_store.put(key, encrypted.ciphertext, expected_sha256=encrypted.storage_sha256)
                event_id = "incident-document:" + request_id
                outcome = conn.execute(
                    """SELECT faos.register_incident_document(
                       %s::uuid,%s::text,%s::uuid,%s::uuid,%s::uuid,%s::text,%s::text,%s::text,
                       %s::text,%s::text,%s::integer,%s::text,%s::bytea,%s::bytea,%s::bytea,%s::text,%s::text)""",
                    (actor.tenant_id, session_id, session.claim_id, document_id, request_id,
                     document_type, side, mime_type, encrypted.source_sha256, encrypted.storage_sha256,
                     len(original_bytes), key.storage_key, encrypted.original_nonce,
                     encrypted.wrapped_data_key, encrypted.wrap_nonce, encrypted.key_id, actor.actor_id),
                ).fetchone()[0]
                if outcome not in ("ACCEPTED", "DUPLICATE"):
                    raise CaptureSessionConflict("INCIDENT_DOCUMENT_REGISTER_NOT_ACCEPTED")
                if outcome == "ACCEPTED":
                    self._append(conn, actor, session_id, history, event_id=event_id,
                                 kind="INCIDENT_DOCUMENT_REGISTERED",
                                 reason="encrypted incident document registered",
                                 payload={"document_id": document_id, "document_type": document_type,
                                          "side": side, "source_sha256": encrypted.source_sha256,
                                          "storage_sha256": encrypted.storage_sha256,
                                          "byte_length": len(original_bytes), "mime_type": mime_type})
                return {"session_id": session_id, "document_id": document_id,
                        "document_type": document_type, "side": side,
                        "mime_type": mime_type, "source_sha256": encrypted.source_sha256,
                        "byte_length": len(original_bytes), "status": "ACTIVE", "replayed": outcome == "DUPLICATE"}
        except Exception:
            if receipt is not None and receipt.created and key is not None:
                try:
                    self.byte_store.delete(key)
                except Exception:
                    pass
            raise

    def list_documents(self, authorization, session_id):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            if actor.actor_role == "owner":
                if session.owner_actor_id != actor.actor_id:
                    raise CaptureAuthorizationError("INCIDENT_DOCUMENT_READ_DENIED")
            elif actor.actor_role in ("operator", "supervisor"):
                if session.created_by != actor.actor_id:
                    raise CaptureAuthorizationError("INCIDENT_DOCUMENT_READ_DENIED")
            else:
                raise CaptureAuthorizationError("INCIDENT_DOCUMENT_READ_DENIED")
            rows = conn.execute(
                """SELECT document_id,claim_id,request_id,document_type,side,mime_type,
                          source_sha256,storage_sha256,byte_length,storage_key,
                          original_nonce,wrapped_data_key,wrap_nonce,encryption_key_id,
                          status,uploaded_by,created_at
                     FROM faos.incident_documents
                    WHERE tenant_id=%s AND session_id=%s ORDER BY created_at,document_id""",
                (actor.tenant_id, session_id),
            ).fetchall()
            return {"session_id": session_id, "documents": [self._metadata(row) for row in rows]}

    @staticmethod
    def _ocr_configuration():
        url = os.environ.get("C2C_OCR_SERVICE_URL", "").strip()
        token = os.environ.get("C2C_OCR_SERVICE_TOKEN", "").strip()
        token_file = os.environ.get("C2C_OCR_SERVICE_TOKEN_FILE", "").strip()
        try:
            if token_file:
                token_path = Path(token_file)
                if token_path.is_symlink() or not token_path.is_file():
                    raise ValueError()
                token = token_path.read_text(encoding="utf-8").strip()
            parsed = urlsplit(url)
            private_loopback_http = (
                parsed.scheme == "http" and parsed.hostname == "claim2car-ocr"
                and parsed.port == 8081 and parsed.path in ("", "/")
                and not parsed.username and not parsed.password
                and not parsed.query and not parsed.fragment
            )
            private_https = (
                parsed.scheme == "https" and bool(parsed.hostname)
                and not parsed.username and not parsed.password
                and not parsed.query and not parsed.fragment
            )
        except ValueError:
            private_loopback_http = private_https = False
        if not (private_loopback_http or private_https) or not 43 <= len(token) <= 128:
            raise IncidentDocumentOCRUnavailable("INCIDENT_DOCUMENT_OCR_NOT_CONFIGURED")
        return url.rstrip("/") + "/v1/ocr", token

    def run_ocr(self, authorization, session_id, document_id, *, request_id):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        document_id = self._uuid(document_id, "INVALID_DOCUMENT_ID")
        request_id = self._uuid(request_id, "INVALID_REQUEST_ID")
        extraction_id = str(uuid5(UUID(document_id), request_id))
        cipher = DocumentCipher.from_environment()
        endpoint, token = self._ocr_configuration()
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_upload_actor(session, actor)
            owner_id = session.owner_actor_id
            if not owner_id:
                raise CaptureSessionConflict("INCIDENT_DOCUMENT_OWNER_NOT_BOUND")
            self._require_capture_consent(history, owner_id)
            self._require_document_consent(history, owner_id)
            row = self._document_row(conn, actor, session_id, document_id)
            if row[14] != "ACTIVE":
                raise CaptureSessionConflict("INCIDENT_DOCUMENT_NOT_ACTIVE")
            previous = conn.execute(
                "SELECT revision,extraction_status FROM faos.incident_document_extractions "
                "WHERE tenant_id=%s AND session_id=%s AND document_id=%s AND extraction_id=%s",
                (actor.tenant_id, session_id, document_id, extraction_id),
            ).fetchone()
            if previous is not None:
                return {"session_id": session_id, "document_id": document_id,
                        "extraction_id": extraction_id, "revision": previous[0],
                        "status": previous[1], "review_required": previous[1] == "OCR_COMPLETED",
                        "replayed": True}
            metadata = self._metadata(row)
            key = ArtifactKey(actor.tenant_id, UUID(session_id), UUID(document_id))
            ciphertext = self.byte_store.get(key, expected_sha256=row[7])
            original = cipher.decrypt_original(
                actor.tenant_id, session_id, document_id, ciphertext, row[6],
                bytes(row[10]), bytes(row[11]), bytes(row[12]), row[13],
            )
        try:
            response = httpx.post(
                endpoint,
                headers={"Authorization": "Bearer " + token},
                data={"artifact_id": document_id, "session_id": session_id,
                      "document_type": metadata["document_type"], "side": row[4]},
                files={"file": ("incident-document", original, metadata["mime_type"])},
                timeout=httpx.Timeout(35.0, connect=5.0),
                follow_redirects=False,
            )
            response.raise_for_status()
            if len(response.content) > 5 * 1024 * 1024:
                raise ValueError("OCR_RESPONSE_TOO_LARGE")
            result = response.json()
        except (httpx.HTTPError, ValueError, TypeError):
            raise IncidentDocumentOCRUnavailable("INCIDENT_DOCUMENT_OCR_UNAVAILABLE") from None
        if (type(result) is not dict or result.get("status") != "OCR_COMPLETED"
                or result.get("engine") != "PaddleOCR" or result.get("artifact_id") != document_id
                or result.get("session_id") != session_id or result.get("source_sha256") != row[6]
                or result.get("document_type") != metadata["document_type"]
                or type(result.get("text_blocks")) is not list or len(result["text_blocks"]) > 10000
                or not isinstance(result.get("engine_version"), str)):
            raise IncidentDocumentOCRUnavailable("INCIDENT_DOCUMENT_OCR_RESPONSE_INVALID")
        for block in result["text_blocks"]:
            if (type(block) is not dict or not isinstance(block.get("text"), str)
                    or len(block["text"]) > 4000
                    or isinstance(block.get("confidence"), bool)
                    or not isinstance(block.get("confidence"), (int, float))
                    or not math.isfinite(float(block["confidence"]))
                    or not 0 <= float(block["confidence"]) <= 1
                    or type(block.get("bbox_xyxy_pixels")) is not list
                    or len(block["bbox_xyxy_pixels"]) != 4
                    or any(type(value) is not int for value in block["bbox_xyxy_pixels"])):
                raise IncidentDocumentOCRUnavailable("INCIDENT_DOCUMENT_OCR_RESPONSE_INVALID")
        fields = extract_labeled_fields(result["text_blocks"])
        payload = {
            "text_blocks": result["text_blocks"],
            "field_candidates": fields,
            "review_status": "UNREVIEWED",
            "identity_verification_status": "NOT_PERFORMED",
            "document_authenticity_status": "NOT_ESTABLISHED",
            "coverage_verification_status": "NOT_PERFORMED",
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_upload_actor(session, actor)
            self._require_capture_consent(history, owner_id)
            self._require_document_consent(history, owner_id)
            row = self._document_row(conn, actor, session_id, document_id)
            nonce, encrypted_payload = cipher.encrypt_payload(
                actor.tenant_id, session_id, document_id, row[6], encoded,
                bytes(row[11]), bytes(row[12]), row[13],
            )
            revision = conn.execute(
                """SELECT faos.save_incident_document_extraction(
                   %s::uuid,%s::text,%s::uuid,%s::uuid,%s::text,%s::text,%s::text,%s::text,
                   %s::bytea,%s::bytea,%s::text)""",
                (actor.tenant_id, session_id, document_id, extraction_id, row[6],
                 "PaddleOCR", result["engine_version"], "OCR_COMPLETED", nonce,
                 encrypted_payload, actor.actor_id),
            ).fetchone()[0]
            event_id = "incident-document-ocr:" + extraction_id
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind="INCIDENT_DOCUMENT_OCR_COMPLETED",
                         reason="encrypted OCR extraction stored",
                         payload={"document_id": document_id, "extraction_id": extraction_id,
                                  "revision": revision, "source_sha256": row[6],
                                  "engine": "PaddleOCR", "engine_version": result["engine_version"],
                                  "field_candidate_count": len(fields["fields"]),
                                  "review_required": True})
            return {"session_id": session_id, "document_id": document_id,
                    "extraction_id": extraction_id, "revision": revision,
                    "status": "OCR_COMPLETED", "review_required": True}

    def get_extraction(self, authorization, session_id, document_id, *, purpose):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        document_id = self._uuid(document_id, "INVALID_DOCUMENT_ID")
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            if actor.actor_role == "owner" and session.owner_actor_id == actor.actor_id and purpose == "owner_review":
                pass
            elif actor.actor_role == "supervisor" and purpose == "incident_document_review":
                pass
            else:
                raise CaptureAuthorizationError("INCIDENT_DOCUMENT_EXTRACTION_PURPOSE_DENIED")
            self._require_capture_consent(history, session.owner_actor_id)
            self._require_document_consent(history, session.owner_actor_id)
            row = self._document_row(conn, actor, session_id, document_id)
            extraction = conn.execute(
                """SELECT extraction_id,revision,source_sha256,engine,engine_version,
                          extraction_status,nonce,ciphertext
                     FROM faos.incident_document_extractions
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s AND is_current""",
                (actor.tenant_id, session_id, document_id),
            ).fetchone()
            if extraction is None or row[14] != "ACTIVE":
                raise CaptureSessionNotFound("INCIDENT_DOCUMENT_EXTRACTION_NOT_FOUND")
            cipher = DocumentCipher.from_environment()
            plaintext = cipher.decrypt_payload(
                actor.tenant_id, session_id, document_id, extraction[2],
                bytes(extraction[6]), bytes(extraction[7]), bytes(row[11]), bytes(row[12]), row[13],
            )
            try:
                payload = json.loads(plaintext.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise CaptureSessionConflict("INCIDENT_DOCUMENT_EXTRACTION_INVALID") from None
            event_id = "incident-document-access:" + str(uuid4())
            self._append(conn, actor, session_id, history, event_id=event_id,
                         kind="INCIDENT_DOCUMENT_EXTRACTION_ACCESSED",
                         reason="authorized purpose-bound document extraction access",
                         payload={"document_id": document_id, "extraction_id": str(extraction[0]),
                                  "revision": extraction[1], "purpose": purpose})
            return {"document_id": document_id, "extraction_id": str(extraction[0]),
                    "revision": extraction[1], "engine": extraction[3],
                    "engine_version": extraction[4], "status": extraction[5],
                    "payload": payload}

    def correct_extraction(self, authorization, session_id, document_id, *, fields, purpose):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        document_id = self._uuid(document_id, "INVALID_DOCUMENT_ID")
        if type(fields) is not dict or not fields or set(fields) - FIELD_NAMES:
            raise ValueError("INVALID_CORRECTED_DOCUMENT_FIELDS")
        corrected = {}
        for key, value in fields.items():
            if not isinstance(value, str) or not value.strip() or len(value) > 500 or not value.isprintable():
                raise ValueError("INVALID_CORRECTED_DOCUMENT_FIELD_VALUE")
            corrected[key] = {"value": value.strip(), "confidence": 1.0,
                              "review_status": "HUMAN_CONFIRMED"}
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            if not (actor.actor_role == "owner" and session.owner_actor_id == actor.actor_id and purpose == "owner_review"):
                raise CaptureAuthorizationError("INCIDENT_DOCUMENT_OWNER_CORRECTION_REQUIRED")
            self._require_capture_consent(history, session.owner_actor_id)
            self._require_document_consent(history, session.owner_actor_id)
            row = self._document_row(conn, actor, session_id, document_id)
            current = conn.execute(
                """SELECT extraction_id,revision,source_sha256,engine_version,nonce,ciphertext
                     FROM faos.incident_document_extractions
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s AND is_current""",
                (actor.tenant_id, session_id, document_id),
            ).fetchone()
            if row[14] != "ACTIVE" or current is None:
                raise CaptureSessionConflict("INCIDENT_DOCUMENT_OCR_REQUIRED_BEFORE_CORRECTION")
            cipher = DocumentCipher.from_environment()
            plaintext = cipher.decrypt_payload(
                actor.tenant_id, session_id, document_id, current[2], bytes(current[4]),
                bytes(current[5]), bytes(row[11]), bytes(row[12]), row[13],
            )
            payload = json.loads(plaintext.decode("utf-8"))
            payload["field_candidates"] = {
                "fields": {key: [value] for key, value in corrected.items()},
                "extraction_method": "HUMAN_CORRECTION",
                "identity_verification_status": "NOT_PERFORMED",
                "document_authenticity_status": "NOT_ESTABLISHED",
                "coverage_verification_status": "NOT_PERFORMED",
                "human_review_required": False,
            }
            payload["review_status"] = "HUMAN_REVIEWED"
            payload["reviewed_by"] = actor.actor_id
            payload["reviewed_at"] = datetime.now(timezone.utc).isoformat()
            encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
            nonce, encrypted_payload = cipher.encrypt_payload(
                actor.tenant_id, session_id, document_id, current[2], encoded,
                bytes(row[11]), bytes(row[12]), row[13],
            )
            extraction_id = str(uuid4())
            revision = conn.execute(
                """SELECT faos.save_incident_document_extraction(
                   %s::uuid,%s::text,%s::uuid,%s::uuid,%s::text,%s::text,%s::text,%s::text,
                   %s::bytea,%s::bytea,%s::text)""",
                (actor.tenant_id, session_id, document_id, extraction_id, current[2],
                 "PaddleOCR", current[3], "HUMAN_CORRECTED", nonce, encrypted_payload, actor.actor_id),
            ).fetchone()[0]
            self._append(conn, actor, session_id, history,
                         event_id="incident-document-correction:" + extraction_id,
                         kind="INCIDENT_DOCUMENT_EXTRACTION_CORRECTED",
                         reason="human-corrected encrypted document extraction",
                         payload={"document_id": document_id, "extraction_id": extraction_id,
                                  "revision": revision, "source_sha256": current[2],
                                  "field_names": sorted(corrected), "reviewed": True})
            return {"document_id": document_id, "extraction_id": extraction_id,
                    "revision": revision, "status": "HUMAN_CORRECTED"}
