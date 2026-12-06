# Claim2Car Execution Status — 3 December 2026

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


## Owner-directed consent and document-scope implementation — 6 December 2026

## Owner-directed consent and document-scope implementation — 6 December 2026

- PR #217 is the active implementation branch: `feat/server-consent-contract-binding`. It remains open and unmerged.
- Owner-approved document classes are insurance card, vehicle registration, and driver's license. Their OCR fields, provenance, masking, deletion, and separate external-lookup rules are recorded in `docs/privacy/INCIDENT_DOCUMENT_CAPTURE_SCOPE_V1.md`.
- A separate `claims2car-14-v1` contract is defined with individual VIN/document/exterior/restraint/odometer slots. It is `defined-not-enabled`; session creation rejects it until capture, OCR, review, withdrawal, and deletion are implemented.
- `incident-documents-v1` is a draft disclosure, not yet participant-approved or enabled.
- Consent API now requires disclosure version, server-matched session protocol, capture purpose, and exact document-scope list. The server persists canonical values in the append-only consent event and returns a contract receipt.
- Frozen `claims2car-12-v1` retains its legacy `doc_ocr` slot as `legacy_doc_ocr` for compatibility and controlled tests. It does not implement the new typed insurance/registration/license OCR workflow.
- NHTSA vPIC VIN decoding remains a separate owner opt-in. Migration `0035_capture_consent_contract_binding.sql` independently verifies the capture consent protocol/purpose/document scope before a decoded vehicle profile can be persisted.
- Root, legacy, vehicle-lab, synthetic staging, API, PostgreSQL, and deletion-worker clients/tests are being aligned to the new request contract.
- Latest branch CI is pending; no pass, merge, deployment, persistent staging qualification, iPad qualification, or M1 acceptance is claimed.
- Existing unbound legacy consent events are retained as audit history but treated as inactive until the owner re-consents to the explicit contract. Historical records are not rewritten.
- Next implementation after this consent slice: implement the typed document artifact lifecycle and OCR provenance/deletion path for `claims2car-14-v1`, then complete iPad-native acquisition and staging qualification. Do not enable the protocol before those are complete.
