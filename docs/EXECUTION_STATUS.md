# Execution Status Snapshot — 1 December 2026

## Canonical repository

- **Repository:** C2C-Connect/claim2car-connect
- **Current main:** e7cf343a77a749fec57bdca8357181fd6b25a158
- **Latest merge:** PR #206, frozen Gavel 12-v1 protocol convergence.
- **PR #206 verification:** all 17 check runs passed on exact PR head a76a2af7d84edbb33be26a620fe37b8cae4fda57. Full suite: 1,098 passed, 7 deselected, 41 warnings, 229 subtests. Database authority cutover: 420/420 counted tests and DB-01–DB-14 14/14 PASS in a synthetic isolated PostgreSQL environment. This is database-gate evidence, not M1 acceptance.
- **PR #204 verification:** all 21 check runs passed on exact PR head dd1f0bd1a856156d251ba160330b0ca669ddde6f, including guided capture, full suite, authority cutover, integrated container smoke, restricted-container verification, and CodeQL.
- **Post-merge exact-main checks:** GitHub started a separate 17-check run for merge SHA e7cf343a77a749fec57bdca8357181fd6b25a158. At the time of this document update, 18 of 19 checks had passed with no failures; the IndexedDB browser verification was still pending. Refresh this line after the exact-main run completes.

## Current owner decisions

See [Founder Decision Register](FOUNDER_DECISIONS_2026-12-01.md). Binding decisions:
- Dealer: $375 per accepted and delivered lead.
- Repair shop: $275 per accepted and delivered lead.
- Towing operation: $100 total per completed delivery, split $50 driver / $50 tow company.
- Pay to Play: tow company/operator payment method on file, charged at vehicle delivery.
- No compensation to accident-involved people, at any amount or under any label.
- Company-issued 11-inch iPad Pro with LiDAR only; BYOD prohibited.
- Frozen Gavel capture baseline: claims2car-12-v1.
- Human review remains authoritative; fee-based ranking remains disabled.

## Verified repository findings

1. The reviewer damage-assessment workbench (PR #203) and durable evidence-linked report backend are present on main.
2. PR #204 corrected a double-escaped decimal regex in the report estimate builder. Whole-dollar and fractional-dollar parsing now has regression coverage.
3. PR #206 makes claims2car-12-v1 the default for new Gavel sessions across backend, API, frontend, integrated workbench, manifest and reviewer paths. The API and database authority function reject new 16-v1/16-v2 Gavel claim cases.
4. The exact 12-v1 slot IDs/order are now aligned across backend, frontend guided-capture/controller, manifest and reviewer paths. Historical 16-v1/16-v2 contracts remain available for readback and compatibility only.
5. The operator controller no longer invents iPad model or OS metadata. Missing device/MDM metadata remains absent; device qualification and MDM field validation are still open.
6. Governance and execution documentation still needs this follow-up reconciliation so historical $110 and older commercial-trigger language cannot be mistaken for current requirements.
7. Sandbox snapshots sandbox/m1-m2-snapshot and sandbox/m3-m4-m5-snapshot are hundreds of commits behind main with no unique commits in the direct comparison. sandbox/m1-m2 is diverged and only two commits ahead, with a small legacy hash-chain snapshot. These are references, not merge candidates.
8. The Square webhook reconciliation branches are substantially diverged from main; do not merge wholesale. The current main already contains the related payment-intent/webhook migrations, so any remaining code must be compared and selectively assessed.
9. No evidence in the inspected current-main workflow set establishes a persistent integrated staging deployment, field qualification, or real-participant use. Container smoke and ARM64 image-build checks are not deployments.

## Pull-request disposition

| PR | State | Current disposition |
|---|---|---|
| [#206 — Enforce frozen Gavel 12-v1 capture protocol](https://github.com/C2C-Connect/claim2car-connect/pull/206) | Merged | 17/17 PR-head checks passed; 1,098 full-suite passes; DB-01–14 14/14. |
| [#204 — Fix reviewer report estimate price parsing](https://github.com/C2C-Connect/claim2car-connect/pull/204) | Merged | 21/21 PR-head checks passed. |
| [#203 — Reviewer damage assessment workbench](https://github.com/C2C-Connect/claim2car-connect/pull/203) | Merged | Present on main. |
| [#202 — Durable evidence-linked damage assessment reports](https://github.com/C2C-Connect/claim2car-connect/pull/202) | Open | Review against current main for duplicate/stale content before deciding whether to close or salvage. Do not merge blindly. |
| [#195 — Evidence Measurement and Substantiation Contract](https://github.com/C2C-Connect/claim2car-connect/pull/195) | Open; based on older main | Contract candidate; refresh its base and review against current owner decisions before reuse. |
| [#196 — Durable consent deletion](https://github.com/C2C-Connect/claim2car-connect/pull/196) | Merged | Main contains the original-artifact deletion outbox/receipt work; full consent, derivative, backup, offline-device, and recovery acceptance remains open. |
| [#187 — M1 acceptance registry](https://github.com/C2C-Connect/claim2car-connect/pull/187) | Merged | Registry is now part of main; its older 16-point capture requirement is superseded by the current 12-v1 owner decision. |
| [#194 — Engineering audit](https://github.com/C2C-Connect/claim2car-connect/pull/194) | Open | Source audit proposal; refresh against current main before relying on its checkpoint. |
| [#188 — OCI persistent staging proposal](https://github.com/C2C-Connect/claim2car-connect/pull/188) | Open | Infrastructure proposal only; does not establish a staging deployment. |

## Release and acceptance truth

- **Gavel M1:** NOT ACCEPTED.
- **Physical device / roadside qualification:** not established.
- **Persistent integrated staging deployment:** not established by inspected evidence.
- **Real participant evidence:** not authorized for the controlled engineering work.
- **Live payment and dispatch:** not activated. Commercial model is specified; provider settlement, delivery reconciliation, partner controls, and release qualification remain implementation work.
- A green CI run is evidence only for the behaviors and environment covered by that run. It is not field qualification, M1 acceptance, or deployment.

## Next five-slice execution batch

1. **Capture contract convergence: COMPLETED** — PR #206 aligned the exact frozen 12-v1 contract across backend, API, frontend, manifest, reviewer and synthetic staging paths.
2. **Safe protocol default: COMPLETED** — new Gavel claim cases default to 12-v1; 16-v1/16-v2 are disabled for new Gavel cases while historical readback remains supported.
3. **Device provenance: IMPLEMENTED** — hard-coded model/OS fallbacks removed from the operator controller; trustworthy device/MDM reporting and qualification remain field work.
4. **Governance and status reconciliation: IN PROGRESS** — update owner register, execution handoff, governance and acceptance/versioning documents against merged code.
5. **Consent/evidence recovery closure: NEXT** — continue interrupted-upload recovery, original-byte persistence/readback, backup/restore, derivative deletion, offline-device acknowledgement, and attributable human review. Keep live dispatch and money movement separately gated.

## Source of truth

- [Founder Decision Register](FOUNDER_DECISIONS_2026-12-01.md)
- [Current execution handoff](EXECUTION_HANDOFF.md)
- [Project governance](GOVERNANCE.md)
- [M1 acceptance matrix](acceptance/ACCEPTANCE_MATRIX.md)
- Founder-supplied Master Pilot Execution Plan v1.1 (active project instruction)
