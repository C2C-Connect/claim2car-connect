"""Persistent owner-directed destination operations on the PostgreSQL authority DB."""
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID
import psycopg

from database.capture_sessions import CaptureAuthorizationError, CaptureSessionStore


class DestinationNotFound(LookupError):
    pass


class DestinationConflict(ValueError):
    pass


@dataclass(frozen=True)
class PreliminaryAssessment:
    assessment_id: str
    claim_id: str
    session_id: str
    category: str
    confidence: float
    rationale: str
    limitations: str
    assessment_version: str
    evidence_manifest_digest: str
    reviewed_by: str
    reviewed_at: str


class DestinationSelectionStore:
    def __init__(self, sessions: CaptureSessionStore):
        if not callable(getattr(sessions, "_authorized", None)) or not callable(getattr(sessions, "_read", None)):
            raise ValueError("INVALID_DESTINATION_STORE_CONFIGURATION")
        self.sessions = sessions

    @staticmethod
    def _uuid(value, code):
        try:
            return str(UUID(str(value)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError(code) from None

    def record_assessment(self, authorization, session_id, *, assessment_id, category,
                          confidence, rationale, limitations, assessment_version):
        session_id = self._uuid(session_id, "INVALID_CAPTURE_SESSION_ID")
        assessment_id = self._uuid(assessment_id, "INVALID_ASSESSMENT_ID")
        if category not in ("TOTAL_LOSS_LIKELY", "REPAIR_LIKELY", "INDETERMINATE"):
            raise ValueError("INVALID_PRELIMINARY_ASSESSMENT_CATEGORY")
        if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
            raise ValueError("INVALID_ASSESSMENT_CONFIDENCE")
        if not isinstance(rationale, str) or not 8 <= len(rationale.strip()) <= 2000:
            raise ValueError("ASSESSMENT_RATIONALE_REQUIRED")
        if not isinstance(limitations, str) or not 8 <= len(limitations.strip()) <= 2000:
            raise ValueError("ASSESSMENT_LIMITATIONS_REQUIRED")
        if not isinstance(assessment_version, str) or not 1 <= len(assessment_version.strip()) <= 64:
            raise ValueError("ASSESSMENT_VERSION_REQUIRED")
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role not in ("reviewer", "supervisor"):
                raise CaptureAuthorizationError("REVIEWER_IDENTITY_REQUIRED")
            session = self.sessions._read(conn, actor, session_id)
            if session.scope != "persistent-claim-case" or not session.claim_id:
                raise DestinationConflict("PERSISTENT_CLAIM_CASE_REQUIRED")
            claim = conn.execute(
                "SELECT claim_id FROM faos.claim_cases WHERE tenant_id=%s AND claim_id=%s "
                "AND capture_session_id=%s",
                (actor.tenant_id, session.claim_id, session_id),
            ).fetchone()
            if claim is None:
                raise DestinationNotFound("CLAIM_CASE_NOT_FOUND")
            root = conn.execute(
                "SELECT r.manifest_digest FROM faos.manifest_roots r "
                "JOIN faos.completion_receipts c ON c.tenant_id=r.tenant_id "
                "AND c.session_id=r.session_id AND c.seal_event_id=r.seal_event_id "
                "WHERE r.tenant_id=%s AND r.session_id=%s "
                "ORDER BY c.recorded_at DESC LIMIT 1",
                (actor.tenant_id, session_id),
            ).fetchone()
            if root is None:
                raise DestinationConflict("SEALED_12_V1_INTAKE_REQUIRED")
            try:
                outcome = conn.execute(
                    "SELECT faos.record_destination_assessment("
                    "%s::uuid,%s::uuid,%s::uuid,%s::text,%s::text,%s::numeric,"
                    "%s::text,%s::text,%s::text,%s::text)",
                    (actor.tenant_id, assessment_id, session.claim_id, session_id, category,
                     confidence, rationale.strip(), limitations.strip(), assessment_version.strip(),
                     actor.actor_id),
                ).fetchone()[0]
                if outcome != "ACCEPTED":
                    raise DestinationConflict("DESTINATION_ASSESSMENT_NOT_ACCEPTED")
            except psycopg.errors.RaiseException as error:
                code = error.diag.message_primary
                if code in ("REVIEWER_RECORDED_REVIEW_REQUIRED", "REVIEWER_IDENTITY_REQUIRED",
                            "DATABASE_ACTOR_BINDING_REQUIRED"):
                    raise CaptureAuthorizationError(code) from None
                if code in ("SEALED_12_V1_INTAKE_REQUIRED", "DESTINATION_ASSESSMENT_ALREADY_RECORDED",
                            "DESTINATION_CLAIM_SESSION_MISMATCH"):
                    raise DestinationConflict(code) from None
                raise
            return PreliminaryAssessment(
                assessment_id, session.claim_id, session_id, category, float(confidence),
                rationale.strip(), limitations.strip(), assessment_version.strip(), root[0],
                actor.actor_id, datetime.now(timezone.utc).isoformat(),
            )

    def current_terms(self, authorization):
        with self.sessions._authorized(authorization) as (conn, _actor):
            try:
                row = conn.execute(
                    "SELECT terms_version,terms_sha256,terms_text "
                    "FROM faos.current_destination_terms()"
                ).fetchone()
            except psycopg.errors.RaiseException as error:
                if error.diag.message_primary == "DATABASE_ACTOR_BINDING_REQUIRED":
                    raise CaptureAuthorizationError("DATABASE_ACTOR_BINDING_REQUIRED") from None
                raise
            if row is None:
                raise DestinationConflict("DESTINATION_TERMS_UNAVAILABLE")
            return {"version": row[0], "sha256": row[1], "text": row[2]}

    def owner_directory(self, authorization, claim_id):
        claim_id = self._uuid(claim_id, "INVALID_CLAIM_CASE_ID")
        with self.sessions._authorized(authorization) as (conn, actor):
            try:
                result = conn.execute(
                    "SELECT faos.owner_destination_directory(%s::uuid,%s::uuid)",
                    (actor.tenant_id, claim_id),
                ).fetchone()[0]
            except psycopg.errors.RaiseException as error:
                code = error.diag.message_primary
                if code in ("OWNER_IDENTITY_REQUIRED", "DATABASE_ACTOR_BINDING_REQUIRED"):
                    raise CaptureAuthorizationError(code) from None
                if code == "REVIEWER_ASSESSMENT_NOT_AVAILABLE":
                    raise DestinationConflict(code) from None
                raise
            if result is None:
                raise DestinationNotFound("OWNER_CLAIM_BINDING_NOT_FOUND")
            return result

    def record_owner_choice(self, authorization, *, claim_id, assessment_id, selection_id,
                            request_id, destination_kind, partner_id, terms_version,
                            terms_sha256, accepted_terms, request_digest,
                            home_ciphertext=None, home_nonce=None, home_key_version=None):
        claim_id = self._uuid(claim_id, "INVALID_CLAIM_CASE_ID")
        assessment_id = self._uuid(assessment_id, "INVALID_ASSESSMENT_ID")
        selection_id = self._uuid(selection_id, "INVALID_SELECTION_ID")
        request_id = self._uuid(request_id, "INVALID_REQUEST_ID")
        partner_id = self._uuid(partner_id, "INVALID_PARTNER_ID") if partner_id else None
        if destination_kind not in ("PARTNER", "TOW_TO_HOME"):
            raise ValueError("INVALID_DESTINATION_KIND")
        if accepted_terms is not True:
            raise ValueError("DESTINATION_TERMS_ACCEPTANCE_REQUIRED")
        if (not isinstance(request_digest, str) or len(request_digest) != 64
                or any(char not in "0123456789abcdef" for char in request_digest)):
            raise ValueError("INVALID_DESTINATION_REQUEST_DIGEST")
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role != "owner":
                raise CaptureAuthorizationError("OWNER_IDENTITY_REQUIRED")
            try:
                claim_session = conn.execute(
                    "SELECT faos.owner_claim_session(%s::uuid,%s::uuid)",
                    (actor.tenant_id, claim_id),
                ).fetchone()[0]
                if claim_session is None:
                    raise CaptureAuthorizationError("OWNER_CLAIM_BINDING_REQUIRED")
                outcome = conn.execute(
                    "SELECT faos.record_owner_destination_selection("
                    "%s::uuid,%s::uuid,%s::uuid,%s::text,%s::uuid,%s::text,%s::text,%s::uuid,"
                    "%s::text,%s::text,%s::boolean,%s::uuid,%s::text,%s::bytea,%s::bytea,%s::text)",
                    (actor.tenant_id, selection_id, claim_id, claim_session, assessment_id,
                     actor.actor_id, destination_kind, partner_id, terms_version, terms_sha256,
                     accepted_terms, request_id, request_digest, home_ciphertext, home_nonce,
                     home_key_version),
                ).fetchone()[0]
            except psycopg.errors.RaiseException as error:
                code = error.diag.message_primary
                if code in ("OWNER_CLAIM_BINDING_REQUIRED", "OWNER_IDENTITY_REQUIRED",
                            "DATABASE_ACTOR_BINDING_REQUIRED"):
                    raise CaptureAuthorizationError(code) from None
                if code in ("SEALED_INTAKE_REQUIRED", "CURRENT_REVIEWER_ASSESSMENT_REQUIRED",
                            "PARTNER_NOT_ELIGIBLE_FOR_ASSESSMENT", "ENCRYPTED_HOME_DESTINATION_REQUIRED",
                            "DESTINATION_TERMS_STALE"):
                    raise DestinationConflict(code) from None
                raise
            if outcome not in ("ACCEPTED", "DUPLICATE"):
                raise DestinationConflict("DESTINATION_SELECTION_CONFLICT")
            row = conn.execute(
                "SELECT faos.owner_destination_selection_readback(%s::uuid,%s::uuid)",
                (actor.tenant_id, claim_id),
            ).fetchone()[0]
            if row is None or str(row["selection_id"]) != selection_id and outcome == "ACCEPTED":
                raise DestinationConflict("DESTINATION_SELECTION_READBACK_FAILED")
            row["created"] = outcome == "ACCEPTED"
            return row
