"""Authenticated HTTP-to-PostgreSQL-to-original-bytes acceptance journey.

Uses synthetic records and the disposable PostgreSQL authority fixture. This
proves the integrated capture API boundary, not real-device or production
hosting acceptance.
"""
import base64
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from io import BytesIO
from pathlib import Path

from PIL import Image
from unittest.mock import patch

from test_capture_sessions_integration import CaptureSessionIntegration


class CaptureHttpIntegration(unittest.TestCase):
    def setUp(self):
        self.db = CaptureSessionIntegration()
        self.db.setUp()
        self.addCleanup(self.db.doCleanups)

    def test_authenticated_http_capture_survives_runtime_restart_and_fails_closed(self):
        try:
            from fastapi.testclient import TestClient
            from app.capture_api import CaptureRuntime, create_capture_app
            from app.identity import ActorBinding, Credential, CredentialResolver
            from app.main import Settings
            from app.artifact_storage import ArtifactKey, ArtifactStorageUnavailable, OriginalByteStore
            from database.capture_sessions import CaptureSessionStore
            from database.claim_cases import ClaimCaseStore
            from app.evidence_manifest import CANONICAL_SLOTS
            from app.capture_protocols import DEFAULT_CAPTURE_PROTOCOL
        except ModuleNotFoundError as error:
            self.skipTest(f"HTTP integration dependencies unavailable in this test lane: {error.name}")

        cross_tenant_reviewer_token = "G" * 43
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        cross_reviewer_role = "http_reviewer_" + uuid.uuid4().hex[:12]
        cross_reviewer_password = uuid.uuid4().hex
        self.db.f.admin.execute(
            sql.SQL("CREATE ROLE {} LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}")
            .format(sql.Identifier(cross_reviewer_role), sql.Literal(cross_reviewer_password))
        )
        self.db.f.admin.execute(sql.SQL("GRANT faos_app TO {}").format(sql.Identifier(cross_reviewer_role)))
        self.db.f.seed.execute(
            "INSERT INTO faos.tenant_login_bindings(role_oid,role_name,tenant_id,enabled,actor_id,actor_role) "
            "SELECT oid,rolname,%s::uuid,true,'cross-tenant-reviewer','reviewer' FROM pg_roles WHERE rolname=%s",
            (self.db.f.tenants[1], cross_reviewer_role),
        )
        self.db.dsns[cross_reviewer_role] = make_conninfo(
            self.db.f.admin.info.dsn, dbname=self.db.f.db, user=cross_reviewer_role,
            password=cross_reviewer_password,
        )

        def drop_cross_reviewer():
            self.db.f.seed.execute("DELETE FROM faos.tenant_login_bindings WHERE role_name=%s", (cross_reviewer_role,))
            self.db.f.admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(cross_reviewer_role)))

        self.addCleanup(drop_cross_reviewer)
        reviewer_role = next(
            credential.binding.database_role for credential in self.db.credentials
            if credential.binding.actor_id == "claim-reviewer-0"
        )
        credentials = [
            *self.db.credentials,
            Credential(
                hashlib.sha256(cross_tenant_reviewer_token.encode()).hexdigest(),
                ActorBinding(
                    "cross-tenant-reviewer",
                    uuid.UUID(self.db.f.tenants[1]),
                    cross_reviewer_role,
                    "reviewer",
                ),
                int(time.time()) + 3600,
            ),
        ]
        resolver = CredentialResolver(credentials)
        store = CaptureSessionStore(resolver, self.db.dsns)
        claim_cases = ClaimCaseStore(store)

        with tempfile.TemporaryDirectory() as directory:
            storage_root = Path(directory) / "original-evidence"
            storage_root.mkdir(mode=0o700)
            environment = {
                "C2C_ARTIFACT_STORAGE_ROOT": str(storage_root),
                "C2C_VIN_HMAC_PEPPER": "P" * 43,
            }
            with patch.dict(os.environ, environment, clear=False):
                runtime = CaptureRuntime(resolver, store, Settings(), claim_cases)
                with TestClient(create_capture_app(runtime, enable_evidence=True)) as client:
                    collision_id = str(uuid.uuid4())
                    collision_created = client.post(
                        "/v1/collisions",
                        headers={"Authorization": self.db.auth()},
                        json={"collision_id": collision_id, "request_id": str(uuid.uuid4())},
                    )
                    self.assertEqual(collision_created.status_code, 201, collision_created.text)

                    claim_id = str(uuid.uuid4())
                    created = client.post(
                        "/v1/claim-cases",
                        headers={"Authorization": self.db.auth()},
                        json={"claim_id": claim_id, "request_id": str(uuid.uuid4())},
                    )
                    self.assertEqual(created.status_code, 201, created.text)
                    session_id = created.json()["capture_session_id"]
                    linked = client.post(
                        f"/v1/collisions/{collision_id}/claims",
                        headers={"Authorization": self.db.auth()},
                        json={"claim_id": claim_id, "request_id": str(uuid.uuid4())},
                    )
                    self.assertEqual(linked.status_code, 201, linked.text)
                    collision_view = client.get(
                        f"/v1/collisions/{collision_id}",
                        headers={"Authorization": self.db.auth()},
                    )
                    self.assertEqual(collision_view.status_code, 200, collision_view.text)
                    self.assertEqual(collision_view.json()["claims"][0]["capture_session_id"], session_id)
                    self.assertEqual(collision_view.json()["claims"][0]["claim_id"], claim_id)

                    owner_headers = {"Authorization": self.db.owner_auth()}
                    operator_headers = {"Authorization": self.db.auth()}

                    from app.vehicle_intelligence.vpic import VpicClient
                    preview_row = {
                        "VIN": "1HGCM82633A004352", "ErrorCode": "0", "SuggestedVIN": "",
                        "Make": "HONDA", "Model": "Accord", "ModelYear": "2003",
                        "BodyClass": "Sedan", "VehicleType": "PASSENGER CAR",
                    }
                    preview_calls = []
                    preview_decoder = VpicClient(fetcher=lambda *args: (
                        preview_calls.append(args) or (
                            200, "application/json",
                            json.dumps({"Count": 1, "Results": [preview_row]}).encode(),
                        )
                    ))
                    with patch("app.capture_api._vpic_client", preview_decoder):
                        preview = client.post(
                            "/v1/vehicle-decode-preview",
                            headers=operator_headers,
                            json={"request_id": str(uuid.uuid4()), "vin": "1HGCM82633A004352"},
                        )
                    self.assertEqual(preview.status_code, 200, preview.text)
                    self.assertEqual(preview.json()["status"], "DECODED")
                    self.assertEqual(preview.json()["attributes"]["body_class"]["value"], "Sedan")
                    self.assertFalse(preview.json()["persisted_to_incident"])
                    self.assertEqual(len(preview_calls), 1)

                    disclosure_response = client.get("/v1/capture-disclosure", headers=operator_headers)
                    self.assertEqual(disclosure_response.status_code, 200, disclosure_response.text)
                    disclosure = disclosure_response.json()
                    consent_context = client.get(
                        f"/v1/capture-sessions/{session_id}/consent-context", headers=owner_headers,
                    )
                    self.assertEqual(consent_context.status_code, 200, consent_context.text)
                    self.assertEqual(consent_context.json()["capture_protocol_version"], DEFAULT_CAPTURE_PROTOCOL)
                    self.assertEqual(consent_context.json()["disclosure_version"], disclosure["disclosure_version"])
                    self.assertEqual(consent_context.json()["disclosure_sha256"], disclosure["sha256"])
                    consent = client.post(
                        f"/v1/capture-sessions/{session_id}/consent",
                        headers=owner_headers,
                        json={
                            "request_id": str(uuid.uuid4()), "accepted": True, "scope": "capture_review",
                            "capture_protocol_version": DEFAULT_CAPTURE_PROTOCOL,
                            "disclosure_version": disclosure["disclosure_version"],
                            "disclosure_sha256": disclosure["sha256"],
                        },
                    )
                    self.assertEqual(consent.status_code, 200, consent.text)

                    vehicle = client.post(
                        f"/v1/capture-sessions/{session_id}/vehicle-reference",
                        headers=operator_headers,
                        json={"request_id": str(uuid.uuid4()), "vin": "1HGCM82633A004352"},
                    )
                    self.assertEqual(vehicle.status_code, 200, vehicle.text)

                    vehicle_id = str(uuid.uuid4())
                    collision_vehicle = client.post(
                        f"/v1/collisions/{collision_id}/vehicles",
                        headers=operator_headers,
                        json={
                            "claim_id": claim_id,
                            "vehicle_id": vehicle_id,
                            "request_id": str(uuid.uuid4()),
                            "relationship": "INVOLVED",
                        },
                    )
                    self.assertEqual(collision_vehicle.status_code, 201, collision_vehicle.text)
                    self.assertEqual(collision_vehicle.json()["vehicle_id"], vehicle_id)
                    self.assertEqual(collision_vehicle.json()["vin_source"], "CONSENTED_CAPTURE_SESSION")
                    self.assertEqual(collision_vehicle.json()["source_consent_status"], "ACTIVE")
                    self.assertTrue(collision_vehicle.json()["vin_recorded"])
                    self.assertNotIn("vin", collision_vehicle.json())
                    self.assertNotIn("vin_hmac_sha256", collision_vehicle.json())
                    canonical_vehicle = self.db.f.seed.execute(
                        "SELECT vin,vin_hmac_sha256 IS NOT NULL,vin_source,vin_validation_status,"
                        "vin_checksum_status,vin_validation_scope,vin_provenance,"
                        "vin_checksum_applicability,vin_applicability_source "
                        "FROM faos.vehicles WHERE tenant_id=%s AND vehicle_id=%s",
                        (self.db.f.tenants[0], vehicle_id),
                    ).fetchone()
                    self.assertEqual(canonical_vehicle, (
                        None, True, "CONSENTED_CAPTURE_SESSION",
                        "ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED", "PASS",
                        "format-and-check-digit-only", "OPERATOR_CAPTURE_ENTRY", "AUTO", "AUTO_NA_WMI",
                    ))
                    vehicle_event = self.db.f.seed.execute(
                        "SELECT payload_json::jsonb FROM faos.events "
                        "WHERE tenant_id=%s AND session_id=%s AND kind='VEHICLE_RECORDED'",
                        (self.db.f.tenants[0], session_id),
                    ).fetchone()[0]
                    self.assertEqual(vehicle_event["vin"], "1HGCM82633A004352")
                    self.assertEqual(
                        vehicle_event["vin_validation_status"],
                        "ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED",
                    )
                    self.assertEqual(vehicle_event["vin_provenance"], "OPERATOR_CAPTURE_ENTRY")

                    self.assertEqual(collision_vehicle.json()["vin_validation_status"], "ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED")
                    self.assertEqual(collision_vehicle.json()["vin_checksum_status"], "PASS")
                    self.assertEqual(collision_vehicle.json()["vin_validation_scope"], "format-and-check-digit-only")
                    self.assertEqual(collision_vehicle.json()["vin_provenance"], "OPERATOR_CAPTURE_ENTRY")
                    self.assertEqual(collision_vehicle.json()["vin_checksum_applicability"], "AUTO")
                    self.assertEqual(collision_vehicle.json()["vin_applicability_source"], "AUTO_NA_WMI")

                    provider_row = {
                        "VIN": "1HGCM82633A004352", "ErrorCode": "0", "SuggestedVIN": "",
                        "Make": "HONDA", "Model": "Accord", "ModelYear": "2003",
                        "Trim": "EX", "BodyClass": "Sedan", "VehicleType": "PASSENGER CAR",
                        "CurbWeightLB": "", "GVWR": "CLASS 1",
                    }
                    provider_calls = []
                    fake_decoder = VpicClient(fetcher=lambda *args: (
                        provider_calls.append(args) or (
                            200, "application/json",
                            json.dumps({"Count": 1, "Results": [provider_row]}).encode(),
                        )
                    ))
                    profile_request_id = str(uuid.uuid4())
                    with patch("app.capture_api._vpic_client", fake_decoder):
                        decoded = client.post(
                            f"/v1/capture-sessions/{session_id}/vehicle-profile",
                            headers=operator_headers,
                            json={"request_id": profile_request_id, "vin": "1HGCM82633A004352"},
                        )
                        decoded_retry = client.post(
                            f"/v1/capture-sessions/{session_id}/vehicle-profile",
                            headers=operator_headers,
                            json={"request_id": profile_request_id, "vin": "1HGCM82633A004352"},
                        )
                    self.assertEqual(decoded.status_code, 200, decoded.text)
                    self.assertEqual(decoded_retry.status_code, 200, decoded_retry.text)
                    self.assertTrue(decoded_retry.json()["replayed"])
                    self.assertEqual(decoded.json()["status"], "DECODED")
                    self.assertEqual(decoded.json()["provider"], "NHTSA_VPIC")
                    self.assertEqual(decoded.json()["attributes"]["make"]["value"], "HONDA")
                    self.assertEqual(decoded.json()["attributes"]["model_year"]["value"], 2003)
                    self.assertEqual(decoded.json()["physics_input_eligibility"], "NOT_ESTABLISHED")
                    self.assertEqual(decoded.json()["data_classification"], "MANUFACTURER_REPORTED")
                    self.assertEqual(decoded.json()["identity_proof_status"], "NOT_ESTABLISHED")
                    self.assertNotIn("vin", decoded.json())
                    self.assertNotIn("vin_hmac_sha256", decoded.json())
                    self.assertEqual(len(provider_calls), 1)
                    persisted_profile = self.db.f.seed.execute(
                        "SELECT payload_json::jsonb FROM faos.events "
                        "WHERE tenant_id=%s AND session_id=%s AND kind='VEHICLE_PROFILE_DECODED'",
                        (self.db.f.tenants[0], session_id),
                    ).fetchone()
                    self.assertEqual(persisted_profile[0]["provider"], "NHTSA_VPIC")
                    self.assertEqual(persisted_profile[0]["decode_status"], "DECODED")
                    self.assertEqual(len(persisted_profile[0]["response_sha256"]), 64)
                    self.assertEqual(persisted_profile[0]["lookup_basis"], "PUBLIC_MANUFACTURER_SPECIFICATIONS")
                    self.assertNotIn("vin", persisted_profile[0])
                    self.assertNotIn("rawResult", persisted_profile[0])

                    collision_view_with_vehicle = client.get(
                        f"/v1/collisions/{collision_id}",
                        headers=operator_headers,
                    )
                    self.assertEqual(collision_view_with_vehicle.status_code, 200, collision_view_with_vehicle.text)
                    self.assertEqual(collision_view_with_vehicle.json()["vehicles"][0]["vehicle_id"], vehicle_id)
                    self.assertEqual(collision_view_with_vehicle.json()["vehicles"][0]["source_consent_status"], "ACTIVE")
                    self.assertTrue(collision_view_with_vehicle.json()["vehicles"][0]["vin_recorded"])
                    self.assertNotIn("vin", collision_view_with_vehicle.json()["vehicles"][0])

                    originals = {}
                    first_mime_artifact_id = None
                    jpeg_buffer = BytesIO()
                    Image.new("RGB", (64, 64), (128, 132, 136)).save(jpeg_buffer, format="JPEG")
                    valid_jpeg = jpeg_buffer.getvalue()

                    # M1-A: prove one required original end-to-end before expanding
                    # the same canonical session to the complete frozen 12-v1 set.
                    first_slot = CANONICAL_SLOTS[0]
                    first_mime_artifact_id = str(uuid.uuid4())
                    originals[first_mime_artifact_id] = valid_jpeg
                    first_upload = client.post(
                        f"/v1/capture-sessions/{session_id}/artifacts",
                        headers=operator_headers,
                        json={
                            "request_id": str(uuid.uuid4()),
                            "artifact_id": first_mime_artifact_id,
                            "slot": first_slot,
                            "payload_base64": base64.b64encode(valid_jpeg).decode("ascii"),
                            "sha256": hashlib.sha256(valid_jpeg).hexdigest(),
                            "mime_type": "image/jpeg",
                        },
                    )
                    self.assertEqual(first_upload.status_code, 200, first_upload.text)
                    self.assertEqual(first_upload.json()["mime_type"], "image/jpeg")
                    self.assertTrue(first_upload.json()["mime_type_signature_verified"])

                    spine_seal = client.post(
                        f"/v1/capture-sessions/{session_id}/evidence-spine-seal",
                        headers=operator_headers,
                        json={"request_id": str(uuid.uuid4()), "artifact_id": first_mime_artifact_id},
                    )
                    self.assertEqual(spine_seal.status_code, 200, spine_seal.text)
                    self.assertTrue(spine_seal.json()["server_sha256_verified"])
                    self.assertFalse(spine_seal.json()["full_manifest_complete"])
                    self.assertEqual(spine_seal.json()["completeness"], "ONE_REQUIRED_SLOT_OF_12")
                    self.assertEqual(spine_seal.json()["sha256"], hashlib.sha256(valid_jpeg).hexdigest())

                    # Start a separate interpreter and rebuild the app/service
                    # objects before reviewer retrieval; only PostgreSQL and the
                    # persistent original-byte directory survive this boundary.
                    spine_restart_environment = {
                        **os.environ,
                        "C2C_TEST_DSNS": json.dumps(self.db.dsns),
                        "C2C_TEST_TENANT_ID": self.db.f.tenants[0],
                        "C2C_TEST_REVIEWER_ROLE": reviewer_role,
                        "C2C_TEST_REVIEWER_TOKEN": self.db.reviewer_token,
                        "C2C_TEST_SESSION_ID": session_id,
                        "C2C_TEST_ARTIFACT_ID": first_mime_artifact_id,
                        "C2C_TEST_ORIGINAL_B64": base64.b64encode(valid_jpeg).decode("ascii"),
                        "C2C_TEST_EXPECTED_SPINE_DIGEST": spine_seal.json()["evidence_digest"],
                    }
                    spine_restart_script = r'''
import base64, hashlib, json, os, time, uuid
from fastapi.testclient import TestClient
from app.capture_api import CaptureRuntime, create_capture_app
from app.identity import ActorBinding, Credential, CredentialResolver
from app.main import Settings
from database.capture_sessions import CaptureSessionStore
from database.claim_cases import ClaimCaseStore

token = os.environ["C2C_TEST_REVIEWER_TOKEN"]
tenant_id = uuid.UUID(os.environ["C2C_TEST_TENANT_ID"])
credential = Credential(
    hashlib.sha256(token.encode()).hexdigest(),
    ActorBinding("claim-reviewer-0", tenant_id, os.environ["C2C_TEST_REVIEWER_ROLE"], "reviewer"),
    int(time.time()) + 3600,
)
resolver = CredentialResolver([credential])
store = CaptureSessionStore(resolver, json.loads(os.environ["C2C_TEST_DSNS"]))
runtime = CaptureRuntime(resolver, store, Settings(), ClaimCaseStore(store))
session_id = os.environ["C2C_TEST_SESSION_ID"]
artifact_id = os.environ["C2C_TEST_ARTIFACT_ID"]
expected_bytes = base64.b64decode(os.environ["C2C_TEST_ORIGINAL_B64"])
with TestClient(create_capture_app(runtime, enable_evidence=True)) as client:
    headers = {"Authorization": "Bearer " + token}
    details = client.get(f"/v1/review-sessions/{session_id}", headers=headers)
    assert details.status_code == 200, details.text
    assert details.json()["seal_type"] == "SINGLE_ARTIFACT"
    assert details.json()["evidence_digest"] == os.environ["C2C_TEST_EXPECTED_SPINE_DIGEST"]
    original = client.get(f"/v1/review-sessions/{session_id}/artifacts/{artifact_id}", headers=headers)
    assert original.status_code == 200, original.text
    assert original.content == expected_bytes
    decision = client.post(
        f"/v1/capture-sessions/{session_id}/review", headers=headers,
        json={
            "request_id": str(uuid.uuid4()), "disposition": "NOTE_ONLY",
            "reason": "Synthetic reviewer decision after a fresh application process.",
        },
    )
    assert decision.status_code == 200, decision.text
    reviewed = client.get(f"/v1/review-sessions/{session_id}", headers=headers)
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["review"]["disposition"] == "NOTE_ONLY"
    print(json.dumps({
        "seal_type": details.json()["seal_type"],
        "evidence_digest": details.json()["evidence_digest"],
        "artifact_sha256": hashlib.sha256(original.content).hexdigest(),
        "review_actor_id": reviewed.json()["review"]["actor_id"],
        "review_event_id": reviewed.json()["review"]["event_id"],
        "review_disposition": reviewed.json()["review"]["disposition"],
        "process_restarted": True,
    }, sort_keys=True))
'''
                    spine_restart_result = subprocess.run(
                        [sys.executable, "-c", spine_restart_script],
                        env=spine_restart_environment, capture_output=True,
                        text=True, timeout=60, check=False,
                    )
                    self.assertEqual(
                        spine_restart_result.returncode, 0,
                        spine_restart_result.stdout + "\\n" + spine_restart_result.stderr,
                    )
                    spine_restart_proof = json.loads(spine_restart_result.stdout.strip().splitlines()[-1])
                    self.assertTrue(spine_restart_proof["process_restarted"])
                    self.assertEqual(spine_restart_proof["seal_type"], "SINGLE_ARTIFACT")
                    self.assertEqual(spine_restart_proof["evidence_digest"], spine_seal.json()["evidence_digest"])
                    self.assertEqual(spine_restart_proof["artifact_sha256"], hashlib.sha256(valid_jpeg).hexdigest())

                    reviewer_identity = client.get("/v1/identity", headers={"Authorization": self.db.reviewer_auth()})
                    self.assertEqual(reviewer_identity.status_code, 200, reviewer_identity.text)
                    spine_details = client.get(
                        f"/v1/review-sessions/{session_id}", headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(spine_details.status_code, 200, spine_details.text)
                    self.assertEqual(spine_details.json()["seal_type"], "SINGLE_ARTIFACT")
                    self.assertFalse(spine_details.json()["full_manifest_complete"])
                    self.assertEqual(len(spine_details.json()["artifacts"]), 1)
                    spine_original = client.get(
                        f"/v1/review-sessions/{session_id}/artifacts/{first_mime_artifact_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(spine_original.status_code, 200, spine_original.text)
                    self.assertEqual(spine_original.content, valid_jpeg)
                    self.assertEqual(hashlib.sha256(spine_original.content).hexdigest(), spine_seal.json()["sha256"])
                    self.assertEqual(spine_restart_proof["review_disposition"], "NOTE_ONLY")
                    self.assertEqual(spine_restart_proof["review_actor_id"], "claim-reviewer-0")
                    spine_reviewed = client.get(
                        f"/v1/review-sessions/{session_id}", headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(spine_reviewed.status_code, 200, spine_reviewed.text)
                    self.assertEqual(spine_reviewed.json()["review"]["actor_id"], reviewer_identity.json()["actor_id"])
                    self.assertEqual(spine_reviewed.json()["review"]["disposition"], "NOTE_ONLY")
                    self.assertFalse(spine_reviewed.json()["full_manifest_complete"])
                    self.assertTrue(consent.json()["consent_event_id"])
                    self.assertTrue(consent.json()["consented_at"])
                    self.assertTrue(spine_details.json()["sealed_at"])
                    self.assertTrue(spine_reviewed.json()["review"]["reviewed_at"])

                    # Preserve a concrete, inspectable proof record in the CI
                    # artifact rather than relying only on a passing assertion.
                    proof = {
                        "schema": "claim2car-evidence-spine-proof-v1",
                        "verification_status": "VERIFIED_IN_CI_SYNTHETIC_POSTGRES",
                        "session_id": session_id,
                        "capture_protocol_version": DEFAULT_CAPTURE_PROTOCOL,
                        "consent": {
                            "event_id": consent.json()["consent_event_id"],
                            "owner_actor_id": consent.json()["owner_actor_id"],
                            "recorded_at": consent.json()["consented_at"],
                            "disclosure_version": consent.json()["disclosure_version"],
                            "disclosure_sha256": consent.json()["disclosure_sha256"],
                            "capture_protocol_version": consent.json()["capture_protocol_version"],
                            "acknowledgement": consent.json()["disclosure_acknowledgement"],
                        },
                        "artifact": {
                            "artifact_id": first_mime_artifact_id,
                            "slot": first_slot,
                            "sha256": hashlib.sha256(valid_jpeg).hexdigest(),
                            "byte_length": len(valid_jpeg),
                            "retrieved_sha256_after_process_restart": spine_restart_proof["artifact_sha256"],
                            "original_bytes_match": spine_restart_proof["artifact_sha256"] == hashlib.sha256(valid_jpeg).hexdigest(),
                        },
                        "seal": {
                            "event_id": spine_seal.json()["seal_event_id"],
                            "evidence_digest": spine_seal.json()["evidence_digest"],
                            "sealed_at": spine_details.json()["sealed_at"],
                            "server_sha256_verified": spine_seal.json()["server_sha256_verified"],
                            "full_manifest_complete": spine_seal.json()["full_manifest_complete"],
                            "completeness": spine_seal.json()["completeness"],
                        },
                        "restart_recovery": {
                            "fresh_application_process": spine_restart_proof["process_restarted"],
                            "reviewer_retrieved_original": True,
                        },
                        "review": {
                            "event_id": spine_reviewed.json()["review"]["event_id"],
                            "actor_id": spine_reviewed.json()["review"]["actor_id"],
                            "reviewed_at": spine_reviewed.json()["review"]["reviewed_at"],
                            "disposition": spine_reviewed.json()["review"]["disposition"],
                        },
                        "not_claimed": ["offline_browser_sync", "persistent_staging_deployment", "physical_ipad_field_qualification", "full_m1_acceptance"],
                    }
                    proof_path = Path("output/full-suite/evidence-spine-proof.json")
                    proof_path.parent.mkdir(parents=True, exist_ok=True)
                    proof_path.write_text(json.dumps(proof, indent=2, sort_keys=True) + "\\n", encoding="utf-8")

                    # Expand the already-proven session to all remaining required
                    # 12-v1 slots; the one-slot seal remains a separate immutable event.
                    for index, slot in enumerate(CANONICAL_SLOTS[1:], start=1):
                        raw = ("synthetic-http-original:" + slot).encode("ascii")
                        artifact_id = str(uuid.uuid4())
                        originals[artifact_id] = raw
                        upload_body = {
                            "request_id": str(uuid.uuid4()),
                            "artifact_id": artifact_id,
                            "slot": slot,
                            "payload_base64": base64.b64encode(raw).decode("ascii"),
                            "sha256": hashlib.sha256(raw).hexdigest(),
                        }
                        uploaded = client.post(
                            f"/v1/capture-sessions/{session_id}/artifacts",
                            headers=operator_headers,
                            json=upload_body,
                        )
                        self.assertEqual(uploaded.status_code, 200, f"{slot}: {uploaded.text}")

                    quality = client.post(
                        f"/v1/capture-sessions/{session_id}/quality",
                        headers=operator_headers,
                        json={"request_id": str(uuid.uuid4()), "results": {slot: True for slot in CANONICAL_SLOTS}},
                    )
                    self.assertEqual(quality.status_code, 200, quality.text)
                    seal_request_id = str(uuid.uuid4())
                    sealed = client.post(
                        f"/v1/capture-sessions/{session_id}/seal",
                        headers=operator_headers,
                        json={"request_id": seal_request_id},
                    )
                    self.assertEqual(sealed.status_code, 200, sealed.text)
                    self.assertTrue(sealed.json()["root_registered"])
                    self.assertEqual(sealed.json()["vehicle_identity"]["vin"], "1HGCM82633A004352")
                    self.assertEqual(
                        sealed.json()["vehicle_identity"]["vin_validation_status"],
                        "ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED",
                    )
                    manifest_digest = sealed.json()["manifest_digest"]
                    seal_retry = client.post(
                        f"/v1/capture-sessions/{session_id}/seal",
                        headers=operator_headers,
                        json={"request_id": seal_request_id},
                    )
                    self.assertEqual(seal_retry.status_code, 200, seal_retry.text)
                    self.assertTrue(seal_retry.json()["root_registered"])
                    self.assertTrue(seal_retry.json()["replayed"])
                    self.assertEqual(seal_retry.json()["manifest_digest"], manifest_digest)
                    root = self.db.f.seed.execute(
                        "SELECT manifest_digest,shot_list_version,seal_sequence,seal_chain_hash,"
                        "context_binding_hash,binding_version FROM faos.manifest_roots "
                        "WHERE tenant_id=%s AND session_id=%s",
                        (self.db.f.tenants[0], session_id),
                    ).fetchone()
                    self.assertIsNotNone(root, "CAPTURE_SEAL_DID_NOT_REGISTER_MANIFEST_ROOT")
                    self.assertEqual(root[0], manifest_digest)
                    self.assertEqual(root[1], DEFAULT_CAPTURE_PROTOCOL)
                    self.assertGreater(root[2], 0)
                    self.assertRegex(root[3], r"^[0-9a-f]{64}$")
                    self.assertRegex(root[4], r"^[0-9a-f]{64}$")
                    self.assertEqual(root[5], "manifest-context-v1")
                    seal_id = self.db.f.seed.execute(
                        "SELECT seal_event_id FROM faos.manifest_roots "
                        "WHERE tenant_id=%s AND session_id=%s",
                        (self.db.f.tenants[0], session_id),
                    ).fetchone()[0]
                    self.assertTrue(self.db.f.seed.execute(
                        "SELECT faos.verify_manifest_root_binding(%s::uuid,%s::text,%s::text)",
                        (self.db.f.tenants[0], session_id, seal_id),
                    ).fetchone()[0])

                    # Restart a separate interpreter immediately after sealing.
                    # It must reconstruct the reviewer path from the PostgreSQL
                    # journal and the durable original-byte store.
                    process_artifact_id, process_original = next(iter(originals.items()))
                    process_environment = {
                        **os.environ,
                        "C2C_TEST_DSNS": json.dumps(self.db.dsns),
                        "C2C_TEST_TENANT_ID": self.db.f.tenants[0],
                        "C2C_TEST_REVIEWER_ROLE": reviewer_role,
                        "C2C_TEST_REVIEWER_TOKEN": self.db.reviewer_token,
                        "C2C_TEST_SESSION_ID": session_id,
                        "C2C_TEST_ARTIFACT_ID": process_artifact_id,
                        "C2C_TEST_ORIGINAL_B64": base64.b64encode(process_original).decode("ascii"),
                        "C2C_TEST_EXPECTED_MANIFEST": manifest_digest,
                    }
                    process_script = r'''
import base64, hashlib, json, os, time, uuid
from fastapi.testclient import TestClient
from app.capture_api import CaptureRuntime, create_capture_app
from app.identity import ActorBinding, Credential, CredentialResolver
from app.main import Settings
from database.capture_sessions import CaptureSessionStore
from database.claim_cases import ClaimCaseStore

token = os.environ["C2C_TEST_REVIEWER_TOKEN"]
tenant_id = uuid.UUID(os.environ["C2C_TEST_TENANT_ID"])
credential = Credential(
    hashlib.sha256(token.encode()).hexdigest(),
    ActorBinding("claim-reviewer-0", tenant_id, os.environ["C2C_TEST_REVIEWER_ROLE"], "reviewer"),
    int(time.time()) + 3600,
)
resolver = CredentialResolver([credential])
store = CaptureSessionStore(resolver, json.loads(os.environ["C2C_TEST_DSNS"]))
runtime = CaptureRuntime(resolver, store, Settings(), ClaimCaseStore(store))
session_id = os.environ["C2C_TEST_SESSION_ID"]
artifact_id = os.environ["C2C_TEST_ARTIFACT_ID"]
expected_bytes = base64.b64decode(os.environ["C2C_TEST_ORIGINAL_B64"])
with TestClient(create_capture_app(runtime, enable_evidence=True)) as client:
    headers = {"Authorization": "Bearer " + token}
    details = client.get(f"/v1/review-sessions/{session_id}", headers=headers)
    assert details.status_code == 200, details.text
    assert details.json()["manifest_digest"] == os.environ["C2C_TEST_EXPECTED_MANIFEST"]
    assert "vin" not in details.json().get("vehicle_identity", {})
    assert "vin_hmac_sha256" not in details.json().get("vehicle_identity", {})
    assert "vin_hmac_sha256" not in details.json().get("vehicle_profile", {})
    original = client.get(f"/v1/review-sessions/{session_id}/artifacts/{artifact_id}", headers=headers)
    assert original.status_code == 200, original.text
    assert original.content == expected_bytes
    print(json.dumps({
        "manifest_digest": details.json()["manifest_digest"],
        "artifact_sha256": hashlib.sha256(original.content).hexdigest(),
        "artifact_id": artifact_id,
        "process_restarted": True,
    }, sort_keys=True))
'''
                    process_result = subprocess.run(
                        [sys.executable, "-c", process_script],
                        env=process_environment,
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                    self.assertEqual(
                        process_result.returncode, 0,
                        process_result.stdout + "\n" + process_result.stderr,
                    )
                    process_result_payload = json.loads(process_result.stdout.strip().splitlines()[-1])
                    self.assertTrue(process_result_payload["process_restarted"])
                    self.assertEqual(process_result_payload["manifest_digest"], manifest_digest)
                    self.assertEqual(
                        process_result_payload["artifact_sha256"],
                        hashlib.sha256(process_original).hexdigest(),
                    )

                    cross_tenant = client.get(
                        f"/v1/review-sessions/{session_id}",
                        headers={"Authorization": f"Bearer {cross_tenant_reviewer_token}"},
                    )
                    self.assertEqual(cross_tenant.status_code, 404)
                    reviewed = client.post(
                        f"/v1/capture-sessions/{session_id}/review",
                        headers={"Authorization": self.db.reviewer_auth()},
                        json={
                            "request_id": str(uuid.uuid4()),
                            "disposition": "NOTE_ONLY",
                            "reason": "Synthetic report-generation test; no real claim decision.",
                        },
                    )
                    self.assertEqual(reviewed.status_code, 200, reviewed.text)

                # Rebuild runtime and database service objects, retaining only
                # PostgreSQL rows and the provisioned evidence directory.
                restarted_store = CaptureSessionStore(resolver, self.db.dsns)
                restarted_runtime = CaptureRuntime(
                    resolver,
                    restarted_store,
                    Settings(),
                    ClaimCaseStore(restarted_store),
                )
                with TestClient(create_capture_app(restarted_runtime, enable_evidence=True)) as restarted:
                    reviewed = restarted.post(
                        f"/v1/capture-sessions/{session_id}/review",
                        headers={"Authorization": self.db.reviewer_auth()},
                        json={
                            "request_id": str(uuid.uuid4()),
                            "disposition": "NOTE_ONLY",
                            "reason": "Synthetic integration review; no physical damage conclusion.",
                        },
                    )
                    self.assertEqual(reviewed.status_code, 200, reviewed.text)
                    details = restarted.get(
                        f"/v1/review-sessions/{session_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(details.status_code, 200, details.text)
                    self.assertEqual(details.json()["manifest_digest"], manifest_digest)
                    self.assertEqual(len(details.json()["artifacts"]), len(CANONICAL_SLOTS))
                    self.assertEqual(details.json()["review"]["actor_id"], "claim-reviewer-0")
                    first_artifact_id, first_bytes = next(iter(originals.items()))
                    first_artifact_details = next(
                        item for item in details.json()["artifacts"]
                        if item["artifact_id"] == first_artifact_id
                    )
                    self.assertEqual(first_artifact_details["mime_type"], "image/jpeg")
                    self.assertTrue(first_artifact_details["mime_type_signature_verified"])
                    first_artifact_id, first_bytes = next(iter(originals.items()))
                    report_request_id = str(uuid.uuid4())
                    report_request = {
                        "request_id": report_request_id,
                        "vehicle_description": "2003 Honda Accord (synthetic integration fixture)",
                        "findings": [{
                            "finding_id": "D-HTTP-001",
                            "component": "Front bumper",
                            "vehicle_location": "Front center",
                            "damage_type": "surface deformation candidate",
                            "observation": "Synthetic fixture region for report rendering.",
                            "evidence_artifact_id": first_artifact_id,
                            "bbox_normalized": [0.2, 0.2, 0.7, 0.7],
                            "status": "CONFIRMED_BY_REVIEWER",
                            "limitations": "Synthetic image; no real damage conclusion.",
                        }],
                        "estimate_lines": [{
                            "line_id": "L-HTTP-001",
                            "category": "BODY_LABOR",
                            "description": "Synthetic body labor line",
                            "quantity": "1.5",
                            "unit": "hours",
                            "unit_price_cents": 8000,
                            "source_name": "Synthetic shop rate matrix",
                            "source_reference": "TEST-RATE-001",
                            "effective_date": "2026-11-24",
                            "related_finding_id": "D-HTTP-001",
                        }],
                        "camera_angles": {
                            first_artifact_id: {"yaw_degrees": 25, "pitch_degrees": -2, "roll_degrees": 0},
                        },
                    }
                    report = restarted.post(
                        f"/v1/review-sessions/{session_id}/damage-assessment-report",
                        headers={"Authorization": self.db.reviewer_auth()},
                        json=report_request,
                    )
                    self.assertEqual(report.status_code, 200, report.text)
                    self.assertTrue(report.content.startswith(b"%PDF-"))
                    self.assertEqual(report.headers["content-type"], "application/pdf")
                    report_artifact_id = report.headers["x-report-artifact-id"]
                    first_report_artifact_id = report_artifact_id
                    first_report_json_artifact_id = report.headers["x-report-json-artifact-id"]
                    report_sha = report.headers["x-report-sha256"]
                    report_path = storage_root / self.db.f.tenants[0] / session_id / (report_artifact_id + ".report-pdf")
                    report_json_artifact_id = report.headers["x-report-json-artifact-id"]
                    report_json_sha = report.headers["x-report-json-sha256"]
                    report_json_path = storage_root / self.db.f.tenants[0] / session_id / (report_json_artifact_id + ".report-json")
                    self.assertTrue(
                        report_path.exists(),
                        "DAMAGE_REPORT_BYTES_NOT_PERSISTED expected="
                        + str(report_path)
                        + " stored_files="
                        + repr(sorted(str(item.relative_to(storage_root)) for item in storage_root.rglob("*") if item.is_file())),
                    )
                    self.assertTrue(report_json_path.exists(), "DAMAGE_REPORT_JSON_BYTES_NOT_PERSISTED")
                    self.assertNotIn(first_bytes, report.content, "REPORT_EMBEDDED_ORIGINAL_BYTES_INSTEAD_OF_REFERENCING_IMMUTABLE_KEY")
                    self.assertEqual(hashlib.sha256(report.content).hexdigest(), report_sha)
                    report_retry = restarted.post(
                        f"/v1/review-sessions/{session_id}/damage-assessment-report",
                        headers={"Authorization": self.db.reviewer_auth()},
                        json=report_request,
                    )
                    self.assertEqual(report_retry.status_code, 200, report_retry.text)
                    self.assertEqual(report_retry.content, report.content)
                    self.assertEqual(report_retry.headers["x-report-json-artifact-id"], report_json_artifact_id)
                    self.assertEqual(report_retry.headers["x-report-json-sha256"], report_json_sha)
                    self.assertEqual(report_retry.headers["x-report-json-artifact-id"], report_json_artifact_id)
                    self.assertEqual(report_retry.headers["x-report-json-sha256"], report_json_sha)
                    altered_request = {**report_request, "vehicle_description": "Altered vehicle"}
                    altered_retry = restarted.post(
                        f"/v1/review-sessions/{session_id}/damage-assessment-report",
                        headers={"Authorization": self.db.reviewer_auth()},
                        json=altered_request,
                    )
                    self.assertEqual(altered_retry.status_code, 409)
                    report_download = restarted.get(
                        f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(report_download.status_code, 200, report_download.text)
                    self.assertEqual(report_download.content, report.content)
                    report_json_download = restarted.get(
                        f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}/json",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(report_json_download.status_code, 200, report_json_download.text)
                    self.assertEqual(hashlib.sha256(report_json_download.content).hexdigest(), report_json_sha)
                    carrier_payload = report_json_download.json()
                    self.assertEqual(carrier_payload["capture_protocol_version"], DEFAULT_CAPTURE_PROTOCOL)
                    self.assertIn("A bounding box is a suspect-region identifier only", carrier_payload["disclosures"][0])
                    carrier_finding = carrier_payload["findings"][0]
                    self.assertEqual(carrier_finding["slot_id"], CANONICAL_SLOTS[0])
                    self.assertEqual(carrier_finding["bbox_normalized"], {
                        "x_min": 0.2, "y_min": 0.2, "x_max": 0.7, "y_max": 0.7,
                    })
                    self.assertEqual(carrier_finding["reviewer_attribution"]["actor_id"], "claim-reviewer-0")
                    self.assertTrue(carrier_finding["reviewer_attribution"]["reviewed_at"])
                    self.assertEqual(carrier_finding["source_image"]["artifact_id"], first_artifact_id)
                    self.assertEqual(
                        carrier_finding["source_image"]["storage_key"],
                        f"{self.db.f.tenants[0]}/{session_id}/{first_artifact_id}.original",
                    )
                    self.assertEqual(carrier_finding["source_image"]["sha256"], hashlib.sha256(first_bytes).hexdigest())
                    self.assertIn(b"A bounding box is a suspect-region identifier only", report.content)
                    self.assertIn(carrier_finding["source_image"]["storage_key"].encode("utf-8"), report.content)
                    self.assertEqual(
                        carrier_finding["bbox_disclosure"],
                        "A bounding box is a suspect-region identifier only. It is not a measured dimension, calibrated geometry, or a structural-severity claim.",
                    )
                    self.assertEqual(carrier_finding["camera_angle"]["yaw_degrees"], 25)
                    self.assertEqual(report_json_download.headers["x-report-json-artifact-id"], report_json_artifact_id)
                    report_event = self.db.f.seed.execute(
                        "SELECT payload_json FROM faos.events WHERE tenant_id=%s AND session_id=%s "
                        "AND kind='DAMAGE_ASSESSMENT_REPORT_GENERATED' AND payload_json::jsonb->>'request_id'=%s",
                        (self.db.f.tenants[0], session_id, report_artifact_id),
                    ).fetchall()
                    self.assertEqual(len(report_event), 1, "DAMAGE_REPORT_REGISTRY_EVENT_NOT_UNIQUE")
                    report_event_payload = json.loads(report_event[0][0])
                    self.assertEqual(report_event_payload["report_json_artifact_id"], report_json_artifact_id)
                    self.assertEqual(report_event_payload["report_json_sha256"], report_json_sha)

                    fresh_store = CaptureSessionStore(resolver, self.db.dsns)
                    fresh_runtime = CaptureRuntime(resolver, fresh_store, Settings(), ClaimCaseStore(fresh_store))
                    with TestClient(create_capture_app(fresh_runtime, enable_evidence=True)) as fresh:
                        fresh_pdf = fresh.get(
                            f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}",
                            headers={"Authorization": self.db.reviewer_auth()},
                        )
                        fresh_json = fresh.get(
                            f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}/json",
                            headers={"Authorization": self.db.reviewer_auth()},
                        )
                        self.assertEqual(fresh_pdf.status_code, 200, fresh_pdf.text)
                        self.assertEqual(fresh_pdf.content, report.content)
                        self.assertEqual(fresh_json.status_code, 200, fresh_json.text)
                        self.assertEqual(fresh_json.content, report_json_download.content)

                    # A separate interpreter must retrieve both persisted report
                    # carriers using only the durable PostgreSQL registry and store.
                    report_process_environment = {
                        **os.environ,
                        "C2C_TEST_DSNS": json.dumps(self.db.dsns),
                        "C2C_TEST_TENANT_ID": self.db.f.tenants[0],
                        "C2C_TEST_REVIEWER_ROLE": reviewer_role,
                        "C2C_TEST_REVIEWER_TOKEN": self.db.reviewer_token,
                        "C2C_TEST_SESSION_ID": session_id,
                        "C2C_TEST_REPORT_ID": report_artifact_id,
                        "C2C_TEST_REPORT_SHA256": report_sha,
                        "C2C_TEST_REPORT_JSON_SHA256": report_json_sha,
                    }
                    report_process_script = r'''
import hashlib, json, os, time, uuid
from fastapi.testclient import TestClient
from app.capture_api import CaptureRuntime, create_capture_app
from app.identity import ActorBinding, Credential, CredentialResolver
from app.main import Settings
from database.capture_sessions import CaptureSessionStore
from database.claim_cases import ClaimCaseStore

token = os.environ["C2C_TEST_REVIEWER_TOKEN"]
tenant_id = uuid.UUID(os.environ["C2C_TEST_TENANT_ID"])
credential = Credential(
    hashlib.sha256(token.encode()).hexdigest(),
    ActorBinding("claim-reviewer-0", tenant_id, os.environ["C2C_TEST_REVIEWER_ROLE"], "reviewer"),
    int(time.time()) + 3600,
)
resolver = CredentialResolver([credential])
store = CaptureSessionStore(resolver, json.loads(os.environ["C2C_TEST_DSNS"]))
runtime = CaptureRuntime(resolver, store, Settings(), ClaimCaseStore(store))
session_id = os.environ["C2C_TEST_SESSION_ID"]
report_id = os.environ["C2C_TEST_REPORT_ID"]
with TestClient(create_capture_app(runtime, enable_evidence=True)) as client:
    headers = {"Authorization": "Bearer " + token}
    pdf = client.get(f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_id}", headers=headers)
    carrier = client.get(f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_id}/json", headers=headers)
    assert pdf.status_code == 200, pdf.text
    assert carrier.status_code == 200, carrier.text
    assert hashlib.sha256(pdf.content).hexdigest() == os.environ["C2C_TEST_REPORT_SHA256"]
    assert hashlib.sha256(carrier.content).hexdigest() == os.environ["C2C_TEST_REPORT_JSON_SHA256"]
    print(json.dumps({"pdf_sha256": hashlib.sha256(pdf.content).hexdigest(),
                      "json_sha256": hashlib.sha256(carrier.content).hexdigest(),
                      "process_restarted": True}, sort_keys=True))
'''
                    report_process_result = subprocess.run(
                        [sys.executable, "-c", report_process_script],
                        env=report_process_environment,
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                    self.assertEqual(
                        report_process_result.returncode, 0,
                        report_process_result.stdout + "\n" + report_process_result.stderr,
                    )
                    report_process_payload = json.loads(report_process_result.stdout.strip().splitlines()[-1])
                    self.assertTrue(report_process_payload["process_restarted"])
                    self.assertEqual(report_process_payload["pdf_sha256"], report_sha)
                    self.assertEqual(report_process_payload["json_sha256"], report_json_sha)

                    # A corrupted persisted PDF must fail closed and leave a durable audit event.
                    report_path.write_bytes(b"tampered synthetic report bytes")
                    tampered_report = restarted.get(
                        f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(tampered_report.status_code, 409, tampered_report.text)
                    self.assertEqual(
                        tampered_report.json(), {"detail": "EVIDENCE_ARTIFACT_INTEGRITY_FAILURE"},
                    )
                    report_integrity_audit = self.db.f.seed.execute(
                        "SELECT payload_json FROM faos.events "
                        "WHERE tenant_id=%s AND session_id=%s AND kind='ARTIFACT_INTEGRITY_FAILURE_RECORDED' "
                        "AND payload_json::jsonb->>'artifact_id'=%s",
                        (self.db.f.tenants[0], session_id, report_artifact_id),
                    ).fetchall()
                    self.assertEqual(len(report_integrity_audit), 1, "DAMAGE_REPORT_TAMPER_AUDIT_NOT_DURABLE")
                    self.assertEqual(
                        json.loads(report_integrity_audit[0][0])["failure_code"], "ARTIFACT_HASH_MISMATCH",
                    )

                    collision_evidence = restarted.get(
                        f"/v1/review-collisions/{collision_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(collision_evidence.status_code, 200, collision_evidence.text)
                    self.assertEqual(len(collision_evidence.json()["claims"]), 1)
                    self.assertEqual(collision_evidence.json()["claims"][0]["claim_id"], claim_id)
                    self.assertEqual(collision_evidence.json()["claims"][0]["capture_session_id"], session_id)
                    self.assertEqual(collision_evidence.json()["claims"][0]["evidence_status"], "READY")
                    self.assertEqual(
                        collision_evidence.json()["claims"][0]["evidence"]["manifest_digest"],
                        manifest_digest,
                    )
                    first_bytes = originals[first_mime_artifact_id]
                    report_request_id = str(uuid.uuid4())
                    report_request = {
                        "request_id": report_request_id,
                        "vehicle_description": "2003 Honda Accord (synthetic integration fixture)",
                        "findings": [{
                            "finding_id": "D-HTTP-001",
                            "component": "Front bumper",
                            "vehicle_location": "Front center",
                            "damage_type": "surface deformation candidate",
                            "observation": "Synthetic fixture region for report rendering.",
                            "evidence_artifact_id": first_mime_artifact_id,
                            "bbox_normalized": [0.2, 0.2, 0.7, 0.7],
                            "status": "CONFIRMED_BY_REVIEWER",
                            "limitations": "Synthetic image; no real damage conclusion.",
                        }],
                        "estimate_lines": [{
                            "line_id": "L-HTTP-001",
                            "category": "BODY_LABOR",
                            "description": "Synthetic body labor line",
                            "quantity": "1.5",
                            "unit": "hours",
                            "unit_price_cents": 8000,
                            "source_name": "Synthetic shop rate matrix",
                            "source_reference": "TEST-RATE-001",
                            "effective_date": "2026-11-24",
                            "related_finding_id": "D-HTTP-001",
                        }],
                        "camera_angles": {
                            first_mime_artifact_id: {"yaw_degrees": 25, "pitch_degrees": -2, "roll_degrees": 0},
                        },
                    }
                    report = restarted.post(
                        f"/v1/review-sessions/{session_id}/damage-assessment-report",
                        headers={"Authorization": self.db.reviewer_auth()},
                        json=report_request,
                    )
                    self.assertEqual(report.status_code, 200, report.text)
                    self.assertTrue(report.content.startswith(b"%PDF-"))
                    self.assertEqual(report.headers["content-type"], "application/pdf")
                    report_artifact_id = report.headers["x-report-artifact-id"]
                    report_sha = report.headers["x-report-sha256"]
                    report_path = storage_root / self.db.f.tenants[0] / session_id / (report_artifact_id + ".report-pdf")
                    report_json_artifact_id = report.headers["x-report-json-artifact-id"]
                    report_json_sha = report.headers["x-report-json-sha256"]
                    report_json_path = storage_root / self.db.f.tenants[0] / session_id / (report_json_artifact_id + ".report-json")
                    self.assertTrue(report_path.exists(), "DAMAGE_REPORT_BYTES_NOT_PERSISTED")
                    self.assertTrue(report_json_path.exists(), "DAMAGE_REPORT_JSON_BYTES_NOT_PERSISTED")
                    self.assertNotIn(first_bytes, report.content, "REPORT_EMBEDDED_ORIGINAL_BYTES_INSTEAD_OF_REFERENCING_IMMUTABLE_KEY")
                    self.assertEqual(hashlib.sha256(report.content).hexdigest(), report_sha)
                    report_retry = restarted.post(
                        f"/v1/review-sessions/{session_id}/damage-assessment-report",
                        headers={"Authorization": self.db.reviewer_auth()},
                        json=report_request,
                    )
                    self.assertEqual(report_retry.status_code, 200, report_retry.text)
                    self.assertEqual(report_retry.content, report.content)
                    self.assertEqual(report_retry.headers["x-report-json-artifact-id"], report_json_artifact_id)
                    self.assertEqual(report_retry.headers["x-report-json-sha256"], report_json_sha)
                    self.assertEqual(report_retry.headers["x-report-json-artifact-id"], report_json_artifact_id)
                    self.assertEqual(report_retry.headers["x-report-json-sha256"], report_json_sha)
                    altered_request = {**report_request, "vehicle_description": "Altered vehicle"}
                    altered_retry = restarted.post(
                        f"/v1/review-sessions/{session_id}/damage-assessment-report",
                        headers={"Authorization": self.db.reviewer_auth()},
                        json=altered_request,
                    )
                    self.assertEqual(altered_retry.status_code, 409)
                    report_download = restarted.get(
                        f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(report_download.status_code, 200, report_download.text)
                    self.assertEqual(report_download.content, report.content)
                    report_json_download = restarted.get(
                        f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}/json",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(report_json_download.status_code, 200, report_json_download.text)
                    self.assertEqual(hashlib.sha256(report_json_download.content).hexdigest(), report_json_sha)
                    carrier_payload = report_json_download.json()
                    self.assertEqual(carrier_payload["capture_protocol_version"], DEFAULT_CAPTURE_PROTOCOL)
                    self.assertIn("A bounding box is a suspect-region identifier only", carrier_payload["disclosures"][0])
                    carrier_finding = carrier_payload["findings"][0]
                    self.assertEqual(carrier_finding["slot_id"], CANONICAL_SLOTS[0])
                    self.assertEqual(carrier_finding["bbox_normalized"], {
                        "x_min": 0.2, "y_min": 0.2, "x_max": 0.7, "y_max": 0.7,
                    })
                    self.assertEqual(carrier_finding["reviewer_attribution"]["actor_id"], "claim-reviewer-0")
                    self.assertTrue(carrier_finding["reviewer_attribution"]["reviewed_at"])
                    self.assertEqual(carrier_finding["source_image"]["artifact_id"], first_mime_artifact_id)
                    self.assertEqual(
                        carrier_finding["source_image"]["storage_key"],
                        f"{self.db.f.tenants[0]}/{session_id}/{first_mime_artifact_id}.original",
                    )
                    self.assertEqual(carrier_finding["source_image"]["sha256"], hashlib.sha256(first_bytes).hexdigest())
                    self.assertIn(b"A bounding box is a suspect-region identifier only", report.content)
                    self.assertIn(carrier_finding["source_image"]["storage_key"].encode("utf-8"), report.content)
                    self.assertEqual(
                        carrier_finding["bbox_disclosure"],
                        "A bounding box is a suspect-region identifier only. It is not a measured dimension, calibrated geometry, or a structural-severity claim.",
                    )
                    self.assertEqual(carrier_finding["camera_angle"]["yaw_degrees"], 25)
                    self.assertEqual(report_json_download.headers["x-report-json-artifact-id"], report_json_artifact_id)
                    report_event = self.db.f.seed.execute(
                        "SELECT payload_json FROM faos.events WHERE tenant_id=%s AND session_id=%s "
                        "AND kind='DAMAGE_ASSESSMENT_REPORT_GENERATED' AND payload_json::jsonb->>'request_id'=%s",
                        (self.db.f.tenants[0], session_id, report_artifact_id),
                    ).fetchall()
                    self.assertEqual(len(report_event), 1, "DAMAGE_REPORT_REGISTRY_EVENT_NOT_UNIQUE")
                    report_event_payload = json.loads(report_event[0][0])
                    self.assertEqual(report_event_payload["report_json_artifact_id"], report_json_artifact_id)
                    self.assertEqual(report_event_payload["report_json_sha256"], report_json_sha)

                    fresh_store = CaptureSessionStore(resolver, self.db.dsns)
                    fresh_runtime = CaptureRuntime(resolver, fresh_store, Settings(), ClaimCaseStore(fresh_store))
                    with TestClient(create_capture_app(fresh_runtime, enable_evidence=True)) as fresh:
                        fresh_pdf = fresh.get(
                            f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}",
                            headers={"Authorization": self.db.reviewer_auth()},
                        )
                        fresh_json = fresh.get(
                            f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}/json",
                            headers={"Authorization": self.db.reviewer_auth()},
                        )
                        self.assertEqual(fresh_pdf.status_code, 200, fresh_pdf.text)
                        self.assertEqual(fresh_pdf.content, report.content)
                        self.assertEqual(fresh_json.status_code, 200, fresh_json.text)
                        self.assertEqual(fresh_json.content, report_json_download.content)

                    # A separate interpreter must retrieve both persisted report
                    # carriers using only the durable PostgreSQL registry and store.
                    report_process_environment = {
                        **os.environ,
                        "C2C_TEST_DSNS": json.dumps(self.db.dsns),
                        "C2C_TEST_TENANT_ID": self.db.f.tenants[0],
                        "C2C_TEST_REVIEWER_ROLE": reviewer_role,
                        "C2C_TEST_REVIEWER_TOKEN": self.db.reviewer_token,
                        "C2C_TEST_SESSION_ID": session_id,
                        "C2C_TEST_REPORT_ID": report_artifact_id,
                        "C2C_TEST_REPORT_SHA256": report_sha,
                        "C2C_TEST_REPORT_JSON_SHA256": report_json_sha,
                    }
                    report_process_script = r'''
import hashlib, json, os, time, uuid
from fastapi.testclient import TestClient
from app.capture_api import CaptureRuntime, create_capture_app
from app.identity import ActorBinding, Credential, CredentialResolver
from app.main import Settings
from database.capture_sessions import CaptureSessionStore
from database.claim_cases import ClaimCaseStore

token = os.environ["C2C_TEST_REVIEWER_TOKEN"]
tenant_id = uuid.UUID(os.environ["C2C_TEST_TENANT_ID"])
credential = Credential(
    hashlib.sha256(token.encode()).hexdigest(),
    ActorBinding("claim-reviewer-0", tenant_id, os.environ["C2C_TEST_REVIEWER_ROLE"], "reviewer"),
    int(time.time()) + 3600,
)
resolver = CredentialResolver([credential])
store = CaptureSessionStore(resolver, json.loads(os.environ["C2C_TEST_DSNS"]))
runtime = CaptureRuntime(resolver, store, Settings(), ClaimCaseStore(store))
session_id = os.environ["C2C_TEST_SESSION_ID"]
report_id = os.environ["C2C_TEST_REPORT_ID"]
with TestClient(create_capture_app(runtime, enable_evidence=True)) as client:
    headers = {"Authorization": "Bearer " + token}
    pdf = client.get(f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_id}", headers=headers)
    carrier = client.get(f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_id}/json", headers=headers)
    assert pdf.status_code == 200, pdf.text
    assert carrier.status_code == 200, carrier.text
    assert hashlib.sha256(pdf.content).hexdigest() == os.environ["C2C_TEST_REPORT_SHA256"]
    assert hashlib.sha256(carrier.content).hexdigest() == os.environ["C2C_TEST_REPORT_JSON_SHA256"]
    print(json.dumps({"pdf_sha256": hashlib.sha256(pdf.content).hexdigest(),
                      "json_sha256": hashlib.sha256(carrier.content).hexdigest(),
                      "process_restarted": True}, sort_keys=True))
'''
                    report_process_result = subprocess.run(
                        [sys.executable, "-c", report_process_script],
                        env=report_process_environment,
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                    self.assertEqual(
                        report_process_result.returncode, 0,
                        report_process_result.stdout + "\n" + report_process_result.stderr,
                    )
                    report_process_payload = json.loads(report_process_result.stdout.strip().splitlines()[-1])
                    self.assertTrue(report_process_payload["process_restarted"])
                    self.assertEqual(report_process_payload["pdf_sha256"], report_sha)
                    self.assertEqual(report_process_payload["json_sha256"], report_json_sha)

                    # A corrupted persisted PDF must fail closed and leave a durable audit event.
                    report_path.write_bytes(b"tampered synthetic report bytes")
                    tampered_report = restarted.get(
                        f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(tampered_report.status_code, 409, tampered_report.text)
                    self.assertEqual(
                        tampered_report.json(), {"detail": "EVIDENCE_ARTIFACT_INTEGRITY_FAILURE"},
                    )
                    report_integrity_audit = self.db.f.seed.execute(
                        "SELECT payload_json FROM faos.events "
                        "WHERE tenant_id=%s AND session_id=%s AND kind='ARTIFACT_INTEGRITY_FAILURE_RECORDED' "
                        "AND payload_json::jsonb->>'artifact_id'=%s",
                        (self.db.f.tenants[0], session_id, report_artifact_id),
                    ).fetchall()
                    self.assertEqual(
                        len(report_integrity_audit), 1,
                        "DAMAGE_REPORT_TAMPER_AUDIT_NOT_DURABLE: "
                        + json.dumps([json.loads(row[0]) for row in report_integrity_audit], sort_keys=True),
                    )
                    self.assertEqual(
                        json.loads(report_integrity_audit[0][0])["failure_code"], "ARTIFACT_HASH_MISMATCH",
                    )

                    collision_evidence = restarted.get(
                        f"/v1/review-collisions/{collision_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(collision_evidence.status_code, 200, collision_evidence.text)
                    self.assertEqual(len(collision_evidence.json()["claims"]), 1)
                    self.assertEqual(collision_evidence.json()["claims"][0]["claim_id"], claim_id)
                    self.assertEqual(collision_evidence.json()["claims"][0]["capture_session_id"], session_id)
                    self.assertEqual(collision_evidence.json()["claims"][0]["evidence_status"], "READY")
                    self.assertEqual(
                        collision_evidence.json()["claims"][0]["evidence"]["manifest_digest"],
                        manifest_digest,
                    )
                    collision_view_after_restart = restarted.get(
                        f"/v1/collisions/{collision_id}",
                        headers={"Authorization": self.db.auth()},
                    )
                    self.assertEqual(collision_view_after_restart.status_code, 200, collision_view_after_restart.text)
                    self.assertEqual(collision_view_after_restart.json()["vehicles"][0]["vehicle_id"], vehicle_id)
                    self.assertEqual(collision_view_after_restart.json()["vehicles"][0]["source_consent_status"], "ACTIVE")
                    self.assertEqual(collision_view_after_restart.json()["vehicles"][0]["vehicle_profile_status"], "DECODED")
                    self.assertEqual(
                        collision_view_after_restart.json()["vehicles"][0]["vehicle_profile"]["make"]["value"],
                        "HONDA",
                    )

                    removed_decode_consent = restarted.post(
                        f"/v1/capture-sessions/{session_id}/vehicle-decode-consent",
                        headers={"Authorization": self.db.owner_auth()},
                        json={
                            "request_id": str(uuid.uuid4()),
                            "accepted": False,
                            "scope": "nhtsa_vpic_decode",
                            "disclosure_version": "vehicle-decode-disclosure-v1",
                        },
                    )
                    self.assertEqual(removed_decode_consent.status_code, 404)
                    profile_without_separate_consent = restarted.get(
                        f"/v1/collisions/{collision_id}",
                        headers={"Authorization": self.db.auth()},
                    )
                    self.assertEqual(profile_without_separate_consent.status_code, 200)
                    self.assertEqual(profile_without_separate_consent.json()["vehicles"][0]["vehicle_profile_status"], "DECODED")
                    self.assertEqual(
                        profile_without_separate_consent.json()["vehicles"][0]["vehicle_profile"]["make"]["value"],
                        "HONDA",
                    )

                    first_mime_artifact_id, first_bytes = next(iter(originals.items()))
                    retrieved = restarted.get(
                        f"/v1/review-sessions/{session_id}/artifacts/{first_mime_artifact_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(retrieved.status_code, 200, retrieved.text)
                    self.assertEqual(retrieved.content, first_bytes)

                    # Corrupt one stored original outside the application; the
                    # reviewer API must detect it instead of returning bytes.
                    key = ArtifactKey(
                        uuid.UUID(self.db.f.tenants[0]),
                        uuid.UUID(session_id),
                        uuid.UUID(first_mime_artifact_id),
                    )
                    stored_path = storage_root / str(key.tenant_id) / str(key.session_id) / (str(key.artifact_id) + ".original")
                    stored_path.write_bytes(b"tampered synthetic bytes")
                    tampered = restarted.get(
                        f"/v1/review-sessions/{session_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(tampered.status_code, 409)
                    self.assertEqual(tampered.json(), {"detail": "EVIDENCE_ARTIFACT_INTEGRITY_FAILURE"})
                    integrity_audit = self.db.f.seed.execute(
                        "SELECT payload_json FROM faos.events "
                        "WHERE tenant_id=%s AND session_id=%s AND kind='ARTIFACT_INTEGRITY_FAILURE_RECORDED'",
                        (self.db.f.tenants[0], session_id),
                    ).fetchall()
                    self.assertEqual(len(integrity_audit), 3, "INTEGRITY_FAILURE_AUDIT_NOT_DURABLE")
                    audit_payloads = [json.loads(row[0]) for row in integrity_audit]
                    self.assertEqual(
                        {payload["artifact_id"] for payload in audit_payloads},
                        {first_mime_artifact_id, first_report_artifact_id, report_artifact_id},
                        "ALL_ORIGINAL_AND_REPORT_INTEGRITY_FAILURES_MUST_BE_AUDITED",
                    )
                    audit_payload = next(
                        payload for payload in audit_payloads
                        if payload["artifact_id"] == first_mime_artifact_id
                    )
                    self.assertEqual(audit_payload["artifact_id"], first_mime_artifact_id)
                    self.assertEqual(audit_payload["expected_sha256"], hashlib.sha256(first_bytes).hexdigest())
                    self.assertEqual(audit_payload["failure_code"], "ARTIFACT_HASH_MISMATCH")
                    self.assertTrue(audit_payload["idempotency_key"])
                    tampered_retry = restarted.get(
                        f"/v1/review-sessions/{session_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(tampered_retry.status_code, 409)
                    repeated_audit_count = self.db.f.seed.execute(
                        "SELECT count(*) FROM faos.events WHERE tenant_id=%s AND session_id=%s "
                        "AND kind='ARTIFACT_INTEGRITY_FAILURE_RECORDED' "
                        "AND payload_json::jsonb->>'artifact_id'=%s",
                        (self.db.f.tenants[0], session_id, first_artifact_id),
                    ).fetchone()[0]
                    self.assertEqual(repeated_audit_count, 1, "INTEGRITY_FAILURE_AUDIT_NOT_IDEMPOTENT")

                    real_delete = OriginalByteStore.delete
                    fail_report_pdf_once = {"failed": False}
                    def flaky_report_delete(store, key):
                        if (key.artifact_kind == "REPORT_PDF"
                                and str(key.artifact_id) == report_artifact_id
                                and not fail_report_pdf_once["failed"]):
                            fail_report_pdf_once["failed"] = True
                            raise ArtifactStorageUnavailable("synthetic report deletion interruption")
                        return real_delete(store, key)

                    with patch.object(OriginalByteStore, "delete", new=flaky_report_delete):
                        withdrawn = restarted.post(
                            f"/v1/capture-sessions/{session_id}/consent",
                            headers={"Authorization": self.db.owner_auth()},
                            json={"request_id": str(uuid.uuid4()), "accepted": False, "scope": "capture_review"},
                        )
                    self.assertEqual(withdrawn.status_code, 503, withdrawn.text)
                    self.assertEqual(withdrawn.json(), {"detail": "CONSENT_ARTIFACT_DELETION_PENDING"})
                    self.assertFalse(stored_path.exists())
                    self.assertTrue(report_path.exists(), "FAILED_REPORT_DELETE_WAS_NOT_RETAINED_FOR_RETRY")
                    self.assertFalse(report_json_path.exists(), "REPORT_JSON_DELETE_DID_NOT_COMPLETE")
                    outbox_after_failure_rows = self.db.f.seed.execute(
                        "SELECT artifact_id,artifact_kind,status,attempt_count "
                        "FROM faos.derived_artifact_deletion_outbox "
                        "WHERE tenant_id=%s AND session_id=%s",
                        (self.db.f.tenants[0], session_id),
                    ).fetchall()
                    outbox_after_failure = {
                        (str(artifact_id), kind): (status, attempts)
                        for artifact_id, kind, status, attempts in outbox_after_failure_rows
                    }
                    self.assertEqual(outbox_after_failure, {
                        (first_report_json_artifact_id, "REPORT_JSON"): ("DELETED", 1),
                        (report_json_artifact_id, "REPORT_JSON"): ("DELETED", 1),
                        (first_report_artifact_id, "REPORT_PDF"): ("DELETED", 1),
                        (report_artifact_id, "REPORT_PDF"): ("PENDING", 1),
                    })

                    withdrawal_retry = restarted.post(
                        f"/v1/capture-sessions/{session_id}/consent",
                        headers={"Authorization": self.db.owner_auth()},
                        json={"request_id": str(uuid.uuid4()), "accepted": False, "scope": "capture_review"},
                    )
                    self.assertEqual(withdrawal_retry.status_code, 200, withdrawal_retry.text)
                    self.assertEqual(withdrawal_retry.json()["pending_derived_artifacts"], 0)
                    self.assertEqual(withdrawal_retry.json()["deleted_derived_artifacts"], 1)
                    self.assertFalse(report_path.exists(), "CONSENT_WITHDRAWAL_DID_NOT_RETRY_REPORT_PDF_DELETE")
                    self.assertFalse(report_json_path.exists(), "CONSENT_WITHDRAWAL_DID_NOT_DELETE_REPORT_JSON_BYTES")
                    outbox_after_retry_rows = self.db.f.seed.execute(
                        "SELECT artifact_id,artifact_kind,status,attempt_count "
                        "FROM faos.derived_artifact_deletion_outbox "
                        "WHERE tenant_id=%s AND session_id=%s",
                        (self.db.f.tenants[0], session_id),
                    ).fetchall()
                    outbox_after_retry = {
                        (str(artifact_id), kind): (status, attempts)
                        for artifact_id, kind, status, attempts in outbox_after_retry_rows
                    }
                    self.assertEqual(outbox_after_retry, {
                        (first_report_json_artifact_id, "REPORT_JSON"): ("DELETED", 1),
                        (report_json_artifact_id, "REPORT_JSON"): ("DELETED", 1),
                        (first_report_artifact_id, "REPORT_PDF"): ("DELETED", 1),
                        (report_artifact_id, "REPORT_PDF"): ("DELETED", 2),
                    })
                    purge_report = {
                        "request_id": str(uuid.UUID(int=9901)),
                        "browser_instance_id": str(uuid.UUID(int=9902)),
                        "purged_item_count": 3,
                        "remaining_item_count": 0,
                    }
                    purge_ack = restarted.post(
                        f"/v1/capture-sessions/{session_id}/consent-queue-purge-ack",
                        headers=operator_headers,
                        json=purge_report,
                    )
                    self.assertEqual(purge_ack.status_code, 200, purge_ack.text)
                    self.assertEqual(purge_ack.json()["acknowledgement_status"], "CLIENT_REPORTED")
                    self.assertFalse(purge_ack.json()["verified"])
                    purge_ack_replay = restarted.post(
                        f"/v1/capture-sessions/{session_id}/consent-queue-purge-ack",
                        headers=operator_headers,
                        json=purge_report,
                    )
                    self.assertEqual(purge_ack_replay.status_code, 200, purge_ack_replay.text)
                    self.assertTrue(purge_ack_replay.json()["replayed"])
                    purge_event_count = self.db.f.seed.execute(
                        "SELECT count(*) FROM faos.events WHERE tenant_id=%s AND session_id=%s "
                        "AND kind='CONSENT_INACTIVE_QUEUE_PURGE_REPORTED'",
                        (self.db.f.tenants[0], session_id),
                    ).fetchone()[0]
                    self.assertEqual(purge_event_count, 1)
                    self.assertFalse(stored_path.exists())
                    self.assertFalse(report_path.exists(), "CONSENT_WITHDRAWAL_DID_NOT_DELETE_REPORT_BYTES")
                    self.assertFalse(report_json_path.exists(), "CONSENT_WITHDRAWAL_DID_NOT_DELETE_REPORT_JSON_BYTES")
                    report_after_withdrawal = restarted.get(
                        f"/v1/review-sessions/{session_id}/damage-assessment-reports/{report_artifact_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(report_after_withdrawal.status_code, 409)

                    vehicle_after_withdrawal = restarted.get(
                        f"/v1/collisions/{collision_id}",
                        headers={"Authorization": self.db.auth()},
                    )
                    self.assertEqual(vehicle_after_withdrawal.status_code, 200, vehicle_after_withdrawal.text)
                    self.assertEqual(vehicle_after_withdrawal.json()["vehicles"][0]["source_consent_status"], "REVOKED")
                    self.assertEqual(vehicle_after_withdrawal.json()["vehicles"][0]["vin_source"], "UNVERIFIED")
                    self.assertEqual(vehicle_after_withdrawal.json()["vehicles"][0]["vin_validation_status"], "UNVERIFIED")
                    relink_after_withdrawal = restarted.post(
                        f"/v1/collisions/{collision_id}/vehicles",
                        headers={"Authorization": self.db.auth()},
                        json={
                            "claim_id": claim_id,
                            "vehicle_id": str(uuid.uuid4()),
                            "request_id": str(uuid.uuid4()),
                            "relationship": "INVOLVED",
                        },
                    )
                    self.assertEqual(relink_after_withdrawal.status_code, 403, relink_after_withdrawal.text)
                    after_withdrawal = restarted.get(
                        f"/v1/review-sessions/{session_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(after_withdrawal.status_code, 409)
                    self.assertEqual(after_withdrawal.json(), {"detail": "CAPTURE_SESSION_CONFLICT"})


if __name__ == "__main__":
    unittest.main()
