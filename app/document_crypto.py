"""Envelope encryption for incident-document originals and OCR payloads.

The KEK is injected by the deployment secret manager (OCI Vault in production);
it is never stored in the database or source tree. Each document gets a random
AES-256 data key. Original bytes and OCR payloads use distinct AES-GCM nonces
and purpose-bound AAD. Missing/invalid key configuration fails closed.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_KEY_ID = re.compile(r"[A-Za-z0-9._:/-]{1,160}")
_VERSION = b"claim2car-incident-document-v1"


class DocumentKeyUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class EncryptedOriginal:
    ciphertext: bytes
    storage_sha256: str
    source_sha256: str
    original_nonce: bytes
    wrapped_data_key: bytes
    wrap_nonce: bytes
    key_id: str


class DocumentCipher:
    def __init__(self, kek: bytes, key_id: str, keyring=None):
        if type(kek) is not bytes or len(kek) != 32:
            raise ValueError("DOCUMENT_KEK_MUST_BE_32_BYTES")
        if not isinstance(key_id, str) or not _KEY_ID.fullmatch(key_id):
            raise ValueError("INVALID_DOCUMENT_KEK_ID")
        keys = dict(keyring or {})
        keys[key_id] = kek
        if any(not isinstance(name, str) or not _KEY_ID.fullmatch(name)
               or type(value) is not bytes or len(value) != 32 for name, value in keys.items()):
            raise ValueError("INVALID_DOCUMENT_KEK_KEYRING")
        self._keyring = keys
        self._kek = kek
        self.key_id = key_id

    @classmethod
    def from_environment(cls):
        key_id = os.environ.get("C2C_DOCUMENT_KEK_ID", "")
        ring_json = os.environ.get("C2C_DOCUMENT_KEK_KEYRING_JSON", "")
        ring_file = os.environ.get("C2C_DOCUMENT_KEK_KEYRING_FILE", "")
        try:
            if ring_file:
                path = Path(ring_file)
                if path.is_symlink() or not path.is_file():
                    raise ValueError()
                ring_json = path.read_text(encoding="utf-8")
            if ring_json:
                parsed = json.loads(ring_json)
                if type(parsed) is not dict or key_id not in parsed:
                    raise ValueError()
                ring = {name: base64.b64decode(value, validate=True) for name, value in parsed.items()}
                kek = ring[key_id]
                return cls(kek, key_id, ring)
            encoded = os.environ.get("C2C_DOCUMENT_KEK_BASE64", "")
            kek = base64.b64decode(encoded, validate=True)
        except (OSError, ValueError, TypeError, KeyError):
            raise DocumentKeyUnavailable("DOCUMENT_ENCRYPTION_KEY_UNAVAILABLE") from None
        if len(kek) != 32 or not _KEY_ID.fullmatch(key_id):
            raise DocumentKeyUnavailable("DOCUMENT_ENCRYPTION_KEY_UNAVAILABLE")
        return cls(kek, key_id)

    @staticmethod
    def _identity(tenant_id, session_id, document_id):
        try:
            tenant = str(UUID(str(tenant_id)))
            session = str(UUID(str(session_id)))
            document = str(UUID(str(document_id)))
        except (TypeError, ValueError, AttributeError):
            raise ValueError("INVALID_DOCUMENT_ENCRYPTION_IDENTITY") from None
        return tenant, session, document

    @staticmethod
    def _aad(tenant, session, document, purpose, source_sha256):
        if not re.fullmatch(r"[0-9a-f]{64}", source_sha256):
            raise ValueError("INVALID_DOCUMENT_SOURCE_DIGEST")
        return b"|".join((_VERSION, tenant.encode(), session.encode(), document.encode(),
                          purpose.encode("ascii"), source_sha256.encode("ascii")))

    def encrypt_original(self, tenant_id, session_id, document_id, original: bytes):
        if type(original) is not bytes or not original:
            raise ValueError("DOCUMENT_BYTES_REQUIRED")
        tenant, session, document = self._identity(tenant_id, session_id, document_id)
        source_sha = hashlib.sha256(original).hexdigest()
        data_key = secrets.token_bytes(32)
        original_nonce = secrets.token_bytes(12)
        wrap_nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(data_key).encrypt(
            original_nonce, original,
            self._aad(tenant, session, document, "original", source_sha),
        )
        wrapped = AESGCM(self._kek).encrypt(
            wrap_nonce, data_key,
            b"|".join((_VERSION, b"wrapped-key", tenant.encode(), session.encode(),
                       document.encode(), self.key_id.encode("utf-8"))),
        )
        return EncryptedOriginal(
            ciphertext=ciphertext,
            storage_sha256=hashlib.sha256(ciphertext).hexdigest(),
            source_sha256=source_sha,
            original_nonce=original_nonce,
            wrapped_data_key=wrapped,
            wrap_nonce=wrap_nonce,
            key_id=self.key_id,
        )

    def unwrap_data_key(self, tenant_id, session_id, document_id, wrapped_data_key, wrap_nonce, key_id):
        tenant, session, document = self._identity(tenant_id, session_id, document_id)
        kek = self._keyring.get(key_id)
        if kek is None or type(wrapped_data_key) is not bytes or type(wrap_nonce) is not bytes or len(wrap_nonce) != 12:
            raise DocumentKeyUnavailable("DOCUMENT_ENCRYPTION_KEY_VERSION_UNAVAILABLE")
        aad = b"|".join((_VERSION, b"wrapped-key", tenant.encode(), session.encode(),
                         document.encode(), key_id.encode("utf-8")))
        try:
            key = AESGCM(kek).decrypt(wrap_nonce, wrapped_data_key, aad)
        except Exception:
            raise DocumentKeyUnavailable("DOCUMENT_ENCRYPTION_KEY_UNAVAILABLE") from None
        if len(key) != 32:
            raise DocumentKeyUnavailable("DOCUMENT_ENCRYPTION_KEY_INVALID")
        return key

    def decrypt_original(self, tenant_id, session_id, document_id, ciphertext, source_sha256,
                         original_nonce, wrapped_data_key, wrap_nonce, key_id):
        tenant, session, document = self._identity(tenant_id, session_id, document_id)
        key = self.unwrap_data_key(tenant, session, document, wrapped_data_key, wrap_nonce, key_id)
        try:
            raw = AESGCM(key).decrypt(
                original_nonce, ciphertext,
                self._aad(tenant, session, document, "original", source_sha256),
            )
        except Exception:
            raise ValueError("DOCUMENT_ORIGINAL_DECRYPTION_FAILED") from None
        if hashlib.sha256(raw).hexdigest() != source_sha256:
            raise ValueError("DOCUMENT_ORIGINAL_DIGEST_MISMATCH")
        return raw

    def encrypt_payload(self, tenant_id, session_id, document_id, source_sha256, payload: bytes,
                        wrapped_data_key, wrap_nonce, key_id):
        tenant, session, document = self._identity(tenant_id, session_id, document_id)
        if type(payload) is not bytes:
            raise ValueError("DOCUMENT_PAYLOAD_BYTES_REQUIRED")
        key = self.unwrap_data_key(tenant, session, document, wrapped_data_key, wrap_nonce, key_id)
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(key).encrypt(
            nonce, payload, self._aad(tenant, session, document, "ocr-payload", source_sha256),
        )
        return nonce, ciphertext

    def decrypt_payload(self, tenant_id, session_id, document_id, source_sha256, nonce,
                        ciphertext, wrapped_data_key, wrap_nonce, key_id):
        tenant, session, document = self._identity(tenant_id, session_id, document_id)
        key = self.unwrap_data_key(tenant, session, document, wrapped_data_key, wrap_nonce, key_id)
        try:
            return AESGCM(key).decrypt(
                nonce, ciphertext, self._aad(tenant, session, document, "ocr-payload", source_sha256),
            )
        except Exception:
            raise ValueError("DOCUMENT_PAYLOAD_DECRYPTION_FAILED") from None
