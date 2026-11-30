"""Authenticated HTTP-to-PostgreSQL-to-original-bytes acceptance journey.

Uses synthetic records and the disposable PostgreSQL authority fixture. This
proves the integrated capture API boundary, not real-device or production
hosting acceptance.
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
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
            from app.artifact_storage import ArtifactKey
            from database.capture_sessions import CaptureSessionStore
            from database.claim_cases import ClaimCaseStore
            from app.evidence_manifest import CANONICAL_SLOTS
            from app.capture_protocols import DEFAULT_CAPTURE_PROTOCOL
        except ModuleNotFoundError as error:
            self.skipTest(f"HTTP integration dependencies unavailable in this test lane: {error.name}")

        cross_tenant_reviewer_token = "G" * 43
        credentials = [
            *self.db.credentials,
            Credential(
                hashlib.sha256(cross_tenant_reviewer_token.encode()).hexdigest(),
                ActorBinding(
                    "cross-tenant-reviewer",
                    uuid.UUID(self.db.f.tenants[1]),
                    self.db.f.roles[1],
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
            runtime = CaptureRuntime(resolver, store, Settings(), claim_cases)
            with patch.dict(os.environ, environment, clear=False):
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

                    consent = client.post(
                        f"/v1/capture-sessions/{session_id}/consent",
                        headers=owner_headers,
                        json={"request_id": str(uuid.uuid4()), "accepted": True, "scope": "capture_review"},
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
                    self.assertNotIn("vin_hmac_sha256", collision_vehicle.json())

                    from app.vehicle_intelligence.vpic import VpicClient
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
                    with patch("app.capture_api._vpic_client", fake_decoder):
                        blocked_decode = client.post(
                            f"/v1/capture-sessions/{session_id}/vehicle-profile",
                            headers=operator_headers,
                            json={"request_id": str(uuid.uuid4()), "vin": "1HGCM82633A004352"},
                        )
                    self.assertEqual(blocked_decode.status_code, 403, blocked_decode.text)
                    self.assertEqual(provider_calls, [])
                    disclosure = client.get(
                        "/v1/vehicle-decode-disclosure",
                        headers=owner_headers,
                    )
                    self.assertEqual(disclosure.status_code, 200, disclosure.text)
                    self.assertEqual(disclosure.json()["disclosure_version"], "vehicle-decode-disclosure-v1")
                    self.assertTrue(any("NHTSA vPIC" in item for item in disclosure.json()["sections"]))
                    stale_disclosure = client.post(
                        f"/v1/capture-sessions/{session_id}/vehicle-decode-consent",
                        headers=owner_headers,
                        json={
                            "request_id": str(uuid.uuid4()),
                            "accepted": True,
                            "scope": "nhtsa_vpic_decode",
                            "disclosure_version": "vehicle-decode-disclosure-old",
                        },
                    )
                    self.assertEqual(stale_disclosure.status_code, 422, stale_disclosure.text)

                    decode_consent = client.post(
                        f"/v1/capture-sessions/{session_id}/vehicle-decode-consent",
                        headers=owner_headers,
                        json={
                            "request_id": str(uuid.uuid4()),
                            "accepted": True,
                            "scope": "nhtsa_vpic_decode",
                            "disclosure_version": "vehicle-decode-disclosure-v1",
                        },
                    )
                    self.assertEqual(decode_consent.status_code, 200, decode_consent.text)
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
                    self.assertNotIn("vin", decoded.json())
                    self.assertNotIn("vin_hmac_sha256", decoded.json())
                    self.assertEqual(len(provider_calls), 1)
                    persisted_profile = self.db.f.seed.execute(
                        "SELECT provider,decode_status,response_sha256,attributes_json::text "
                        "FROM faos.vehicle_decode_snapshots WHERE tenant_id=%s AND source_session_id=%s",
                        (self.db.f.tenants[0], session_id),
                    ).fetchone()
                    self.assertEqual(persisted_profile[0:2], ("NHTSA_VPIC", "DECODED"))
                    self.assertEqual(len(persisted_profile[2]), 64)
                    self.assertNotIn("1HGCM82633A004352", persisted_profile[3])
                    self.assertNotIn("rawResult", persisted_profile[3])

                    collision_view_with_vehicle = client.get(
                        f"/v1/collisions/{collision_id}",
                        headers=operator_headers,
                    )
                    self.assertEqual(collision_view_with_vehicle.status_code, 200, collision_view_with_vehicle.text)
                    self.assertEqual(collision_view_with_vehicle.json()["vehicles"][0]["vehicle_id"], vehicle_id)
                    self.assertEqual(collision_view_with_vehicle.json()["vehicles"][0]["source_consent_status"], "ACTIVE")

                    originals = {}
                    first_mime_artifact_id = None
                    for index, slot in enumerate(CANONICAL_SLOTS):
                        raw = (b"\x89PNG\r\n\x1a\nsynthetic-png-body" if index == 0
                               else ("synthetic-http-original:" + slot).encode("ascii"))
                        artifact_id = str(uuid.uuid4())
                        originals[artifact_id] = raw
                        upload_body = {
                            "request_id": str(uuid.uuid4()),
                            "artifact_id": artifact_id,
                            "slot": slot,
                            "payload_base64": base64.b64encode(raw).decode("ascii"),
                            "sha256": hashlib.sha256(raw).hexdigest(),
                        }
                        if index == 0:
                            first_mime_artifact_id = artifact_id
                            upload_body["mime_type"] = "image/png"
                        uploaded = client.post(
                            f"/v1/capture-sessions/{session_id}/artifacts",
                            headers=operator_headers,
                            json=upload_body,
                        )
                        self.assertEqual(uploaded.status_code, 200, f"{slot}: {uploaded.text}")
                        if index == 0:
                            self.assertEqual(uploaded.json()["mime_type"], "image/png")
                            self.assertTrue(uploaded.json()["mime_type_signature_verified"])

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
                    seal_event_count = self.db.f.seed.execute(
                        "SELECT count(*) FROM faos.events "
                        "WHERE tenant_id=%s AND session_id=%s AND event_id=%s AND kind='MANIFEST_SEALED'",
                        (self.db.f.tenants[0], session_id, "seal:" + seal_request_id),
                    ).fetchone()[0]
                    self.assertEqual(seal_event_count, 1, "SEAL_REPLAY_CREATED_DUPLICATE_JOURNAL_EVENT")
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

                    # Start a separate Python process immediately after sealing.
                    # It must reconstruct the HTTP reviewer path using only the
                    # persisted PostgreSQL journal and durable original-byte store.
                    process_artifact_id, process_original = next(iter(originals.items()))
                    process_environment = {
                        **os.environ,
                        "C2C_TEST_DSNS": json.dumps(self.db.dsns),
                        "C2C_TEST_TENANT_ID": self.db.f.tenants[0],
                        "C2C_TEST_REVIEWER_ROLE": self.db.f.roles[0],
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
role = os.environ["C2C_TEST_REVIEWER_ROLE"]
credential = Credential(
    hashlib.sha256(token.encode()).hexdigest(),
    ActorBinding("claim-reviewer-0", tenant_id, role, "reviewer"),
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
                    details = restarted.get(
                        f"/v1/review-sessions/{session_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(details.status_code, 200, details.text)
                    self.assertEqual(details.json()["manifest_digest"], manifest_digest)
                    self.assertEqual(len(details.json()["artifacts"]), len(CANONICAL_SLOTS))
                    first_review_artifact = next(
                        item for item in details.json()["artifacts"]
                        if item["artifact_id"] == first_mime_artifact_id
                    )
                    self.assertEqual(first_review_artifact["mime_type"], "image/png")
                    self.assertTrue(first_review_artifact["mime_type_signature_verified"])
                    persisted_root = self.db.f.seed.execute(
                        "SELECT seal_event_id FROM faos.manifest_roots "
                        "WHERE tenant_id=%s AND session_id=%s",
                        (self.db.f.tenants[0], session_id),
                    ).fetchone()
                    self.assertIsNotNone(persisted_root, "MANIFEST_ROOT_NOT_PERSISTED_AFTER_RESTART")
                    self.assertTrue(self.db.f.seed.execute(
                        "SELECT faos.verify_manifest_root_binding(%s::uuid,%s::text,%s::text)",
                        (self.db.f.tenants[0], session_id, persisted_root[0]),
                    ).fetchone()[0], "FRESH_RUNTIME_MANIFEST_ROOT_VERIFICATION_FAILED")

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

                    decode_withdrawn = restarted.post(
                        f"/v1/capture-sessions/{session_id}/vehicle-decode-consent",
                        headers={"Authorization": self.db.owner_auth()},
                        json={
                            "request_id": str(uuid.uuid4()),
                            "accepted": False,
                            "scope": "nhtsa_vpic_decode",
                            "disclosure_version": "vehicle-decode-disclosure-v1",
                        },
                    )
                    self.assertEqual(decode_withdrawn.status_code, 200, decode_withdrawn.text)
                    profile_after_decode_withdrawal = restarted.get(
                        f"/v1/collisions/{collision_id}",
                        headers={"Authorization": self.db.auth()},
                    )
                    self.assertEqual(profile_after_decode_withdrawal.status_code, 200)
                    self.assertEqual(profile_after_decode_withdrawal.json()["vehicles"][0]["vehicle_profile_status"], "REVOKED")
                    self.assertIsNone(profile_after_decode_withdrawal.json()["vehicles"][0]["vehicle_profile"])

                    first_artifact_id, first_bytes = next(iter(originals.items()))
                    retrieved = restarted.get(
                        f"/v1/review-sessions/{session_id}/artifacts/{first_artifact_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(retrieved.status_code, 200, retrieved.text)
                    self.assertEqual(retrieved.content, first_bytes)

                    # Corrupt one stored original outside the application; the
                    # reviewer API must detect it instead of returning bytes.
                    key = ArtifactKey(
                        uuid.UUID(self.db.f.tenants[0]),
                        uuid.UUID(session_id),
                        uuid.UUID(first_artifact_id),
                    )
                    stored_path = storage_root / str(key.tenant_id) / str(key.session_id) / (str(key.artifact_id) + ".original")
                    stored_path.write_bytes(b"tampered synthetic bytes")
                    tampered = restarted.get(
                        f"/v1/review-sessions/{session_id}",
                        headers={"Authorization": self.db.reviewer_auth()},
                    )
                    self.assertEqual(tampered.status_code, 409, tampered.text)
                    self.assertEqual(
                        tampered.json(), {"detail": "EVIDENCE_ARTIFACT_INTEGRITY_FAILURE"},
                        "TAMPER_REJECTION_DETAIL_MISMATCH: " + tampered.text,
                    )
                    integrity_audit = self.db.f.seed.execute(
                        "SELECT kind,payload_json FROM faos.events "
                        "WHERE tenant_id=%s AND session_id=%s "
                        "AND kind='ARTIFACT_INTEGRITY_FAILURE_RECORDED'",
                        (self.db.f.tenants[0], session_id),
                    ).fetchall()
                    self.assertEqual(len(integrity_audit), 1, "INTEGRITY_FAILURE_AUDIT_NOT_DURABLE")
                    audit_payload = json.loads(integrity_audit[0][1])
                    self.assertEqual(integrity_audit[0][0], "ARTIFACT_INTEGRITY_FAILURE_RECORDED")
                    self.assertEqual(audit_payload["artifact_id"], first_artifact_id)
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
                        "AND kind='ARTIFACT_INTEGRITY_FAILURE_RECORDED'",
                        (self.db.f.tenants[0], session_id),
                    ).fetchone()[0]
                    self.assertEqual(repeated_audit_count, 1, "INTEGRITY_FAILURE_AUDIT_NOT_IDEMPOTENT")

                    withdrawn = restarted.post(
                        f"/v1/capture-sessions/{session_id}/consent",
                        headers={"Authorization": self.db.owner_auth()},
                        json={"request_id": str(uuid.uuid4()), "accepted": False, "scope": "capture_review"},
                    )
                    self.assertEqual(withdrawn.status_code, 200, withdrawn.text)
                    self.assertFalse(stored_path.exists())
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
