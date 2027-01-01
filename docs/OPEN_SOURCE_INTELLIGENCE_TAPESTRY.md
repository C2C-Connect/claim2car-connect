# Claim2Car Vehicle & Evidence Intelligence Tapestry

**Capture authority:** claims2car-12-v1  
**Purpose:** compose open-source and public-data capabilities with the canonical incident/evidence chain without creating a parallel incident store.

## Implemented on this branch

| Capability | Resource | Code | Status |
|---|---|---|---|
| VIN specifications | NHTSA vPIC | app/vehicle_intelligence/vpic.py | Already integrated before this branch |
| Recall context | NHTSA Recalls API | app/vehicle_intelligence/recalls.py + database/capture_evidence.py + app/capture_api.py + app/web/assets/app.js | Persisted in canonical tenant event journal; operator UI decodes and then requests recall context |
| Document OCR | PaddleOCR 3.8.0 | workers/document_ocr/ + database/incident_documents.py + app/capture_api.py + authority_migrations/0042_encrypted_incident_documents.sql | Separate insurance-card, registration and driver's-license flows; per-type consent; AES-256-GCM encrypted source and OCR persistence; human-confirmed field review; isolated private worker image and staging deployment wiring; protected OCI deployment not yet executed |
| Image descriptors | OpenCV | app/vision/opencv_quality.py + database/capture_evidence.py + app/capture_api.py + app/web/assets/app.js | Pinned in integrated API runtime; operator action persists descriptive metrics against each latest registered original image |
| Human annotation | CVAT Community | app/intelligence_tapestry/cvat.py | CVAT rectangle-export mapper implemented; CVAT not deployed |
| Public references | Scrapy | research_collector/ | Fixed-source collector implemented; not scheduled |

The operator workbench exposes public VIN decode before consent, persists the vehicle profile and model-level recall context after the existing consented VIN-reference step, and provides an explicit action to analyze registered original images. The machine-readable resource inventory is app.intelligence_tapestry.registry.registry_document().

## Data flow

1. The existing tenant-authorized incident and 12-v1 session remain canonical.
2. The existing vPIC client remains the only VIN decoder. Recall lookup consumes make/model/year from the currently persisted server-side vPIC profile, binds the lookup to its VIN HMAC and vPIC response digest, and appends a separate VEHICLE_RECALLS_ENRICHED event. The operator API is POST /v1/capture-sessions/{session_id}/vehicle-recalls; GET /v1/capture-sessions/{session_id}/vehicle-intelligence returns the current linked profile and recall sidecar. The authority migration 0041_vehicle_recall_enrichment_event.sql adds the event kind without changing the original VIN or 12-v1 capture records.
3. Insurance cards, registrations and driver's licenses use a separate incident-document sidecar and do not consume the frozen 12-v1 `doc_ocr` slot. The owner records granular consent for each document type. The API sends the image to the private PaddleOCR worker over an internal-only network, verifies the returned source SHA-256 and request/document binding, and encrypts both the original image and OCR output with AES-256-GCM before persisting them in the tenant-RLS `faos.claim_case_documents` table. Associated data binds tenant, session, document ID, type, side, source digest and key ID. Label-matched fields are only `UNCONFIRMED_OCR_SUGGESTION`; adjacent OCR label/value lines are paired with the source block indices and the value-line engine score. A human must confirm allowlisted field names before encrypted confirmed values are saved. The owner sees the server-owned `contracts/incident-document-disclosure-v1.json`; consent is bound to its exact SHA-256 and version, and the disclosure explicitly limits the prototype to synthetic documents until legal/privacy and backup-erasure controls are approved. The iPad can retrieve the encrypted original through an authenticated no-store endpoint and recomputes SHA-256 in-browser before displaying it. An unavailable OCR worker can be retried from the encrypted original without re-uploading the document. A successful retry preserves prior human-entered values but resets review status to `PENDING_HUMAN_REVIEW`; the new OCR output must be reviewed again before those values are used. No raw OCR text or PII is written to the append-only journal.
4. OpenCV computes in-memory image-space descriptors from the exact registered original bytes. POST /v1/capture-sessions/{session_id}/artifacts/{artifact_id}/quality-analysis appends ARTIFACT_QUALITY_ANALYZED to the tenant journal, bound to the original artifact event and SHA-256. The endpoint exposes no universal pass/fail threshold and does not modify the original bytes.
5. CVAT rectangles are mapped to existing DamageAnnotation / DamageRegion types for controlled dataset curation. They are not claim findings or reviewer decisions.
6. Scrapy collects two fixed NHTSA reference pages only, obeying robots.txt, with no redirects, cookies, link-following, login, CAPTCHA or paywall bypass.

