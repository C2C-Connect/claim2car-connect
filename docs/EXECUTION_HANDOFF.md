# Claim2Car — Current Engineering Handoff (7 December 2026)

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
- Owner capture consent remains required before the VIN and decoded profile are persisted to the incident and before evidence collection. The append-only `VEHICLE_RECORDED` event and sealed evidence packet retain the validated VIN, checksum applicability/status, scope, keyed HMAC, and operator-entry provenance.
- VIN validation distinguishes 17-character North-American VINs with ISO 3779 check-digit validation, 17-character non-North-American VINs with `CHECKSUM_NOT_APPLICABLE`, and 5–17-character historical VINs only when the operator explicitly selects the pre-1981 path. I/O/Q and invalid WMI region zero are rejected; input is never silently repaired.
- vPIC uses a three-second timeout. Live provider specifications are labeled `MANUFACTURER_REPORTED`, with source/retrieval provenance and no claim of physical measurement or identity proof. An operator-selected body class is separately labeled `OPERATOR_OBSERVATION`; it never overwrites a provider attribute. The root workbench now captures and persists that fallback, but AR silhouette asset mapping/rendering is not yet connected and remains outstanding.
- Reviewer-facing details omit the raw VIN and VIN HMAC; the sealed evidence packet retains the raw validated VIN and its provenance.
- The current UI supports live decode, unavailable handling, and operator-selected fallback. The offline `PENDING_ENRICHMENT` queue, airplane-mode VIN/capture/sync path, and idempotent server-authoritative enrichment on sync are not yet integrated; current server profile persistence performs its authoritative decode during consented incident persistence. These remain part of the next capture/sync slice.
- Active implementation: [PR #220](https://github.com/C2C-Connect/claim2car-connect/pull/220), branch `fix/m1-vpic-public-decode-final2`; verify the live PR head before acting. Exact-head CI is pending; it is not merged, deployed, or field-qualified.
- The typed insurance-card, vehicle-registration, and driver's-license OCR contracts are post-M1 work. The legacy `doc_ocr` slot is not permission to collect or OCR those documents.

## Next execution priorities

1. Finish PR #220: exact-head CI, migration execution, service/API/frontend tests, and privacy/provenance review. Merge only after all required checks pass.
2. Build operator capture and offline sync as one integrated 12-v1 field slice: session/slot outcomes, local encrypted persistence, per-artifact idempotency, resumable upload, conflict/clock-skew rules, and visible pending/uploading/synced/failed status. Do not make vPIC availability a capture prerequisite.
3. Extend the canonical root app with evidence-guarded completion and immutable complete/incomplete manifest sealing; enforce consent/authority permissions and tenant/role isolation at the server/data layer.
4. Connect authorized reviewer and dealer decisions to the exact sealed packet; then implement the idempotent append-only payout-obligation event. Live disbursement remains disabled pending settled commercial terms.
5. Establish persistent OCI staging early and deploy each integrated increment when viable: PostgreSQL/PostGIS, original-evidence storage, backup/restore, and supervised deletion worker. Final acceptance still requires the complete journey in that environment.
6. Qualify the approved 11-inch iPad Pro/LiDAR field device against the complete 12-v1 workflow. A lower-cost 11-inch iPad A16/256GB Wi-Fi + Cellular is a prototype purchase candidate, not a substitute for the currently recorded field-acceptance device decision without an explicit owner change.
7. Execute controlled M1 acceptance with retained artifacts in the required environment.

## Resume procedure

1. Read the charter and [live execution status](EXECUTION_STATUS.md).
2. Verify current main SHA and working tree/branch state before editing.
3. Verify PR #220's exact head and CI before editing or merging. Then proceed through the capture/sync, guarded completion, review/dealer, payout-obligation, and staging slices in order.
4. Keep the 12-v1 protocol frozen. Do not reimplement merged PR #195 or PR #210; integrate their contracts/worker into the canonical root application.
5. Record real file changes, commit SHAs, exact test results, deployment revision, and retained acceptance artifacts. Distinguish implemented, tested, deployed, field-qualified, and accepted.

## Standing execution rules

The founder has authorized implementation autonomy within the recorded governance boundaries. Do not ask the founder to repeat established product decisions. Ask only where a purchase, external financial commitment, production credential, or irreversible/external action is required.

No vaporware, placeholder-only work, mock deployment, status-only monitoring, unsupported AI/forensic claims, or acceptance-by-documentation. Do not alter branch protection, provision paid infrastructure, activate live payment/dispatch, or bypass release gates. Preserve historical records; mark superseded guidance rather than erasing audit evidence.

Historical thread handoffs and dated progress snapshots remain in Git history. They are not active task instructions.
