# Claim2Car Vehicle & Evidence Intelligence Tapestry

**Capture authority:** claims2car-12-v1  
**Purpose:** compose open-source and public-data capabilities with the canonical incident/evidence chain without creating a parallel incident store.

## Implemented on this branch

| Capability | Resource | Code | Status |
|---|---|---|---|
| VIN specifications | NHTSA vPIC | app/vehicle_intelligence/vpic.py | Already integrated before this branch |
| Recall context | NHTSA Recalls API | app/vehicle_intelligence/recalls.py + database/capture_evidence.py + app/capture_api.py + app/web/assets/app.js | Persisted in canonical tenant event journal; operator UI decodes and then requests recall context |
| Document OCR | PaddleOCR 3.8.0 | workers/document_ocr/ | Private stateless worker implemented; not deployed or connected |
| Image descriptors | OpenCV | app/vision/opencv_quality.py + database/capture_evidence.py + app/capture_api.py + app/web/assets/app.js | Pinned in integrated API runtime; operator action persists descriptive metrics against each latest registered original image |
| Human annotation | CVAT Community | app/intelligence_tapestry/cvat.py | CVAT rectangle-export mapper implemented; CVAT not deployed |
| Public references | Scrapy | research_collector/ | Fixed-source collector implemented; not scheduled |

The operator workbench exposes public VIN decode before consent, persists the vehicle profile and model-level recall context after the existing consented VIN-reference step, and provides an explicit action to analyze registered original images. The machine-readable resource inventory is app.intelligence_tapestry.registry.registry_document().

## Data flow

1. The existing tenant-authorized incident and 12-v1 session remain canonical.
2. The existing vPIC client remains the only VIN decoder. Recall lookup consumes make/model/year from the currently persisted server-side vPIC profile, binds the lookup to its VIN HMAC and vPIC response digest, and appends a separate VEHICLE_RECALLS_ENRICHED event. The operator API is POST /v1/capture-sessions/{session_id}/vehicle-recalls; GET /v1/capture-sessions/{session_id}/vehicle-intelligence returns the current linked profile and recall sidecar. The authority migration 0041_vehicle_recall_enrichment_event.sql adds the event kind without changing the original VIN or 12-v1 capture records.
3. OCR accepts an already-authorized document artifact through a private service boundary. It returns text blocks, confidence, bounding boxes and the source SHA-256. It does not store files or results. The caller must persist a versioned extraction record against the immutable evidence artifact.
4. OpenCV computes in-memory image-space descriptors from the exact registered original bytes. POST /v1/capture-sessions/{session_id}/artifacts/{artifact_id}/quality-analysis appends ARTIFACT_QUALITY_ANALYZED to the tenant journal, bound to the original artifact event and SHA-256. The endpoint exposes no universal pass/fail threshold and does not modify the original bytes.
5. CVAT rectangles are mapped to existing DamageAnnotation / DamageRegion types for controlled dataset curation. They are not claim findings or reviewer decisions.
6. Scrapy collects two fixed NHTSA reference pages only, obeying robots.txt, with no redirects, cookies, link-following, login, CAPTCHA or paywall bypass.

## Governance

- Preserve original evidence bytes in the existing evidence store; never recompress or overwrite them.
- Every enrichment must be bound to tenant, actor, incident, session, source artifact, provider/model version and retrieval/processing timestamp before persistence.
- Document OCR is sensitive-data processing. Real-participant activation requires approved legal purpose, consent scope, tenant authorization, field minimization, redaction, retention and withdrawal/deletion propagation. OCR output is not permission to query DMV/DPS or insurer systems.
- OCR confidence is an engine score, not the probability that a field is correct. Human confirmation is required before values become incident data.
- PaddleOCR source code is Apache-2.0; selected model-weight terms and transitive dependencies require separate review. OpenCV 4.5+ is Apache-2.0; CVAT Community is MIT; Scrapy is BSD-3-Clause. Verify all licenses at the exact version/image used.
- NHTSA recalls are not proof of VIN applicability, repair completion, defect diagnosis, unsafe condition or crash causation.
- OpenCV blur/exposure metrics have no universal pass threshold. Do not reject field images until metrics are qualified for the target iPad camera, lighting and 12-v1 slots.
- Scrapy is constrained to the two fixed NHTSA URLs. It must remain a public-reference research tool, not a personal-data crawler.

## Production prerequisites still open

1. Build/publish the ARM64 PaddleOCR worker beside the integrated API image and deploy it on the private Podman network. The guarded OCI workflow now builds both images; actual publication/deployment still requires protected workflow approval and the OCI host.
2. Tenant-bound incident-document persistence is implemented in branch code: encrypted original bytes, wrapped per-document data keys, encrypted OCR payloads/field candidates, source digest/engine linkage, append-only metadata events, and a separate document-deletion outbox consumed by the supervised worker. Migration 0042 is not yet applied to the target database.
3. The iPad owner shell now supports separate document consent, image upload, explicit OCR, owner extraction review and correction. No OCR data is sent to DMV/DPS/insurers. Legal purpose, retention and real-participant approval remain required before live participant use.
4. Deploy CVAT Community in a restricted internal environment with access controls, backups and a reviewed label taxonomy.
5. Apply authority migrations 0041_vehicle_recall_enrichment_event.sql and 0042_encrypted_incident_documents.sql to the target database before enabling recall and incident-document routes. Recall results are now journal-persisted and linked to the current vPIC profile by source event ID, response digest and VIN HMAC.
6. Schedule the public-reference collector only after source-specific terms review and retention approval.

This branch does not provide identity proofing, document authenticity, insurance coverage verification, DMV/DPS access, VIN-level recall applicability, calibrated physical measurements, damage severity, fault, causation, repair estimating or automated adjudication. Document OCR is an unreviewed text-extraction aid only. It does not make Gavel M1 accepted or authorize real-participant use.
