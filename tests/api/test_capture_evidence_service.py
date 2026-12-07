"""Database-event contract tests for consent and HMAC vehicle references."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import base64
import hashlib
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from psycopg.pq import TransactionStatus
from uuid import UUID

from app.artifact_storage import ArtifactStorageUnavailable, OriginalByteStore
from app.evidence_manifest import LEGACY_CANONICAL_SLOTS as CANONICAL_SLOTS
from app.capture_protocols import DEFAULT_CAPTURE_PROTOCOL, HISTORICAL_16_V1_CAPTURE_PROTOCOL, LEGACY_CAPTURE_PROTOCOL, resolve_capture_protocol
from database.capture_evidence import CaptureEvidenceService, OriginalArtifactDeletionPending, load_disclosure_contract
from database.evidence_spine import EvidenceSpineService
from database.capture_sessions import (
    CaptureAuthorizationError, CaptureSession, CaptureSessionConflict, CaptureSessionStore,
)


@dataclass(frozen=True)
class Actor:
    actor_id: str
    tenant_id: UUID
    actor_role: str


class Result:
    def __init__(self, one=None, many=None):
        self.one, self.many = one, many
    def fetchone(self): return self.one
    def fetchall(self): return self.many


class FakeConnection:
    def __init__(self, protocol_version=LEGACY_CAPTURE_PROTOCOL):
        payload = {"synthetic": True} if protocol_version == LEGACY_CAPTURE_PROTOCOL else {
            "capture_protocol_version": protocol_version, "synthetic": True,
        }
        self.rows = [(1, "SESSION_CREATED", "operator-1", json.dumps(payload), "capture-created")]
        self.appended = []
        self.owner_bindings = {}
        self.deletion_jobs = {}
        self.autocommit = True
        self.info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        self._lease_sequence = 0

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, sql, args=()):
        if "current_setting('faos.tenant_id'" in sql:
            return Result(one=(None,))
        if "set_config('faos.tenant_id'" in sql:
            return Result(one=(args[0],))
        if "faos.bind_claim_case_owner" in sql:
            _tenant, session, owner = args
            current = self.owner_bindings.get(session)
            if current is None:
                self.owner_bindings[session] = owner
                return Result(one=("BOUND",))
            return Result(one=("BOUND" if current == owner else "CONFLICT",))
        if "SELECT s.session_id FROM faos.sessions" in sql:
            return Result(many=[(str(UUID(int=2)),)])
        if "SELECT sequence,kind,actor,payload_json,event_id" in sql:
            return Result(many=list(self.rows))
        if "faos.enqueue_original_artifact_deletions" in sql:
            _tenant, session, owner, _withdrawal_event_id = args
            jobs = self.deletion_jobs.setdefault(session, {})
            inserted = 0
            for _sequence, kind, _actor, payload_json, _event_id in self.rows:
                if kind != "ARTIFACT_REGISTERED":
                    continue
                artifact_id = json.loads(payload_json).get("artifact_id")
                if artifact_id and artifact_id not in jobs:
                    jobs[artifact_id] = {
                        "owner": owner,
                        "status": "PENDING",
                        "attempt_count": 0,
                    }
                    inserted += 1
            return Result(one=(inserted,))
        if "faos.claim_original_artifact_deletions_for_owner" in sql:
            _tenant, session, owner, _limit, _lease_seconds = args
            jobs = []
            for artifact_id, job in self.deletion_jobs.get(session, {}).items():
                if job["owner"] != owner or job["status"] != "PENDING" or job.get("lease_token"):
                    continue
                self._lease_sequence += 1
                lease_token = UUID(int=self._lease_sequence)
                job["attempt_count"] += 1
                job["lease_token"] = lease_token
                jobs.append((UUID(artifact_id), job["attempt_count"], lease_token))
            return Result(many=jobs)
        if "faos.complete_original_artifact_deletion_attempt" in sql:
            _tenant, session, artifact_id, lease_token, outcome, _error_code = args
            job = self.deletion_jobs.get(session, {}).get(str(artifact_id))
            if job is None or job.get("lease_token") != lease_token:
                raise AssertionError("deletion completion must hold the current lease")
            job["lease_token"] = None
            if outcome in ("DELETED", "ALREADY_ABSENT"):
                job["status"] = outcome
                next_attempt_at = None
            else:
                job["status"] = "PENDING"
                job["last_error_code"] = _error_code
                next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=30)
            return Result(one=(job["status"], next_attempt_at, False))
        if "faos.pending_original_artifact_deletions" in sql:
            _tenant, session, owner = args
            jobs = [
                (UUID(artifact_id), job["attempt_count"])
                for artifact_id, job in self.deletion_jobs.get(session, {}).items()
                if job["owner"] == owner and job["status"] == "PENDING"
            ]
            return Result(many=jobs)
        if "faos.append_consent_deletion_event" in sql:
            _tenant, session, event_id, kind, _reason, payload = args
            sequence = len(self.rows) + 1
            actor = "system:consent-deletion-worker"
            self.rows.append((sequence, kind, actor, payload, event_id))
            self.appended.append((kind, actor, json.loads(payload)))
            return Result(one=("ACCEPTED",))
        if "faos.register_manifest_root_from_capture" in sql:
            return Result(one=("REGISTERED",))
        if "faos.verify_manifest_root_binding" in sql:
            return Result(one=(True,))
        if "faos.append_event" in sql:
            tenant, session, event_id, sequence, kind, actor, when, reason, payload, version = args
            self.rows.append((sequence, kind, actor, payload, event_id))
            self.appended.append((kind, actor, json.loads(payload)))
            return Result(one=("ACCEPTED",))
        return Result(one=(None,))


class FakeSessions(CaptureSessionStore):
    def __init__(self, creator, protocol_version=LEGACY_CAPTURE_PROTOCOL):
        self.protocol_version = protocol_version
        self.conn = FakeConnection(protocol_version)
        self.creator = creator
        self.actors = {}
        self.scope = 'controlled-test'
        self.claim_id = None

    @contextmanager
    def _authorized(self, authorization):
        yield self.conn, self.actors[authorization]

    def _read(self, conn, actor, session_id, created=False):
        return CaptureSession(session_id, str(actor.tenant_id), self.creator,
                              "2026-11-08T00:00:00+00:00", created, self.scope,
                              self.claim_id, self.conn.owner_bindings.get(session_id), self.protocol_version)


class RecordingByteStore(OriginalByteStore):
    def __init__(self, root):
        super().__init__(root)
        self.originals = {}

    def put(self, key, data, *, expected_sha256):
        self.asserted = hashlib.sha256(data).hexdigest() == expected_sha256
        old = self.originals.setdefault(key, data)
        if old != data:
            raise ValueError("ARTIFACT_ALREADY_EXISTS_WITH_DIFFERENT_BYTES")
        return type("Receipt", (), {"created": old == data})()

    def get(self, key, *, expected_sha256):
        data = self.originals[key]
        if hashlib.sha256(data).hexdigest() != expected_sha256:
            raise ValueError("ARTIFACT_HASH_MISMATCH")
        return data

    def delete(self, key):
        return self.originals.pop(key, None) is not None


class FailingByteStore(RecordingByteStore):
    def delete(self, key):
        raise ArtifactStorageUnavailable("synthetic storage outage")


class CaptureEvidenceServiceTests(unittest.TestCase):
    def setUp(self):
        self.session_id = str(UUID(int=2))
        self.tenant = UUID(int=1)
        self.operator = Actor("operator-1", self.tenant, "operator")
        self.owner = Actor("owner-1", self.tenant, "owner")
        self.reviewer = Actor("reviewer-1", self.tenant, "reviewer")
        self.sessions = FakeSessions(self.operator.actor_id)
        self.readback_patch = patch(
            "database.capture_evidence.locked_verified_journal_in_transaction",
            side_effect=self.fake_verified_readback,
        )
        self.readback_patch.start()
        self.addCleanup(self.readback_patch.stop)
        self.sessions.actors = {
            "operator-token": self.operator, "owner-token": self.owner,
            "reviewer-token": self.reviewer,
        }
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tempdir = Path(temp.name).resolve()
        # This suite does not write the byte store; POSIX byte publication has
        # dedicated Linux integration coverage in the repository.
        self.byte_store = RecordingByteStore(Path(temp.name).resolve())
        self.service = CaptureEvidenceService(self.sessions, self.byte_store, "p" * 43)

    def fake_verified_readback(self, conn, tenant, session_id):
        # This suite exercises service state logic with an in-memory fake. The
        # PostgreSQL integration suite verifies the real persisted-chain reader.
        events = tuple(
            SimpleNamespace(sequence=row[0], kind=row[1], actor=row[2],
                            payload_json=row[3], event_id=row[4])
            for row in conn.rows
        )
        return SimpleNamespace(events=events)

    def test_evidence_readiness_exposes_resume_state_without_sensitive_identity(self):
        readiness = self.service.evidence_readiness("operator-token", self.session_id)
        self.assertFalse(readiness["consent_active"])
        self.assertFalse(readiness["vehicle_reference_present"])
        self.assertFalse(readiness["capture_allowed"])
        self.assertEqual(readiness["registered_artifacts"], [])
        self.assertFalse(readiness["quality_recorded"])
        self.assertEqual(readiness["quality_results"], {})
        self.assertFalse(readiness["sealed"])
        self.assertFalse(readiness["review_recorded"])

    def test_owner_consent_and_vehicle_event_retain_validated_vin_with_hmac_provenance(self):
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=3),
            accepted=True, scope="capture_review",
        )
        vin = "1HGCM82633A004352"
        result = self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=4), vin=vin,
        )
        self.assertEqual(len(result["vin_hmac_sha256"]), 64)
        vehicle_event = self.sessions.conn.appended[-1][2]
        self.assertEqual(vehicle_event["vin"], vin)
        self.assertEqual(vehicle_event["vin_validation_status"], "ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED")
        self.assertEqual(vehicle_event["vin_checksum_status"], "PASS")
        self.assertEqual(vehicle_event["vin_validation_scope"], "format-and-check-digit-only")
        self.assertEqual(vehicle_event["vin_provenance"], "OPERATOR_CAPTURE_ENTRY")
        self.assertEqual([event[0] for event in self.sessions.conn.appended],
                         ["CONSENT_RECORDED", "VEHICLE_RECORDED"])

    def test_public_vpic_preview_is_available_before_owner_capture_consent_and_is_not_persisted(self):
        from app.vehicle_intelligence.vpic import VpicClient

        calls = []
        row = {
            "VIN": "1HGCM82633A004352", "ErrorCode": "0", "SuggestedVIN": "",
            "Make": "HONDA", "Model": "Accord", "ModelYear": "2003",
            "BodyClass": "Sedan",
        }
        decoder = VpicClient(fetcher=lambda *args: (
            calls.append(args) or (200, "application/json", json.dumps({"Count": 1, "Results": [row]}).encode())
        ))
        result = self.service.preview_vehicle_profile(
            "operator-token", vin="1HGCM82633A004352", decoder=decoder,
        )
        self.assertEqual(result["status"], "DECODED")
        self.assertEqual(result["attributes"]["body_class"]["value"], "Sedan")
        self.assertEqual(result["vin_validation_status"], "ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED")
        self.assertFalse(result["persisted_to_incident"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.sessions.conn.appended, [])

    def test_persistent_claim_consent_binds_one_owner_identity(self):
        self.sessions.scope = "persistent-claim-case"
        self.sessions.claim_id = str(UUID(int=77))
        self.sessions.actors["other-owner-token"] = Actor("owner-2", self.tenant, "owner")
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=78),
            accepted=True, scope="capture_review",
        )
        self.assertEqual(self.sessions.conn.owner_bindings[self.session_id], "owner-1")
        with self.assertRaisesRegex(CaptureAuthorizationError, "CLAIM_CASE_OWNER_BINDING_DENIED"):
            self.service.record_consent(
                "other-owner-token", self.session_id, request_id=UUID(int=79),
                accepted=True, scope="capture_review",
            )
        self.assertEqual(len([event for event in self.sessions.conn.appended if event[0] == "CONSENT_RECORDED"]), 1)

    def test_single_artifact_spine_survives_service_recreation_and_records_independent_review(self):
        self.sessions.scope = "persistent-claim-case"
        self.sessions.claim_id = str(UUID(int=77))
        self.sessions.protocol_version = DEFAULT_CAPTURE_PROTOCOL
        self.sessions.conn = FakeConnection(DEFAULT_CAPTURE_PROTOCOL)
        disclosure, disclosure_sha256 = load_disclosure_contract()
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=900),
            accepted=True, scope="capture_review",
            capture_protocol_version=DEFAULT_CAPTURE_PROTOCOL,
            disclosure_version=disclosure["disclosure_version"],
            disclosure_sha256=disclosure_sha256,
        )
        consent_payload = next(row[2] for row in self.sessions.conn.appended if row[0] == "CONSENT_RECORDED")
        self.assertEqual(consent_payload["capture_protocol_version"], DEFAULT_CAPTURE_PROTOCOL)
        self.assertEqual(consent_payload["disclosure_version"], disclosure["disclosure_version"])
        self.assertEqual(consent_payload["disclosure_sha256"], disclosure_sha256)
        self.assertEqual(consent_payload["disclosure_acknowledgement"], "CLIENT_ACKNOWLEDGED")
        self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=901),
            vin="1HGCM82633A004352",
        )
        raw = b"\xff\xd8\xffclaim2car-original-byte-proof"
        artifact_id = str(UUID(int=902))
        self.service.register_artifact(
            "operator-token", self.session_id, request_id=UUID(int=903),
            artifact_id=artifact_id, slot=CANONICAL_SLOTS[0],
            payload_base64=base64.b64encode(raw).decode("ascii"),
            sha256_hex=hashlib.sha256(raw).hexdigest(), mime_type="image/jpeg",
        )

        spine = EvidenceSpineService(self.service)
        sealed = spine.seal(
            "operator-token", self.session_id,
            request_id=UUID(int=904), artifact_id=artifact_id,
        )
        self.assertTrue(sealed["server_sha256_verified"])
        self.assertFalse(sealed["full_manifest_complete"])
        self.assertEqual(sealed["completeness"], "ONE_REQUIRED_SLOT_OF_12")
        self.assertEqual(sealed["sha256"], hashlib.sha256(raw).hexdigest())

        # Re-instantiating the service must not lose the journal-backed seal.
        recovered = EvidenceSpineService(self.service)
        details = recovered.get_review_details("reviewer-token", self.session_id)
        self.assertEqual(details["seal_type"], "SINGLE_ARTIFACT")
        self.assertFalse(details["full_manifest_complete"])
        self.assertEqual(details["evidence_digest"], sealed["evidence_digest"])
        self.assertEqual(recovered.retrieve_for_review(
            "reviewer-token", self.session_id, artifact_id,
        ), raw)

        decision = recovered.record_review(
            "reviewer-token", self.session_id, request_id=UUID(int=905),
            disposition="NOTE_ONLY", reason="Synthetic evidence-spine verification.",
        )
        self.assertEqual(decision["evidence_digest"], sealed["evidence_digest"])
        reviewed = recovered.get_review_details("reviewer-token", self.session_id)
        self.assertEqual(reviewed["review"]["actor_id"], self.reviewer.actor_id)
        self.assertEqual(reviewed["review"]["disposition"], "NOTE_ONLY")
        self.assertFalse(reviewed["full_manifest_complete"])

    def test_single_artifact_spine_rejects_preexisting_server_bound_unacknowledged_disclosure(self):
        # Simulate a legacy/pre-hardening record written while the session
        # was a controlled test, then presented as a persistent claim case.
        # New persistent sessions cannot create these records.
        self.sessions.scope = "controlled-test"
        self.sessions.protocol_version = DEFAULT_CAPTURE_PROTOCOL
        self.sessions.conn = FakeConnection(DEFAULT_CAPTURE_PROTOCOL)
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=910),
            accepted=True, scope="capture_review",
        )
        self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=911),
            vin="1HGCM82633A004352",
        )
        raw = bytes.fromhex("ffd8ff") + b"unacknowledged-disclosure"
        artifact_id = str(UUID(int=912))
        self.service.register_artifact(
            "operator-token", self.session_id, request_id=UUID(int=913),
            artifact_id=artifact_id, slot=CANONICAL_SLOTS[0],
            payload_base64=base64.b64encode(raw).decode("ascii"),
            sha256_hex=hashlib.sha256(raw).hexdigest(), mime_type="image/jpeg",
        )
        self.sessions.scope = "persistent-claim-case"
        self.sessions.claim_id = str(UUID(int=78))
        with self.assertRaisesRegex(CaptureSessionConflict, "CAPTURE_DISCLOSURE_ACKNOWLEDGEMENT_REQUIRED"):
            EvidenceSpineService(self.service).seal(
                "operator-token", self.session_id,
                request_id=UUID(int=914), artifact_id=artifact_id,
            )


    def test_declined_or_withdrawn_consent_blocks_vehicle_recording(self):
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=5),
            accepted=False, scope="capture_review",
        )
        with self.assertRaisesRegex(CaptureSessionConflict, "ACTIVE_OWNER_CONSENT_REQUIRED"):
            self.service.record_vehicle(
                "operator-token", self.session_id, request_id=UUID(int=6), vin="1HGCM82633A004352",
            )

    def test_withdrawal_queue_purge_report_is_idempotent_and_explicitly_unverified(self):
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=810),
            accepted=True, scope="capture_review",
        )
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=811),
            accepted=False, scope="capture_review",
        )
        arguments = {
            "request_id": UUID(int=812),
            "browser_instance_id": UUID(int=813),
            "purged_item_count": 2,
            "remaining_item_count": 0,
        }
        result = self.service.record_consent_queue_purge_report(
            "operator-token", self.session_id, **arguments,
        )
        self.assertEqual(result["acknowledgement_status"], "CLIENT_REPORTED")
        self.assertFalse(result["verified"])
        self.assertEqual(result["purged_item_count"], 2)
        self.assertEqual(result["remaining_item_count"], 0)
        event = next(item for item in self.sessions.conn.appended
                     if item[0] == "CONSENT_INACTIVE_QUEUE_PURGE_REPORTED")
        self.assertEqual(event[2]["report_type"], "CLIENT_REPORTED")
        self.assertEqual(event[2]["browser_instance_id"], str(UUID(int=813)))
        replay = self.service.record_consent_queue_purge_report(
            "operator-token", self.session_id, **arguments,
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual(
            len([item for item in self.sessions.conn.appended
                 if item[0] == "CONSENT_INACTIVE_QUEUE_PURGE_REPORTED"]),
            1,
        )

    def test_owner_can_report_local_purge_after_recording_withdrawal(self):
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=818),
            accepted=True, scope="capture_review",
        )
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=819),
            accepted=False, scope="capture_review",
        )
        result = self.service.record_consent_queue_purge_report(
            "owner-token", self.session_id,
            request_id=UUID(int=820), browser_instance_id=UUID(int=821),
            purged_item_count=0, remaining_item_count=0,
        )
        self.assertEqual(result["acknowledgement_status"], "CLIENT_REPORTED")
        self.assertFalse(result["verified"])

    def test_withdrawal_queue_purge_report_requires_withdrawal_and_capture_actor(self):
        with self.assertRaisesRegex(CaptureSessionConflict, "CONSENT_INACTIVE_REQUIRED"):
            self.service.record_consent_queue_purge_report(
                "operator-token", self.session_id,
                request_id=UUID(int=814), browser_instance_id=UUID(int=815),
                purged_item_count=0, remaining_item_count=0,
            )
        with self.assertRaisesRegex(CaptureAuthorizationError, "OWNER_OR_CAPTURE_OPERATOR_REQUIRED"):
            self.service.record_consent_queue_purge_report(
                "reviewer-token", self.session_id,
                request_id=UUID(int=816), browser_instance_id=UUID(int=817),
                purged_item_count=0, remaining_item_count=0,
            )

    def test_evidence_readiness_tracks_active_consent_and_vehicle_reference(self):
        initial = self.service.evidence_readiness("operator-token", self.session_id)
        self.assertFalse(initial["consent_active"])
        self.assertFalse(initial["vehicle_reference_present"])
        self.assertFalse(initial["capture_allowed"])

        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=80),
            accepted=True, scope="capture_review",
        )
        consented = self.service.evidence_readiness("operator-token", self.session_id)
        self.assertTrue(consented["consent_active"])
        self.assertFalse(consented["vehicle_reference_present"])
        self.assertFalse(consented["capture_allowed"])

        self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=81), vin="1HGCM82633A004352",
        )
        ready = self.service.evidence_readiness("operator-token", self.session_id)
        self.assertTrue(ready["capture_allowed"])

        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=82),
            accepted=False, scope="capture_review",
        )
        withdrawn = self.service.evidence_readiness("operator-token", self.session_id)
        self.assertFalse(withdrawn["consent_active"])
        self.assertFalse(withdrawn["capture_allowed"])

    def test_evidence_readiness_requires_creator_operator_or_supervisor(self):
        self.sessions.actors["other-operator-token"] = Actor("operator-2", self.tenant, "operator")
        with self.assertRaisesRegex(CaptureAuthorizationError, "CAPTURE_AUTHORITY_DENIED"):
            self.service.evidence_readiness("other-operator-token", self.session_id)
        with self.assertRaisesRegex(CaptureAuthorizationError, "OPERATOR_IDENTITY_REQUIRED"):
            self.service.evidence_readiness("reviewer-token", self.session_id)

    def test_only_owner_role_can_record_consent_and_only_operator_can_record_vehicle(self):
        with self.assertRaisesRegex(CaptureAuthorizationError, "OWNER_IDENTITY_REQUIRED"):
            self.service.record_consent(
                "operator-token", self.session_id, request_id=UUID(int=7),
                accepted=True, scope="capture_review",
            )
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=8),
            accepted=True, scope="capture_review",
        )
        with self.assertRaisesRegex(CaptureAuthorizationError, "OPERATOR_IDENTITY_REQUIRED"):
            self.service.record_vehicle(
                "owner-token", self.session_id, request_id=UUID(int=9), vin="1HGCM82633A004352",
            )

    def test_original_bytes_are_registered_only_under_active_consent(self):
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=10),
            accepted=True, scope="capture_review",
        )
        original = b"synthetic-original-image-bytes"
        digest = hashlib.sha256(original).hexdigest()
        encoded = base64.b64encode(original).decode("ascii")
        with self.assertRaisesRegex(CaptureSessionConflict, "VEHICLE_REFERENCE_REQUIRED"):
            self.service.register_artifact(
                "operator-token", self.session_id, request_id=UUID(int=11),
                artifact_id=UUID(int=12), slot="front", payload_base64=encoded, sha256_hex=digest,
            )
        self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=16), vin="1HGCM82633A004352",
        )
        result = self.service.register_artifact(
            "operator-token", self.session_id, request_id=UUID(int=11),
            artifact_id=UUID(int=12), slot="front", payload_base64=encoded, sha256_hex=digest,
        )
        key = next(iter(self.byte_store.originals))
        self.assertEqual(self.byte_store.originals[key], original)
        self.assertTrue(self.byte_store.asserted)
        self.assertEqual(result["sha256"], digest)
        self.assertNotIn(encoded, json.dumps(self.sessions.conn.appended))

        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=13),
            accepted=False, scope="capture_review",
        )
        self.assertEqual(len(self.byte_store.originals), 0)
        deletion_kinds = [event[0] for event in self.sessions.conn.appended]
        self.assertIn("CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED", deletion_kinds)
        self.assertIn("CONSENT_ARTIFACT_DELETION_COMPLETED", deletion_kinds)
        with self.assertRaisesRegex(CaptureSessionConflict, "ACTIVE_OWNER_CONSENT_REQUIRED"):
            self.service.register_artifact(
                "operator-token", self.session_id, request_id=UUID(int=14),
                artifact_id=UUID(int=15), slot="front_left", payload_base64=encoded,
                sha256_hex=digest,
            )
        self.assertEqual(len(self.byte_store.originals), 0)

    def test_failed_server_deletion_is_scheduled_for_background_retry(self):
        failing_store = FailingByteStore(self.tempdir)
        self.service.byte_store = failing_store
        self.byte_store = failing_store
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=17),
            accepted=True, scope="capture_review",
        )
        self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=18), vin="1HGCM82633A004352",
        )
        original = b"synthetic-original-image-bytes"
        digest = hashlib.sha256(original).hexdigest()
        self.service.register_artifact(
            "operator-token", self.session_id, request_id=UUID(int=19),
            artifact_id=UUID(int=20), slot="front", payload_base64=base64.b64encode(original).decode("ascii"),
            sha256_hex=digest,
        )
        with self.assertRaises(OriginalArtifactDeletionPending):
            self.service.record_consent(
                "owner-token", self.session_id, request_id=UUID(int=21),
                accepted=False, scope="capture_review",
            )
        job = self.sessions.conn.deletion_jobs[self.session_id][str(UUID(int=20))]
        self.assertEqual(job["status"], "PENDING")
        self.assertEqual(job["attempt_count"], 1)
        self.assertIsNone(job["lease_token"])
        deletion_events = [event[0] for event in self.sessions.conn.appended]
        self.assertIn("CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED", deletion_events)
        self.assertIn("CONSENT_ARTIFACT_DELETION_RETRY_SCHEDULED", deletion_events)

    def test_persistent_claim_case_rejects_server_bound_unconfirmed_consent(self):
        disclosure, disclosure_sha256 = load_disclosure_contract()
        request_id = str(UUID(int=903))
        consent_payload = {
            "request_id": request_id,
            "accepted": True,
            "owner_actor_id": self.owner.actor_id,
            "disclosure_version": disclosure["disclosure_version"],
            "scope": "capture_review",
            "capture_protocol_version": DEFAULT_CAPTURE_PROTOCOL,
            "disclosure_sha256": disclosure_sha256,
            "disclosure_acknowledgement": "SERVER_BOUND_UNCONFIRMED",
        }
        history = [(
            "CONSENT_RECORDED", self.owner.actor_id, consent_payload,
            "consent:" + request_id,
        )]
        session = CaptureSession(
            self.session_id, str(self.tenant), self.operator.actor_id,
            "2026-11-08T00:00:00+00:00", True, "persistent-claim-case",
            str(UUID(int=78)), None, DEFAULT_CAPTURE_PROTOCOL,
        )
        with patch.object(self.service, "_history", return_value=(session, history)):
            readiness = self.service.evidence_readiness("operator-token", self.session_id)
            self.assertFalse(readiness["consent_active"])
            self.assertFalse(readiness["consent_binding_valid"])
            self.assertFalse(readiness["capture_allowed"])
            with self.assertRaisesRegex(CaptureSessionConflict, "CAPTURE_DISCLOSURE_ACKNOWLEDGEMENT_REQUIRED"):
                self.service.record_vehicle(
                    "operator-token", self.session_id, request_id=UUID(int=904),
                    vin="1HGCM82633A004352",
                )
            original = b"synthetic-original"
            with self.assertRaisesRegex(CaptureSessionConflict, "CAPTURE_DISCLOSURE_ACKNOWLEDGEMENT_REQUIRED"):
                self.service.register_artifact(
                    "operator-token", self.session_id, request_id=UUID(int=905),
                    artifact_id=UUID(int=906), slot="front",
                    payload_base64=base64.b64encode(original).decode("ascii"),
                    sha256_hex=hashlib.sha256(original).hexdigest(),
                )

    def test_full_manifest_seal_rejects_consent_bound_to_another_protocol(self):
        disclosure, disclosure_sha256 = load_disclosure_contract()
        request_id = str(UUID(int=901))
        consent_payload = {
            "request_id": request_id,
            "accepted": True,
            "owner_actor_id": self.owner.actor_id,
            "disclosure_version": disclosure["disclosure_version"],
            "scope": "capture_review",
            "capture_protocol_version": "claims2car-16-v1",
            "disclosure_sha256": disclosure_sha256,
            "disclosure_acknowledgement": "CLIENT_ACKNOWLEDGED",
        }
        history = [(
            "CONSENT_RECORDED", self.owner.actor_id, consent_payload,
            "consent:" + request_id,
        )]
        session = CaptureSession(
            self.session_id, str(self.tenant), self.operator.actor_id,
            "2026-11-08T00:00:00+00:00", True, "persistent-claim-case",
            str(UUID(int=77)), None, DEFAULT_CAPTURE_PROTOCOL,
        )
        with patch.object(self.service, "_history", return_value=(session, history)):
            with self.assertRaisesRegex(CaptureSessionConflict, "CONSENT_CAPTURE_PROTOCOL_BINDING_REQUIRED"):
                self.service.seal_capture(
                    "operator-token", self.session_id, request_id=UUID(int=902),
                )

    def test_quality_is_advisory_then_integrity_seal_and_human_review(self):
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=30),
            accepted=True, scope="capture_review",
        )
        self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=31), vin="1HGCM82633A004352",
        )
        profile = SimpleNamespace(to_dict=lambda: {
            "status": "DECODED", "enrichment_status": "DECODED_LIVE",
            "provider": "NHTSA_VPIC", "provider_api": "DecodeVinValuesExtended",
            "requested_at": "2026-12-07T00:00:00+00:00", "response_sha256": "a" * 64,
            "decode_error_code": None, "attributes": {},
            "physics_input_eligibility": "NOT_ESTABLISHED",
        })
        self.service.decode_vehicle_profile(
            "operator-token", self.session_id, request_id=UUID(int=809),
            vin="1HGCM82633A004352", decoder=SimpleNamespace(decode=lambda _vin: profile),
        )
        for index, slot in enumerate(CANONICAL_SLOTS, start=1):
            original = ("synthetic-image:" + slot).encode("ascii")
            self.service.register_artifact(
                "operator-token", self.session_id,
                request_id=UUID(int=100 + index), artifact_id=UUID(int=200 + index),
                slot=slot, payload_base64=base64.b64encode(original).decode("ascii"),
                sha256_hex=hashlib.sha256(original).hexdigest(),
            )
        quality = {slot: slot != "front" for slot in CANONICAL_SLOTS}
        self.assertTrue(self.service.record_quality(
            "operator-token", self.session_id, request_id=UUID(int=32), results=quality,
        )["advisory_only"])
        sealed = self.service.seal_capture(
            "operator-token", self.session_id, request_id=UUID(int=33),
        )
        self.assertEqual(len(sealed["manifest_digest"]), 64)
        self.assertEqual(sealed["vehicle_identity"]["vin"], "1HGCM82633A004352")
        self.assertEqual(sealed["vehicle_identity"]["vin_validation_status"], "ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED")
        queue = self.service.list_review_queue("reviewer-token")
        self.assertEqual(queue[0]["session_id"], self.session_id)
        self.assertEqual(len(queue[0]["artifacts"]), len(CANONICAL_SLOTS))
        details = self.service.get_review_details("reviewer-token", self.session_id)
        self.assertEqual(details["session_id"], self.session_id)
        self.assertEqual(details["manifest_digest"], sealed["manifest_digest"])
        self.assertEqual(len(details["artifacts"]), len(CANONICAL_SLOTS))
        self.assertTrue(details["vehicle_identity"]["vin_recorded"])
        self.assertEqual(details["vehicle_identity"]["vin_validation_status"], "ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED")
        self.assertEqual(details["vehicle_identity"]["vin_provenance"], "OPERATOR_CAPTURE_ENTRY")
        self.assertNotIn("vin", details["vehicle_identity"])
        self.assertNotIn("1HGCM82633A004352", repr(details))
        self.assertNotIn("vin_hmac_sha256", details["vehicle_profile"])
        self.assertEqual(
            {item["slot"] for item in details["artifacts"]}, set(CANONICAL_SLOTS)
        )

        first_slot = CANONICAL_SLOTS[0]
        first_artifact = UUID(int=201)
        self.assertEqual(queue[0]["artifacts"][0]["artifact_id"], str(first_artifact))
        self.assertEqual(queue[0]["artifacts"][0]["slot"], first_slot)
        self.assertEqual(queue[0]["artifacts"][0]["byte_length"], len(("synthetic-image:" + first_slot).encode("ascii")))
        expected_bytes = ("synthetic-image:" + first_slot).encode("ascii")
        self.assertEqual(
            self.service.retrieve_for_review("reviewer-token", self.session_id, first_artifact),
            expected_bytes,
        )
        with self.assertRaisesRegex(CaptureAuthorizationError, "REVIEWER_IDENTITY_REQUIRED"):
            self.service.retrieve_for_review("operator-token", self.session_id, first_artifact)
        review = self.service.record_review(
            "reviewer-token", self.session_id, request_id=UUID(int=34),
            disposition="HUMAN_QC_REQUIRED", reason="Reviewer requests shop confirmation.",
        )
        self.assertEqual(review["manifest_digest"], sealed["manifest_digest"])
        self.assertEqual(self.sessions.conn.appended[-1][1], "reviewer-1")


    def test_historical_vin_and_operator_body_class_fallback_are_preserved(self):
        class DecoderMustNotRun:
            def decode(self, *_args, **_kwargs):
                raise AssertionError("pre-1981 VIN must not be sent to vPIC")

        vin = "1AB23456"
        preview = self.service.preview_vehicle_profile(
            "operator-token", vin=vin, checksum_applicability="PRE_1981",
            operator_body_class="PICKUP", decoder=DecoderMustNotRun(),
        )
        self.assertEqual(preview["enrichment_status"], "OPERATOR_SELECTED")
        self.assertEqual(preview["vin_validation_status"], "FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE")
        self.assertEqual(preview["vin_checksum_status"], "NOT_APPLICABLE")
        self.assertEqual(preview["attributes"]["body_class"]["value"], "PICKUP")
        self.assertEqual(preview["attributes"]["body_class"]["source"], "OPERATOR_SELECTED")
        self.assertEqual(preview["attributes"]["body_class"]["assertion_type"], "OPERATOR_OBSERVATION")

        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=810),
            accepted=True, scope="capture_review",
        )
        recorded = self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=811), vin=vin,
            checksum_applicability="PRE_1981", operator_body_class="PICKUP",
        )
        self.assertEqual(recorded["vin"], vin)
        self.assertEqual(recorded["vin_checksum_status"], "NOT_APPLICABLE")
        self.assertEqual(recorded["operator_body_class"], "PICKUP")

        persisted = self.service.decode_vehicle_profile(
            "operator-token", self.session_id, request_id=UUID(int=812), vin=vin,
            checksum_applicability="PRE_1981", operator_body_class="PICKUP",
            decoder=DecoderMustNotRun(),
        )
        self.assertEqual(persisted["enrichment_status"], "OPERATOR_SELECTED")
        self.assertTrue(persisted["persisted_to_incident"])
        self.assertEqual(persisted["attributes"]["body_class"]["source"], "OPERATOR_SELECTED")
        self.assertEqual(persisted["attributes"]["body_class"]["assertion_type"], "OPERATOR_OBSERVATION")

    def test_audited_capture_exception_must_be_resolved_before_quality_or_seal(self):
        slots = resolve_capture_protocol(DEFAULT_CAPTURE_PROTOCOL).slots
        sessions = FakeSessions(self.operator.actor_id, DEFAULT_CAPTURE_PROTOCOL)
        sessions.actors = self.sessions.actors
        service = CaptureEvidenceService(sessions, self.byte_store, "p" * 43)
        service.record_consent("owner-token", self.session_id, request_id=UUID(int=700), accepted=True, scope="capture_review")
        service.record_vehicle("operator-token", self.session_id, request_id=UUID(int=701), vin="1HGCM82633A004352")
        for index, slot in enumerate(slots[:-1], start=1):
            raw = ("exception-test:" + slot).encode()
            service.register_artifact("operator-token", self.session_id, request_id=UUID(int=710+index),
                artifact_id=UUID(int=810+index), slot=slot, payload_base64=base64.b64encode(raw).decode(),
                sha256_hex=hashlib.sha256(raw).hexdigest())
        missing = slots[-1]
        opened = service.record_capture_exception("operator-token", self.session_id,
            request_id=UUID(int=799), slot=missing, reason_code="UNSAFE_TO_APPROACH",
            explanation="Vehicle is positioned beside moving traffic.")
        self.assertFalse(opened["replayed"])
        readiness = service.evidence_readiness("operator-token", self.session_id)
        self.assertEqual(readiness["active_capture_exceptions"][0]["slot"], missing)
        raw = ("exception-test:" + missing).encode()
        service.register_artifact("operator-token", self.session_id, request_id=UUID(int=899),
            artifact_id=UUID(int=999), slot=missing, payload_base64=base64.b64encode(raw).decode(),
            sha256_hex=hashlib.sha256(raw).hexdigest())
        with self.assertRaisesRegex(CaptureSessionConflict, "UNRESOLVED_CAPTURE_EXCEPTIONS"):
            service.seal_capture("operator-token", self.session_id, request_id=UUID(int=898))
        with self.assertRaisesRegex(CaptureAuthorizationError, "SUPERVISOR_IDENTITY_REQUIRED"):
            service.resolve_capture_exception("operator-token", self.session_id,
                request_id=UUID(int=897), slot=missing, resolution_code="SUPERVISOR_REVIEWED",
                explanation="Operator cannot attest a supervisor review.")
        with self.assertRaisesRegex(CaptureSessionConflict, "UNRESOLVED_CAPTURE_EXCEPTIONS"):
            service.record_quality("operator-token", self.session_id, request_id=UUID(int=900),
                                        results={slot: True for slot in slots})
        resolved = service.resolve_capture_exception("operator-token", self.session_id,
            request_id=UUID(int=901), slot=missing, resolution_code="CAPTURED_AFTER_RETRY",
            explanation="Safe access restored; replacement view uploaded.")
        self.assertEqual(resolved["exception_event_id"], "capture-exception:" + str(UUID(int=799)))
        self.assertEqual(service.evidence_readiness("operator-token", self.session_id)["active_capture_exceptions"], [])
        service.record_quality("operator-token", self.session_id, request_id=UUID(int=902),
                                    results={slot: True for slot in slots})
        sealed = service.seal_capture("operator-token", self.session_id, request_id=UUID(int=903))
        self.assertEqual(len(sealed["artifact_ids"]), 12)
        kinds = [item[0] for item in sessions.conn.appended]
        self.assertIn("CAPTURE_EXCEPTION_RECORDED", kinds)
        self.assertIn("CAPTURE_EXCEPTION_RESOLVED", kinds)

    def test_pause_resume_is_audited_and_blocks_artifact_upload_while_paused(self):
        sessions = FakeSessions(self.operator.actor_id, DEFAULT_CAPTURE_PROTOCOL)
        sessions.actors = self.sessions.actors
        service = CaptureEvidenceService(sessions, self.byte_store, "p" * 43)
        service.record_consent("owner-token", self.session_id, request_id=UUID(int=920), accepted=True, scope="capture_review")
        service.record_vehicle("operator-token", self.session_id, request_id=UUID(int=921), vin="1HGCM82633A004352")
        paused = service.pause_capture_session("operator-token", self.session_id,
            request_id=UUID(int=922), reason="Operator must leave the roadside.")
        self.assertTrue(paused["paused"])
        replay = service.pause_capture_session("operator-token", self.session_id,
            request_id=UUID(int=922), reason="Operator must leave the roadside.")
        self.assertTrue(replay["replayed"])
        self.assertTrue(service.evidence_readiness("operator-token", self.session_id)["capture_paused"])
        raw = b"pause-test-original"
        with self.assertRaisesRegex(CaptureSessionConflict, "CAPTURE_SESSION_PAUSED"):
            service.register_artifact("operator-token", self.session_id, request_id=UUID(int=923),
                artifact_id=UUID(int=924), slot=resolve_capture_protocol(DEFAULT_CAPTURE_PROTOCOL).slots[0],
                payload_base64=base64.b64encode(raw).decode(), sha256_hex=hashlib.sha256(raw).hexdigest())
        resumed = service.resume_capture_session("operator-token", self.session_id,
            request_id=UUID(int=925), reason="Roadside hazard cleared.")
        self.assertFalse(resumed["paused"])
        self.assertFalse(service.evidence_readiness("operator-token", self.session_id)["capture_paused"])
        result = service.register_artifact("operator-token", self.session_id, request_id=UUID(int=923),
            artifact_id=UUID(int=924), slot=resolve_capture_protocol(DEFAULT_CAPTURE_PROTOCOL).slots[0],
            payload_base64=base64.b64encode(raw).decode(), sha256_hex=hashlib.sha256(raw).hexdigest())
        self.assertFalse(result["replayed"])
        self.assertIn("CAPTURE_SESSION_PAUSED", [item[0] for item in sessions.conn.appended])
        self.assertIn("CAPTURE_SESSION_RESUMED", [item[0] for item in sessions.conn.appended])

    def test_historical_16_v1_persistent_evidence_lifecycle_uses_exact_session_slots(self):
        sessions = FakeSessions(self.operator.actor_id, HISTORICAL_16_V1_CAPTURE_PROTOCOL)
        sessions.actors = self.sessions.actors
        service = CaptureEvidenceService(sessions, self.byte_store, "p" * 43)
        readiness = service.evidence_readiness("operator-token", self.session_id)
        self.assertEqual(readiness["capture_protocol_version"], HISTORICAL_16_V1_CAPTURE_PROTOCOL)
        self.assertEqual(readiness["capture_protocol_status"], "implemented")
        self.assertFalse(readiness["capture_allowed"])
        service.record_consent("owner-token", self.session_id, request_id=UUID(int=430),
                               accepted=True, scope="capture_review")
        service.record_vehicle("operator-token", self.session_id, request_id=UUID(int=431),
                               vin="1HGCM82633A004352")
        slots = resolve_capture_protocol(HISTORICAL_16_V1_CAPTURE_PROTOCOL).slots
        for index, slot in enumerate(slots, start=1):
            original = ("synthetic-16-v1:" + slot).encode("ascii")
            service.register_artifact(
                "operator-token", self.session_id, request_id=UUID(int=500 + index),
                artifact_id=UUID(int=600 + index), slot=slot,
                payload_base64=base64.b64encode(original).decode("ascii"),
                sha256_hex=hashlib.sha256(original).hexdigest(),
            )
        self.assertTrue(service.record_quality(
            "operator-token", self.session_id, request_id=UUID(int=432),
            results={slot: True for slot in slots},
        )["advisory_only"])
        sealed = service.seal_capture("operator-token", self.session_id, request_id=UUID(int=433))
        self.assertEqual(sealed["shot_list_version"], HISTORICAL_16_V1_CAPTURE_PROTOCOL)
        self.assertEqual(len(sealed["artifact_ids"]), 16)
        queue = service.list_review_queue("reviewer-token")
        self.assertEqual(queue[0]["shot_list_version"], HISTORICAL_16_V1_CAPTURE_PROTOCOL)
        self.assertEqual(len(queue[0]["artifacts"]), 16)
        details = service.get_review_details("reviewer-token", self.session_id)
        self.assertEqual(details["shot_list_version"], HISTORICAL_16_V1_CAPTURE_PROTOCOL)
        self.assertEqual(len(details["artifacts"]), 16)
        self.assertEqual({item["slot"] for item in details["artifacts"]}, set(slots))

    def test_server_detected_mime_is_bound_to_artifact_event_and_readiness(self):
        self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=1200),
            accepted=True, scope="capture_review",
        )
        self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=1201),
            vin="1HGCM82633A004352",
        )
        original = b"\x89PNG\r\n\x1a\nsynthetic-png-body"
        result = self.service.register_artifact(
            "operator-token", self.session_id, request_id=UUID(int=1202),
            artifact_id=UUID(int=1203), slot="front",
            payload_base64=base64.b64encode(original).decode("ascii"),
            sha256_hex=hashlib.sha256(original).hexdigest(), mime_type="image/png",
        )
        self.assertEqual(result["mime_type"], "image/png")
        self.assertTrue(result["mime_type_signature_verified"])
        event_payload = self.sessions.conn.appended[-1][2]
        self.assertEqual(event_payload["mime_type"], "image/png")
        self.assertTrue(event_payload["mime_type_signature_verified"])
        readiness = self.service.evidence_readiness("operator-token", self.session_id)
        self.assertEqual(readiness["registered_artifacts"][0]["mime_type"], "image/png")
        self.assertTrue(readiness["registered_artifacts"][0]["mime_type_signature_verified"])

    def test_client_mime_hint_cannot_override_original_byte_signature(self):
        original = b"synthetic-original-image-bytes"
        with self.assertRaisesRegex(ValueError, "ARTIFACT_MIME_TYPE_MISMATCH"):
            self.service.register_artifact(
                "operator-token", self.session_id, request_id=UUID(int=1210),
                artifact_id=UUID(int=1211), slot="front",
                payload_base64=base64.b64encode(original).decode("ascii"),
                sha256_hex=hashlib.sha256(original).hexdigest(), mime_type="image/jpeg",
            )
        self.assertEqual(self.byte_store.originals, {})

if __name__ == "__main__":
    unittest.main()
