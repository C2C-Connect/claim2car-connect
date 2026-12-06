# Claim2Car Execution Status — 6 December 2026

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

**Gavel M1 Recovery & Field Qualification.** Keep the first pilot on the frozen `claims2car-12-v1` protocol. Do not expand M1 to a 14- or 16-slot document workflow.

### M1 VIN and public vehicle-specification sequence

- The NHTSA vPIC `DecodeVinValuesExtended` service is a public manufacturer-specification lookup. It does not return title, ownership, driver, insurance, or restricted DMV records; it must not be gated behind a separate owner-consent screen.
- The active work branch `fix/m1-vpic-public-decode-final2` introduces an authenticated, non-persisting VIN preview before owner capture consent. After the ordinary capture disclosure is accepted, the validated VIN and normalized vPIC attributes are persisted to the incident event journal and sealed evidence packet.
- The canonical vehicle event carries the 17-character VIN, ISO 3779 format/check-digit validation status, keyed HMAC reference, and operator-entry provenance. The tenant-scoped `faos.vehicles.vin` projection is populated when the incident vehicle is linked to a collision.
- This branch is **not yet merged, deployed, or field-qualified**. Its migration, API, UI, and integration tests must pass before the change can be treated as delivered.
- Insurance-card, vehicle-registration, and driver's-license capture/OCR remain post-M1 contract work. Do not change the frozen `doc_ocr` slot into those document workflows or add new capture slots during M1.

### Ordered M1 execution

1. Finish and verify the public vPIC/VIN-retention correction on the 12-v1 workbench; merge only after exact-head CI and database migration verification.
2. Reconcile PR #195's merged evidence-substantiation contract with the live canonical root application; do not reimplement already-merged work.
3. Consolidate the operator/reviewer journey in the canonical root application, including the evidence-linked report workflow.
4. Deploy the integrated service to persistent OCI staging with PostgreSQL/PostGIS, original-evidence storage, backup/restore, and the supervised deletion worker.
5. Qualify the founder's 11-inch iPad Pro, 512GB, Wi-Fi + Cellular against the complete 12-v1 roadside workflow, including offline capture and recovery.
6. Execute controlled M1 acceptance with retained artifacts in the required persistent environment.

## Remaining blockers and limits

- The public vPIC/VIN-retention correction is in an unmerged work branch; exact-head CI, database migration verification, merge, deployment, and field qualification remain pending.
- The typed insurance-card, vehicle-registration, and driver's-license OCR contracts are deliberately deferred until after M1; legacy `doc_ocr` is not authorization for them.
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
