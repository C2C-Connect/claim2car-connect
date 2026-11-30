import unittest

from app.media_metadata import detect_media_type, resolve_media_type


class MediaMetadataTests(unittest.TestCase):
    def test_detects_supported_image_and_document_signatures(self):
        samples = (
            (b"\xff\xd8\xffrest", "image/jpeg"),
            (b"\x89PNG\r\n\x1a\nrest", "image/png"),
            (b"GIF89arest", "image/gif"),
            (b"RIFFxxxxWEBPrest", "image/webp"),
            (b"%PDF-1.7 rest", "application/pdf"),
            (b"0000ftypheicrest", "image/heic"),
            (b"0000ftypavifrest", "image/avif"),
        )
        for original, expected in samples:
            with self.subTest(expected=expected):
                self.assertEqual(detect_media_type(original), expected)

    def test_client_declaration_must_match_server_signature(self):
        original = b"\x89PNG\r\n\x1a\nrest"
        self.assertEqual(resolve_media_type(original, "image/png"), ("image/png", True))
        self.assertEqual(resolve_media_type(original, "image/x-png"), ("image/png", True))
        with self.assertRaisesRegex(ValueError, "ARTIFACT_MIME_TYPE_MISMATCH"):
            resolve_media_type(original, "image/jpeg")

    def test_unknown_bytes_are_not_promoted_by_client_declaration(self):
        original = b"synthetic-original-bytes"
        self.assertEqual(resolve_media_type(original), ("application/octet-stream", False))
        self.assertEqual(resolve_media_type(original, "application/octet-stream"),
                         ("application/octet-stream", False))
        with self.assertRaisesRegex(ValueError, "ARTIFACT_MIME_TYPE_MISMATCH"):
            resolve_media_type(original, "image/jpeg")

    def test_media_detection_requires_original_bytes(self):
        with self.assertRaisesRegex(ValueError, "INVALID_ARTIFACT_BYTES"):
            detect_media_type("not-bytes")

    def test_invalid_client_mime_is_rejected(self):
        for declared in (17, "image", "image/jpeg;\nheader=x", " "):
            with self.subTest(declared=declared):
                with self.assertRaisesRegex(ValueError, "INVALID_ARTIFACT_MIME_TYPE"):
                    resolve_media_type(b"\xff\xd8\xffrest", declared)


if __name__ == "__main__":
    unittest.main()
