# Secure incident documents

## Scope

Insurance cards, vehicle registrations, and driver's licenses are stored as
separate incident-linked document records. They are **not** capture slots and
do not change the frozen `claims2car-12-v1` manifest. Front/back sides are
separate document records. Accepted source formats are JPEG, PNG, WebP, and native iPad HEIC;
PDF and video are not accepted by this version.

## Data path

1. An authenticated owner records the separate `incident_documents` consent.
   Capture consent alone does not authorize document OCR.
2. The API validates document type, side, media signature, byte limit, and
   SHA-256. It encrypts original bytes with a fresh per-document AES-256 data
   key before writing the ciphertext to the existing persistent evidence
   volume. The original plaintext digest is recorded separately.
3. The data key is wrapped with the configured 32-byte KEK. The KEK is injected
   at runtime from OCI Vault (or an equivalent approved secret manager); it is
   never committed or stored in PostgreSQL. The key identifier is persisted
   with the wrapped key to support controlled rotation.
4. OCR is an explicit operator action through the private PaddleOCR service.
   The API decrypts the exact original in memory, verifies its plaintext hash,
   sends it only to the configured internal OCR endpoint, and validates the
   returned source digest and artifact identity.
5. OCR text blocks and conservative label-based field candidates are
   immediately encrypted with the document data key before database storage.
   Plaintext OCR values are not put in events, ordinary metadata, or logs.
6. Owners can retrieve their own extraction. A supervisor can retrieve it only
   with the explicit `incident_document_review` purpose. Operators and
   partners receive metadata/status only. Corrections create a new encrypted
   extraction revision; they do not overwrite the original OCR result.
7. Withdrawal of document consent or capture consent queues each document
   ciphertext in the existing tenant-scoped original-artifact deletion outbox.
   The deletion worker removes the ciphertext file and the completion function
   deletes encrypted extraction revisions and wrapped keys, leaving only a
   non-PII tombstone/receipt.

## API

- `POST /v1/capture-sessions/{session_id}/incident-document-consent`
- `POST /v1/capture-sessions/{session_id}/incident-documents`
- `GET /v1/capture-sessions/{session_id}/incident-documents`
- `POST /v1/capture-sessions/{session_id}/incident-documents/{document_id}/ocr`
- `GET /v1/capture-sessions/{session_id}/incident-documents/{document_id}/extraction?purpose=incident_document_review`
- `PUT /v1/capture-sessions/{session_id}/incident-documents/{document_id}/extraction`

Every response is `Cache-Control: no-store`. The upload response contains only
document metadata and status, never OCR values.

## Deployment requirements

- Configure `C2C_DOCUMENT_KEK_ID` and `C2C_DOCUMENT_KEK_KEYRING_JSON` from OCI Vault
  secret delivery. The keyring is a JSON object mapping each immutable key-version ID to a
  base64-encoded 32-byte random KEK; the active ID must be present. A single-key fallback
  uses `C2C_DOCUMENT_KEK_BASE64`. Do not use
  a developer-generated or checked-in key. Keep old KEK versions available
  until all wrapped data keys have been rewrapped and verified.
- Configure `C2C_OCR_SERVICE_URL` to the private HTTPS PaddleOCR service and
  `C2C_OCR_SERVICE_TOKEN` as a high-entropy secret. The OCR service must not be
  publicly reachable. Restrict network egress to this endpoint.
- Apply authority migration `0042_encrypted_incident_documents.sql`.
- The integrated API and the supervised deletion worker must share the same
  persistent artifact mount. The worker must run with its tenant-bound
  `faos_deletion_worker` role; never grant BYPASSRLS or table-owner access.
- Backups/PITR containing ciphertext remain within the approved retention and
  deletion policy. This component does not claim cryptographic erasure from
  historical backups until the backup retention/restore process is qualified.
- Do not configure DMV/DPS lookups from OCR. Any later external query requires
  a separate documented permitted purpose, authorization, and field-level
  disclosure control.

## Authority limits

OCR is an extraction aid, not identity verification, proof of coverage,
registration/ownership verification, document authenticity, or proof of
accident causation. Field candidates remain unreviewed until a human corrects
or confirms them. Low-confidence or absent fields remain absent; the service
does not invent values.
