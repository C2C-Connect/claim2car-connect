import base64
import hashlib
import json
import os
import io
import tempfile
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch
from app.capture_api import CaptureRuntime, create_capture_app
from app.identity import CredentialResolver
from app.main import Settings

from database.capture_sessions import CaptureSessionStore, CaptureSessionConflict
from database.incident_documents import (
    IncidentDocumentService, PrivateOcrClient,
    suggest_labeled_fields, validate_document_image, load_incident_document_disclosure,
)


class IncidentDocumentRouteCompositionTests(unittest.TestCase):
    def test_enabled_integrated_capture_app_mounts_document_routes(self):
        store = Mock(spec=CaptureSessionStore)
        runtime = CaptureRuntime(CredentialResolver([]), store, Settings())
        env = {
            "C2C_ARTIFACT_STORAGE_ROOT": tempfile.gettempdir(),
            "C2C_VIN_HMAC_PEPPER": "P" * 43,
            "C2C_INCIDENT_DOCUMENTS_ENABLED": "true",
            "C2C_DOCUMENT_ENCRYPTION_KEY": base64.b64encode(b"k" * 32).decode("ascii"),
            "C2C_DOCUMENT_ENCRYPTION_KEY_ID": "test-key-v1",
            "C2C_OCR_SERVICE_URL": "http://claim2car-ocr:8081",
            "C2C_OCR_SERVICE_TOKEN": "x" * 48,
        }
        with patch.dict(os.environ, env), \
             patch("app.capture_api.CollisionLifecycleStore"), \
             patch("app.capture_api.ClaimCaseStore"), \
             patch("app.capture_api.CaptureEvidenceService"), \
             patch("app.capture_api.EvidenceSpineService"), \
             patch("app.capture_api.IncidentIntakeService"), \
             patch("app.capture_api.IncidentDocumentService"), \
             patch("app.capture_api.PrivateOcrClient"):
            app = create_capture_app(runtime, enable_evidence=True)
        paths = {route.path for route in app.routes}
        self.assertIn("/v1/incident-document-disclosure", paths)
        self.assertIn("/v1/capture-sessions/{session_id}/incident-document-consent", paths)
        self.assertIn("/v1/capture-sessions/{session_id}/incident-documents", paths)
        self.assertIn("/v1/capture-sessions/{session_id}/incident-documents/{document_id}", paths)
        self.assertIn("/v1/capture-sessions/{session_id}/incident-documents/{document_id}/source", paths)
        self.assertIn("/v1/capture-sessions/{session_id}/incident-documents/{document_id}/retry-ocr", paths)
        self.assertIn("/v1/capture-sessions/{session_id}/incident-documents/{document_id}/review", paths)


