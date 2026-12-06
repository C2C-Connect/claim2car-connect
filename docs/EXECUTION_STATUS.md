# Live repository update — 6 December 2026

**Live main:** `90651c08aa8731eca95ad7e1d411114e5b6daec6` (PR #215 squash merge).  
**M1:** **NOT ACCEPTED**. Post-merge main checks passed 13/13; no persistent integrated OCI staging, physical-device field qualification, or controlled M1 acceptance is established.

## Merged product increments

- **PR #203** — reviewer damage-assessment workbench merged; feature head `afdbb8e9a002825e959828d5fe4b645616bcf561`. Human-authored reviewer findings/report workflow exist in source; this is not a consolidated production UI or field qualification.
- **PR #204** — estimate-price parser correction merged.
- **PR #213** — evidence-substantiation contract v1.1 merged as `eb8e79a6e37299b5e3cfdec05237c124e513eb67`.
- **PR #202** — durable evidence-linked PDF/JSON report pipeline and tenant-scoped derived-artifact deletion outbox merged as `c80e384f41b41f9b7be879894b479120d497690b`.
- **PR #215** — merged to main as `90651c08aa8731eca95ad7e1d411114e5b6daec6`. It repairs report persistence/retrieval, typed derived storage, report-to-review metadata binding, migration inventory/order, strict request validation, and the evidence-substantiation contract v1.2.0. It restores migration 0037 byte-for-byte and introduces additive migration 0038 for event-kind compatibility.
- **PR #214** — closed as superseded after confirming its unique three-file contract/type/test fixes are present on current main.

## Exact verification evidence for PR #215

- Candidate head: `05eea4ab40f82337607f30c1ea99889461b2479d`.
- **13/13 unique workflow types passed**; 18 successful exact-head workflow runs total.
- Full suite: **1,148 passed, 7 deselected, 233 subtests passed** (116.02s).
- Isolated PostgreSQL authority suite: **429/429 passed**, zero failures/errors/skips; DB-01–DB-14 criteria **14/14 PASS**; complete 38-migration inventory.
- Integrated ARM64 runtime-container smoke passed.
- The post-merge `main` push workflow set for merge commit `90651c0` passed **13/13**.

These are source/CI/synthetic-environment results. They do not establish persistent staging, physical-device qualification, real-participant readiness, or M1 product acceptance.

## Current next executable sequence

1. Finish and verify the documentation/continuity PR #216 update.
2. Implement server-enforced consent/disclosure binding to exact disclosure version, immutable `claims2car-12-v1` protocol, purpose, and approved document scope. Keep `doc_ocr` blocked from any expanded document collection until its allowed content is explicitly resolved; the current repository has no precise owner-approved document list/wording.
3. Prove PostgreSQL and original-evidence backup/restore, including deletion reconciliation and no resurrection after restore.
4. Consolidate operator/reviewer UI into one canonical root-app journey: claim intake → consent → 12-v1 capture → offline sync → server verification → reviewer decision → report → withdrawal.
5. Qualify the founder's company-issued 11-inch M5 iPad Pro, 512GB, on the complete workflow; record real model/OS/browser/network and device provenance.
6. Deploy guarded persistent OCI staging with PostgreSQL 16 + PostGIS, durable original evidence, and a separately supervised deletion worker.
7. Execute controlled M1 acceptance with retained artifacts. Do not promote M1 from NOT ACCEPTED until all applicable gates pass in their required environment.

## Current open workstreams

- **PR #216** — documentation/continuity handoff only; open draft. Update its checkpoint and rerun checks after the PR #215 mainline repair.
- No active code repair PR supersedes #215 at this checkpoint.
- No deployment, field qualification, real-participant use, live payments, live dispatch, or M1 acceptance is claimed.

---

# Claim2Car Execution Status — 5 December 2026 (historical baseline follows)

**Authority:** [Tangible Execution Charter & Thread Handoff](TANGIBLE_EXECUTION_CHARTER_2026-12-02.md)  
**Canonical repository:** `C2C-Connect/claim2car-connect`  
**Product-code baseline:** `99fe2e972cb4f15bee984feb52d53dd2ae988ae6` (PR #210 merged; documentation-only commits may advance the main ref)  
**Overall Gavel M1:** **NOT ACCEPTED**.

## Verified merge: deletion-worker software increment

- PR: [#210 — Gavel M1 tenant-scoped consent deletion worker](https://github.com/C2C-Connect/claim2car-connect/pull/210)
- Merge commit on main: `99fe2e972cb4f15bee984feb52d53dd2ae988ae6`
- Exact tested candidate head: `285ce6ae6e8a1d5b69c457c69ec825da482347c6`
- State: **MERGED / TESTED** at source and synthetic-database level.
- 18/18 exact-candidate workflow runs succeeded.
- Full suite: **1,110 passed**, 229 subtests passed, 7 explicitly deselected; no failures.
- PostgreSQL 16.4 post-cutover database suite: **428 executed, 0 failures, 0 errors, 0 skipped**.
- Database technical gates: **DB-01 through DB-14, 14/14 PASS**.
- Legacy pre-cutover database suite: **420 executed, 0 failures, 0 errors**; 8 explicitly not applicable.
- Restricted-container, integrated-container smoke, API, frontend, offline-capture, and related workflows succeeded.

These results establish the worker's source implementation and synthetic integration behavior. They do not establish persistent staging, deployment, field qualification, global erasure, or M1 acceptance.

## Deletion-worker implementation facts

- The worker uses a dedicated tenant-bound database login.
- The worker login has **no direct privileges on the deletion outbox or event journal**; it receives EXECUTE only on narrow tenant-scoped SECURITY DEFINER functions.
- Tenant identity is checked against the authenticated database login binding; a caller-supplied GUC alone is not trusted.
- Claim queries lock only outbox rows (`FOR UPDATE OF d SKIP LOCKED`), not the append-only event journal.
- The process exits non-zero on database connection loss; the external supervisor must restart it with bounded backoff.
- The OCI bootstrap provisions a dedicated worker credential/environment file but **does not launch the worker container**.
- A completed outbox record proves only that the configured artifact store reported the object deleted or already absent. It does not prove erasure from disconnected devices, backups/PITR, replicas, derivatives, or third-party copies.

## Current engineering milestone

**Gavel M1 Recovery & Field Qualification.** The objective remains one recoverable, demonstrable integrated application—not disconnected software-verified components.

The deletion-worker source/test increment is complete. Continue in this order:

1. **Next: server-enforced consent and disclosure binding.** Bind the exact disclosure version, frozen protocol, purpose, and document scope to server-side consent and enforce it across capture, sync, review, and withdrawal. Resolve the exact permitted meaning of `doc_ocr`; do not silently broaden document collection.
2. Prove PostgreSQL and original-evidence backup/restore plus deletion reconciliation.
3. Consolidate operator/reviewer UI and move report generation into the canonical root application.
4. Qualify the founder's 11-inch M5 iPad Pro, 512GB, on the complete 12-v1 workflow.
5. Deploy integrated staging through guarded OCI architecture, including the separately supervised deletion worker.
6. Execute controlled M1 acceptance with retained artifacts.

## Remaining blockers and limits

- Capture consent is not yet fully bound server-side to exact disclosure version, protocol version, purpose, and document-capture scope.
- The `doc_ocr` scope is not yet fully defined and authorized.
- Backup/restore witness and deletion reconciliation against restored backups/PITR are not established.
- The root application and separate `/prototype` workbench are not yet one consolidated operator/reviewer journey; the damage-report builder remains in the prototype surface.
- The worker is not deployed or supervised in persistent staging.
- Complete physical M5 iPad field qualification is not established.
- No integrated persistent OCI staging deployment is recorded as completed.
- LiDAR measurement, autonomous structural adjudication, live dispatch, and live payment activation are not M1 capabilities or accepted outcomes.

## Environment and acceptance truth

- Exact-head CI and synthetic PostgreSQL results are software verification only.
- The 14/14 DB technical-gate result is not overall Gavel M1 acceptance.
- No integrated persistent OCI staging deployment is recorded as completed.
- No complete M1 end-to-end field acceptance is recorded.
- **M1 remains NOT ACCEPTED.** Do not upgrade this state without gate-by-gate artifacts in the required environment.

## Continuity instructions

Read the [Tangible Execution Charter](TANGIBLE_EXECUTION_CHARTER_2026-12-02.md), then inspect live main and resume at Step 2: server-enforced consent/disclosure binding. Do not restart planning or repeat the deletion-worker work already merged. Preserve exact SHAs, test logs, implementation evidence, and unresolved blockers in every handoff.


## Owner-directed immediate workstream update — 3 December 2026

- Immediate implementation vehicle: [PR #213 — M1 evidence substantiation contract v1.1](https://github.com/C2C-Connect/claim2car-connect/pull/213), based on current main.
- PR #213 is open/draft; exact-head workflows were queued at initial inspection. No test pass or merge is claimed yet.
- This owner-directed sequencing update places the evidence contract ahead of the previously listed consent-binding implementation. Consent/disclosure binding remains the next required implementation after the contract is reviewed and merged; it is not waived.
- M1 capture remains frozen at `claims2car-12-v1`; historical 16-point protocols are readback compatibility only.
- Contract rules explicitly represent unavailable calibration as null with uncertainty flags; append-only client/server ledgers are not cloud WORM.
- Overall Gavel M1 remains **NOT ACCEPTED**.
