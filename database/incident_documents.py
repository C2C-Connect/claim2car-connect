"""Encrypted, consent-bound incident document capture and human review.

Insurance cards, registrations and driver's licenses are sidecars to the
persistent claim incident. They never consume or mutate claims2car-12-v1 slots.
Raw image bytes and OCR output are AES-256-GCM encrypted before database writes.
"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import io
from pathlib import Path
import warnings
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid5, uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image

from database.capture_sessions import (
    CaptureAuthorizationError, CaptureSessionConflict, CaptureSessionNotFound,
    CaptureSessionStore,
)
from database.readback import locked_verified_journal_in_transaction

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_OCR_RESPONSE_BYTES = 4 * 1024 * 1024
DOCUMENT_TYPES = frozenset({"insurance_card", "vehicle_registration", "drivers_license"})
DOCUMENT_SIDES = frozenset({"front", "back", "single"})
MIME_SIGNATURES = {
    "image/jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
    "image/png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/webp": lambda b: len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP",
}
EVENT_SCHEMA_VERSION = "0.1"


def load_incident_document_disclosure():
    """Load the exact server-owned disclosure shown before granular consent."""
    path = Path(__file__).resolve().parents[1] / "contracts" / "incident-document-disclosure-v1.json"
    try:
        raw = path.read_bytes()
        disclosure = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("INCIDENT_DOCUMENT_DISCLOSURE_UNAVAILABLE") from None
    if (type(disclosure) is not dict
            or set(disclosure) != {"disclosure_version", "title", "sections"}
            or disclosure.get("disclosure_version") != "incident-document-v1"
            or not isinstance(disclosure.get("title"), str)
            or type(disclosure.get("sections")) is not list
            or len(disclosure["sections"]) < 6
            or any(not isinstance(section, str) or not section.strip()
                   for section in disclosure["sections"])):
        raise ValueError("INCIDENT_DOCUMENT_DISCLOSURE_INVALID")
    return disclosure, hashlib.sha256(raw).hexdigest()


class DocumentOcrUnavailable(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PrivateOcrClient:
    """Call only a configured private HTTPS OCR endpoint; never log payloads."""

    def __init__(self, endpoint: str, token: str, timeout_seconds: float = 20.0):
        parsed = urlsplit(endpoint or "")
        private_container_http = (
            parsed.scheme == "http" and parsed.hostname == "claim2car-ocr"
            and parsed.port == 8081
        )
        if ((parsed.scheme != "https" and not private_container_http)
                or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or not token or len(token) < 43
                or not 1 <= timeout_seconds <= 60):
            raise ValueError("PRIVATE_OCR_CONFIGURATION_REQUIRED")
        self.endpoint = endpoint.rstrip("/")
        self.token = token
        self.timeout_seconds = timeout_seconds
        self._opener = build_opener(_NoRedirect())

    def process(self, *, raw: bytes, mime_type: str, document_id: str,
                session_id: str, document_type: str, side: str) -> dict:
        boundary = "c2c-" + uuid4().hex
        fields = {
            "artifact_id": document_id,
            "session_id": session_id,
            "document_type": document_type,
            "side": side,
        }
        chunks = []
        for name, value in fields.items():
            chunks.extend([
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                value.encode("utf-8"), b"\r\n",
            ])
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="file"; filename="document"\r\n'.encode(),
            f"Content-Type: {mime_type}\r\n\r\n".encode(),
            raw, b"\r\n", f"--{boundary}--\r\n".encode(),
        ])
        request = Request(
            self.endpoint + "/v1/ocr",
            data=b"".join(chunks),
            headers={
                "Authorization": "Bearer " + self.token,
                "Content-Type": "multipart/form-data; boundary=" + boundary,
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with self._opener.open(request, timeout=self.timeout_seconds) as response:
                if response.status != 200:
                    raise DocumentOcrUnavailable("OCR_PROVIDER_UNAVAILABLE")
                payload_bytes = response.read(MAX_OCR_RESPONSE_BYTES + 1)
        except (HTTPError, URLError, TimeoutError, OSError):
            raise DocumentOcrUnavailable("OCR_PROVIDER_UNAVAILABLE") from None
        if not payload_bytes or len(payload_bytes) > MAX_OCR_RESPONSE_BYTES:
            raise DocumentOcrUnavailable("OCR_RESPONSE_SIZE_INVALID")
        try:
            payload = json.loads(payload_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise DocumentOcrUnavailable("OCR_RESPONSE_INVALID") from None
        if (type(payload) is not dict or payload.get("status") != "OCR_COMPLETED"
                or payload.get("artifact_id") != document_id
                or payload.get("session_id") != session_id
                or payload.get("document_type") != document_type
                or payload.get("side") != side
                or payload.get("source_sha256") != hashlib.sha256(raw).hexdigest()
                or payload.get("field_extraction_status") != "NOT_PERFORMED"
                or payload.get("identity_verification_status") != "NOT_PERFORMED"):
            raise DocumentOcrUnavailable("OCR_RESPONSE_BINDING_INVALID")
        blocks = payload.get("text_blocks")
        if type(blocks) is not list or len(blocks) > 5000:
            raise DocumentOcrUnavailable("OCR_RESPONSE_INVALID")
        clean_blocks = []
        for block in blocks:
            if type(block) is not dict:
                raise DocumentOcrUnavailable("OCR_RESPONSE_INVALID")
            text = block.get("text")
            score = block.get("confidence")
            box = block.get("bbox_xyxy_pixels")
            if (not isinstance(text, str) or len(text) > 4000
                    or isinstance(score, bool) or not isinstance(score, (int, float))
                    or not 0 <= score <= 1
                    or type(box) is not list or len(box) != 4
                    or any(type(v) is not int or abs(v) > 100000 for v in box)):
                raise DocumentOcrUnavailable("OCR_RESPONSE_INVALID")
            clean_blocks.append({
                "page_index": block.get("page_index", 0),
                "text": text,
                "confidence": float(score),
                "bbox_xyxy_pixels": box,
            })
        return {
            "status": "OCR_COMPLETED",
            "engine": str(payload.get("engine", "PaddleOCR"))[:64],
            "engine_version": str(payload.get("engine_version", "unknown"))[:64],
            "source_sha256": payload["source_sha256"],
            "text_blocks": clean_blocks,
            "identity_verification_status": "NOT_PERFORMED",
            "document_authenticity_status": "NOT_ESTABLISHED",
            "human_review_required": True,
        }


FIELD_PATTERNS = {
    "insurance_card": {
        "insurer": r"(?:insurance company|company name|insurer)\s*[:#-]?\s*(.*)",
        "policy_number": r"(?:policy(?:\s*(?:number|no\.?|#))?|policy id)\s*[:#-]?\s*(.*)",
        "named_insured": r"(?:named insured|insured name|insured)\s*[:#-]?\s*(.*)",
        "effective_date": r"(?:effective date|effective)\s*[:#-]?\s*(.*)",
        "expiration_date": r"(?:expiration date|expires|expiration)\s*[:#-]?\s*(.*)",
        "vehicle_vin": r"(?:vehicle identification number|vin)\s*[:#-]?\s*([A-HJ-NPR-Z0-9]{0,17})",
        "vehicle_year": r"(?:vehicle year|year)\s*[:#-]?\s*(\d{0,4})",
        "vehicle_make": r"(?:vehicle make|make)\s*[:#-]?\s*(.*)",
        "vehicle_model": r"(?:vehicle model|model)\s*[:#-]?\s*(.*)",
    },
    "vehicle_registration": {
        "registered_owner": r"(?:registered owner|owner name|owner)\s*[:#-]?\s*(.*)",
        "license_plate": r"(?:license plate|plate number|plate no\.?|plate)\s*[:#-]?\s*([A-Z0-9 -]{0,16})",
        "registration_state": r"(?:registration state|state)\s*[:#-]?\s*([A-Z]{0,2})",
        "vehicle_vin": r"(?:vehicle identification number|vin)\s*[:#-]?\s*([A-HJ-NPR-Z0-9]{0,17})",
        "expiration_date": r"(?:expiration date|expires|expiration)\s*[:#-]?\s*(.*)",
    },
    "drivers_license": {
        "full_name": r"(?:full name|name)\s*[:#-]?\s*(.*)",
        "license_number": r"(?:driver'?s license(?: number| no\.?| #)?|license number|license no\.?|dl number)\s*[:#-]?\s*([A-Z0-9-]{0,32})",
        "issuing_state": r"(?:issuing state|state)\s*[:#-]?\s*([A-Z]{0,2})",
        "date_of_birth": r"(?:date of birth|birth date|dob)\s*[:#-]?\s*(.*)",
        "expiration_date": r"(?:expiration date|expires|expiration)\s*[:#-]?\s*(.*)",
        "address": r"(?:street address|address)\s*[:#-]?\s*(.*)",
    },
}
CONFIRMABLE_FIELDS = {key: frozenset(value) for key, value in FIELD_PATTERNS.items()}


def suggest_labeled_fields(document_type: str, text_blocks: list[dict]) -> list[dict]:
    """Return label-matched OCR candidates, never verified incident facts.

    OCR engines frequently place a printed label and its value in adjacent
    text lines. A next-line candidate is accepted only when it is not itself
    another recognized label; its own engine score and source block are kept.
    """
    suggestions = []
    patterns = FIELD_PATTERNS[document_type]
    lines = []
    for block_index, block in enumerate(text_blocks):
        for line in block["text"].splitlines():
            candidate = " ".join(line.split())
            if candidate:
                lines.append((candidate, block["confidence"], block_index))
    for line_index, (candidate, score, block_index) in enumerate(lines):
        for field_name, pattern in patterns.items():
            match = re.search(pattern, candidate, flags=re.IGNORECASE)
            if not match:
                continue
            value = match.group(1).strip()
            value_score, value_block_index = score, block_index
            if not value and line_index + 1 < len(lines):
                next_value, next_score, next_block_index = lines[line_index + 1]
                is_next_label = any(
                    re.search(other_pattern, next_value, flags=re.IGNORECASE)
                    for other_pattern in patterns.values()
                )
                if not is_next_label:
                    value = next_value
                    value_score, value_block_index = next_score, next_block_index
            if value:
                candidate_value = value.strip()
                validators = {
                    "vehicle_year": r"\d{4}",
                    "vehicle_vin": r"[A-HJ-NPR-Z0-9]{17}",
                    "registration_state": r"[A-Z]{2}",
                    "issuing_state": r"[A-Z]{2}",
                    "license_plate": r"[A-Z0-9 -]{2,16}",
                    "license_number": r"[A-Z0-9-]{3,32}",
                }
                if field_name in validators and not re.fullmatch(
                    validators[field_name], candidate_value, flags=re.IGNORECASE
                ):
                    continue
                suggestions.append({
                    "field_name": field_name,
                    "value": value[:256],
                    "engine_confidence": float(value_score),
                    "source_block_index": block_index,
                    "value_block_index": value_block_index,
                    "status": "UNCONFIRMED_OCR_SUGGESTION",
                })
    return suggestions

def validate_document_image(raw: bytes, mime_type: str) -> None:
    """Validate container format and dimensions without modifying original bytes."""
    expected = {
        "image/jpeg": "JPEG",
        "image/png": "PNG",
        "image/webp": "WEBP",
    }.get(mime_type)
    if expected is None:
        raise ValueError("DOCUMENT_MEDIA_SIGNATURE_MISMATCH")
    signature = MIME_SIGNATURES[mime_type]
    if not signature(raw):
        raise ValueError("DOCUMENT_MEDIA_SIGNATURE_MISMATCH")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                width, height = image.size
                if image.format != expected or width < 1 or height < 1 or width * height > 25_000_000:
                    raise ValueError("DOCUMENT_IMAGE_DIMENSIONS_INVALID")
                image.verify()
    except ValueError:
        raise
    except Exception:
        raise ValueError("DOCUMENT_IMAGE_INVALID") from None


class IncidentDocumentService:
    def __init__(self, sessions: CaptureSessionStore, *, encryption_key: str,
                 encryption_key_id: str, ocr_client: PrivateOcrClient):
        if not isinstance(sessions, CaptureSessionStore) or not isinstance(ocr_client, PrivateOcrClient):
            raise ValueError("INCIDENT_DOCUMENT_CONFIGURATION_INVALID")
        try:
            key = base64.b64decode(encryption_key, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("DOCUMENT_ENCRYPTION_KEY_INVALID") from None
        if len(key) != 32 or not isinstance(encryption_key_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", encryption_key_id):
            raise ValueError("DOCUMENT_ENCRYPTION_KEY_CONFIGURATION_REQUIRED")
        keyring = {encryption_key_id: key}
        raw_keyring = os.environ.get("C2C_DOCUMENT_ENCRYPTION_KEYS_JSON", "")
        if raw_keyring:
            try:
                parsed_keyring = json.loads(raw_keyring)
                if type(parsed_keyring) is not dict or len(parsed_keyring) > 16:
                    raise ValueError
                for key_id, encoded in parsed_keyring.items():
                    if not isinstance(key_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", key_id):
                        raise ValueError
                    decoded = base64.b64decode(encoded, validate=True)
                    if len(decoded) != 32:
                        raise ValueError
                    if key_id == encryption_key_id and decoded != key:
                        raise ValueError
                    keyring[key_id] = decoded
                if len(keyring) > 16:
                    raise ValueError
            except (ValueError, TypeError, binascii.Error, json.JSONDecodeError):
                raise ValueError("DOCUMENT_ENCRYPTION_KEYRING_INVALID") from None
        self.sessions = sessions
        self._keys = keyring
        self._ciphers = {key_id: AESGCM(material) for key_id, material in keyring.items()}
        self._cipher = self._ciphers[encryption_key_id]
        self._key_id = encryption_key_id
        self.ocr = ocr_client

    @staticmethod
    def _uuid(value, code):
        try:
            return str(UUID(str(value)))
        except (TypeError, ValueError, AttributeError):
            raise ValueError(code) from None

    @staticmethod
    def _history(conn, actor, session_id):
        session = IncidentDocumentService.sessions_read_session(conn, actor, session_id)
        if session.scope != "persistent-claim-case" or not session.claim_id or not session.owner_actor_id:
            raise CaptureAuthorizationError("PERSISTENT_CLAIM_CASE_REQUIRED")
        try:
            journal = locked_verified_journal_in_transaction(conn, actor.tenant_id, session_id)
            events = journal.events
            history = [(e.kind, e.actor, json.loads(e.payload_json), e.event_id) for e in events]
        except (ValueError, TypeError):
            raise CaptureSessionConflict("INCIDENT_DOCUMENT_HISTORY_INVALID") from None
        if not history or len(history) > 1000:
            raise CaptureSessionConflict("INCIDENT_DOCUMENT_HISTORY_INVALID")
        return session, history

    @staticmethod
    def sessions_read_session(conn, actor, session_id):
        return CaptureSessionStore._read(conn, actor, session_id)

    @staticmethod
    def _require_actor(session, actor):
        if actor.actor_role == "owner":
            if actor.actor_id != session.owner_actor_id:
                raise CaptureAuthorizationError("DOCUMENT_OWNER_REQUIRED")
        elif actor.actor_role in ("operator", "supervisor"):
            if actor.actor_id != session.created_by:
                raise CaptureAuthorizationError("CAPTURE_AUTHORITY_DENIED")
        else:
            raise CaptureAuthorizationError("INCIDENT_DOCUMENT_AUTHORITY_DENIED")

    @staticmethod
    def _active_capture_consent(history, session):
        consents = [(a, p) for k, a, p, _ in history if k == "CONSENT_RECORDED"]
        if not consents:
            return False
        actor, payload = consents[-1]
        return (
            actor == session.owner_actor_id
            and type(payload) is dict
            and payload.get("accepted") is True
            and payload.get("owner_actor_id") == session.owner_actor_id
            and payload.get("scope") == "capture_review"
        )

    @staticmethod
    def _active_document_consent(history, session, document_type):
        capture_consent_positions = [
            index for index, event in enumerate(history)
            if event[0] == "CONSENT_RECORDED"
        ]
        if not capture_consent_positions:
            return False
        latest_capture_consent = capture_consent_positions[-1]
        document_consents = [
            (index, actor, payload)
            for index, (kind, actor, payload, _) in enumerate(history)
            if kind == "INCIDENT_DOCUMENT_CONSENT_RECORDED"
            and type(payload) is dict and payload.get("document_type") == document_type
        ]
        if not document_consents or document_consents[-1][0] <= latest_capture_consent:
            return False
        _, actor, payload = document_consents[-1]
        return (
            IncidentDocumentService._active_capture_consent(history, session)
            and actor == session.owner_actor_id
            and payload.get("owner_actor_id") == session.owner_actor_id
            and payload.get("accepted") is True
            and payload.get("scope") == "incident_document:" + document_type
        )

    @staticmethod
    def _append(conn, actor, session_id, history, *, event_id, kind, reason, payload):
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        status = conn.execute(
            "SELECT faos.append_event(%s::uuid,%s::text,%s::text,%s::bigint,%s::text,%s::text,%s::text,%s::text,%s::text,%s::text)",
            (actor.tenant_id, session_id, event_id, len(history) + 1, kind,
             actor.actor_id, datetime.now(timezone.utc).isoformat(), reason,
             canonical, EVENT_SCHEMA_VERSION),
        ).fetchone()[0]
        if status != "ACCEPTED":
            raise CaptureSessionConflict("INCIDENT_DOCUMENT_EVENT_NOT_ACCEPTED")

    def record_consent(self, authorization, session_id, *, request_id, document_type, accepted,
                       disclosure_version=None, disclosure_sha256=None):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        request_id = self._uuid(request_id, "INVALID_REQUEST_ID")
        if document_type not in DOCUMENT_TYPES or type(accepted) is not bool:
            raise ValueError("INVALID_INCIDENT_DOCUMENT_CONSENT")
        disclosure, expected_disclosure_sha256 = load_incident_document_disclosure()
        if accepted and (
            disclosure_version != disclosure["disclosure_version"]
            or disclosure_sha256 != expected_disclosure_sha256
        ):
            raise CaptureSessionConflict("INCIDENT_DOCUMENT_DISCLOSURE_BINDING_MISMATCH")
        # Withdrawal must remain possible even when the client has stale or
        # unavailable disclosure state; the server records its current version.
        disclosure_version = disclosure["disclosure_version"]
        disclosure_sha256 = expected_disclosure_sha256
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            if actor.actor_role != "owner" or actor.actor_id != session.owner_actor_id:
                raise CaptureAuthorizationError("DOCUMENT_OWNER_CONSENT_REQUIRED")
            if not self._active_capture_consent(history, session):
                raise CaptureSessionConflict("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            event_id = "incident-document-consent:" + request_id
            payload = {
                "accepted": accepted, "owner_actor_id": actor.actor_id,
                "document_type": document_type,
                "disclosure_version": disclosure_version,
                "disclosure_sha256": disclosure_sha256,
                "scope": "incident_document:" + document_type,
                "request_id": request_id,
            }
            prior = next((e for e in history if e[3] == event_id), None)
            if prior is not None:
                if prior[0] != "INCIDENT_DOCUMENT_CONSENT_RECORDED" or prior[1] != actor.actor_id or prior[2] != payload:
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                replayed = True
            else:
                self._append(
                    conn, actor, session_id, history, event_id=event_id,
                    kind="INCIDENT_DOCUMENT_CONSENT_RECORDED",
                    reason="owner recorded granular incident document processing consent",
                    payload=payload,
                )
                replayed = False
        return {
            "session_id": session_id, "document_type": document_type,
            "accepted": accepted, "scope": payload["scope"],
            "disclosure_version": disclosure_version,
            "disclosure_sha256": disclosure_sha256,
            "withdrawal_purges_live_encrypted_documents": not accepted,
            "replayed": replayed,
        }

    def _aad(self, tenant_id, session_id, document_id, document_type, side, source_sha, key_id=None):
        return "|".join((
            str(tenant_id), session_id, document_id, document_type, side,
            source_sha, key_id or self._key_id,
        )).encode("utf-8")

    def _confirmed_fields_digest(self, fields, key_id=None):
        key_id = key_id or self._key_id
        key = self._keys.get(key_id)
        if key is None:
            raise CaptureSessionConflict("DOCUMENT_IDEMPOTENCY_KEY_UNAVAILABLE")
        canonical = json.dumps(
            fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        derived = hmac.new(key, b"Claim2Car incident document field digest v1", hashlib.sha256).digest()
        return hmac.new(derived, canonical, hashlib.sha256).hexdigest()

    def _encrypt(self, data, aad):
        nonce = os.urandom(12)
        return nonce, self._cipher.encrypt(nonce, data, aad)

    def _decrypt(self, nonce, ciphertext, aad, key_id=None):
        try:
            cipher = self._ciphers[key_id or self._key_id]
            return cipher.decrypt(bytes(nonce), bytes(ciphertext), aad)
        except Exception:
            raise CaptureSessionConflict("DOCUMENT_ENCRYPTION_INTEGRITY_FAILURE") from None

    def capture_document(self, authorization, session_id, *, request_id, document_type,
                         side, raw, mime_type):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        request_id = self._uuid(request_id, "INVALID_REQUEST_ID")
        if document_type not in DOCUMENT_TYPES or side not in DOCUMENT_SIDES:
            raise ValueError("INVALID_DOCUMENT_CLASSIFICATION")
        if type(raw) is not bytes or not raw or len(raw) > MAX_DOCUMENT_BYTES:
            raise ValueError("DOCUMENT_SIZE_INVALID")
        validate_document_image(raw, mime_type)
        source_sha = hashlib.sha256(raw).hexdigest()
        document_id = str(uuid5(UUID(session_id), "incident-document:" + request_id))

        # Authorize before the OCR network call, then re-authorize and re-check
        # consent in the write transaction so a concurrent withdrawal wins.
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_actor(session, actor)
            if not self._active_capture_consent(history, session):
                raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            if not self._active_document_consent(history, session, document_type):
                raise CaptureAuthorizationError("ACTIVE_DOCUMENT_PROCESSING_CONSENT_REQUIRED")
            if actor.actor_role in ("operator", "supervisor") and session.created_by != actor.actor_id:
                raise CaptureAuthorizationError("CAPTURE_AUTHORITY_DENIED")

        try:
            extraction = self.ocr.process(
                raw=raw, mime_type=mime_type, document_id=document_id,
                session_id=session_id, document_type=document_type, side=side,
            )
            extraction["suggested_fields"] = suggest_labeled_fields(
                document_type, extraction["text_blocks"]
            )
            ocr_status, ocr_engine = "OCR_COMPLETED", "PaddleOCR"
            engine_version = extraction["engine_version"]
        except DocumentOcrUnavailable:
            extraction = {
                "status": "OCR_UNAVAILABLE", "text_blocks": [],
                "identity_verification_status": "NOT_PERFORMED",
                "document_authenticity_status": "NOT_ESTABLISHED",
                "human_review_required": True,
            }
            ocr_status, ocr_engine, engine_version = "OCR_UNAVAILABLE", "NONE", None

        aad = self._aad(actor.tenant_id, session_id, document_id, document_type, side, source_sha)
        source_nonce, source_ciphertext = self._encrypt(raw, aad + b"|source")
        extraction_nonce, extraction_ciphertext = self._encrypt(
            json.dumps({"ocr": extraction, "confirmed_fields": {}}, ensure_ascii=False,
                       sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8"),
            aad + b"|extraction",
        )
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_actor(session, actor)
            if not self._active_capture_consent(history, session):
                raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            if not self._active_document_consent(history, session, document_type):
                raise CaptureAuthorizationError("ACTIVE_DOCUMENT_PROCESSING_CONSENT_REQUIRED")
            existing = conn.execute(
                "SELECT document_id,source_sha256,document_type,side FROM faos.claim_case_documents "
                "WHERE tenant_id=%s AND session_id=%s AND request_id=%s",
                (actor.tenant_id, session_id, request_id),
            ).fetchone()
            if existing:
                if (str(existing[0]) != document_id or existing[1] != source_sha
                        or existing[2] != document_type or existing[3] != side):
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                return {"document_id": document_id, "source_sha256": source_sha,
                        "document_type": document_type, "side": side,
                        "ocr_status": "REPLAYED", "replayed": True}
            conn.execute(
                """INSERT INTO faos.claim_case_documents(
                    tenant_id,session_id,claim_id,document_id,request_id,owner_actor_id,
                    document_type,side,mime_type,source_sha256,source_byte_length,
                    source_nonce,source_ciphertext,extraction_nonce,extraction_ciphertext,
                    encryption_key_id,ocr_engine,ocr_engine_version,ocr_status
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (actor.tenant_id, session_id, session.claim_id, document_id, request_id,
                 session.owner_actor_id, document_type, side, mime_type, source_sha,
                 len(raw), source_nonce, source_ciphertext, extraction_nonce,
                 extraction_ciphertext, self._key_id, ocr_engine, engine_version, ocr_status),
            )
            self._append(
                conn, actor, session_id, history,
                event_id="incident-document-captured:" + request_id,
                kind="INCIDENT_DOCUMENT_CAPTURED",
                reason="encrypted incident document source registered",
                payload={"document_id": document_id, "request_id": request_id,
                         "document_type": document_type, "side": side,
                         "source_sha256": source_sha, "source_byte_length": len(raw),
                         "mime_type": mime_type, "encryption_key_id": self._key_id,
                         "ocr_status": ocr_status},
            )
            if ocr_status == "OCR_COMPLETED":
                self._append(
                    conn, actor, session_id, history + [("INCIDENT_DOCUMENT_CAPTURED", actor.actor_id, {}, "")],
                    event_id="incident-document-ocr:" + request_id,
                    kind="INCIDENT_DOCUMENT_OCR_COMPLETED",
                    reason="private OCR completed; extraction remains encrypted and human review required",
                    payload={"document_id": document_id, "request_id": request_id,
                             "source_sha256": source_sha, "engine": ocr_engine,
                             "engine_version": engine_version,
                             "field_extraction_status": "TEXT_BLOCKS_ONLY",
                             "identity_verification_status": "NOT_PERFORMED"},
                )
        return {
            "document_id": document_id, "session_id": session_id,
            "document_type": document_type, "side": side,
            "source_sha256": source_sha, "source_byte_length": len(raw),
            "ocr_status": ocr_status, "review_status": "PENDING_HUMAN_REVIEW",
            "persisted_encrypted": True, "replayed": False,
        }

    def list_documents(self, authorization, session_id):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_actor(session, actor)
            if not self._active_capture_consent(history, session):
                raise CaptureSessionNotFound("INCIDENT_DOCUMENTS_NOT_FOUND")
            rows = conn.execute(
                """SELECT document_id,document_type,side,mime_type,source_sha256,
                          source_byte_length,ocr_status,review_status,created_at,reviewed_at
                     FROM faos.claim_case_documents
                    WHERE tenant_id=%s AND session_id=%s AND owner_actor_id=%s
                    ORDER BY created_at,document_id""",
                (actor.tenant_id, session_id, session.owner_actor_id),
            ).fetchall()
            return {"session_id": session_id, "documents": [
                {"document_id": str(r[0]), "document_type": r[1], "side": r[2],
                 "mime_type": r[3], "source_sha256": r[4], "source_byte_length": r[5],
                 "ocr_status": r[6], "review_status": r[7],
                 "created_at": r[8].astimezone(timezone.utc).isoformat(),
                 "reviewed_at": r[9].astimezone(timezone.utc).isoformat() if r[9] else None}
                for r in rows
            ]}

    def get_document(self, authorization, session_id, document_id):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        document_id = self._uuid(document_id, "INVALID_DOCUMENT_ID")
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_actor(session, actor)
            if not self._active_capture_consent(history, session):
                raise CaptureSessionNotFound("INCIDENT_DOCUMENT_NOT_FOUND")
            row = conn.execute(
                """SELECT document_type,side,mime_type,source_sha256,source_byte_length,
                          source_nonce,source_ciphertext,extraction_nonce,extraction_ciphertext,
                          encryption_key_id,ocr_status,review_status
                     FROM faos.claim_case_documents
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s
                      AND owner_actor_id=%s""",
                (actor.tenant_id, session_id, document_id, session.owner_actor_id),
            ).fetchone()
            if row is None:
                raise CaptureSessionNotFound("INCIDENT_DOCUMENT_NOT_FOUND")
            doc_type, side, mime, source_sha, length, source_nonce, source_ciphertext, extraction_nonce, extraction_ciphertext, key_id, ocr_status, review_status = row
            if key_id not in self._ciphers:
                raise CaptureSessionConflict("DOCUMENT_ENCRYPTION_KEY_VERSION_UNAVAILABLE")
            aad = self._aad(actor.tenant_id, session_id, document_id, doc_type, side, source_sha, key_id)
            # Decrypt and verify the source bytes before exposing derived content.
            source = self._decrypt(source_nonce, source_ciphertext, aad + b"|source", key_id)
            if len(source) != length or hashlib.sha256(source).hexdigest() != source_sha:
                raise CaptureSessionConflict("DOCUMENT_SOURCE_INTEGRITY_FAILURE")
            extraction = json.loads(self._decrypt(
                extraction_nonce, extraction_ciphertext, aad + b"|extraction", key_id
            ).decode("utf-8"))
            return {
                "document_id": document_id, "session_id": session_id,
                "document_type": doc_type, "side": side, "mime_type": mime,
                "source_sha256": source_sha, "source_byte_length": length,
                "ocr_status": ocr_status, "review_status": review_status,
                "ocr": extraction.get("ocr", {}),
                "confirmed_fields": extraction.get("confirmed_fields", {}),
                "identity_verification_status": "NOT_PERFORMED",
                "document_authenticity_status": "NOT_ESTABLISHED",
                "human_review_required": True,
            }

    def retry_ocr(self, authorization, session_id, document_id, *, request_id):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        document_id = self._uuid(document_id, "INVALID_DOCUMENT_ID")
        request_id = self._uuid(request_id, "INVALID_REQUEST_ID")
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_actor(session, actor)
            row = conn.execute(
                """SELECT document_type,side,mime_type,source_sha256,source_byte_length,
                          source_nonce,source_ciphertext,encryption_key_id,ocr_status,
                          review_status,reviewed_by,reviewed_at
                     FROM faos.claim_case_documents
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s
                      AND owner_actor_id=%s FOR UPDATE""",
                (actor.tenant_id, session_id, document_id, session.owner_actor_id),
            ).fetchone()
            if row is None:
                raise CaptureSessionNotFound("INCIDENT_DOCUMENT_NOT_FOUND")
            (doc_type, side, mime, source_sha, length, nonce, ciphertext, key_id,
             old_status, review_status, reviewed_by, reviewed_at) = row
            if not self._active_capture_consent(history, session):
                raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            if not self._active_document_consent(history, session, doc_type):
                raise CaptureAuthorizationError("ACTIVE_DOCUMENT_PROCESSING_CONSENT_REQUIRED")
            if old_status == "OCR_COMPLETED":
                return {"document_id": document_id, "ocr_status": "OCR_COMPLETED",
                        "already_completed": True, "replayed": True}
            if key_id not in self._ciphers:
                raise CaptureSessionConflict("DOCUMENT_ENCRYPTION_KEY_VERSION_UNAVAILABLE")
            aad_old = self._aad(actor.tenant_id, session_id, document_id, doc_type, side, source_sha, key_id)
            source = self._decrypt(nonce, ciphertext, aad_old + b"|source", key_id)
            if len(source) != length or hashlib.sha256(source).hexdigest() != source_sha:
                raise CaptureSessionConflict("DOCUMENT_SOURCE_INTEGRITY_FAILURE")
            retry_event_id = "incident-document-ocr-retry:" + request_id
            retry_failure_event_id = "incident-document-ocr-retry-failed:" + request_id
            prior_failure = next((event for event in history if event[3] == retry_failure_event_id), None)
            if prior_failure is not None:
                if (prior_failure[0] != "INCIDENT_DOCUMENT_OCR_RETRY_FAILED"
                        or prior_failure[1] != actor.actor_id
                        or prior_failure[2].get("document_id") != document_id
                        or prior_failure[2].get("source_sha256") != source_sha):
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                return {"document_id": document_id, "ocr_status": "OCR_UNAVAILABLE", "replayed": True}
            prior = next((event for event in history if event[3] == retry_event_id), None)
            if prior is not None:
                if (prior[0] != "INCIDENT_DOCUMENT_OCR_COMPLETED" or prior[1] != actor.actor_id
                        or prior[2].get("document_id") != document_id
                        or prior[2].get("source_sha256") != source_sha):
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                return {"document_id": document_id, "ocr_status": "OCR_COMPLETED", "replayed": True}
        try:
            extraction = self.ocr.process(
                raw=source, mime_type=mime, document_id=document_id,
                session_id=session_id, document_type=doc_type, side=side,
            )
            extraction["suggested_fields"] = suggest_labeled_fields(
                doc_type, extraction["text_blocks"]
            )
        except DocumentOcrUnavailable as error:
            with self.sessions._authorized(authorization) as (conn, actor):
                session, history = self._history(conn, actor, session_id)
                self._require_actor(session, actor)
                if not self._active_capture_consent(history, session):
                    raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
                if not self._active_document_consent(history, session, doc_type):
                    raise CaptureAuthorizationError("ACTIVE_DOCUMENT_PROCESSING_CONSENT_REQUIRED")
                current = conn.execute(
                    "SELECT source_sha256 FROM faos.claim_case_documents "
                    "WHERE tenant_id=%s AND session_id=%s AND document_id=%s",
                    (actor.tenant_id, session_id, document_id),
                ).fetchone()
                if current is None or current[0] != source_sha:
                    raise CaptureSessionConflict("DOCUMENT_SOURCE_CHANGED_DURING_OCR")
                failure_event_id = "incident-document-ocr-retry-failed:" + request_id
                self._append(
                    conn, actor, session_id, history,
                    event_id=failure_event_id, kind="INCIDENT_DOCUMENT_OCR_RETRY_FAILED",
                    reason="private OCR retry failed; encrypted original retained for a later retry",
                    payload={"document_id": document_id, "request_id": request_id,
                             "source_sha256": source_sha,
                             "failure_code": str(error)[:96]},
                )
            return {"document_id": document_id, "ocr_status": "OCR_UNAVAILABLE", "replayed": False}

        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_actor(session, actor)
            if not self._active_capture_consent(history, session):
                raise CaptureAuthorizationError("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            if not self._active_document_consent(history, session, doc_type):
                raise CaptureAuthorizationError("ACTIVE_DOCUMENT_PROCESSING_CONSENT_REQUIRED")
            current = conn.execute(
                """SELECT source_sha256,ocr_status,extraction_nonce,extraction_ciphertext,
                          encryption_key_id,review_status,reviewed_by,reviewed_at
                     FROM faos.claim_case_documents
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s FOR UPDATE""",
                (actor.tenant_id, session_id, document_id),
            ).fetchone()
            if current is None or current[0] != source_sha:
                raise CaptureSessionConflict("DOCUMENT_SOURCE_CHANGED_DURING_OCR")
            if current[1] == "OCR_COMPLETED":
                return {"document_id": document_id, "ocr_status": "OCR_COMPLETED", "replayed": True}
            current_key_id, current_review_status, current_reviewed_by, current_reviewed_at = current[4:8]
            if current_key_id not in self._ciphers:
                raise CaptureSessionConflict("DOCUMENT_ENCRYPTION_KEY_VERSION_UNAVAILABLE")
            aad_current = self._aad(
                actor.tenant_id, session_id, document_id, doc_type, side,
                source_sha, current_key_id,
            )
            prior_extraction = json.loads(self._decrypt(
                current[2], current[3], aad_current + b"|extraction", current_key_id
            ).decode("utf-8"))
            # New OCR output has not been reviewed. Preserve the operator's
            # prior confirmed values, but demote the document back to pending
            # review so the new OCR text cannot inherit an old approval.
            extraction["confirmed_fields"] = prior_extraction.get("confirmed_fields", {})
            prior_review = prior_extraction.get("human_review") or prior_extraction.get("prior_human_review")
            if prior_review:
                extraction["prior_human_review"] = prior_review
            extraction.pop("human_review", None)
            extraction["human_review_required"] = True
            current_review_status = "PENDING_HUMAN_REVIEW"
            current_reviewed_by = None
            current_reviewed_at = None
            aad_new = self._aad(actor.tenant_id, session_id, document_id, doc_type, side, source_sha, self._key_id)
            source_nonce, source_ciphertext = self._encrypt(source, aad_new + b"|source")
            extraction_nonce, extraction_ciphertext = self._encrypt(
                json.dumps(extraction, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), allow_nan=False).encode("utf-8"),
                aad_new + b"|extraction",
            )
            conn.execute(
                """UPDATE faos.claim_case_documents
                      SET source_nonce=%s,source_ciphertext=%s,
                          extraction_nonce=%s,extraction_ciphertext=%s,
                          encryption_key_id=%s,ocr_engine='PaddleOCR',
                          ocr_engine_version=%s,ocr_status='OCR_COMPLETED',
                          review_status=%s,reviewed_by=%s,reviewed_at=%s,
                          updated_at=clock_timestamp()
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s""",
                (source_nonce, source_ciphertext, extraction_nonce, extraction_ciphertext,
                 self._key_id, extraction["engine_version"], current_review_status,
                 current_reviewed_by, current_reviewed_at, actor.tenant_id, session_id, document_id),
            )
            self._append(
                conn, actor, session_id, history,
                event_id=retry_event_id, kind="INCIDENT_DOCUMENT_OCR_COMPLETED",
                reason="private OCR retry completed; prior confirmed values preserved and renewed human review required",
                payload={"document_id": document_id, "request_id": request_id,
                         "source_sha256": source_sha, "engine": "PaddleOCR",
                         "engine_version": extraction["engine_version"],
                         "field_extraction_status": "TEXT_BLOCKS_ONLY",
                         "identity_verification_status": "NOT_PERFORMED",
                         "retry": True},
            )
        return {"document_id": document_id, "ocr_status": "OCR_COMPLETED",
                "review_status": current_review_status, "replayed": False}

    def get_document_source(self, authorization, session_id, document_id):
        """Return the verified original image only to an authorized case actor."""
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        document_id = self._uuid(document_id, "INVALID_DOCUMENT_ID")
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_actor(session, actor)
            if not self._active_capture_consent(history, session):
                raise CaptureSessionNotFound("INCIDENT_DOCUMENT_NOT_FOUND")
            row = conn.execute(
                """SELECT document_type,side,mime_type,source_sha256,source_byte_length,
                          source_nonce,source_ciphertext,encryption_key_id
                     FROM faos.claim_case_documents
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s
                      AND owner_actor_id=%s""",
                (actor.tenant_id, session_id, document_id, session.owner_actor_id),
            ).fetchone()
            if row is None:
                raise CaptureSessionNotFound("INCIDENT_DOCUMENT_NOT_FOUND")
            doc_type, side, mime, source_sha, length, nonce, ciphertext, key_id = row
            if key_id not in self._ciphers:
                raise CaptureSessionConflict("DOCUMENT_ENCRYPTION_KEY_VERSION_UNAVAILABLE")
            aad = self._aad(actor.tenant_id, session_id, document_id, doc_type, side, source_sha, key_id)
            source = self._decrypt(nonce, ciphertext, aad + b"|source", key_id)
            if len(source) != length or hashlib.sha256(source).hexdigest() != source_sha:
                raise CaptureSessionConflict("DOCUMENT_SOURCE_INTEGRITY_FAILURE")
            return mime, source, source_sha

    def review_document(self, authorization, session_id, document_id, *, request_id, confirmed_fields):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        document_id = self._uuid(document_id, "INVALID_DOCUMENT_ID")
        request_id = self._uuid(request_id, "INVALID_REQUEST_ID")
        if (type(confirmed_fields) is not dict or len(confirmed_fields) > 32
                or any(not isinstance(k, str)
                       or not isinstance(v, str) or len(v) > 512 or not v.isprintable()
                       for k, v in confirmed_fields.items())):
            raise ValueError("INVALID_CONFIRMED_DOCUMENT_FIELDS")
        with self.sessions._authorized(authorization) as (conn, actor):
            session, history = self._history(conn, actor, session_id)
            self._require_actor(session, actor)
            if not self._active_capture_consent(history, session):
                raise CaptureSessionConflict("ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED")
            row = conn.execute(
                """SELECT document_type,side,source_sha256,extraction_nonce,
                          extraction_ciphertext,encryption_key_id
                     FROM faos.claim_case_documents
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s
                      AND owner_actor_id=%s FOR UPDATE""",
                (actor.tenant_id, session_id, document_id, session.owner_actor_id),
            ).fetchone()
            if row is None:
                raise CaptureSessionNotFound("INCIDENT_DOCUMENT_NOT_FOUND")
            doc_type, side, source_sha, old_nonce, old_ciphertext, key_id = row
            if any(field_name not in CONFIRMABLE_FIELDS[doc_type] for field_name in confirmed_fields):
                raise ValueError("UNSUPPORTED_CONFIRMED_DOCUMENT_FIELD")
            if not self._active_document_consent(history, session, doc_type):
                raise CaptureAuthorizationError("ACTIVE_DOCUMENT_PROCESSING_CONSENT_REQUIRED")
            if key_id not in self._ciphers:
                raise CaptureSessionConflict("DOCUMENT_ENCRYPTION_KEY_VERSION_UNAVAILABLE")
            aad_old = self._aad(actor.tenant_id, session_id, document_id, doc_type, side, source_sha, key_id)
            prior_event_id = "incident-document-reviewed:" + request_id
            prior = next((event for event in history if event[3] == prior_event_id), None)
            if prior is not None:
                prior_key_id = prior[2].get("field_digest_key_id")
                if (prior[0] != "INCIDENT_DOCUMENT_REVIEWED" or prior[1] != actor.actor_id
                        or prior[2].get("confirmed_fields_hmac")
                           != self._confirmed_fields_digest(confirmed_fields, prior_key_id)):
                    raise CaptureSessionConflict("IDEMPOTENCY_CONFLICT")
                return {"document_id": document_id, "review_status": "HUMAN_REVIEWED",
                        "confirmed_field_count": len(confirmed_fields),
                        "confirmed_field_names": sorted(confirmed_fields), "replayed": True}
            extraction = json.loads(self._decrypt(
                old_nonce, old_ciphertext, aad_old + b"|extraction", key_id
            ).decode("utf-8"))
            source_row = conn.execute(
                """SELECT source_nonce,source_ciphertext,source_byte_length
                     FROM faos.claim_case_documents
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s FOR UPDATE""",
                (actor.tenant_id, session_id, document_id),
            ).fetchone()
            source = self._decrypt(source_row[0], source_row[1], aad_old + b"|source", key_id)
            if len(source) != source_row[2] or hashlib.sha256(source).hexdigest() != source_sha:
                raise CaptureSessionConflict("DOCUMENT_SOURCE_INTEGRITY_FAILURE")
            aad_new = self._aad(actor.tenant_id, session_id, document_id, doc_type, side, source_sha, self._key_id)
            source_nonce, source_ciphertext = self._encrypt(source, aad_new + b"|source")
            extraction["confirmed_fields"] = confirmed_fields
            extraction.pop("prior_human_review", None)
            extraction["human_review"] = {
                "reviewed_by": actor.actor_id,
                "reviewed_at": datetime.now(timezone.utc).isoformat(),
                "method": "AUTHORIZED_ACTOR_CONFIRMED",
            }
            new_nonce, new_ciphertext = self._encrypt(
                json.dumps(extraction, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), allow_nan=False).encode("utf-8"),
                aad_new + b"|extraction",
            )
            conn.execute(
                """UPDATE faos.claim_case_documents
                      SET source_nonce=%s,source_ciphertext=%s,
                          extraction_nonce=%s,extraction_ciphertext=%s,encryption_key_id=%s,
                          review_status='HUMAN_REVIEWED',reviewed_by=%s,
                          reviewed_at=clock_timestamp(),updated_at=clock_timestamp()
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s""",
                (source_nonce, source_ciphertext, new_nonce, new_ciphertext, self._key_id,
                 actor.actor_id, actor.tenant_id, session_id, document_id),
            )
            # The append-only journal stores only a keyed digest, never field
            # values. The digest is also the idempotency proof used on replay.
            confirmed_fields_hmac = self._confirmed_fields_digest(confirmed_fields)
            self._append(
                conn, actor, session_id, history,
                event_id="incident-document-reviewed:" + request_id,
                kind="INCIDENT_DOCUMENT_REVIEWED",
                reason="human-confirmed incident document fields recorded encrypted",
                payload={"document_id": document_id, "request_id": request_id,
                         "document_type": doc_type, "source_sha256": source_sha,
                         "field_names": sorted(confirmed_fields),
                         "field_digest_key_id": self._key_id,
                         "confirmed_fields_hmac": confirmed_fields_hmac,
                         "review_status": "HUMAN_REVIEWED"},
            )
            return {"document_id": document_id, "review_status": "HUMAN_REVIEWED",
                    "confirmed_field_count": len(confirmed_fields),
                    "confirmed_field_names": sorted(confirmed_fields)}