class IncidentDocumentCryptoTests(unittest.TestCase):
    def setUp(self):
        self.sessions = CaptureSessionStore(CredentialResolver([]), {})
        self.ocr = PrivateOcrClient(
            "https://ocr.internal.example", "x" * 48
        )
        self.service = IncidentDocumentService(
            self.sessions,
            encryption_key=base64.b64encode(b"k" * 32).decode("ascii"),
            encryption_key_id="test-key-v1",
            ocr_client=self.ocr,
        )

    def test_document_consent_must_follow_the_current_capture_consent_grant(self):
        session = SimpleNamespace(owner_actor_id="owner-1")
        capture_accepted = ("CONSENT_RECORDED","owner-1",{
            "accepted":True,"owner_actor_id":"owner-1","scope":"capture_review"
        },"capture-accepted")
        document_accepted = ("INCIDENT_DOCUMENT_CONSENT_RECORDED","owner-1",{
            "accepted":True,"owner_actor_id":"owner-1","document_type":"drivers_license",
            "scope":"incident_document:drivers_license"
        },"document-accepted")
        capture_withdrawn = ("CONSENT_RECORDED","owner-1",{
            "accepted":False,"owner_actor_id":"owner-1","scope":"capture_review"
        },"capture-withdrawn")
        capture_reaccepted = ("CONSENT_RECORDED","owner-1",{
            "accepted":True,"owner_actor_id":"owner-1","scope":"capture_review"
        },"capture-reaccepted")
        history = [capture_accepted,document_accepted,capture_withdrawn,capture_reaccepted]
        self.assertFalse(IncidentDocumentService._active_document_consent(
            history,session,"drivers_license"
        ))
        history.append(("INCIDENT_DOCUMENT_CONSENT_RECORDED","owner-1",{
            "accepted":True,"owner_actor_id":"owner-1","document_type":"drivers_license",
            "scope":"incident_document:drivers_license"
        },"document-reaccepted"))
        self.assertTrue(IncidentDocumentService._active_document_consent(
            history,session,"drivers_license"
        ))

    def test_document_consent_rejects_missing_or_stale_disclosure_digest(self):
        actor = SimpleNamespace(
            tenant_id="00000000-0000-0000-0000-000000000001",
            actor_role="owner", actor_id="owner-1",
        )
        session = SimpleNamespace(
            scope="persistent-claim-case", claim_id="00000000-0000-0000-0000-000000000003",
            owner_actor_id="owner-1",
        )
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (
            "incident-document-v1",
            "e8bf3dc25fa3f7497130480eb4bb93946ebabfbe8f229a44c009197bbf774489",
        )
        for version,digest in ((None,None),("incident-document-v1","0"*64)):
            with self.subTest(version=version,digest=digest):
                with self.assertRaisesRegex(CaptureSessionConflict,"INCIDENT_DOCUMENT_DISCLOSURE_BINDING_MISMATCH"):
                    with patch.object(self.sessions,"_authorized",return_value=nullcontext((conn,actor))), \
                         patch.object(IncidentDocumentService,"_history",return_value=(session,[])):
                        self.service.record_consent(
                            "Bearer unused","00000000-0000-0000-0000-000000000001",
                            request_id="00000000-0000-0000-0000-000000000002",
                            document_type="drivers_license",accepted=True,
                            disclosure_version=version,disclosure_sha256=digest,
                        )

    def test_document_disclosure_is_versioned_and_hashes_exact_source_bytes(self):
        disclosure,digest = load_incident_document_disclosure()
        path = __import__("pathlib").Path(__file__).resolve().parents[2] / "contracts" / "incident-document-disclosure-v1.json"
        self.assertEqual(digest,hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(disclosure["disclosure_version"],"incident-document-v1")
        self.assertTrue(any("backup" in section.lower() for section in disclosure["sections"]))
        self.assertTrue(any("synthetic documents" in section.lower() for section in disclosure["sections"]))

    def test_aes_gcm_round_trip_is_bound_to_document_context(self):
        aad = self.service._aad(
            "00000000-0000-0000-0000-000000000001",
            "00000000-0000-0000-0000-000000000002",
            "00000000-0000-0000-0000-000000000003",
            "drivers_license", "front", hashlib.sha256(b"synthetic").hexdigest(),
        )
        nonce, ciphertext = self.service._encrypt(b"synthetic OCR data", aad)
        self.assertEqual(self.service._decrypt(nonce, ciphertext, aad), b"synthetic OCR data")
        with self.assertRaises(CaptureSessionConflict):
            self.service._decrypt(nonce, ciphertext, aad + b"|different-session")

    def test_confirmed_field_idempotency_digest_is_keyed_and_deterministic(self):
        fields = {"license_number":"SYNTHETIC-123","issuing_state":"TX"}
        first = self.service._confirmed_fields_digest(fields)
        self.assertEqual(first,self.service._confirmed_fields_digest(dict(reversed(list(fields.items())))))
        self.assertNotEqual(first,self.service._confirmed_fields_digest({"license_number":"SYNTHETIC-456","issuing_state":"TX"}))
        self.assertNotIn("SYNTHETIC-123",first)

    def test_review_journal_digest_supports_safe_idempotent_replay(self):
        session_id = "00000000-0000-0000-0000-000000000002"
        document_id = "00000000-0000-0000-0000-000000000003"
        request_id = "00000000-0000-0000-0000-000000000004"
        tenant_id = "00000000-0000-0000-0000-000000000001"
        actor = SimpleNamespace(tenant_id=tenant_id, actor_role="owner", actor_id="owner-1")
        session = SimpleNamespace(owner_actor_id="owner-1")
        source = b"synthetic original document"
        source_sha = hashlib.sha256(source).hexdigest()
        key_id = self.service._key_id
        aad = self.service._aad(tenant_id, session_id, document_id,
                                "drivers_license", "front", source_sha, key_id)
        source_nonce, source_ciphertext = self.service._encrypt(source, aad + b"|source")
        extraction_nonce, extraction_ciphertext = self.service._encrypt(
            json.dumps({"ocr":{"text_blocks":[]},"confirmed_fields":{}}).encode(),
            aad + b"|extraction",
        )
        document_row = (
            "00000000-0000-0000-0000-000000000005", "owner-1", "drivers_license", "front",
            "image/jpeg", source_sha, len(source), source_nonce, source_ciphertext,
            extraction_nonce, extraction_ciphertext, key_id, "OCR_COMPLETED",
            "PENDING_HUMAN_REVIEW", None, None,
        )
        conn = Mock()
        conn.execute.side_effect = [
            Mock(fetchone=Mock(return_value=document_row)),
            Mock(fetchone=Mock(return_value=("ACCEPTED",))),
        ]
        history = [
            ("CONSENT_RECORDED","owner-1",{
                "accepted":True,"owner_actor_id":"owner-1","scope":"capture_review"
            },"capture-consent"),
            ("INCIDENT_DOCUMENT_CONSENT_RECORDED","owner-1",{
                "accepted":True,"owner_actor_id":"owner-1",
                "document_type":"drivers_license","scope":"incident_document:drivers_license"
            },"document-consent"),
        ]
        fields = {"license_number":"SYNTHETIC-123","issuing_state":"TX"}
        with patch.object(self.sessions,"_authorized",return_value=nullcontext((conn,actor))), \
             patch.object(IncidentDocumentService,"_history",return_value=(session,history)):
            first = self.service.review_document(
                "Bearer synthetic",session_id,document_id,
                request_id=request_id,confirmed_fields=fields,
            )
        self.assertEqual(first["review_status"],"HUMAN_REVIEWED")
        review_call = conn.execute.call_args_list[-1]
        self.assertIn("faos.document_review",review_call.args[0])
        self.assertEqual(review_call.args[1][11],sorted(fields))
        self.assertEqual(review_call.args[1][12],key_id)
        self.assertEqual(review_call.args[1][13],self.service._confirmed_fields_digest(fields))
        replay_event = (
            "INCIDENT_DOCUMENT_REVIEWED","owner-1",{
                "confirmed_fields_hmac":self.service._confirmed_fields_digest(fields),
                "field_digest_key_id":key_id,
            },
            "incident-document-reviewed:"+request_id,
        )
        conn.execute.reset_mock()
        conn.execute.side_effect = [Mock(fetchone=Mock(return_value=document_row))]
        with patch.object(self.sessions,"_authorized",return_value=nullcontext((conn,actor))), \
             patch.object(IncidentDocumentService,"_history",return_value=(session,history+[replay_event])):
            replay = self.service.review_document(
                "Bearer synthetic",session_id,document_id,
                request_id=request_id,confirmed_fields=fields,
            )
        self.assertTrue(replay["replayed"])
        self.assertEqual(conn.execute.call_count,1)

    def test_ocr_retry_preserves_values_but_requires_renewed_human_review(self):
        from datetime import datetime, timezone
        session_id = "00000000-0000-0000-0000-000000000012"
        document_id = "00000000-0000-0000-0000-000000000013"
        request_id = "00000000-0000-0000-0000-000000000014"
        tenant_id = "00000000-0000-0000-0000-000000000011"
        actor = SimpleNamespace(tenant_id=tenant_id, actor_role="owner", actor_id="owner-1")
        session = SimpleNamespace(owner_actor_id="owner-1")
        source = b"synthetic original document"
        source_sha = hashlib.sha256(source).hexdigest()
        key_id = self.service._key_id
        aad = self.service._aad(tenant_id,session_id,document_id,
                                "drivers_license","front",source_sha,key_id)
        source_nonce,source_ciphertext = self.service._encrypt(source,aad+b"|source")
        old_extraction = {
            "ocr":{"status":"OCR_UNAVAILABLE","text_blocks":[]},
            "confirmed_fields":{"license_number":"SYNTHETIC-123","issuing_state":"TX"},
            "human_review":{"reviewed_by":"owner-1","reviewed_at":"2026-12-08T00:00:00+00:00"},
        }
        extraction_nonce,extraction_ciphertext = self.service._encrypt(
            json.dumps(old_extraction).encode(),aad+b"|extraction"
        )
        reviewed_at = datetime(2026,12,8,tzinfo=timezone.utc)
        initial_row = (
            "00000000-0000-0000-0000-000000000015", "owner-1", "drivers_license", "front",
            "image/jpeg", source_sha, len(source), source_nonce, source_ciphertext,
            extraction_nonce, extraction_ciphertext, key_id, "OCR_UNAVAILABLE",
            "HUMAN_REVIEWED", reviewed_at, reviewed_at,
        )
        conn = Mock()
        conn.execute.side_effect = [
            Mock(fetchone=Mock(return_value=initial_row)),
            Mock(fetchone=Mock(return_value=("ACCEPTED",))),
        ]
        history = [
            ("CONSENT_RECORDED","owner-1",{
                "accepted":True,"owner_actor_id":"owner-1","scope":"capture_review"
            },"capture-consent"),
            ("INCIDENT_DOCUMENT_CONSENT_RECORDED","owner-1",{
                "accepted":True,"owner_actor_id":"owner-1",
                "document_type":"drivers_license","scope":"incident_document:drivers_license"
            },"document-consent"),
        ]
        with patch.object(self.sessions,"_authorized",return_value=nullcontext((conn,actor))), \
             patch.object(IncidentDocumentService,"_history",return_value=(session,history)), \
             patch.object(self.service.ocr,"process",return_value={
                 "engine_version":"3.8.0","text_blocks":[
                     {"text":"Name: Example","confidence":0.9,"bbox_xyxy_pixels":[0,0,10,10]}
                 ],
             }):
            result = self.service.retry_ocr(
                "Bearer synthetic",session_id,document_id,request_id=request_id
            )
        self.assertEqual(result["review_status"],"PENDING_HUMAN_REVIEW")
        retry_call = conn.execute.call_args_list[-1]
        self.assertIn("faos.document_retry_complete",retry_call.args[0])
        update_params = retry_call.args[1]
        self.assertEqual(update_params[10],"3.8.0")
        new_aad = self.service._aad(tenant_id,session_id,document_id,
                                    "drivers_license","front",source_sha,key_id)
        persisted = json.loads(self.service._decrypt(
            update_params[7],update_params[8],new_aad+b"|extraction",key_id
        ).decode())
        self.assertEqual(persisted["confirmed_fields"],old_extraction["confirmed_fields"])
        self.assertEqual(persisted["prior_human_review"],old_extraction["human_review"])
        self.assertNotIn("human_review",persisted)

    def test_encrypted_payload_changes_nonce_and_ciphertext(self):
        aad = b"tenant|session|document|insurance_card|front|digest|key"
        n1, c1 = self.service._encrypt(b"same bytes", aad)
        n2, c2 = self.service._encrypt(b"same bytes", aad)
        self.assertNotEqual(n1, n2)
        self.assertNotEqual(c1, c2)
        self.assertEqual(self.service._decrypt(n1, c1, aad), b"same bytes")
        self.assertEqual(self.service._decrypt(n2, c2, aad), b"same bytes")

    def test_keyring_retains_previous_key_for_existing_documents(self):
        old_key = base64.b64encode(b"o" * 32).decode("ascii")
        with patch.dict(os.environ, {
            "C2C_DOCUMENT_ENCRYPTION_KEYS_JSON": json.dumps({"previous-key": old_key})
        }):
            service = IncidentDocumentService(
                self.sessions,
                encryption_key=base64.b64encode(b"n" * 32).decode("ascii"),
                encryption_key_id="active-key",
                ocr_client=self.ocr,
            )
        aad = service._aad("tenant","session","document","insurance_card","front","a"*64,"previous-key")
        old_cipher = __import__("cryptography.hazmat.primitives.ciphers.aead", fromlist=["AESGCM"]).AESGCM(b"o"*32)
        nonce = b"n"*12
        ciphertext = old_cipher.encrypt(nonce,b"previous encrypted record",aad)
        self.assertEqual(service._decrypt(nonce,ciphertext,aad,"previous-key"),b"previous encrypted record")
        self.assertEqual(service._key_id,"active-key")

    def test_key_configuration_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "DOCUMENT_ENCRYPTION_KEY_INVALID"):
            IncidentDocumentService(
                self.sessions, encryption_key="not-base64", encryption_key_id="k1",
                ocr_client=self.ocr,
            )
        with self.assertRaisesRegex(ValueError, "DOCUMENT_ENCRYPTION_KEY_CONFIGURATION_REQUIRED"):
            IncidentDocumentService(
                self.sessions,
                encryption_key=base64.b64encode(b"short").decode("ascii"),
                encryption_key_id="k1", ocr_client=self.ocr,
            )

    def test_ocr_service_requires_private_https_or_fixed_internal_container_host(self):
        with self.assertRaisesRegex(ValueError, "PRIVATE_OCR_CONFIGURATION_REQUIRED"):
            PrivateOcrClient("http://ocr.internal.example", "x" * 48)
        with self.assertRaisesRegex(ValueError, "PRIVATE_OCR_CONFIGURATION_REQUIRED"):
            PrivateOcrClient("https://ocr.internal.example", "short")
        internal = PrivateOcrClient("http://claim2car-ocr:8081", "x" * 48)
        self.assertEqual(internal.endpoint, "http://claim2car-ocr:8081")


