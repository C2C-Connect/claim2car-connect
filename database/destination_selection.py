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
                if code == "REVIEWER_RECORDED_REVIEW_REQUIRED":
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

    def owner_directory(self, authorization, claim_id):
        claim_id = self._uuid(claim_id, "INVALID_CLAIM_CASE_ID")
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role != "owner":
                raise CaptureAuthorizationError("OWNER_IDENTITY_REQUIRED")
            claim = conn.execute(
                "SELECT claim_id,capture_session_id,owner_actor_id FROM faos.claim_cases "
                "WHERE tenant_id=%s AND claim_id=%s AND owner_actor_id=%s",
                (actor.tenant_id, claim_id, actor.actor_id),
            ).fetchone()
            if claim is None:
                raise DestinationNotFound("OWNER_CLAIM_BINDING_NOT_FOUND")
            assessment = conn.execute(
                "SELECT assessment_id,category,confidence,rationale,limitations,assessment_version,"
                "evidence_manifest_digest,reviewed_by,reviewed_at FROM faos.destination_assessments "
                "WHERE tenant_id=%s AND claim_id=%s ORDER BY reviewed_at DESC LIMIT 1",
                (actor.tenant_id, claim_id),
            ).fetchone()
            if assessment is None:
                raise DestinationConflict("REVIEWER_ASSESSMENT_NOT_AVAILABLE")
            category = ("DEALERSHIP" if assessment[1] == "TOTAL_LOSS_LIKELY" else
                        "REPAIR_SHOP" if assessment[1] == "REPAIR_LIKELY" else None)
            rows = []
            if category is not None:
                rows = conn.execute(
                    "SELECT partner_id,display_name,category,city,region,postal_code "
                    "FROM faos.destination_partners WHERE tenant_id=%s AND category=%s "
                    "AND verified AND active ORDER BY lower(display_name),partner_id",
                    (actor.tenant_id, category),
                ).fetchall()
            return {
                "claim_id": str(claim[0]), "session_id": claim[1],
                "assessment": {
                    "assessment_id": str(assessment[0]), "category": assessment[1],
                    "confidence": float(assessment[2]), "rationale": assessment[3],
                    "limitations": assessment[4], "assessment_version": assessment[5],
                    "evidence_manifest_digest": assessment[6], "reviewed_by": assessment[7],
                    "reviewed_at": assessment[8].isoformat(),
                    "is_preliminary": True,
                },
                "partners": [{
                    "partner_id": str(row[0]), "name": row[1], "category": row[2],
                    "city": row[3], "region": row[4], "postal_code": row[5],
                } for row in rows],
                "tow_to_home_available": True,
            }

    def record_owner_choice(self, authorization, *, claim_id, assessment_id, selection_id,
                            request_id, destination_kind, partner_id, terms_version,
                            terms_sha256, home_ciphertext=None, home_nonce=None,
                            home_key_version=None):
        claim_id = self._uuid(claim_id, "INVALID_CLAIM_CASE_ID")
        assessment_id = self._uuid(assessment_id, "INVALID_ASSESSMENT_ID")
        selection_id = self._uuid(selection_id, "INVALID_SELECTION_ID")
        request_id = self._uuid(request_id, "INVALID_REQUEST_ID")
        partner_id = self._uuid(partner_id, "INVALID_PARTNER_ID") if partner_id else None
        if destination_kind not in ("PARTNER", "TOW_TO_HOME"):
            raise ValueError("INVALID_DESTINATION_KIND")
        with self.sessions._authorized(authorization) as (conn, actor):
            if actor.actor_role != "owner":
                raise CaptureAuthorizationError("OWNER_IDENTITY_REQUIRED")
            claim = conn.execute(
                "SELECT capture_session_id FROM faos.claim_cases WHERE tenant_id=%s "
                "AND claim_id=%s AND owner_actor_id=%s",
                (actor.tenant_id, claim_id, actor.actor_id),
            ).fetchone()
            if claim is None:
                raise CaptureAuthorizationError("OWNER_CLAIM_BINDING_REQUIRED")
            try:
                outcome = conn.execute(
                    "SELECT faos.record_owner_destination_selection("
                    "%s::uuid,%s::uuid,%s::uuid,%s::text,%s::uuid,%s::text,%s::text,%s::uuid,"
                    "%s::text,%s::text,%s::uuid,%s::bytea,%s::bytea,%s::text)",
                    (actor.tenant_id, selection_id, claim_id, claim[0], assessment_id,
                     actor.actor_id, destination_kind, partner_id, terms_version, terms_sha256,
                     request_id, home_ciphertext, home_nonce, home_key_version),
                ).fetchone()[0]
            except psycopg.errors.RaiseException as error:
                code = error.diag.message_primary
                if code in ("OWNER_CLAIM_BINDING_REQUIRED",):
                    raise CaptureAuthorizationError(code) from None
                if code in ("SEALED_INTAKE_REQUIRED", "CURRENT_REVIEWER_ASSESSMENT_REQUIRED",
                            "PARTNER_NOT_ELIGIBLE_FOR_ASSESSMENT", "ENCRYPTED_HOME_DESTINATION_REQUIRED"):
                    raise DestinationConflict(code) from None
                raise
            if outcome not in ("ACCEPTED", "DUPLICATE"):
                raise DestinationConflict("DESTINATION_SELECTION_CONFLICT")
            row = conn.execute(
                "SELECT selection_id,claim_id,session_id,assessment_id,owner_actor_id,"
                "destination_kind,partner_id,terms_version,terms_sha256,selected_at "
                "FROM faos.owner_destination_selections WHERE tenant_id=%s AND claim_id=%s",
                (actor.tenant_id, claim_id),
            ).fetchone()
            if row is None or str(row[0]) != selection_id and outcome == "ACCEPTED":
                raise DestinationConflict("DESTINATION_SELECTION_READBACK_FAILED")
            return {
                "selection_id": str(row[0]), "claim_id": str(row[1]), "session_id": row[2],
                "assessment_id": str(row[3]), "owner_actor_id": row[4],
                "destination_kind": row[5], "partner_id": str(row[6]) if row[6] else None,
                "terms_version": row[7], "terms_sha256": row[8],
                "selected_at": row[9].isoformat(), "created": outcome == "ACCEPTED",
            }
