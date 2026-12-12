# Claim2Car Connect

**Working product mandate:** deliver a functioning, recoverable, demonstrable product. No vaporware, placeholders presented as features, or status-only milestones.

## Current execution authority — 12 December 2026

- **Canonical repository:** `C2C-Connect/claim2car-connect`; `main` is the product line.
- **Verified main baseline for this status update:** `82a9f40850ade13f1b7a72ee9583421b4a8dadf0`.
- **Merged implementation increments:** PRs #220 (VIN/vPIC), #222 (12-v1 manifest, consent and reviewer path), #224 (iPad/Safari shell), #239 (DARCI provenance contract), #242 (image-quality gate), and #243 (sequential artifact hash chain and master-session seal).
- **M1 disposition:** **NOT ACCEPTED**; pilot authorization remains RED.
- **Immediate delivery objective:** publish and deploy the exact integrated ARM64 application image to protected persistent OCI staging, then prove the complete 12-v1 journey and qualify it on the physical M5 iPad.
- **Execution status:** [Execution Status](docs/EXECUTION_STATUS.md).
- **Pilot gate scorecard:** [Pilot Readiness Scorecard](docs/acceptance/PILOT_READINESS_SCORECARD.md).
- **Acceptance evidence register:** [M1 Acceptance Evidence Register](docs/acceptance/M1_ACCEPTANCE_EVIDENCE_REGISTER.md).
- **iPad gates:** [iPad Field Readiness](docs/IPAD_FIELD_READINESS.md).
- **Execution charter:** [Tangible Execution Charter & Thread Handoff](docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md).
- **Founder decisions:** [Founder Decision Register](docs/FOUNDER_DECISIONS_2026-12-01.md).

## Mainline implementation milestones

| PR | Delivered |
|---|---|
| #220 | Public NHTSA vPIC VIN decode, VIN validation, and canonical VIN retention |
| #222 | Full `claims2car-12-v1` session manifest/sealing path, separately labeled single-artifact seal, explicit consent enforcement, reviewer retrieval/decision path, migration 0040, staging acceptance harness |
| #224 | iPad/Safari shell metadata, Web App Manifest endpoint and icon, safe-area/touch-first styling, integrated-runtime route tests |
| #239 | DARCI mechanics v2 provenance-bearing result contract |
| #242 | High-assurance image-quality gate implementation |
| #243 | Sequential SHA-256 artifact chaining and master-session seal |

PR #223 was closed as superseded by #224 because its branch was based on the pre-#222 application tree.

## Product definition and evidence invariants

The product journey remains:

**Acquisition → Measurement → Inference → Decision**

For the current M1 boundary:

1. An authorized operator authenticates and creates a persistent incident.
2. Explicit consent is bound to the immutable disclosure, protocol, scope, actor, and server timestamp.
3. The canonical `claims2car-12-v1` capture protocol guides all twelve required evidence slots.
4. At least one required original-byte slot can be acquired offline and queued locally.
5. Evidence synchronizes unchanged; the server independently computes hashes and seals the full manifest.
6. The application and server can restart without losing the incident or evidence.
7. An authorized reviewer retrieves originals, independently verifies byte hashes, and records an attributable decision.
8. The evidence-linked report and required downstream dealer/commercial events are verified in the same persistent journey.

The single-artifact evidence spine is a separately labeled partial seal. It is not a substitute for the complete 12-v1 manifest.

Non-negotiable invariants:

- Preserve original bytes; never silently recompress, overwrite, or substitute evidence.
- Bind material actions to tenant, actor, session, protocol, disclosure, and consent.
- The server is authoritative for identity, authorization, state, sealing, and integrity.
- A digest proves byte consistency against that digest, not scene authenticity, ownership, fault, or causation.
- Human review remains authoritative; AI/physics output is advisory or separately gated.
- PostgreSQL 16 + PostGIS is the persistence authority.
- The frozen M1 protocol is `claims2car-12-v1`. 16-v1/16-v2 are not the active new-case protocol.
- VIN validation and public NHTSA vPIC vehicle-specification lookup remain separate from broad document OCR.
- No live dispatch, payment, payout, or automated fault determination is activated by these merges.

## What the latest verification proves

