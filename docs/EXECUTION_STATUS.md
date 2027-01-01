# Claim2Car Execution Status — 11 December 2026

**Canonical repository:** C2C-Connect/claim2car-connect  
**Current main SHA:** 82a9f40850ade13f1b7a72ee9583421b4a8dadf0  
**Latest merged code increment:** #243 (standalone sequential SHA-256 artifact-chain library; not integrated into M1 capture/seal path).  
**Latest acceptance-document PR:** #240 (M1 evidence framework and OCI deployment runbook).  
**Overall Gavel M1:** **NOT ACCEPTED**.  
**Pilot authorization:** **RED / NOT APPROVED**.

## Mainline implementation record

- **PR #220** — NHTSA vPIC VIN decode, validation, and canonical VIN retention.
- **PR #222** — full 12-v1 session manifest/sealing, partial single-artifact seal, consent binding, reviewer retrieval/decision path, migration 0040, staging acceptance harness.
- **PR #224** — iPad/Safari PWA shell metadata, manifest endpoint/icon, safe-area/touch styling, integrated-runtime route tests.
- **PR #238** — DARCI mechanics v2: unit-explicit physical calculations, source/measurement provenance, uncertainty requirements and propagation, strict input guards; legacy heuristic API explicitly deprecated/non-authoritative.
- **PR #239** — provenance-bearing result envelopes for two-body relative kinetic energy and Johnson–Cook flow stress, explicit reference-frame and uncertainty requirements.
- **PR #240** — M1 acceptance evidence matrix/register, pilot-readiness scorecard, OCI deployment acceptance runbook, and operational knowledge-transfer checklist.
- **PR #243** — standalone deterministic sequential SHA-256 artifact-chain library and Master Session hash-of-hashes, with server-side recomputation and explicit limits on authenticity/timestamp claims; not integrated into the current M1 capture/seal path.

PR #238/#239 do not change the frozen M1 capture contract and do not qualify M5 sensors, validate material-model applicability, or authorize automated adjudication. PR #243 adds a standalone software hash-chain library; repository code search finds no call site in the M1 capture/seal path. Its synthetic unit tests do not establish capture authenticity, trusted timestamps, or external notarization. Existing physics-indicators-v1 remains advisory; human review remains authoritative.

## Exact-main software verification

The push-triggered verification for main SHA 82a9f40850ade13f1b7a72ee9583421b4a8dadf0 completed all **13 listed workflow runs successfully**.

