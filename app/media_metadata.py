"""Server-side media-type identification for immutable capture originals.

Client MIME declarations are hints only. A recognized file signature is the
authority; unrecognized bytes remain explicitly typed as octet-stream.
"""
from __future__ import annotations

import re

_MIME_TOKEN = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*$")
_ALIASES = {
    "image/jpg": "image/jpeg",
    "image/pjpeg": "image/jpeg",
    "image/x-png": "image/png",
    "image/heif": "image/heic",
}


def detect_media_type(data: bytes) -> str:
    """Return a MIME type supported by a byte signature, never by filename."""
    if type(data) is not bytes:
        raise ValueError("INVALID_ARTIFACT_BYTES")
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "image/tiff"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}:
            return "image/heic"
        if brand in {b"avif", b"avis"}:
            return "image/avif"
    return "application/octet-stream"


def resolve_media_type(data: bytes, declared: str | None = None) -> tuple[str, bool]:
    """Return (server-detected MIME, signature_verified).

    A generic client declaration is treated as absent. A specific declaration
    must agree with the bytes or registration fails closed.
    """
    detected = detect_media_type(data)
    if declared is None:
        return detected, detected != "application/octet-stream"
    if (not isinstance(declared, str) or len(declared) > 127
            or any(ord(character) < 32 or ord(character) == 127 for character in declared)):
        raise ValueError("INVALID_ARTIFACT_MIME_TYPE")
    if declared == "" or declared.strip().lower() == "application/octet-stream":
        return detected, detected != "application/octet-stream"
    normalized = declared.split(";", 1)[0].strip().lower()
    normalized = _ALIASES.get(normalized, normalized)
    if not _MIME_TOKEN.fullmatch(normalized):
        raise ValueError("INVALID_ARTIFACT_MIME_TYPE")
    if detected == "application/octet-stream" or normalized != detected:
        raise ValueError("ARTIFACT_MIME_TYPE_MISMATCH")
    return detected, True
