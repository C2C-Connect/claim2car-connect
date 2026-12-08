import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from workers.document_ocr import main as worker


class DocumentOcrWorkerReadinessTests(unittest.TestCase):
    def test_ready_requires_successful_paddleocr_initialization(self):
        with patch.object(worker, "engine", return_value=object()):
            response = TestClient(worker.app).get("/health/ready")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ready")
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_ready_fails_closed_when_paddleocr_cannot_initialize(self):
        with patch.object(worker, "engine", side_effect=RuntimeError("synthetic model failure")):
            response = TestClient(worker.app).get("/health/ready")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {
            "status": "not_ready",
            "code": "OCR_ENGINE_INITIALIZATION_FAILED",
        })
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_live_probe_does_not_claim_model_readiness(self):
        with patch.object(worker, "engine") as initialize:
            response = TestClient(worker.app).get("/health/live")
        self.assertEqual(response.status_code, 200)
        initialize.assert_not_called()


if __name__ == "__main__":
    unittest.main()