For the verified main baseline above, the inspected push-triggered GitHub Actions snapshot contained 13 completed workflow runs, all successful. The previously recorded PR #224 candidate metrics below are historical evidence for that candidate, not a substitute for exact-main or operational acceptance:

- Full suite: **1,170 passed, 7 deselected, 250 subtests passed**; 61 warnings.
- Database authority cutover: **434/434 tests passed**, zero errors/failures/skips; all 14 technical database criteria passed in an isolated synthetic PostgreSQL 16.4 + PostGIS 3.4.3 environment.
- Integrated runtime container smoke: passed, including the ARM64 build.
- Browser IndexedDB, guided capture, VIN, FastAPI, restricted-container, and controlled synthetic demonstration lanes: passed.

These are software and synthetic-environment verification results. They do **not** establish persistent OCI deployment, physical iPad qualification, real-participant readiness, or Gavel M1 acceptance. Database technical-gate acceptance is not overall product acceptance.

The PWA `manifest.webmanifest` is the browser-installation manifest; it is distinct from the forensic 12-v1 evidence manifest.

## Remaining execution gates

1. **Persistent OCI staging:** run the protected manual workflow “Publish integrated Claim2Car image to OCIR” from `main` with `confirm_publish=yes`; retain the immutable image reference (commit tag plus digest).
2. **OCI deployment:** run “Deploy integrated Claim2Car image to private OCI staging” from `main` with `confirm_deploy=yes` and the exact immutable image reference; complete the protected environment approval. Required OCI/OCIR secrets and variables must be present.
3. **Staging API proof:** run `scripts/oci_staging_capture_acceptance.py` against the deployed revision through the documented loopback/Bastion path. This synthetic-only runner verifies all 12 slots, manifest seal, reviewer retrieval/hash matches, attributable decision, application-container restart, tamper rejection, and consent-withdrawal deletion. Retain its JSON result and the synthetic session ID. It does not exercise the browser offline queue.
4. **Staging offline/reconnect proof:** separately exercise the encrypted browser IndexedDB queue against the deployed revision: capture while disconnected, verify local persistence, reconnect, confirm server synchronization/idempotency, then restart and retrieve the original bytes. Retain browser/device versions, session and artifact IDs, queue/sync records, and post-restart hash matches. Automated queue CI alone is not staging or physical-iPad acceptance.
5. **Physical iPad qualification:** verify Safari install, camera behavior, offline capture, reconnect, restart/recovery, and the full reviewer journey on the target device. Record device/iPadOS/Safari versions and retained proof.
6. **Formal M1 acceptance:** close the outstanding legal, consent, reporting, dealer acceptance, and commercial obligation gates with their required artifacts.

The integrated publish/deploy workflows are intentionally manual and protected. No OCI image has been published and no staging deployment is recorded as completed.

## Product-policy boundaries

- Broad `doc_ocr` and insurance-card, registration, and driver's-license extraction remain deferred.
- The legal basis and operational restrictions for evidence collection without full owner authorization must be resolved before real-participant use.
- No live financial transactions or dispatch activation.
- The iPad readiness record is explicit: the shell is implemented, but actual iPadOS home-screen icon rendering, device operation, and field qualification remain unverified.

## Device and commercial decisions

Company-issued 11-inch iPad Pro with LiDAR; BYOD prohibited; device qualification required before field use. Commercial terms remain governed by the Founder Decision Register and are not activated by this software merge.

## Authoritative references

- [Execution Status](docs/EXECUTION_STATUS.md)
- [iPad Field Readiness](docs/IPAD_FIELD_READINESS.md)
- [Founder Decision Register](docs/FOUNDER_DECISIONS_2026-12-01.md)
- [Tangible Execution Charter](docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md)
- [Acceptance Matrix](docs/acceptance/ACCEPTANCE_MATRIX.md)
- [M1 Acceptance Evidence Register](docs/acceptance/M1_ACCEPTANCE_EVIDENCE_REGISTER.md)
- [Pilot Readiness Scorecard](docs/acceptance/PILOT_READINESS_SCORECARD.md)
- [Project Governance](docs/GOVERNANCE.md)

Older dated checkpoints and historical audits are retained for traceability only; they do not override the current execution authority above.
