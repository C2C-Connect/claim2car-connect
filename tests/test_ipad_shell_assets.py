import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web"


class IpadShellAssetTests(unittest.TestCase):
    def test_manifest_is_installable_and_uses_existing_icon_assets(self):
        manifest = json.loads((WEB / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual(manifest["scope"], "/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertTrue(manifest["icons"])
        for icon in manifest["icons"]:
            self.assertTrue((WEB / icon["src"].lstrip("/")).is_file(), icon["src"])

    def test_root_shell_links_manifest_and_declares_ios_metadata(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"', html)
        self.assertIn('name="apple-mobile-web-app-capable" content="yes"', html)
        self.assertIn('rel="manifest" href="/manifest.webmanifest"', html)
        self.assertIn('rel="icon" type="image/svg+xml" href="/assets/icon.svg"', html)

    def test_dynamic_capture_slots_request_rear_camera(self):
        source = (WEB / "assets" / "app.js").read_text(encoding="utf-8")
        self.assertIn('input.accept = "image/*"', source)
        self.assertIn('input.setAttribute("capture","environment")', source)

    def test_vehicle_and_image_intelligence_are_wired_into_operator_shell(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        source = (WEB / "assets" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="preview-vin-decode"', html)
        self.assertIn('id="vehicle-intelligence-status"', html)
        self.assertIn('id="analyze-registered-images"', html)
        self.assertIn('/api/v1/vehicle-decode-preview', source)
        self.assertIn('/vehicle-profile', source)
        self.assertIn('/vehicle-recalls', source)
        self.assertIn('/quality-analysis', source)

    def test_incident_document_capture_consent_and_review_are_wired(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        source = (WEB / "assets" / "app.js").read_text(encoding="utf-8")
        for element_id in (
            "incident-document-type", "incident-document-side", "incident-document-file",
            "upload-incident-document", "refresh-incident-documents",
            "incident-document-consent-type", "incident-document-consent-accepted",
            "load-incident-document-disclosure", "incident-document-disclosure",
            "record-incident-document-consent", "withdraw-incident-document-consent",
            "incident-documents",
        ):
            self.assertIn('id="' + element_id + '"', html)
        self.assertIn("/incident-document-consent", source)
        self.assertIn("/api/v1/incident-document-disclosure", source)
        self.assertIn("disclosure_sha256", source)
        self.assertIn("/incident-documents", source)
        self.assertIn("Save human-confirmed fields", source)
        self.assertIn("UNCONFIRMED_OCR_SUGGESTION", source)
        self.assertIn("FormData", source)
        self.assertIn("/source", source)
        self.assertIn("crypto.subtle.digest", source)
        self.assertIn("Retry OCR from encrypted original", source)
        self.assertIn("clearIncidentDocuments", source)

    def test_offline_service_worker_caches_shell_only_and_status_module_is_loaded(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        worker = (WEB / "sw.js").read_text(encoding="utf-8")
        status = (WEB / "assets" / "field_ops_status.mjs").read_text(encoding="utf-8")
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn('navigator.serviceWorker.register("/sw.js"', html)
        self.assertIn('src="/assets/field_ops_status.mjs"', html)
        self.assertIn('"/assets/field_ops_status.mjs"', worker)
        self.assertIn('url.pathname.startsWith("/api")', worker)
        self.assertIn('url.pathname.startsWith("/health")', worker)
        self.assertIn("return;", worker)
        self.assertIn("@api.get('/sw.js'", main)
        self.assertIn("Service-Worker-Allowed", main)
        self.assertIn("renderQueueFromDom", status)
        self.assertIn("renderShell", status)

    def test_touch_and_safe_area_rules_are_present(self):
        css = (WEB / "assets" / "app.css").read_text(encoding="utf-8")
        self.assertIn("env(safe-area-inset-top, 0px)", css)
        self.assertIn("@media (pointer: coarse)", css)
        self.assertIn('.slot input[type="file"] { min-height: 52px;', css)
        self.assertIn("button, .intro-link, .owned-session button { min-height: 48px; }", css)


if __name__ == "__main__":
    unittest.main()