- Full suite: **1,201 passed, 7 deselected, 250 subtests passed, 61 warnings** in 128.04 seconds.
- [Exact-head full-suite run](https://github.com/C2C-Connect/claim2car-connect/actions/runs/48698474569).
- Database authority cutover, integrated runtime container smoke, restricted-container checks, browser IndexedDB, offline guided capture, VIN integration, FastAPI, and controlled synthetic demonstration workflows completed successfully.

These results establish the behavior exercised by those CI workflows only. They do not establish persistent deployment, realistic-image load behavior, physical-device qualification, backup/restore, legal approval, real-participant readiness, or overall M1 acceptance.

## Capability and release status

| Capability | Source status | Exact-main CI | Persistent staging | Physical iPad | Accepted |
|---|---|---|---|---|---|
| Operator/case/session workflow | Implemented | Passed applicable lanes | Not evidenced | Not qualified | No |
| Consent and VIN workflow | Implemented | Passed applicable lanes | Not evidenced | Not qualified | No |
| Frozen claims2car-12-v1 capture and sealing | Implemented | Passed applicable lanes | Not evidenced | Not qualified | No |
| Original-byte verification and reviewer decision | Implemented; server rejects invalid originals before decision | Passed applicable lanes | Not evidenced | Not qualified | No |
| Encrypted offline queue and withdrawal handling | Implemented in browser software | Browser CI passed | Not evidenced | Not qualified | No |
| DARCI mechanics v2 result contracts | Implemented | Exact-main full suite passed | Not applicable to M1 deployment proof | No qualified sensor inputs | No decision authority |
| Sequential SHA-256 artifact-chain library | Standalone library present; not integrated into M1 capture/seal path | Unit and exact-main CI passed using synthetic byte fixtures | Not evidenced in staging | Not physically qualified | No M1 capture authority; tamper-evidence only |
| OCI image publication and persistent staging | Workflows/runbooks exist | Workflow code only | Not established | — | No |
| Backup, restore and deletion reconciliation | Requirements/runbook defined; operational proof absent | Synthetic coverage is not a restore witness | Not established | — | No |
| Gavel M1 overall | — | — | Not established | Not qualified | **NOT ACCEPTED** |

## Remaining release blockers

1. **Field ingress/TLS:** no verified HTTPS path from the target iPad over cellular to the integrated application.
2. **Persistent OCI staging:** no retained publish/deploy evidence for the exact integrated image and protected staging environment.
3. **Backup and restore:** no configured, witnessed database/evidence restore and deletion reconciliation.
4. **VIN retention:** raw VIN is present in immutable journal events; withdrawal clears a projection but cannot erase those event values. The current disclosure does not clearly explain this retention limitation. Founder/counsel decision and a versioned remediation are required.
5. **Identity and owner consent:** static pre-provisioned credentials do not provide a viable general roadside owner-onboarding flow.
6. **Offline queue key lifecycle:** encryption key dependence on the operator bearer token and queue quarantine/recovery behavior need remediation and real-device proof.
7. **Realistic image/load behavior:** current acceptance runner's 1×1 PNGs do not validate realistic payload size, memory, CPU, concurrency, or decompression defenses.
8. **Physical iPad qualification:** no witnessed full 12-v1 run on the exact target hardware/iPadOS/Safari over realistic networks.
9. **Legal, consent and commercial gates:** counsel-approved participant policy and retention language remain open. Live payment, payout, dispatch and partner distribution remain disabled/not authorized.

## Policy and technical boundaries

- Frozen new-case protocol: claims2car-12-v1; do not mutate it in place.
- Do not edit frozen disclosure-v1; any retention/consent correction requires a new disclosure version and migration/workflow alignment.
- No owner/accident-participant compensation in any form.
- Commercial fee and tow-operation rules remain governed by the binding Founder Decision Register; no live settlement is activated.
- No live dispatch or external partner distribution.
- Hashes and hash chains establish byte consistency/tamper evidence within their stated threat model, not scene truth, identity, authenticity, or legal admissibility.
- DARCI v2 calculations are provenance-bearing software calculations, not calibrated crash reconstruction or structural-failure verdicts.
- Human review remains authoritative.

## Acceptance authority

Do not restart a historical repository audit or build a competing prototype. Continue from the merged `main` implementation. The next unfinished operation is the protected OCI publish/deploy sequence, followed by observable staging proof and physical iPad qualification. Keep Implemented, Verified, Deployed, Field-qualified, and Accepted as separate statuses.


## Incident-document subsystem — PR #226

**Implementation state:** Code is integrated into the existing capture API, tenant event journal, database authority migrations, and iPad workbench in the combined PR #226/#237 change set. The established migrations remain `0041_vehicle_recall_enrichment_event.sql` and `0042_encrypted_incident_documents.sql`; the additive migrations are `0043_owner_destination_selection.sql` and `0044_document_authorization_routines.sql`. Migration `0042` adds the separate `faos.claim_case_documents` sidecar; `0044` adds composite `NO ACTION` foreign keys, a database-owned disclosure registry, and security-definer routines for active document operations. The frozen `claims2car-12-v1` slot manifest and capture semantics are unchanged.

**Implemented:** Separate insurance-card, vehicle-registration, and driver's-license image uploads; AES-256-GCM encryption of original bytes and OCR extraction; versioned keyring; owner consent per document type; live-row deletion on document or capture consent withdrawal; private stateless PaddleOCR worker; source-image hash verification in the iPad UI; unconfirmed field suggestions and human confirmation; OCR retry from the encrypted original; append-only capture/OCR/review/retry events; RLS and column-level privilege restrictions; ARM64 worker build and paired-image staging deployment/rollback wiring.

**Not claimed:** OCR does not establish identity, authenticity, coverage, ownership, or entitlement. It does not automatically update canonical identity fields or query DMV/DPS/insurer systems. Documents are online-only and are not put in the offline evidence queue. Backup/PITR copies may persist until expiry.

**Release blockers:** Final PR-head workflows and migration/RLS matrix must pass; OCI staging has not been deployed. Before real-participant PII activation, the disclosure/retention/deletion language requires legal approval, runtime secrets must move from the root-only staging file to OCI Vault, and a controlled batch key-re-encryption/retirement procedure must be established. The separate consent-deletion worker remains separately supervised. Physical iPad qualification remains pending.

**Evidence discipline:** A green workflow is verification only; it does not award production readiness, M1 acceptance, legal approval, or field qualification. Do not mark this component deployed or accepted without the actual migration, image publish, protected staging deployment, and on-device qualification evidence.

## Database-boundary identity and destination terms — PR #237

Enabled database login bindings carry one tenant-scoped actor ID and role; trusted `faos.actor_id()` and `faos.actor_role()` derive them from `session_user`, and application transactions verify they match the credential binding. Journal consent/review appends and owner binding use that database identity. Destination assessment/selection routines enforce reviewer/owner authority and compare accepted terms against the active database terms registry. Staging bootstrap provisions distinct owner, operator, and reviewer logins. These changes are not deployed; persistent staging and production identity/terms provisioning remain gated.

Use the repository's G1–G8 iPad field-readiness taxonomy and the M1 acceptance evidence register. An item is not accepted by CI alone. It must have evidence in the required environment, repeatable instructions, and authorized sign-off. Overall M1 remains **NOT ACCEPTED** until persistent staging, witnessed recovery, physical iPad qualification, and legal/consent gates are closed.
