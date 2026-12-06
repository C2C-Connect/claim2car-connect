# Claim2Car — Current Engineering Handoff

**Last verified against live GitHub:** 6 December 2026  
**Canonical repository:** `C2C-Connect/claim2car-connect`  
**Canonical product branch:** `main`  
**Main SHA at checkpoint:** `90651c08aa8731eca95ad7e1d411114e5b6daec6`  
**Active milestone:** Gavel M1 Recovery & Field Qualification  
**Overall M1 disposition:** **NOT ACCEPTED**

> This is the short session-entry document. The [Tangible Execution Charter](TANGIBLE_EXECUTION_CHARTER_2026-12-02.md) governs execution methodology and release boundaries; [Execution Status](EXECUTION_STATUS.md) carries the dated implementation facts; the [Founder Decision Register](FOUNDER_DECISIONS_2026-12-01.md) controls binding product/commercial/device/protocol decisions.

## 1. What has been done

- **PR #210** merged tenant-scoped consent deletion worker source. Exact candidate head `285ce6ae6e8a1d5b69c457c69ec825da482347c6` passed 18/18 workflow runs and synthetic DB authority checks. The worker is not launched/supervised in persistent staging.
- **PR #203** merged the reviewer damage-assessment workbench (feature head `afdbb8e9a002825e959828d5fe4b645616bcf561`). It supports human-authored damage findings and reviewer report workflow in its current prototype surface; do not mistake it for a consolidated production UI.
- **PR #204** merged an estimate-price parser correction.
- **PR #213** merged evidence-substantiation contract v1.1 (`eb8e79a6e37299b5e3cfdec05237c124e513eb67`).
- **PR #202** merged durable evidence-linked PDF and canonical JSON report carriers, reviewer/seal/manifest binding, typed derived storage, report-generation event, and tenant-scoped retryable derived-artifact deletion outbox (`c80e384f41b41f9b7be879894b479120d497690b`).
- **PR #215** merged to main as `90651c08aa8731eca95ad7e1d411114e5b6daec6`. It restores report persistence/retrieval, enforces typed report storage, binds report carriers to reviewed evidence/reviewer metadata, advances evidence-substantiation contract to v1.2.0, restores migration 0037 byte-for-byte, and adds forward-only migration 0038.
- **PR #214** closed as superseded by #215 after verifying all its unique contract/type/test fixes are present in main.
- **PR #215 exact-head verification:** 13/13 unique workflow types passed (18 successful runs); full suite 1,148 passed, 7 deselected, 233 subtests; isolated PostgreSQL authority 429/429 with DB-01–DB-14 14/14; integrated ARM64 container smoke passed. Post-merge main push checks passed 13/13.
- **PR #216** is the open draft continuity-documentation PR. It is being refreshed to this merged state; it is not part of main yet.

## 2. Current open PRs

- **PR #216** — documentation/continuity handoff only; open draft. Keep it isolated from application code and merge only after its exact-head checks pass.
- No active code-repair PR supersedes the merged PR #215 at this checkpoint.

## 3. Resume here — do not re-plan

1. Finish and verify the documentation/continuity PR #216 update; ensure the README, Execution Status, this handoff, and charter all point to main `90651c08aa8731eca95ad7e1d411114e5b6daec6`.
2. Implement server-enforced consent/disclosure binding: exact disclosure version + immutable `claims2car-12-v1` protocol + purpose + approved document-capture scope. Consent must be server-derived from the session protocol, and every subsequent capture/review/report/withdrawal operation must enforce the persisted consent binding.
3. **Do not broaden `doc_ocr` collection yet.** The frozen 12-v1 protocol includes `doc_ocr`, but the current capture disclosure only describes vehicle photographs and a VIN plate image. Prior context confirms the owner has not yet specified the exact allowed document list or disclosure wording. Ask the owner to resolve that single scope decision before enabling document types or changing collection behavior.
4. Prove PostgreSQL/original-evidence backup and restore with deletion reconciliation and no resurrection.
5. Consolidate operator/reviewer interfaces into one canonical root-app journey.
6. Qualify the founder's company-issued 11-inch M5 iPad Pro, 512GB, on the complete workflow.
7. Deploy guarded persistent OCI staging with PostgreSQL 16 + PostGIS, durable original evidence, and supervised deletion worker.
8. Run controlled M1 acceptance and retain artifacts. M1 remains NOT ACCEPTED until all applicable gates pass in their required environment.

## 4. Product direction and non-negotiable invariants

