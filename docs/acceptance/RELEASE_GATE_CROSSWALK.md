> **Founder decision override (2026-12-01):** For current Gavel work, the frozen capture baseline is claims2car-12-v1; company-issued 11-inch iPad Pro with LiDAR is the only approved capture-device class; BYOD is prohibited. Current commercial terms are dealer $375 and repair shop $275 per accepted/delivered lead, plus $100 towing-operation compensation split $50/$50 with Pay to Play charged at vehicle delivery. Accident-involved person compensation is prohibited. This owner decision supersedes conflicting historical protocol, device, and commercial wording in this acceptance document. PR #206 has aligned the active Gavel capture and reviewer layers to 12-v1; see [Founder Decision Register](../FOUNDER_DECISIONS_2026-12-01.md) and [Execution Status](../EXECUTION_STATUS.md).

# Claim2Car — M1 Intake & Evidence Preservation Acceptance Registry

**Document ID:** C2C-M1-AC-001  
**Version:** 2.0.1  
**Scope:** M1 Intake & Preservation only  
**Authority:** Owner-approved M1 boundary. This registry does not authorize field deployment, real participant evidence, payment, dispatch, or marketplace activity.
**Status snapshot:** 2026-12-01. This registry is canonical on `main` following PR #187. M1 remains NOT ACCEPTED. The 1 December Founder Decision Register supersedes the 16-point capture statement below: the frozen Gavel baseline is 12-v1, and current code parity is blocked.

## 1. M1 product promise

M1 accepts an authorized incident intake, records consent and actor attribution, captures the frozen claims2car-12-v1 evidence package (with explicit safety exceptions), preserves original bytes, synchronizes reliably across offline/online states, independently verifies the persisted evidence and custody chain on the server, and allows an authorized reviewer to retrieve the evidence and record an attributable decision.

M1 is an evidence intake and preservation product. It is not an automated damage adjudicator.

## 2. Four-layer epistemic boundary

| Layer | M1 status | Rule |
|---|---|---|
| Acquisition | In scope | Preserve original media bytes and available device/sensor metadata. Capture calibration metadata only when the device/API actually supplies it. |
| Measurement | Contracted, not an M1 acceptance claim | Record only measurements with documented method, calibration/reference, coordinate frame and uncertainty. LiDAR volumetric crush measurement is deferred. |
| Inference | Advisory/research only | Preserve source/model/method versions, applicability, assumptions, alternatives and missing priors. CRASH3 and structural-yield inference are not M1 adjudication authorities. |
| Decision | Human-governed | M1 supports authorized review and explicit abstention. No autonomous repairability, total-loss, structural-safety, causation or financial eligibility verdict. |

## 3. M1 acceptance gates

Each gate requires implementation evidence on the current main revision, exact-head automated verification, retained artifacts where applicable, and a controlled end-to-end demonstration. Passing one gate does not silently pass another.

| Gate | Acceptance requirement | Required evidence | Current status |
|---|---|---|---|
| M1-01 Authorization & consent | Authenticated actor and tenant; disclosure version; explicit scope/acceptance; withdrawal and retry semantics fail safely; no consent inferred from session creation. | API/database tests for unauthorized, declined, withdrawn, duplicate, retry, tenant-isolation and audit behavior. | PARTIAL — PR #196 is merged. Main includes durable deletion intent/receipts for registered originals; PR #201 also adds deletion handling for generated report carriers. Full consent-withdrawal lifecycle, backup/PITR, offline-device acknowledgement, legal holds, and recovery acceptance remain open. |
| M1-02 Versioned capture | Exact claims2car-12-v1 protocol identity and ordering; historical 16-v1/16-v2 sessions remain interpretable but are not selected for new Gavel sessions; retakes supersede rather than erase; unavailable/unsafe slots are explicit exceptions and never represented as captured. | Protocol contract, operator workflow tests, safety pause/abort tests, quality/retake and package-completeness tests. | VERIFIED COMPONENT ON MAIN — PR #206 aligned the exact 12-v1 slot IDs/order across backend, API, guided capture, manifest, localization and reviewer paths; new Gavel cases default to 12-v1 and the API/database authority reject new 16-v1/16-v2 cases. PR-head verification: 17/17 checks, full suite 1,098 passed/7 deselected, DB authority 420/420 and DB-01–14 14/14 in synthetic PostgreSQL. Physical-device qualification and M1 acceptance remain open. |
| M1-03 Original evidence preservation | Original bytes, artifact ID, SHA-256, byte length, MIME, actor/session/protocol and immutable storage reference are bound to a registered manifest. Derivatives remain separate and parent-linked. | Original-byte round trip, manifest/artifact binding, mismatch and mutation rejection, fresh-process retrieval. | VERIFIED COMPONENTS ON MAIN — registered original-byte preservation and manifest binding are implemented; report artifacts are added by merged PR #201. PR #204 passed 21/21 checks on its exact PR head, but no separate post-merge check run was reported. M1 end-to-end acceptance remains open. |
| M1-04 Offline/online synchronization | Durable encrypted local queue; stable artifact/request IDs; FIFO retry; idempotent server ingest; conflict and partial failure do not silently lose or duplicate evidence. | Browser IndexedDB and API integration tests, interrupted upload/restart/retry and tamper tests. | IMPLEMENTED IN SOFTWARE / FIELD-UNQUALIFIED — field-device recovery qualification remains open. |
| M1-05 Independent server verification | Server recomputes persisted event chain and original artifact digests; registered manifest root is bound to the exact seal event, chain tip/sequence/version, tenant/session/protocol context; failures block downstream use and create durable audit events. | PostgreSQL authority tests, authenticated HTTP seal/replay, fresh-runtime verification, one-byte tamper rejection and tenant isolation. | VERIFIED COMPONENT ON MAIN — persisted chain/context verification and manifest-root binding are implemented. PR #204 passed 21/21 checks on its exact PR head; no separate post-merge check run was reported. M1 end-to-end acceptance remains open. |
| M1-06 Reviewer retrieval & decision | Authorized reviewer retrieves verified originals and manifest; reviewer identity, decision, reason and referenced artifacts are recorded; invalid/unverified context fails closed. | Separate reviewer identity, cross-tenant denial, original retrieval, attributable decision and tamper-failure tests. | IMPLEMENTED ON MAIN — the reviewer workbench is merged in PR #203. PR #204 passed 21/21 exact-head checks, including guided capture and the full suite. Physical-device/field qualification and M1 acceptance remain open. |
| M1-07 Operational readiness | Consent lifecycle, storage encryption, backup/restore, recovery, monitoring, access/device qualification and a repeatable controlled demonstration are evidenced. | Restore drill, key/access controls, device qualification, monitoring evidence, controlled end-to-end run and incident/recovery procedures. | NOT ACCEPTED — PR #194 audit retains open consent, encryption/backup, device qualification and monitoring findings. |

