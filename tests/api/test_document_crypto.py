import base64
import hashlib

import pytest

from app.document_crypto import DocumentCipher, DocumentKeyUnavailable


def test_original_and_payload_are_encrypted_and_bound_to_document_identity():
    cipher = DocumentCipher(b"k" * 32, "oci-vault-key-version-1")
    original = b"private document bytes"
    encrypted = cipher.encrypt_original("00000000-0000-0000-0000-000000000001",
                                        "00000000-0000-0000-0000-000000000002",
                                        "00000000-0000-0000-0000-000000000003", original)
    assert encrypted.ciphertext != original
    assert encrypted.storage_sha256 == hashlib.sha256(encrypted.ciphertext).hexdigest()
    assert encrypted.source_sha256 == hashlib.sha256(original).hexdigest()
    raw = cipher.decrypt_original("00000000-0000-0000-0000-000000000001",
                                  "00000000-0000-0000-0000-000000000002",
                                  "00000000-0000-0000-0000-000000000003",
                                  encrypted.ciphertext, encrypted.source_sha256,
                                  encrypted.original_nonce, encrypted.wrapped_data_key,
                                  encrypted.wrap_nonce, encrypted.key_id)
    assert raw == original
    nonce, ciphertext = cipher.encrypt_payload("00000000-0000-0000-0000-000000000001",
                                                "00000000-0000-0000-0000-000000000002",
                                                "00000000-0000-0000-0000-000000000003",
                                                encrypted.source_sha256, b'{"policy_number":"secret"}',
                                                encrypted.wrapped_data_key, encrypted.wrap_nonce,
                                                encrypted.key_id)
    assert b"secret" not in ciphertext
    assert cipher.decrypt_payload("00000000-0000-0000-0000-000000000001",
                                  "00000000-0000-0000-0000-000000000002",
                                  "00000000-0000-0000-0000-000000000003",
                                  encrypted.source_sha256, nonce, ciphertext,
                                  encrypted.wrapped_data_key, encrypted.wrap_nonce,
                                  encrypted.key_id) == b'{"policy_number":"secret"}'


def test_ciphertext_cannot_be_moved_to_another_document():
    cipher = DocumentCipher(b"k" * 32, "key-v1")
    encrypted = cipher.encrypt_original("00000000-0000-0000-0000-000000000001",
                                        "00000000-0000-0000-0000-000000000002",
                                        "00000000-0000-0000-0000-000000000003", b"document")
    with pytest.raises(ValueError, match="DOCUMENT_ORIGINAL_DECRYPTION_FAILED"):
        cipher.decrypt_original("00000000-0000-0000-0000-000000000001",
                                "00000000-0000-0000-0000-000000000002",
                                "00000000-0000-0000-0000-000000000004",
                                encrypted.ciphertext, encrypted.source_sha256,
                                encrypted.original_nonce, encrypted.wrapped_data_key,
                                encrypted.wrap_nonce, encrypted.key_id)


def test_environment_key_fails_closed(monkeypatch):
    monkeypatch.setenv("C2C_DOCUMENT_KEK_BASE64", base64.b64encode(b"x" * 31).decode())
    monkeypatch.setenv("C2C_DOCUMENT_KEK_ID", "key-v1")
    with pytest.raises(DocumentKeyUnavailable):
        DocumentCipher.from_environment()


def test_keyring_can_read_older_wrapped_document_key(monkeypatch):
    import json
    old = b"o" * 32
    active = b"n" * 32
    original = DocumentCipher(old, "vault-key-v1").encrypt_original(
        "00000000-0000-0000-0000-000000000001",
        "00000000-0000-0000-0000-000000000002",
        "00000000-0000-0000-0000-000000000003",
        b"older encrypted original",
    )
    monkeypatch.setenv("C2C_DOCUMENT_KEK_ID", "vault-key-v2")
    monkeypatch.setenv("C2C_DOCUMENT_KEK_KEYRING_JSON", json.dumps({
        "vault-key-v1": base64.b64encode(old).decode(),
        "vault-key-v2": base64.b64encode(active).decode(),
    }))
    rotated = DocumentCipher.from_environment()
    assert rotated.decrypt_original(
        "00000000-0000-0000-0000-000000000001",
        "00000000-0000-0000-0000-000000000002",
        "00000000-0000-0000-0000-000000000003",
        original.ciphertext, original.source_sha256, original.original_nonce,
        original.wrapped_data_key, original.wrap_nonce, original.key_id,
    ) == b"older encrypted original"
