"""PostgreSQL-backed incident-document persistence, review and withdrawal journey."""
import base64
import hashlib
import io
import json
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch

from PIL import Image

from app.artifact_storage import OriginalByteStore
from app.capture_protocols import DEFAULT_CAPTURE_PROTOCOL
from database.capture_evidence import CaptureEvidenceService, load_disclosure_contract
from database.capture_sessions import CaptureSessionNotFound
from database.incident_documents import (
    DocumentOcrUnavailable,
    IncidentDocumentService,
    PrivateOcrClient,
    load_incident_document_disclosure,
)
from test_capture_sessions_integration import CaptureSessionIntegration, record_bound_owner_consent


class IncidentDocumentDatabaseIntegration(unittest.TestCase):
    def setUp(self):
        self.db = CaptureSessionIntegration()
        self.db.setUp()
        self.addCleanup(self.db.doCleanups)

    def _synthetic_png(self):
        output = io.BytesIO()
        Image.new("RGB", (320, 200), (210, 220, 230)).save(output, format="PNG")
        return output.getvalue()

    def test_encrypted_capture_human_review_retry_and_consent_withdrawal(self):
        claim_id = str(uuid.uuid4())
        case = self.db.claim_cases.create(
            self.db.auth(), claim_id=claim_id, request_id=str(uuid.uuid4())
        )
        session_id = case.capture_session_id
        with tempfile.TemporaryDirectory() as root:
            capture = CaptureEvidenceService(
                self.db.store, OriginalByteStore(root), "P" * 43
            )
            record_bound_owner_consent(
                capture, self.db.owner_auth(), session_id, uuid.uuid4()
            )
            disclosure, disclosure_sha256 = load_incident_document_disclosure()
            key = base64.b64encode(b"K" * 32).decode("ascii")
            ocr = PrivateOcrClient(
                "http://claim2car-ocr:8081", "synthetic-ocr-token-" + "x" * 48
            )
            service = IncidentDocumentService(
                self.db.store, encryption_key=key,
                encryption_key_id="integration-key-v1", ocr_client=ocr,
            )
            consent = service.record_consent(
                self.db.owner_auth(), session_id, request_id=uuid.uuid4(),
                document_type="drivers_license", accepted=True,
                disclosure_version=disclosure["disclosure_version"],
                disclosure_sha256=disclosure_sha256,
            )
            self.assertTrue(consent["accepted"])
            self.assertEqual(consent["disclosure_sha256"], disclosure_sha256)

            raw = self._synthetic_png()
            request_id = uuid.uuid4()
            ocr_result = {
                "engine_version": "3.8.0",
                "text_blocks": [{
                    "text": "License Number: SYNTHETIC-123\\nState: TX",
                    "confidence": 0.97,
                    "bbox_xyxy_pixels": [12, 18, 180, 44],
                    "page_index": 0,
                }],
                "identity_verification_status": "NOT_PERFORMED",
                "document_authenticity_status": "NOT_ESTABLISHED",
                "human_review_required": True,
            }
            with patch.object(
                ocr, "process",
                side_effect=[DocumentOcrUnavailable("OCR_PROVIDER_UNAVAILABLE"), ocr_result],
            ) as process:
                captured = service.capture_document(
                    self.db.auth(), session_id, request_id=request_id,
                    document_type="drivers_license", side="front",
                    raw=raw, mime_type="image/png",
                )
                self.assertEqual(captured["ocr_status"], "OCR_UNAVAILABLE")
                document_id = captured["document_id"]

                review_request_id = uuid.uuid4()
                confirmed_fields = {
                    "license_number": "SYNTHETIC-123",
                    "issuing_state": "TX",
                }
                reviewed = service.review_document(
                    self.db.owner_auth(), session_id, document_id,
                    request_id=review_request_id, confirmed_fields=confirmed_fields,
                )
                self.assertEqual(reviewed["review_status"], "HUMAN_REVIEWED")
                replayed_review = service.review_document(
                    self.db.owner_auth(), session_id, document_id,
                    request_id=review_request_id, confirmed_fields=confirmed_fields,
                )
                self.assertTrue(replayed_review["replayed"])

                retried = service.retry_ocr(
                    self.db.owner_auth(), session_id, document_id,
                    request_id=uuid.uuid4(),
                )
                self.assertEqual(retried["ocr_status"], "OCR_COMPLETED")
                self.assertEqual(retried["review_status"], "PENDING_HUMAN_REVIEW")
                self.assertEqual(process.call_count, 2)

            details = service.get_document(self.db.owner_auth(), session_id, document_id)
            self.assertEqual(details["confirmed_fields"], {
                "license_number": "SYNTHETIC-123",
                "issuing_state": "TX",
            })
            self.assertEqual(details["review_status"], "PENDING_HUMAN_REVIEW")
            self.assertEqual(details["ocr"]["text_blocks"][0]["text"],
                             "License Number: SYNTHETIC-123\\nState: TX")
            self.assertTrue(details["human_review_required"])
            mime, restored, source_sha256 = service.get_document_source(
                self.db.owner_auth(), session_id, document_id
            )
            self.assertEqual(mime, "image/png")
            self.assertEqual(restored, raw)
            self.assertEqual(source_sha256, hashlib.sha256(raw).hexdigest())

            row = self.db.f.seed.execute(
                """SELECT source_ciphertext,extraction_ciphertext,source_sha256
                     FROM faos.claim_case_documents
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s""",
                (self.db.f.tenants[0], session_id, document_id),
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertNotIn(raw, bytes(row[0]))
            self.assertNotIn(b"SYNTHETIC-123", bytes(row[1]))
            self.assertEqual(row[2], source_sha256)

            journal = self.db.f.seed.execute(
                "SELECT payload_json FROM faos.events WHERE tenant_id=%s AND session_id=%s ORDER BY sequence",
                (self.db.f.tenants[0], session_id),
            ).fetchall()
            journal_text = "\\n".join(item[0] for item in journal)
            self.assertNotIn("SYNTHETIC-123", journal_text)
            self.assertIn("confirmed_fields_hmac", journal_text)

            # Withdrawing the parent capture consent purges all document
            # sidecars and invalidates older document-specific grants.
            capture_disclosure, capture_disclosure_sha = load_disclosure_contract()
            capture.record_consent(
                self.db.owner_auth(), session_id, request_id=uuid.uuid4(),
                accepted=False, scope="capture_review",
                capture_protocol_version=DEFAULT_CAPTURE_PROTOCOL,
                disclosure_version=capture_disclosure["disclosure_version"],
                disclosure_sha256=capture_disclosure_sha,
            )
            remaining = self.db.f.seed.execute(
                "SELECT count(*) FROM faos.claim_case_documents WHERE tenant_id=%s AND session_id=%s",
                (self.db.f.tenants[0], session_id),
            ).fetchone()[0]
            self.assertEqual(remaining, 0)
            with self.assertRaises(CaptureSessionNotFound):
                service.get_document(self.db.owner_auth(), session_id, document_id)

            record_bound_owner_consent(
                capture, self.db.owner_auth(), session_id, uuid.uuid4()
            )
            with patch.object(ocr, "process", return_value=ocr_result):
                with self.assertRaisesRegex(Exception,"ACTIVE_DOCUMENT_PROCESSING_CONSENT_REQUIRED"):
                    service.capture_document(
                        self.db.auth(), session_id, request_id=uuid.uuid4(),
                        document_type="drivers_license", side="front",
                        raw=raw, mime_type="image/png",
                    )

            # A new parent-consent epoch requires a fresh, separately bound
            # document disclosure and grant before the next upload.
            disclosure, disclosure_sha256 = load_incident_document_disclosure()
            service.record_consent(
                self.db.owner_auth(), session_id, request_id=uuid.uuid4(),
                document_type="drivers_license", accepted=True,
                disclosure_version=disclosure["disclosure_version"],
                disclosure_sha256=disclosure_sha256,
            )
            with patch.object(ocr, "process", return_value=ocr_result):
                next_document = service.capture_document(
                    self.db.auth(), session_id, request_id=uuid.uuid4(),
                    document_type="drivers_license", side="front",
                    raw=raw, mime_type="image/png",
                )
            final_withdrawal = service.record_consent(
                self.db.owner_auth(), session_id, request_id=uuid.uuid4(),
                document_type="drivers_license", accepted=False,
            )
            self.assertFalse(final_withdrawal["accepted"])
            remaining = self.db.f.seed.execute(
                "SELECT count(*) FROM faos.claim_case_documents WHERE tenant_id=%s AND session_id=%s",
                (self.db.f.tenants[0], session_id),
            ).fetchone()[0]
            self.assertEqual(remaining, 0)
            with self.assertRaises(CaptureSessionNotFound):
                service.get_document(
                    self.db.owner_auth(), session_id, next_document["document_id"]
                )


if __name__ == "__main__":
    unittest.main()
