# Claim2Car Connect

**Working product mandate:** deliver a functioning, recoverable, demonstrable product. No vaporware, placeholders presented as features, or status-only milestones.

## Current execution authority — 11 December 2026

- **Canonical repository:** `C2C-Connect/claim2car-connect`; `main` is the product line.
- **Latest merged code increment:** PR #243 — standalone sequential-seal library; not integrated into the M1 capture/seal path (`82a9f40850ade13f1b7a72ee9583421b4a8dadf0`).
- **Current main baseline:** `82a9f40850ade13f1b7a72ee9583421b4a8dadf0`.
- **Latest acceptance-document increment:** PR #240 — merged; M1 evidence register and OCI deployment runbook added.
- **M1 disposition:** **NOT ACCEPTED**.
- **Immediate delivery objective:** publish and deploy the exact integrated ARM64 application image to protected persistent OCI staging, then demonstrate the same incident through the complete `claims2car-12-v1` journey and qualify it on the target iPad.
- **Execution status:** [Execution Status](docs/EXECUTION_STATUS.md).
- **Vehicle & Evidence Intelligence Tapestry:** [Open-source integrations and governance](docs/OPEN_SOURCE_INTELLIGENCE_TAPESTRY.md).
- **iPad gates:** [iPad Field Readiness](docs/IPAD_FIELD_READINESS.md).
- **Execution charter:** [Tangible Execution Charter & Thread Handoff](docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md).
- **Founder decisions:** [Founder Decision Register](docs/FOUNDER_DECISIONS_2026-12-01.md).

## Mainline implementation milestones

| PR | Merge commit | Delivered |
|---|---|---|
| #220 | `85a3d5928c17ac4e0f059f753ba3c35d154cc9db` | Public NHTSA vPIC VIN decode, VIN validation, and canonical VIN retention |
| #222 | `32234dc36f2959f39ab71914105e503a406c7fd5` | Full `claims2car-12-v1` session manifest/sealing path, separately labeled single-artifact seal, explicit consent enforcement, reviewer retrieval/decision path, migration 0040, staging acceptance harness |
| #224 | `b1ce23dc8fc8156ce3a219012c870eb6fa1fc5f1` | iPad/Safari shell metadata, Web App Manifest endpoint and icon, safe-area/touch-first styling, integrated-runtime route tests |
| #238 | `a8c3049a9c6ae2bb37ab400e8a89f18b86e52deb` | DARCI mechanics v2: provenance-bound, unit-explicit physical calculations; not field-calibrated or M1 decision authority |
| #239 | `5645ab269e16dd47e42ead666d56b2258589a1e0` | DARCI v2 provenance-bearing result envelopes and explicit uncertainty/reference-frame requirements; not sensor or field validation |
| #240 | `0fe01676cfe336b1096624db0e2745b934a936c6` | M1 acceptance evidence matrix/register, pilot-readiness scorecard, OCI deployment acceptance runbook, knowledge-transfer checklist |
| #243 | `82a9f40850ade13f1b7a72ee9583421b4a8dadf0` | Standalone sequential SHA-256 artifact-chain library and Master Session seal v1; not integrated into the M1 capture/seal path |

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

Current main baseline: **82a9f40850ade13f1b7a72ee9583421b4a8dadf0** (PR #243 merge). The push-triggered verification for this exact SHA completed all **13 listed workflow runs successfully**.

- Full suite: **1,201 passed, 7 deselected, 250 subtests passed, 61 warnings** in 128.04 seconds. [Exact-head full-suite run](https://github.com/C2C-Connect/claim2car-connect/actions/runs/48698474569).
- Database authority cutover, integrated runtime container smoke, restricted-container checks, browser IndexedDB, offline guided capture, VIN integration, FastAPI, and controlled synthetic demonstration workflows all completed successfully.
- PR #238/#239 tests establish software behavior and provenance contracts for the DARCI mechanics v2 kernel. They do not establish sensor qualification, material-model applicability, field accuracy, or production adjudication authority.
- PR #243 adds a standalone deterministic sequential artifact-chain library and Master Session digest. Repository code search finds the implementation only in `app/sequential_seal.py` and its unit tests; it is not wired into the current M1 capture/seal path. Tests use synthetic byte fixtures and do not establish camera authenticity, trusted timestamps, external notarization, or physical-device capture provenance.
- PR #240 adds the acceptance evidence framework and operational runbooks. Its register entries remain open until evidence is actually retained.

These are exact-main CI and synthetic-environment results. They do **not** establish persistent OCI deployment, physical iPad qualification, realistic-image load performance, legal approval, real-participant readiness, backup/restore, or Gavel M1 acceptance. Database technical-gate acceptance is not overall product acceptance.

The PWA `manifest.webmanifest` is the browser-installation manifest; it is distinct from the forensic 12-v1 evidence manifest.

## Remaining execution gates

1. **Persistent OCI staging:** run the protected manual workflow “Publish integrated Claim2Car image to OCIR” from `main` with `confirm_publish=yes`; retain the immutable image reference (commit tag plus digest).
2. **OCI deployment:** run “Deploy integrated Claim2Car image to private OCI staging” from `main` with `confirm_deploy=yes` and the exact immutable image reference; complete the protected environment approval. Required OCI/OCIR secrets and variables must be present.
3. **Staging proof:** run the 12-v1 staging acceptance runner against that deployed revision. Retain a real staging session ID, 12-slot manifest digest, server-side hashes, retrieved-original hash matches after application/server restart, reviewer decision event, and deletion/reconciliation evidence.
4. **Physical iPad qualification:** verify Safari install, camera behavior, offline capture, reconnect, restart/recovery, and the full reviewer journey on the target device. Record device/iPadOS/Safari versions and retained proof.
5. **Formal M1 acceptance:** close the outstanding legal, consent, reporting, dealer acceptance, and commercial obligation gates with their required artifacts.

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
- [Project Governance](docs/GOVERNANCE.md)

Older dated checkpoints and historical audits are retained for traceability only; they do not override the current execution authority above.
