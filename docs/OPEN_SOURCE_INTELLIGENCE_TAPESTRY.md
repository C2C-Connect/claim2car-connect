# Claim2Car Vehicle & Evidence Intelligence Tapestry

**Capture authority:** claims2car-12-v1  
**Purpose:** compose open-source and public-data capabilities with the canonical incident/evidence chain without creating a parallel incident store.

## Implemented on this branch

| Capability | Resource | Code | Status |
|---|---|---|---|
| VIN specifications | NHTSA vPIC | app/vehicle_intelligence/vpic.py | Already integrated before this branch |
| Recall context | NHTSA Recalls API | app/vehicle_intelligence/recalls.py | Adapter implemented; incident persistence/route not wired |
| Document OCR | PaddleOCR 3.8.0 | workers/document_ocr/ | Private stateless worker implemented; not deployed or connected |
| Image descriptors | OpenCV | app/vision/opencv_quality.py | Adapter implemented; optional dependency not added to core runtime |
| Human annotation | CVAT Community | app/intelligence_tapestry/cvat.py | CVAT rectangle-export mapper implemented; CVAT not deployed |
| Public references | Scrapy | research_collector/ | Fixed-source collector implemented; not scheduled |

The machine-readable resource inventory is app.intelligence_tapestry.registry.registry_document().

## Data flow

1. The existing tenant-authorized incident and 12-v1 session remain canonical.
2. The existing vPIC client remains the only VIN decoder. Recall lookup consumes server-verified make/model/year attributes; its result is model-level context.
3. OCR accepts an already-authorized document artifact through a private service boundary. It returns text blocks, confidence, bounding boxes and the source SHA-256. It does not store files or results. The caller must persist a versioned extraction record against the immutable evidence artifact.
4. OpenCV computes in-memory image-space descriptors. It never modifies the original bytes.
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

1. Deploy OCR as a private sidecar with model artifacts baked into an immutable image, restricted egress, resource limits, health monitoring and secret-manager credential rotation.
2. Add tenant-bound extraction persistence and append-only extraction/review events in PostgreSQL, linked to source artifact ID/hash and engine version.
3. Approve legal purpose, consent, retention and deletion for insurance cards, registrations and driver's licenses before real-participant OCR.
4. Deploy CVAT Community in a restricted internal environment with access controls, backups and a reviewed label taxonomy.
5. Persist recall results against the server-owned vehicle profile with source digest and retrieval timestamp.
6. Schedule the public-reference collector only after source-specific terms review and retention approval.

This branch does not provide identity proofing, document authenticity, insurance coverage verification, DMV/DPS access, VIN-level recall applicability, calibrated physical measurements, damage severity, fault, causation, repair estimating or automated adjudication. It does not make Gavel M1 accepted or authorize real-participant use.
