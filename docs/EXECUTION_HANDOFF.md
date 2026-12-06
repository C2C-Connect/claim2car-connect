# Claim2Car — Current Engineering Handoff (6 December 2026)

> **Start here:** [Tangible Execution Charter & Thread Handoff](TANGIBLE_EXECUTION_CHARTER_2026-12-02.md). It governs the execution sequence, evidence standard, and continuity contract. This file is a concise continuation pointer, not a competing roadmap.

## Current state

- Canonical repository: `C2C-Connect/claim2car-connect`.
- Product-code baseline: `99fe2e972cb4f15bee984feb52d53dd2ae988ae6` (PR #210 merge; later documentation-only commits may advance the main ref).
- Active milestone: **Gavel M1 Recovery & Field Qualification**.
- Overall M1 disposition: **NOT ACCEPTED**.
- PR [#210](https://github.com/C2C-Connect/claim2car-connect/pull/210), tenant-scoped consent deletion worker, is merged at `99fe2e9`; exact candidate head `285ce6ae6e8a1d5b69c457c69ec825da482347c6` passed 18/18 workflow runs.
- Full suite: 1,110 passed, 229 subtests passed, 7 explicitly deselected. PostgreSQL post-cutover: 428/428 executed; DB-01–DB-14: 14/14 technical PASS. Legacy pre-cutover suite: 420/420 executed.
- Worker source and synthetic integration are tested, but the worker is not launched or supervised in staging. The bootstrap only provisions its separate tenant-bound credential/environment file.
- Persistent integrated OCI staging, witnessed backup/restore, unified operator/reviewer application, and physical-device field qualification remain open.

## Current correction — M1 VIN-first sequence

- Keep M1 exclusively on frozen `claims2car-12-v1`. Do not add a new capture protocol or typed document slots during M1.
- NHTSA vPIC `DecodeVinValuesExtended` is a public manufacturer-specification lookup, not a DMV/title/ownership/driver/insurance query. An authenticated operator may preview it immediately after VIN validation, before owner capture consent, with no separate vPIC consent screen.
- Owner capture consent remains required before the VIN and decoded profile are persisted to the incident and before evidence collection. The append-only `VEHICLE_RECORDED` event and sealed evidence packet retain the validated 17-character VIN, ISO 3779 format/check-digit status, keyed HMAC, and provenance.
- The typed insurance-card, vehicle-registration, and driver's-license OCR contracts are post-M1 work. The legacy `doc_ocr` slot is not permission to collect or OCR those documents.
- Active implementation branch: `fix/m1-vpic-public-decode-final2`. It is not merged or deployed; verify exact-head CI and migration execution before considering it complete.

## Next execution priorities

1. Finish and verify the public vPIC preview, consented incident persistence, canonical VIN retention, and M1 12-v1 workbench integration.
2. Reconcile the already-merged PR #195 evidence-substantiation contract with the live root application; do not reimplement it.
3. Consolidate the operator/reviewer journey and evidence-linked reporting in the canonical root application.
4. Establish persistent OCI staging, PostgreSQL/PostGIS, original-evidence storage, backup/restore, and supervised deletion worker.
5. Qualify the founder's 11-inch iPad Pro, 512GB, Wi-Fi + Cellular against the complete 12-v1 field workflow.
6. Execute controlled M1 acceptance with retained artifacts in the required environment.

## Resume procedure

1. Read the charter and [live execution status](EXECUTION_STATUS.md).
2. Verify current main SHA and working tree/branch state before editing.
3. Continue the M1 VIN-first correction and unified root application work; do not reopen or reimplement merged PR #195 or PR #210 unless a concrete regression is found.
4. Follow the ordered priorities above: unified app/reporting; persistent OCI staging and backup/restore; iPad qualification; controlled M1 acceptance.
5. Record real file changes, commit SHAs, exact test results, deployment revision, and retained acceptance artifacts. Distinguish implemented, tested, deployed, field-qualified, and accepted.

## Standing execution rules

The founder has authorized implementation autonomy within the recorded governance boundaries. Do not ask the founder to repeat established product decisions. Ask only where a purchase, external financial commitment, production credential, or irreversible/external action is required.

No vaporware, placeholder-only work, mock deployment, status-only monitoring, unsupported AI/forensic claims, or acceptance-by-documentation. Do not alter branch protection, provision paid infrastructure, activate live payment/dispatch, or bypass release gates. Preserve historical records; mark superseded guidance rather than erasing audit evidence.

Historical thread handoffs and dated progress snapshots remain in Git history. They are not active task instructions.