## Governance

- Preserve original evidence bytes in the existing evidence store; never recompress or overwrite them.
- Every enrichment must be bound to tenant, actor, incident, session, source artifact, provider/model version and retrieval/processing timestamp before persistence.
- Document OCR is sensitive-data processing. The staging bootstrap generates a 256-bit AES key and private OCR token into the root-only runtime environment file; the API receives them only as runtime environment variables, and the OCR worker receives only its service token. The OCR worker runs on an internal Podman network with no host port and no outbound route. Production use still requires OCI Vault-backed key/token injection, key rotation/re-encryption, approved legal purpose and disclosure, retention and backup/PITR policy, and review of permitted access/field disclosure. OCR output is not permission to query DMV/DPS or insurer systems.
- OCR confidence is an engine score, not the probability that a field is correct. Human confirmation is required before values become incident data.
- PaddleOCR source code is Apache-2.0; selected model-weight terms and transitive dependencies require separate review. OpenCV 4.5+ is Apache-2.0; CVAT Community is MIT; Scrapy is BSD-3-Clause. Verify all licenses at the exact version/image used.
- NHTSA recalls are not proof of VIN applicability, repair completion, defect diagnosis, unsafe condition or crash causation.
- OpenCV blur/exposure metrics have no universal pass threshold. Do not reject field images until metrics are qualified for the target iPad camera, lighting and 12-v1 slots.
- Scrapy is constrained to the two fixed NHTSA URLs. It must remain a public-reference research tool, not a personal-data crawler.

## Production prerequisites still open

1. On a target already migrated through 0040, apply authority migrations 0041–0044 in order (recall enrichment, encrypted incident documents, database-bound actor/destination terms, and document composite-key/authorization routines), then publish immutable API and ARM64 OCR images and deploy through the protected OCI staging workflow. The private sidecar wiring, startup readiness probe (which initializes PaddleOCR), internal-only network, resource limits and rollback path are implemented; no OCI deployment has yet been performed.
2. Move the generated staging AES key and OCR service token from the root-only host environment file into OCI Vault-backed injection. Implement and qualify batch re-encryption/key retirement, backup/PITR cryptographic-erasure guarantees and restore-time withdrawal reconciliation before production PII.
3. Obtain legal/privacy approval for the document-specific purpose, exact disclosure, retention, permitted fields and withdrawal behavior before real-participant OCR. The current disclosure is versioned and hash-bound but explicitly restricts the iPad prototype to synthetic documents.
4. Deploy CVAT Community in a restricted internal environment with access controls, backups and a reviewed label taxonomy.
5. Schedule the public-reference collector only after source-specific terms review and retention approval.

The incident-document component stores encrypted originals and OCR derivatives, but does not provide identity proofing, document authenticity, insurance coverage verification, DMV/DPS access, VIN-level recall applicability, calibrated physical measurements, damage severity, fault, causation, repair estimating or automated adjudication. Withdrawal purges live database rows transactionally; it does not claim immediate erasure from database backups/PITR or external storage snapshots. It does not make Gavel M1 accepted or authorize real-participant use.
