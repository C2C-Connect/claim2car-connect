# Claim2Car — Tangible Execution Charter & Thread Handoff

**Effective:** 2 December 2026  
**Last updated:** 6 December 2026  
**Status:** Active execution authority  
**Canonical repository:** `C2C-Connect/claim2car-connect`  
**Product-code baseline at 6 December 2026 checkpoint:** `90651c08aa8731eca95ad7e1d411114e5b6daec6` (PR #215 merge; later documentation-only commits may advance main)  
**Selected milestone:** **Gavel M1 Recovery & Field Qualification**

> This document governs current engineering execution and continuity between ChatGPT work sessions. It does not override the Founder Decision Register on product, commercial, device, or protocol decisions. Where older plans conflict with this charter's execution order or evidence standard, this charter controls execution sequencing and status reporting. Historical records remain preserved but are not current instructions.

## 1. The delivery mandate

Claim2Car is being built as a working product, not a planning exercise, slide deck, mockup, collection of disconnected prototypes, or status-reporting project.

**No vaporware. No house of cards. No nothing-burger deliverables.**

The following do not count as product completion:
- A proposal, roadmap, specification, architecture diagram, mockup, prototype screen, placeholder, TODO, stub, simulated workflow, or generated demo data without the working product behavior it describes.
- A green CI badge, passing unit test, synthetic demonstration, branch, commit, PR, merged code, or documentation update by itself.
- A deployment script or infrastructure plan that has not actually deployed and been verified in the target environment.
- A client-reported acknowledgement represented as proof of server deletion, device attestation, or global erasure.
- An AI/physics/forensic result that lacks validated ground truth, uncertainty, limitations, and an accountable human decision path.
- A feature described as complete when only one component, one isolated test, or one UI path exists.

Documentation and tests are necessary engineering work, but they are not substitutes for functional product behavior. Every claimed result must identify what actually changed and what remains unproven.

## 2. Required reporting vocabulary

Use these states precisely; never promote a state to make progress appear better:

| State | Meaning |
|---|---|
| NOT STARTED | No implementation work has begun. |
| SPECIFIED | Requirement/contract exists; no complete implementation is claimed. |
| IN PROGRESS | Work is actively being implemented; no completion claim. |
| IMPLEMENTED | Source code exists in the canonical repository; runtime behavior is not yet sufficiently verified. |
| TESTED | Named automated/manual tests passed on the exact identified commit in the stated environment. |
| DEPLOYED | Exact artifact/revision is running in the named environment; deployment evidence is retained. |
| FIELD-QUALIFIED | The complete relevant workflow has been exercised on the real target device/in real operating conditions, with evidence and limitations recorded. |
| ACCEPTED | Every applicable acceptance gate has objective evidence and authorized approval. |
| BLOCKED | A dependency, failure, missing authority, credential, decision, or external action prevents progress. |
| NOT ACCEPTED | Acceptance criteria are not all met. This is the current overall M1 disposition. |
| SUPERSEDED / HISTORICAL | Retained record, not an active instruction or current status. |

Tests prove only the behavior they actually exercise. Synthetic data proves synthetic behavior. A component test does not prove integrated workflow behavior. A workflow pass does not prove deployment, field qualification, or acceptance.

## 3. Evidence required for every engineering claim

Every substantive status update and PR must state:
1. Repository, branch, exact base SHA, exact head SHA, and changed files.
2. What user-visible or operational product behavior changed.
3. Test names, environment, exact tested SHA, pass/fail/skip counts, and links to retained logs/artifacts.
4. Failures, known limitations, untested paths, security/privacy implications, and rollback considerations.
5. Deployment state separately from CI state; name the environment and exact deployed artifact if deployed.
6. Acceptance state separately from implementation and testing.

No claim of completion without reproducible evidence. No invented test results, deployed URLs, acceptance artifacts, or production capabilities. If a result cannot be inspected, say so.

## 4. Product and evidence invariants

- Canonical implementation is `C2C-Connect/claim2car-connect`, branch `main`. The retired `C2C` scaffold is not a product source of truth. `claim2car-faos-v1` is historical/reference material, not the executable product authority.
- Gavel new-case capture protocol is frozen at `claims2car-12-v1`; 16-v1/16-v2 are historical/readback compatibility only unless a later explicit owner decision changes this.
- Preserve original evidence bytes. Server-side hashes and hash chains establish byte/digest consistency and linkage, not the authenticity or truth of the photographed scene.
- PostgreSQL 16 + PostGIS is the authoritative persistence target. Do not introduce MongoDB/MySQL as a competing source of truth.
- Enforce tenant isolation and least privilege in the server/database; client-side controls are not authorization.
- Consent must be explicit, version-bound to disclosure and protocol, scope-specific, recorded server-side, and enforced on capture, sync, review, and withdrawal/deletion paths.
- A local browser tombstone or client acknowledgement is not proof that disconnected devices, backups/PITR, replicas, derivatives, or third-party copies have been erased.
- Human review remains authoritative. Do not claim that images alone prove fault, severity, hidden damage, safety, or repair outcomes. Distinguish acquisition, measurement, inference, and decision; preserve uncertainty and abstain when evidence is insufficient.
- Do not activate live dispatch, live payments, or irreversible production operations without the separate required authorization and acceptance gates.

## 5. Selected milestone: Gavel M1 Recovery & Field Qualification

**Objective:** Move existing capture, evidence, and reviewer capabilities from software-verified components into one recoverable, demonstrable application.

Execute in this order. Do not pivot to unrelated feature families while a blocking step remains open unless a concrete dependency requires it.

### Step 1 — Verify and complete the consent deletion worker

**Disposition — 3 December 2026: SOURCE IMPLEMENTATION MERGED AND TESTED; NOT DEPLOYED.**

- PR [#210](https://github.com/C2C-Connect/claim2car-connect/pull/210) merged to `main` as `99fe2e972cb4f15bee984feb52d53dd2ae988ae6`.
- Exact tested candidate head: `285ce6ae6e8a1d5b69c457c69ec825da482347c6`; 18/18 workflow runs passed.
- Full suite: 1,110 passed, 229 subtests passed, 7 explicitly deselected. PostgreSQL post-cutover: 428 executed, 0 failures/errors/skips; DB-01–DB-14 14/14 technical PASS. Legacy pre-cutover: 420 executed, 0 failures/errors; 8 explicitly not applicable.
- Root cause corrected: an unqualified `FOR UPDATE SKIP LOCKED` attempted to lock rows from the joined append-only event journal. Claim SQL now locks only outbox rows with `FOR UPDATE OF d SKIP LOCKED`; session locking explicitly targets `s`.
- The worker uses a dedicated tenant-bound login with no direct outbox or event-journal table privileges; all database operations use narrow SECURITY DEFINER functions. The worker exits non-zero on database connection loss so an external supervisor can restart it.
- This completes the source-code and synthetic-verification portion of Step 1. The OCI bootstrap provisions a separate worker credential/environment file but does not launch or supervise a worker container. Deployment, health/restart verification, persistent evidence storage, and backup/PITR reconciliation remain part of Step 6.
- Do not interpret the 14/14 database technical-gate result as overall M1 acceptance. Do not claim global erasure from an outbox completion record.

### Step 2 — Server-enforced consent and disclosure binding

- Bind the exact disclosure version, protocol version, capture purpose, and document-capture scope to the server-side consent record.
- Resolve the actual meaning and permitted content of `doc_ocr`; do not silently broaden document collection.
- Align user-visible disclosure, capture UI, API request schema, server validation, persisted consent event, manifest, sync, review authorization, and withdrawal behavior.
- Reject capture/upload when the accepted disclosure/protocol/scope does not match the server's active contract.
- Test stale disclosure, protocol mismatch, scope escalation, replay, revoked consent, offline queue sync after withdrawal, and cross-tenant attempts.
- Do not treat a UI checkbox as server-enforced consent.

### Step 3 — Backup and recovery

- Establish persistent evidence storage and PostgreSQL backup/PITR policy in the intended staging environment.
- Demonstrate restoration of database state and original evidence bytes from a defined recovery point.
- Reconcile deletion outbox state after restore; prove that previously withdrawn artifacts are not silently resurrected.
- Document retention windows, backup expiry, replicas, derivatives, disconnected devices, legal holds, and the limits of erasure guarantees.
- Retain a witnessed restore report with exact database snapshot, evidence-volume snapshot, checksums, reconciliation output, and timestamps.

### Step 4 — Consolidate operator and reviewer interfaces

- Make the root application the canonical operator/reviewer journey.
- Move the working damage-report functionality from the separate prototype route into the canonical application; remove duplicate/stale copy and dead-end navigation.
- Preserve API contracts, server authorization, evidence attribution, original-image linkage, human rationale, uncertainty, and report reproducibility.
- Verify the complete user journey from case intake through capture, sync, server verification, reviewer access, report generation, and withdrawal behavior.
- Do not call the UI consolidated until a single integrated journey works; a shared design or navigation shell is insufficient.

### Step 5 — Qualify the founder's M5 iPad Pro

- Target device: 11-inch M5 iPad Pro, 512GB, owned by the founder for prototype qualification.
- Record exact model identifier, OS version, browser version, camera/sensor capabilities, and network conditions.
- Exercise the complete 12-v1 capture protocol, consent, image quality, offline capture, encrypted queue persistence, interrupted sync/recovery, server byte/hash verification, reviewer retrieval, report generation, and withdrawal.
- Test cellular/Wi-Fi transitions and realistic field handling. Record failures and usability observations.
- Distinguish browser camera/file access from native LiDAR integration or calibrated 3D measurement; do not claim LiDAR capability without a tested implementation.
- Fleet deployment later requires company ownership, Apple Business Manager/MDM/ADE supervision, managed cellular, device inventory, driver checkout/authentication, and tested remote lock/wipe. The founder's device test does not prove fleet management.

### Step 6 — Deploy integrated staging

- Use the existing guarded OCI architecture; do not bypass deployment controls or provision paid infrastructure without authorization.
- Target runtime includes the integrated API/application, PostgreSQL 16 + PostGIS, persistent original-evidence storage, and a supervised deletion worker.
- Verify TLS, secrets handling, tenant-scoped credentials, storage permissions/encryption, health/readiness, migrations, backups, restore, worker supervision, logs/alerts, and rollback.
- Record exact source SHA, image digest, deployment revision, environment, migration results, smoke tests, and evidence URLs.
- CI, a bootstrap script, a synthetic local container, or an unlaunched worker is not a staging deployment.

### Step 7 — Controlled M1 acceptance

- Execute every applicable M1 gate in its required environment.
- Retain raw test artifacts, screenshots/logs, checksums, restore witness, device test record, reviewer/report output, and approver/time.
- Each gate is PASS / FAIL / NOT RUN / NOT APPLICABLE with rationale. NOT RUN and synthetic-only results are never PASS for field/deployment gates.
- Acceptance requires a complete end-to-end journey on the integrated staged product and the qualified physical device, with recovery and deletion behavior demonstrated.
- Until every applicable gate is satisfied, M1 remains **NOT ACCEPTED**.

## 6. Branch, PR, and change discipline

- Work in a narrowly scoped branch based on current main; state the exact base/head SHAs.
- Rebase or reconcile stale work; never wholesale-merge a stale mega-branch, duplicate migration history, or an unreviewed snapshot.
- One PR should deliver one coherent, reviewable product increment.
- Do not merge on green CI alone. Inspect exact-head results, diff, migrations, runtime behavior, security boundaries, and acceptance evidence.
- Do not alter branch protection, provision infrastructure, enable live payments/dispatch, or bypass acceptance controls.
- Preserve audit trails. Mark superseded documentation as such rather than deleting evidence. Remove active contradictory instructions from current navigation and replace them with clear links to the governing source.
- Do not create passive scheduled monitoring as a substitute for active execution in the current work session.

## 7. Document authority and maintenance

1. Founder Decision Register — binding product/commercial/device/protocol decisions.
2. This Tangible Execution Charter — execution mandate, sequence, evidence standard, continuity handoff.
3. `docs/GOVERNANCE.md` — governance, authority, change control.
4. `docs/EXECUTION_STATUS.md` — current verified implementation and blockers (must be refreshed from live GitHub state).
5. `docs/acceptance/ACCEPTANCE_MATRIX.md` and versioned contracts — gate definitions and evidence.
6. Technical architecture, deployment, security, forensic, and operational specifications — requirements and methods, not proof of implementation.
7. Historical audits, dated progress snapshots, old plans and prior handoffs — retained for traceability; not current instructions.

When documents conflict, the higher authority wins. A document's age, length, confident wording, or previous approval does not make an unverified claim true.

## 8. Historical checkpoint at charter creation — 2 December 2026 (superseded)

- Main: `b0f3ec4795cb41010094826351e4d3ef40dab170`; PR #209 is documentation-only after product-code PR #208.
- Product-code baseline: `f56e74c767e4290ba31bf80506c49a201298c0a8`.
- Deletion-worker PR #210 is open and draft. Latest inspected branch head: `62185f02b476135bbda90dedb137f04329363886`.
- On that exact worker head, the latest inspected workflow set contains failures in database-authority cutover, full test suite, and legacy database verification. Several frontend, FastAPI, browser queue, restricted-container, controlled synthetic, and integrated-container checks pass. This is not a green exact-head verification.
- Mainline M1 acceptance remains NOT ACCEPTED.
- Integrated persistent OCI staging, supervised deletion worker, backup/restore witness, and physical-device field qualification are not established by this checkpoint.
- No production deployment, live payments, or dispatch activation is authorized by this charter.

**Next action at charter creation (superseded):** continue fixing the exact-head failures on PR #210; do not begin Step 2 until Step 1 has a verified, reviewable completion or a documented dependency justifies a narrowly scoped parallel change.


## 9. Current checkpoint — 3 December 2026

- Product-code baseline: `99fe2e972cb4f15bee984feb52d53dd2ae988ae6` (PR #210 merge; later documentation-only commits may advance main).
- Exact tested PR #210 candidate: `285ce6ae6e8a1d5b69c457c69ec825da482347c6`; all 18 workflow runs succeeded.
- Full suite: 1,110 passed, 229 subtests passed, 7 explicitly deselected. PostgreSQL post-cutover: 428 executed, 0 failures/errors/skips; DB-01–DB-14 14/14 technical PASS. Legacy pre-cutover: 420 executed, 0 failures/errors; 8 explicitly not applicable.
- Deletion-worker source implementation and synthetic verification are complete. The worker login has no direct outbox or event-journal table privileges and uses only tenant-scoped SECURITY DEFINER functions.
- The worker is not deployed or supervised in staging. The OCI bootstrap provisions its separate credential/environment file only. Persistent staging, restart/health evidence, backup/PITR recovery, and deletion reconciliation remain open.
- **Overall M1 remains NOT ACCEPTED.**

**Next action:** execute Step 2 — server-enforced consent/disclosure binding to the exact disclosure version, frozen protocol, purpose, and document scope. Resolve `doc_ocr` before broadening document collection. Preserve the remaining sequence: backup/recovery → UI consolidation → M5 iPad qualification → guarded integrated staging with supervised worker → controlled M1 acceptance.


## 10. Owner-directed sequencing update — 3 December 2026

The owner has explicitly directed that the Evidence Measurement and Substantiation Contract be the immediate workstream before returning to the previously listed Step 2 consent-binding implementation. PR #213 is the current-main implementation vehicle for that contract. This is a sequencing override only: it does not waive or remove exact server-enforced consent/disclosure binding, backup/recovery, integrated UI, physical-device qualification, guarded staging, or controlled M1 acceptance.

Contract scope is frozen to `claims2car-12-v1` for new M1 cases; 16-point protocols remain read/readback compatibility only. Calibration must reflect actual sensor output; unavailable browser/device calibration is null with explicit uncertainty. The client outbox and PostgreSQL journal are an Append-Only Event Ledger, not physical WORM. Cloud WORM archival remains a separately verified infrastructure requirement. DARCI physics/stress/entropy outputs remain detached shadow telemetry and cannot drive M1 commercial decisions.


## 8. Live continuity addendum — 5 December 2026

This addendum is the latest repository-state checkpoint; it does not change founder decisions or release gates.

- Live `main` at inspection: `c80e384f41b41f9b7be879894b479120d497690b`.
- PR #203 reviewer workbench and PR #204 estimate parser correction are merged.
- PR #213 evidence substantiation contract v1.1 is merged at `eb8e79a6e37299b5e3cfdec05237c124e513eb67`.
- PR #202 durable PDF/JSON report pipeline and derived-artifact deletion outbox is merged as `c80e384f41b41f9b7be879894b479120d497690b`.
- PR #215 repair branch head `1802a5ff9ccb94a6f977d30d565ac9e8fd643336` has 13/13 inspected workflow runs successful, but remains open and unmerged. Review its complete diff and findings before merge.
- PR #214 head `607a8beb6cadd820fe5cb469ed452a03bf953c6a` has 12 failed and one successful inspected workflow runs; do not merge as-is. Compare with #215 before superseding.
- Current next executable action: review PR #215; if accepted, merge and verify exact main. Then implement server-enforced consent/disclosure binding, followed by backup/restore, UI consolidation, founder iPad qualification, guarded OCI staging with worker supervision, and controlled M1 acceptance.
- M1 remains **NOT ACCEPTED**. PR merges and CI do not establish integrated staging, field qualification, real participant readiness, or product acceptance.

### Continuity maintenance rule

Before every new ChatGPT thread, refresh `docs/EXECUTION_HANDOFF.md` and `docs/EXECUTION_STATUS.md` from live GitHub. The new thread must inspect live state again, use the charter and founder decision register as governing authority, and continue the first incomplete executable task. Do not create a competing roadmap or restart architecture discussions without concrete evidence. For each increment, preserve the cycle: orient → baseline → define acceptance → implement → test/fix/rerun → exact-SHA review → merge → verify main → deploy → exercise real journey → record evidence. Update the handoff after every material merge, deployment, acceptance change, or before context exhaustion.


## 9. Live continuity addendum — 6 December 2026

This addendum is the latest repository-state checkpoint; it does not change founder decisions or release gates.

- Live `main`: `90651c08aa8731eca95ad7e1d411114e5b6daec6`, squash merge of PR #215.
- PR #215 exact candidate `05eea4ab40f82337607f30c1ea99889461b2479d`: 13/13 unique workflow types passed (18 successful runs); full suite 1,148 passed, 7 deselected, 233 subtests; isolated PostgreSQL authority 429/429 with DB-01–DB-14 14/14; ARM64 integrated-container smoke passed.
- Post-merge main push checks for `90651c0` passed 13/13.
- PR #215 restored migration 0037 byte-for-byte and introduced forward-only migration 0038; the PostgreSQL regression test proves a database already at 0037 advances with only 0038 pending and no 0037 checksum change.
- PR #214 was closed as superseded; its unique three-file contract/type/test corrections are present in main.
- PR #216 is the open draft continuity-documentation PR. Refresh and verify it before merging.
- Next code task: server-enforced consent/disclosure binding to exact disclosure version, immutable `claims2car-12-v1` protocol, purpose, and approved document scope. The 12-v1 `doc_ocr` slot remains ambiguous: current disclosure covers vehicle photos and a VIN plate image, but no precise owner-approved document list/wording exists. Do not broaden document collection until the owner resolves it.
- Then proceed to PostgreSQL/original-evidence backup/restore and deletion reconciliation, canonical UI consolidation, founder iPad qualification, guarded OCI staging with supervised worker, and controlled M1 acceptance.
- Overall M1 remains **NOT ACCEPTED**. CI/synthetic database results do not establish persistent staging, field qualification, real-participant readiness, or product acceptance.

### Continuity maintenance rule

Before every new ChatGPT thread, refresh `docs/EXECUTION_HANDOFF.md` and `docs/EXECUTION_STATUS.md` from live GitHub. The new thread must inspect live state again, use the charter and founder decision register as governing authority, and continue the first incomplete executable task. Do not create a competing roadmap or restart architecture discussions without concrete evidence. For each increment, preserve the cycle: orient → baseline → define acceptance → implement → test/fix/rerun → exact-SHA review → merge → verify main → deploy → exercise real journey → record evidence. Update the handoff after every material merge, deployment, acceptance change, or before context exhaustion.