## 4. Explicitly excluded from M1 acceptance

The following are not M1 acceptance criteria and must not be represented as implemented, validated or accepted by passing M1:

- LiDAR-derived volumetric crush/deformation measurement or point-cloud metrology.
- Autonomous structural-yield, material-strength or hidden-damage adjudication.
- Automated CRASH3 energy/force conclusions, collision causation, roadworthiness, repair authorization or total-loss determination.
- Uncalibrated AI ensemble voting or confidence percentages.
- Financial eligibility, Gold Lead status, dealer/shop marketplace, dispatch, navigation, payment or settlement.
- FRE 902(13)/(14) certification by the platform itself, external notarization, trusted timestamping or public blockchain anchoring.

These may be developed in separately versioned research/telemetry modules behind disabled feature flags. Research telemetry must never alter originals, enter M1 decision authority, or be presented as a validated measurement. Enabling a deferred capability requires its own data contract, validation population, independent measurement reference, uncertainty/error envelope, abstention criteria, security review and explicit acceptance gate.

## 5. Evidence and status vocabulary

Use only these implementation states:

- **Specified:** requirement documented; no implementation claim.
- **Implemented-unverified:** code exists; required verification is incomplete.
- **Tested:** named automated tests passed on an exact SHA.
- **Verified component:** integrated behavior and required tests passed on an exact SHA.
- **Field-qualified:** tested on the declared physical device/OS/operator/environment matrix.
- **Accepted:** all applicable M1 gates and required owner approvals passed.
- **Deployed:** immutable build is running in the approved environment and independently verified.
- **Operational:** monitored, recoverable, supported and demonstrated in the approved workflow.

A green workflow is not field qualification, acceptance, deployment or operational status. A database technical gate is not a product release gate.

## 6. Current implementation checkpoint — 2026-12-01

- **Main:** `5dae34e6ed82192b1ae99380b17e90797a12cec1`, following PR #204. PR #204 passed 21/21 checks on exact PR head `dd1f0bd1a856156d251ba160330b0ca669ddde6f`; GitHub reported no separate post-merge check run for the merge SHA.
- **PR #195:** open/draft at `934f7cca7ff9d145d2a187f444c9bbcc4422c0f8`; all 13 distinct workflow types passed. This implements contract validation, not sensor, metrology, model validation or M1 acceptance.
- **PR #196:** merged. Durable original-artifact deletion outbox/receipts are on main; report-carrier deletion is separately represented by the merged PR #201 report implementation. Backup/PITR, offline-device acknowledgement, legal holds, and complete recovery remain open.
- **PR #186:** open and based on an earlier pre-#198 main revision; rebase and exact-head verification are required before its report implementation is treated as current.
- **PR #187:** merged; the acceptance registry is canonical on main, with the current 12-v1 owner override above. **PR #194:** remains open as an audit proposal and needs refresh against current main. **PR #188:** remains an infrastructure proposal only; no integrated deployment is established. **PR #202:** remains open on a divergent branch with a competing migration 0033; do not merge without source reconciliation.
- **Release disposition:** M1 remains **NOT ACCEPTED**. Real participant evidence, field use, payment, dispatch and production deployment are not authorized.

## 7. Release prohibitions

No real participant evidence, production deployment, live payment, dispatch activation, commercial recipient delivery or autonomous structural decision is authorized by this registry. These require separate explicit release gates and approvals. Keep M1 narrow: preserve a trustworthy record and make it independently reviewable.