- Product mission: controlled accident-evidence acquisition and substantiation, traceable from original observation through measurement and inference to an accountable human decision.
- Evidence chain: **Acquisition → Measurement → Inference → Decision**. Preserve original bytes; bind derivatives to parents; record methods, versions, units, calibration, uncertainty, and reviewer attribution; abstain when evidence is insufficient.
- Frozen new-case Gavel capture protocol: `claims2car-12-v1`. Historical 16-point protocols are readback compatibility only; never silently relabel or switch protocols.
- Architecture direction: React/Capacitor capture client; FastAPI modular monolith; PostgreSQL 16 + PostGIS authority; durable object storage; background workers/outbox. No competing database/ledger without demonstrated need.
- Human review remains authoritative. Images alone do not establish fault, causation, hidden damage, structural safety, severity, roadworthiness, or repair outcome.
- Hashes and chains establish byte/digest consistency and linkage, not scene authenticity or truth.
- Consent must be explicit, server-enforced, disclosure/protocol/purpose/scope-bound, and effective across capture, sync, review, and withdrawal.
- No real participant data before privacy/consent/retention controls are verified. No live payment or dispatch activation without separate authorization and completed gates.
- Company-issued 11-inch M5 iPad Pro, 512GB, is the current founder qualification target; BYOD is prohibited. LiDAR measurement is not decision-authoritative without separate calibration/qualification.
- Commercial terms are governed by the Founder Decision Register; do not copy historical conflicting values into code or docs.

## 5. CTO task-work methodology

For each coherent product increment:

1. **Orient:** read this handoff, the charter, execution status, founder decisions, acceptance matrix, and relevant technical contracts; inspect live GitHub refs, PRs, branches, and exact workflow results.
2. **Baseline:** identify the actual main SHA, target branch, current behavior, affected files/interfaces/migrations, dependencies, and existing tests. Do not assume prior chat statements are current.
3. **Define completion:** write concrete user-visible behavior, data/security invariants, failure modes, rollback implications, and objective acceptance evidence before implementation.
4. **Implement:** make the smallest complete vertical slice in an isolated branch based on current main. Prefer real API/database/UI behavior over scaffolds, mock data, or placeholder wiring.
5. **Verify:** run targeted tests, relevant integration/security/database tests, then required full CI. Inspect logs; diagnose root causes; fix and rerun. Verify exact tested SHA.
6. **Review:** inspect the full diff, schema/migration order, RLS/tenant boundaries, API contracts, privacy/consent, storage semantics, and regression surface. Resolve substantive review findings.
7. **Integrate:** merge only after exact-head checks and review pass. Verify the resulting main commit and its checks; never infer main status from a PR candidate.
8. **Exercise:** deploy only to an authorized environment, then exercise the real end-to-end workflow. Record environment, deployed revision/image digest, logs, artifacts, and limitations.
9. **Accept:** mark each applicable gate PASS/FAIL/NOT RUN/NOT APPLICABLE with evidence and approver. CI, synthetic tests, docs, or merge do not equal deployment, field qualification, or acceptance.
10. **Handoff:** update this file and Execution Status with date, SHAs, changed behavior, tests, deployment, acceptance, blockers, and the single next executable task.

**Working rhythm:** inspect → implement → test → inspect failures → fix → rerun → exact-SHA review → merge → verify main → deploy → exercise real journey → record evidence → next dependency. Tests verify product behavior; they are not the deliverable. Do not stop at status narration when executable work remains.

## 6. New-thread startup contract

A new ChatGPT thread should:
- Start by reading this file, the Tangible Execution Charter, Execution Status, Founder Decision Register, and relevant acceptance/technical docs.
- Inspect live GitHub state before relying on any SHA, PR state, CI result, or task sequence in this document.
- Resume the first incomplete step above; do not pitch a new architecture, roadmap, or strategy unless live evidence demonstrates the existing one is invalid.
- Preserve owner decisions and release boundaries. Ask only for a real missing authorization, credential, external spend, partner/legal decision, or irreversible action.
- Update this handoff and status snapshot before a context window becomes exhausted, and after every material merge/deployment/acceptance transition.
- Never create passive scheduled monitoring instead of executing available work in-session.

### Copy/paste startup instruction

"Resume Claim2Car as CTO using the repository's current handoff as the operating contract. First inspect live GitHub main, open PRs, exact branch heads, diffs/review comments, and workflow results. Read docs/EXECUTION_HANDOFF.md, docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md, docs/EXECUTION_STATUS.md, docs/FOUNDER_DECISIONS_2026-12-01.md, and applicable acceptance/technical docs. Do not re-plan or re-architect without evidence. Resume the first incomplete executable task, work sequentially through implementation, exact-head verification, review, merge, deployment and real journey validation as authorized. Report actual file changes, SHAs, tests, failures, deployment, acceptance and blockers. Keep the handoff/status docs current."

