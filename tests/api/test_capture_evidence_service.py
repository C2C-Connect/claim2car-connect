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
        self.byte_store = RecordingByteStore(Path(temp.name).resolve())
        self.service = CaptureEvidenceService(self.sessions, self.byte_store, "p" * 43)

    def fake_verified_readback(self, conn, tenant, session_id):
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

    def test_priority1_operator_spine_claim_consent_vehicle_readiness(self):
        """Doctrine Priority 1 spine: persistent claim → Consent Event 1 → vehicle → readiness.

        Server-authoritative path only. Client Booleans do not establish completion.
        """
        self.sessions.scope = "persistent-claim-case"
        self.sessions.claim_id = str(UUID(int=9001))
        self.sessions.protocol_version = DEFAULT_CAPTURE_PROTOCOL
        self.sessions.conn = FakeConnection(DEFAULT_CAPTURE_PROTOCOL)
        disclosure, disclosure_sha256 = load_disclosure_contract()

        readiness_before = self.service.evidence_readiness("operator-token", self.session_id)
        self.assertFalse(readiness_before["consent_active"])
        self.assertFalse(readiness_before["vehicle_reference_present"])
        self.assertFalse(readiness_before["capture_allowed"])

        with self.assertRaises(CaptureSessionConflict):
            self.service.record_vehicle(
                "operator-token", self.session_id, request_id=UUID(int=9100),
                vin="1HGCM82633A004352",
            )

        consent = self.service.record_consent(
            "owner-token", self.session_id, request_id=UUID(int=9101),
            accepted=True, scope="capture_review",
            capture_protocol_version=DEFAULT_CAPTURE_PROTOCOL,
            disclosure_version=disclosure["disclosure_version"],
            disclosure_sha256=disclosure_sha256,
        )
        self.assertIn("consent_event_id", consent)
        consent_payload = next(row[2] for row in self.sessions.conn.appended if row[0] == "CONSENT_RECORDED")
        self.assertEqual(consent_payload["disclosure_version"], disclosure["disclosure_version"])
        self.assertEqual(consent_payload["disclosure_sha256"], disclosure_sha256)
        self.assertEqual(consent_payload["capture_protocol_version"], DEFAULT_CAPTURE_PROTOCOL)

        vehicle = self.service.record_vehicle(
            "operator-token", self.session_id, request_id=UUID(int=9102),
            vin="1HGCM82633A004352",
        )
        self.assertEqual(vehicle["vin"], "1HGCM82633A004352")
        vehicle_event = next(row[2] for row in self.sessions.conn.appended if row[0] == "VEHICLE_RECORDED")
        self.assertEqual(vehicle_event["vin_provenance"], "OPERATOR_CAPTURE_ENTRY")
        self.assertEqual(vehicle_event["vin_validation_status"], "ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED")

        readiness = self.service.evidence_readiness("operator-token", self.session_id)
        self.assertTrue(readiness["consent_active"])
        self.assertTrue(readiness["vehicle_reference_present"])
        self.assertTrue(readiness["capture_allowed"])
        self.assertFalse(readiness["sealed"])


if __name__ == "__main__":
    unittest.main()
