# Execution Status Snapshot — 1 December 2026

## Canonical repository

- **Repository:** C2C-Connect/claim2car-connect
- **Current main:** 5dae34e6ed82192b1ae99380b17e90797a12cec1
- **Latest merge:** PR #204, reviewer-report estimate parser fix.
- **PR #204 verification:** all 21 check runs passed on exact PR head dd1f0bd1a856156d251ba160330b0ca669ddde6f, including guided capture, full suite, authority cutover, integrated container smoke, restricted-container verification, and CodeQL.
- **Post-merge exact-main checks:** GitHub reported no separate check runs for merge SHA 5dae34e6ed82192b1ae99380b17e90797a12cec1. The PR-head results apply to the merged tree; a distinct post-merge run is not claimed.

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
3. The current application/backend still defaults new capture sessions to claims2car-16-v1. This conflicts with the current owner decision and is an open implementation blocker.
4. The backend 12-v1 contract in contracts/shot-list.json and the 12-slot definition in frontend/src/modules/capture/slice2_workbench_controller.mjs have different slot IDs/order. Do not switch the default until the cross-layer 12-v1 contract is reconciled.
5. Some device-context code supplies hard-coded iPad model/OS fallback values. Replace invented defaults with actual device-reported or managed-device metadata.
6. The current governance and execution documents contain superseded $110 tow payout and older commercial trigger language. This branch records the owner correction; it is not yet merged to main.
7. Sandbox snapshots sandbox/m1-m2-snapshot and sandbox/m3-m4-m5-snapshot are hundreds of commits behind main with no unique commits in the direct comparison. sandbox/m1-m2 is diverged and only two commits ahead, with a small legacy hash-chain snapshot. These are references, not merge candidates.
8. The Square webhook reconciliation branches are substantially diverged from main; do not merge wholesale. The current main already contains the related payment-intent/webhook migrations, so any remaining code must be compared and selectively assessed.
9. No evidence in the inspected current-main workflow set establishes a persistent integrated staging deployment, field qualification, or real-participant use. Container smoke and ARM64 image-build checks are not deployments.

## Pull-request disposition

| PR | State | Current disposition |
|---|---|---|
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

1. **Capture contract convergence:** make the owner-approved 12-v1 contract canonical across backend, API registry, integrated UI, frontend controller, manifest and reviewer path. Resolve the conflicting slot list before changing defaults.
2. **Safe protocol default:** switch new Gavel sessions to 12-v1, retain historical 16-v1/16-v2 interpretation, and prevent unapproved 16-point capture from being selected for new sessions.
3. **Device provenance:** remove hard-coded iPad model/OS fallbacks; record trustworthy device/MDM metadata only. Keep LiDAR measurements outside M1 decision authority.
4. **Governance and status reconciliation:** merge the current owner decision register and corrected handoff/status documents after CI and source review.
5. **Consent/evidence recovery closure:** continue the Gavel M1 workflow through consent, durable original evidence, interrupted upload recovery, verified readback, and attributable human review. Keep live dispatch and money movement separately gated.

## Source of truth

- [Founder Decision Register](FOUNDER_DECISIONS_2026-12-01.md)
- [Current execution handoff](EXECUTION_HANDOFF.md)
- [Project governance](GOVERNANCE.md)
- [M1 acceptance matrix](acceptance/ACCEPTANCE_MATRIX.md)
- Founder-supplied Master Pilot Execution Plan v1.1 (active project instruction)
