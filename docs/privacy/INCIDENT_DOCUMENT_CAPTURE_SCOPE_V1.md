# Incident document capture and OCR scope v1

**Decision owner:** Product owner (explicit instruction, 2026-12-06)  
**Status:** Approved collection categories; implementation and legal/provider qualification pending  
**Applies to:** A future versioned capture protocol and its matching disclosure. It does not alter the meaning of `claims2car-12-v1`.

## Approved document classes

The owner has authorized the product to capture and OCR these three document classes for incident-profile creation:

1. **Insurance card / proof of insurance**
   - Capture the document image as an original evidence artifact.
   - OCR candidate fields: insurer/carrier name, policy number, named insured, covered vehicle identifiers (VIN and/or year/make/model where printed), policy effective and expiration dates, and insurer contact/claims contact details where printed.
   - Do not infer that a policy is active, that a vehicle is covered, or that a claim is accepted from OCR alone.

2. **Vehicle registration**
   - Capture the registration document image as an original evidence artifact.
   - OCR candidate fields: registered owner name, vehicle year/make/model, VIN, plate number and jurisdiction, registration expiration, and document/transaction identifiers where present.
   - Do not treat OCR as proof of title, current registration status, ownership, or a DMV record match.

3. **Driver's license**
   - Capture the front and, only where the approved workflow requires it, the reverse as original evidence artifacts.
   - OCR candidate fields: legal name, issuing jurisdiction, license number, class, endorsements/restrictions, issue/expiration dates, and address only when necessary for the incident profile.
   - Do not extract, persist, or transmit a document barcode's full payload wholesale. Do not collect or process a Social Security number or other unrelated identifier. Do not perform facial recognition or biometric matching.

## Contract requirements

- These categories must be separate, explicit scopes; the legacy catch-all `doc_ocr` permission is not sufficient.
- Under frozen `claims2car-12-v1`, the active `disclosure-v1` contract retains the frozen legacy `doc_ocr` slot as `legacy_doc_ocr` for compatibility only. It is not the new typed document workflow and must not be used for real participant documents or treated as authorization for OCR-derived processing. The new 14-slot protocol has separate document classes.
- The new `claims2car-14-v1` contract binds `incident-documents-v1`, purpose `incident_evidence_capture`, and exactly `driver_license`, `insurance_card`, and `vehicle_registration`. This protocol is currently `defined-not-enabled`; session creation must continue to reject it until capture, OCR, review, withdrawal, and deletion are fully integrated.
- A future protocol must assign a distinct slot to each document class. The frozen `claims2car-12-v1` slot map is immutable and must not be repurposed.
- The server-side consent event must bind the exact disclosure version, capture protocol version, capture purpose, owner identity, and the exact accepted document-scope set.
- A client cannot add, remove, or broaden scopes at submission time. The server validates the complete canonical set against the session protocol and disclosure.
- Consent withdrawal immediately blocks new capture, OCR, upload, profile use, and external lookups. Existing deletion workflows must also cover derived OCR fields, searchable indexes, caches, queued jobs, and downstream copies where controllable; the system must report any pending deletion honestly.
- OCR output is a proposed extraction. Preserve field-level provenance (source artifact, OCR engine/model and version, confidence, extraction time) and allow correction. Never overwrite original evidence.
- Store only fields necessary for the incident purpose. Mask license and policy numbers in ordinary operator/reviewer views; reveal only to roles with a documented need. Never place raw document images, license numbers, policy numbers, or addresses in public verification records or public ledgers.

## VIN decoding through NHTSA vPIC

VIN capture and VIN decoding are distinct operations. The physical VIN image and/or manually entered VIN are incident evidence; decoding is an optional, separately consented lookup.

- Provider: U.S. National Highway Traffic Safety Administration (NHTSA), Product Information Catalog and Vehicle Listing (vPIC).
- API: `DecodeVinValuesExtended`, using the fixed official endpoint and bounded transport already implemented in `app/vehicle_intelligence/vpic.py`.
- The current vehicle-decode disclosure is `vehicle-decode-disclosure-v1`; the owner must explicitly accept scope `nhtsa_vpic_decode` before the server calls vPIC. This permission remains separate from document capture and OCR consent.
- Validate VIN locally before network access; reject malformed VINs and provider VIN mismatches. Preserve provider/API, request timestamp, per-attribute source field/status, and a digest of the VIN-redacted provider response. Do not retain raw VIN in the decoded profile or raw provider response.
- Use returned make, model, model year, trim, series, body class, vehicle type, drive type, engine attributes, and other actually returned fields to pre-populate the incident vehicle profile. Missing values remain unavailable; never synthesize them.
- Compare the decoded VIN against independently OCR-extracted VINs from the physical VIN evidence, vehicle registration, and insurance document when present. Preserve each source separately. A mismatch, partial read, or OCR uncertainty creates a human-review exception; do not silently choose one source or auto-correct a VIN.
- vPIC output is manufacturer-reported descriptive data, not an independent physical inspection, proof of ownership, title/registration status, insurance coverage, vehicle history, condition, roadworthiness, or a calibrated physical mass measurement. Curb-weight fields remain descriptive and are not automatically physics inputs.
- Keep the existing consent re-check before and after the provider request and clear active decoded profile attributes when decode consent is withdrawn.

## External record lookups are separate permissions

Document capture and OCR consent do **not** themselves authorize a database query. Each external lookup must have its own provider integration, approved permissible-purpose determination, minimum field allowlist, request/response audit event, and failure/retention policy. A provider must confirm that Claim2Car is an eligible requester for the selected purpose and jurisdiction before production calls are enabled.

Initial provider posture:
- Texas TxDMV motor-vehicle records: **not enabled** until Claim2Car's eligibility, permitted purpose, service agreement, and access method are confirmed.
- Texas DPS driver records: **not enabled** until requestor eligibility and permitted-purpose access are confirmed.
- Insurance carrier/policy verification: **not enabled** until a carrier, insurer-authorized aggregator, or other lawful provider contract and API credentials exist.
- Texas TxDMV, Texas DPS, and insurer lookups remain separate and disabled pending provider eligibility, purpose, contracts, and credentials. NHTSA vPIC is the already-integrated public VIN/specification decoder described above; it does not verify registration, title, owner, insurance, or driver identity.

## Privacy and security controls

- TLS in transit; encryption at rest; tenant and role authorization; no third-party analytics/session replay on document screens.
- No document data in URLs, logs, telemetry, exception messages, or client analytics.
- Strict upload size/type validation, malware scanning where supported, OCR sandboxing, and output schema validation.
- Retention and deletion policy must be explicit for originals, OCR derivatives, provider responses, backups, and legal holds.
- Treat a document mismatch, low-confidence extraction, expired date, or provider disagreement as an exception for human review, not an automated adverse conclusion.
- Do not use extracted information for marketing, unrelated identity profiling, driver scoring, or contact enrichment.

## Release gate

This scope decision is not production authorization. Before real participant data is used, implementation must include a matching reviewed disclosure, versioned protocol, server-enforced consent, derived-data deletion, access controls, OCR provenance, provider eligibility review, and end-to-end tests. Texas and federal motor-vehicle record privacy requirements must be reviewed by qualified counsel for the actual Claim2Car entity, role, and business purpose.