class IncidentDocumentImageValidationTests(unittest.TestCase):
    def test_supported_original_image_formats_validate_without_reencoding(self):
        from PIL import Image
        for image_format, mime_type in (("JPEG","image/jpeg"),("PNG","image/png"),("WEBP","image/webp")):
            buffer = io.BytesIO()
            Image.new("RGB",(16,12),(20,40,60)).save(buffer,format=image_format)
            original = buffer.getvalue()
            validate_document_image(original,mime_type)
            self.assertTrue(original)

    def test_invalid_signature_and_mime_mismatch_are_rejected(self):
        with self.assertRaisesRegex(ValueError,"DOCUMENT_MEDIA_SIGNATURE_MISMATCH"):
            validate_document_image(b"not an image","image/jpeg")
        buffer = io.BytesIO()
        from PIL import Image
        Image.new("RGB",(8,8)).save(buffer,format="PNG")
        with self.assertRaisesRegex(ValueError,"DOCUMENT_MEDIA_SIGNATURE_MISMATCH"):
            validate_document_image(buffer.getvalue(),"image/jpeg")


class IncidentDocumentFieldSuggestionTests(unittest.TestCase):
    def test_label_matched_fields_are_unconfirmed_and_keep_engine_score(self):
        suggestions = suggest_labeled_fields("insurance_card", [
            {"text": "Policy Number: SYNTHETIC-123", "confidence": 0.91,
             "bbox_xyxy_pixels": [1, 2, 3, 4]},
            {"text": "Effective Date: 01/01/2026", "confidence": 0.82,
             "bbox_xyxy_pixels": [1, 2, 3, 4]},
        ])
        by_name = {item["field_name"]: item for item in suggestions}
        self.assertEqual(by_name["policy_number"]["value"], "SYNTHETIC-123")
        self.assertEqual(by_name["policy_number"]["status"], "UNCONFIRMED_OCR_SUGGESTION")
        self.assertEqual(by_name["policy_number"]["engine_confidence"], 0.91)
        self.assertEqual(by_name["effective_date"]["source_block_index"], 1)

    def test_label_and_value_on_adjacent_ocr_lines_keep_value_provenance(self):
        suggestions = suggest_labeled_fields("insurance_card", [
            {"text": "Policy Number", "confidence": 0.71,
             "bbox_xyxy_pixels": [0, 0, 10, 10]},
            {"text": "SYNTHETIC-123", "confidence": 0.94,
             "bbox_xyxy_pixels": [0, 12, 10, 20]},
        ])
        policy = next(item for item in suggestions if item["field_name"] == "policy_number")
        self.assertEqual(policy["value"], "SYNTHETIC-123")
        self.assertEqual(policy["source_block_index"], 0)
        self.assertEqual(policy["value_block_index"], 1)
        self.assertEqual(policy["engine_confidence"], 0.94)
        self.assertEqual(policy["status"], "UNCONFIRMED_OCR_SUGGESTION")

    def test_driver_license_field_scope_is_explicit(self):
        suggestions = suggest_labeled_fields("drivers_license", [
            {"text": "DOB: 01/02/1990", "confidence": 0.77,
             "bbox_xyxy_pixels": [0, 0, 10, 10]},
            {"text": "Address: 123 Example Road", "confidence": 0.88,
             "bbox_xyxy_pixels": [0, 0, 10, 10]},
        ])
        self.assertEqual({item["field_name"] for item in suggestions},
                         {"date_of_birth", "address"})
        self.assertTrue(all(item["status"] == "UNCONFIRMED_OCR_SUGGESTION"
                            for item in suggestions))


if __name__ == "__main__":
    unittest.main()
