# Claim2Car — Current Engineering Handoff (3 December 2026)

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

## Next task — Step 2: server-enforced consent/disclosure binding

Bind the exact disclosure version, frozen `claims2car-12-v1` protocol version, capture purpose, and document scope to the server-side consent record. Resolve the precise permitted meaning of `doc_ocr`. Align disclosure copy, capture UI, API request schema, server validation, persisted consent event, manifest, sync, review authorization, and withdrawal behavior. Reject mismatches and test stale disclosure, protocol mismatch, scope escalation, replay, revoked consent, offline sync after withdrawal, and cross-tenant attempts.

Do not treat a UI checkbox as server-enforced consent.

## Resume procedure

1. Read the charter and [live execution status](EXECUTION_STATUS.md).
2. Verify current main SHA and working tree/branch state before editing.
3. Continue Step 2 from the canonical root application and server/API/database contracts; do not reopen or reimplement PR #210 unless a concrete regression is found.
4. Follow the remaining sequence exactly: backup/recovery; root/prototype UI consolidation; M5 iPad qualification; guarded OCI integrated staging with supervised worker; controlled M1 acceptance.
5. Record real file changes, commit SHAs, exact test results, deployment revision, and retained acceptance artifacts. Distinguish implemented, tested, deployed, field-qualified, and accepted.

## Standing execution rules

The founder has authorized implementation autonomy within the recorded governance boundaries. Do not ask the founder to repeat established product decisions. Ask only where a purchase, external financial commitment, production credential, or irreversible/external action is required.

No vaporware, placeholder-only work, mock deployment, status-only monitoring, unsupported AI/forensic claims, or acceptance-by-documentation. Do not alter branch protection, provision paid infrastructure, activate live payment/dispatch, or bypass release gates. Preserve historical records; mark superseded guidance rather than erasing audit evidence.

Historical thread handoffs and dated progress snapshots remain in Git history. They are not active task instructions.


## 6 December 2026 execution continuation

## 6 December 2026 execution continuation

The active work is PR [#217](https://github.com/C2C-Connect/claim2car-connect/pull/217), branch `feat/server-consent-contract-binding`. It is open and unmerged. The founder explicitly approved capture/OCR scope for insurance cards, vehicle registrations, and driver's licenses, plus separate NHTSA vPIC VIN decoding.

Read `docs/privacy/INCIDENT_DOCUMENT_CAPTURE_SCOPE_V1.md` and `docs/privacy/INCIDENT_DOCUMENTS_DISCLOSURE_V1.md` before continuing. The 14-slot `claims2car-14-v1` protocol and its matching disclosure are defined but disabled. Frozen `claims2car-12-v1` is unchanged; its ambiguous `doc_ocr` slot is blocked under `disclosure-v1`. The server consent contract now requires exact disclosure, protocol, purpose, and document scope, and the NHTSA profile persistence SQL gate independently checks that contract.

Do not call the document feature complete: typed document upload, OCR extraction/provenance, derived-data deletion, UI, review authorization, and physical iPad qualification are still outstanding. Verify the exact PR head and CI before merging. No staging deployment or M1 acceptance is implied by this branch.
