# Claim2Car — Tangible Execution Charter & Thread Handoff

**Effective:** 2 December 2026  
**Status:** Active execution authority  
**Canonical repository:** `C2C-Connect/claim2car-connect`  
**Current main:** `b0f3ec4795cb41010094826351e4d3ef40dab170`  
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

- Starting candidate branch: `gavel-consent-deletion-worker-2026-12-01`.
- PR: [#210](https://github.com/C2C-Connect/claim2car-connect/pull/210).
- Latest inspected branch head at charter creation: `62185f02b476135bbda90dedb137f04329363886`.
- Verify the full branch diff against current main; remove accidental/unrelated changes only after identifying their origin and dependencies.
- Fix every exact-head CI failure; run the full suite, PostgreSQL authority/migration tests, worker integration tests, API/container tests, and tenant-isolation/security tests.
- Require current-head checks and retained evidence. Earlier green runs on older SHAs do not count.
- Open/maintain a draft PR until verification is complete; do not merge on partial green checks.
- Prove worker identity is non-superuser/non-BYPASSRLS, tenant-bound, has no direct outbox access, has only the minimum event-journal access required, and cannot mutate the journal or cross tenant boundaries.
- Prove claim/lease/retry/backoff/expiry/reclaim/idempotency and append-only audit behavior against PostgreSQL.
- Keep external storage I/O outside open database transactions; verify deletion and readback receipts.
- The worker is not deployed/supervised merely because its code or OCI bootstrap exists.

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

## 8. Current checkpoint at charter creation

- Main: `b0f3ec4795cb41010094826351e4d3ef40dab170`; PR #209 is documentation-only after product-code PR #208.
- Product-code baseline: `f56e74c767e4290ba31bf80506c49a201298c0a8`.
- Deletion-worker PR #210 is open and draft. Latest inspected branch head: `62185f02b476135bbda90dedb137f04329363886`.
- On that exact worker head, the latest inspected workflow set contains failures in database-authority cutover, full test suite, and legacy database verification. Several frontend, FastAPI, browser queue, restricted-container, controlled synthetic, and integrated-container checks pass. This is not a green exact-head verification.
- Mainline M1 acceptance remains NOT ACCEPTED.
- Integrated persistent OCI staging, supervised deletion worker, backup/restore witness, and physical-device field qualification are not established by this checkpoint.
- No production deployment, live payments, or dispatch activation is authorized by this charter.

**Next action:** continue fixing the exact-head failures on PR #210; do not begin Step 2 until Step 1 has a verified, reviewable completion or a documented dependency justifies a narrowly scoped parallel change.
