# Claim2Car Connect — Project Governance and Decision Register

> **Current owner-decision override (2026-12-01):** The [Founder Decision Register](FOUNDER_DECISIONS_2026-12-01.md) supersedes any conflicting commercial, device, or capture-protocol statements in this file. In particular, the current tow-operation amount is $100 split $50/$50, not $110; the frozen Gavel baseline is 12-v1, not 16-v1; and capture is company-issued 11-inch iPad Pro with LiDAR only, never BYOD.

The current requirement-to-evidence status is recorded in the [Acceptance & Release Gate Matrix](acceptance/ACCEPTANCE_MATRIX.md); it does not replace the decisions and release controls in this register.

**Status:** Active  
**Effective:** 2026-12-01 (current founder decisions; see the binding Founder Decision Register)  
**Supersedes:** Conflicting prior pilot, commercial, device, and capture-protocol decisions, including Master Pilot Execution Plan v1.3 values

## 1. Canonical Repository and Scope

- Canonical implementation repository: `C2C-Connect/claim2car-connect`
- Historical and prototype repositories are reference/backlog sources only. They are not active sources of truth.
- This repository is the sole active engineering repository for the product.

**Product objective**  
Prove the Gavel M1 capture-to-review workflow first: authorized operator → incident and consent → VIN → guided 12-v1 capture → durable original evidence → offline recovery → verification → attributable human review. Downstream distribution, partner acceptance, dispatch, payments and marketplace operations are separate release-gated workstreams, not M1 scope.

## 2. Owner Decisions (Binding)

The founder's current decisions are recorded in [Founder Decision Register — 1 December 2026](FOUNDER_DECISIONS_2026-12-01.md), which supersedes conflicting values in earlier plans, including plan v1.3. The founder-supplied Master Pilot Execution Plan v1.1 governs the current pilot sequence, as updated by that register.

- Gavel M1 remains the first engineering milestone: authorized operator, incident, consent, VIN, guided capture, original evidence preservation, offline recovery, verification, and attributable human review.
- The frozen Gavel capture baseline is claims2car-12-v1. PR #206 aligned the cross-layer slot contract and made 12-v1 the default for new Gavel claim cases; 16-v1/16-v2 remain historical-only for new Gavel sessions.
- The commercial model is dealer $375 per accepted/delivered lead; repair shop $275 per accepted/delivered lead; towing operation $100 total split $50 to the driver and $50 to the tow company. Pay to Play requires a payment method on file and charges at vehicle delivery.
- Accident-involved person compensation is permanently prohibited. This does not prohibit the separately approved tow-driver compensation for completed towing work.
- Capture devices are company-issued 11-inch iPad Pro units with LiDAR. BYOD is prohibited. Device qualification and MDM controls must be evidenced.
- Fee-based ranking remains disabled. Human review remains authoritative for consequential decisions. No unsupported physics, AI, total-loss, causation, or admissibility claims.
- Engineering work is authorized without routine per-change approval. Keep live payment, dispatch, real participant evidence, and external distribution behind their actual legal, privacy, security, partner, and operational release prerequisites.
- Performance figures and unit-economics targets are measured, not assumed.

## 3. Explicit Commercial & Incentive Rules

| Item | Rule |
|------|------|
| Towing operation compensation | **$100 total per completed towing operation**, split $50 to the tow-truck driver and $50 to the tow company. Trigger is vehicle delivery to destination. |
| Tow-company Pay to Play | Tow company/operator keeps a payment method on file; charge it when the vehicle is delivered to its destination. Provider confirmation and reconciliation are distinct from an internal obligation. |
| Owner / accident-participant compensation | **Permanently prohibited at every amount and in every form.** No cash, gift card, referral reward, rebate, or other compensation for consent, capture, referral, or participation. Historical $80 references are prohibited history only. |
| Dealer fee | **Flat $375 per accepted and delivered lead.** |
| Repair-shop fee | **Flat $275 per accepted and delivered lead.** |
| Automatic distribution | Outside Gavel M1. Any dealer/shop/carrier/owner document distribution requires separately approved recipients, purpose-specific consent, legal review, delivery acknowledgements, and auditable release controls. Live sends remain disabled. |
| Acceptance & guided navigation | On acceptance by the receiving party (dealer or repair shop), the system provides step-by-step guided navigation (Google Maps or equivalent, behind an adapter) to that party's destination; the tow driver receives guided routing to the accepting shop for vehicle delivery (plan v1.3 §4). |
| Marketplace & auctions | Separately gated commercial workstream (plan v1.3 phases 12A–12C). Not M1 scope. |
| Fee-based dealer ranking (fee_factor) | **Disabled** per plan v1.3 D-06. Remains off until governance, explainability, conflicts, and tests are approved. |
| Anchoring | Internal append-only ledger is the default. Full public verify flow is required. Chain-anchor adapter interface is maintained for possible later external anchoring. |

## 4. Approved Engineering Decisions

- Capture protocol: claims2car-12-v1 is the frozen Gavel baseline. Historical 16-v1/16-v2 support must not become the default for new sessions without a new explicit owner decision, cross-layer contract parity, and device/operator qualification.
- Device: standardized company-issued 11-inch iPad Pro with LiDAR; BYOD is prohibited. Do not invent device metadata.
- Integrity: SHA-256 chaining and manifest/Merkle verification establish byte consistency and chain integrity only; they do not establish scene truth, authenticity, or legal admissibility.
- Human review is authoritative. No unvalidated 55/45 voting, entropy override, or physics score may autonomously determine total loss, causation, structural safety, or fraud.
- All constants and thresholds must be versioned and evidence-backed; unvalidated values remain research or advisory only.
- Conflicts are resolved in favor of the 1 December 2026 Founder Decision Register for the subjects it covers, and are recorded in SPEC_DECISIONS.md.

## 5. Implementation checkpoint (2026-12-01)

- PR #208 squash-merged at main `f56e74c767e4290ba31bf80506c49a201298c0a8`.
- PR #208 exact-head verification: 13/13 workflow checks passed; full suite passed; database authority 421/421 counted tests and DB-01–14 14/14 in synthetic isolated PostgreSQL; Chromium verified the IndexedDB withdrawal tombstone survives reload and blocks stale-tab requeue.
- PR #208 adds an authenticated, append-only `CONSENT_INACTIVE_QUEUE_PURGE_REPORTED` event. Its status is explicitly `CLIENT_REPORTED` and `verified=false`; it records one browser instance's report and does not attest to disconnected devices, other browser profiles, backups or PITR copies.
- PR #206 aligned the frozen `claims2car-12-v1` contract and made it the default for new Gavel sessions; historical 16-v1/16-v2 contracts remain readable but are not selectable for new Gavel cases. Migration `0034_gavel_12_v1_default.sql` enforces the default and new-case guard.
- The operator controller no longer fills absent device model/OS values with invented defaults. Physical device/MDM qualification remains unverified outside CI.
- **Gavel M1 remains NOT ACCEPTED.** Server deletion retry/alerting, backup/PITR retention and witnessed restore, complete offline-device inventory/acknowledgement, persistent integrated staging, monitoring/runbooks and field qualification remain open.

## 6. Milestone Discipline

The active milestone and execution order are governed by the [Tangible Execution Charter](TANGIBLE_EXECUTION_CHARTER_2026-12-02.md): Gavel M1 Recovery & Field Qualification. Its ordered sequence is deletion worker, server-enforced consent/disclosure binding, backup/recovery, UI consolidation, M5 iPad qualification, guarded OCI staging, and controlled M1 acceptance. The broader five-slice plan remains product scope/reference, not a reason to bypass this sequence.

### Evidence-first / no-vaporware rule

Claim2Car is an implementation-first product effort. No mockup, placeholder, stub, proposal, architecture diagram, synthetic demo, green CI badge, un-deployed deployment script, or documentation update alone counts as delivered product functionality. Every progress claim must name the exact repository/branch/commit, changed behavior, exact-head tests and artifacts, failures/limitations, and deployment/field/acceptance status separately. Tests support product delivery; they are not the deliverable by themselves.

Use the status vocabulary in the Tangible Execution Charter. Never promote IMPLEMENTED to TESTED, TESTED to DEPLOYED, DEPLOYED to FIELD-QUALIFIED, or any of those to ACCEPTED without evidence for that transition. NOT RUN is not PASS. Synthetic verification is not field acceptance. M1 remains NOT ACCEPTED until every applicable gate has retained evidence in its required environment.

Preserve originals, tenant isolation, server-enforced consent, human accountability, and fail-closed behavior. Do not claim authenticity, fault, severity, safety, global erasure, LiDAR measurement, or autonomous adjudication beyond what has actually been implemented and validated.

## 7. Document Hierarchy

1. Founder Decision Register — binding product, commercial, device, and protocol decisions.
2. [Tangible Execution Charter](TANGIBLE_EXECUTION_CHARTER_2026-12-02.md) — active execution order, evidence standard, and continuity handoff.
3. This GOVERNANCE.md — governance, authority, and change control.
4. `LEGAL_REVIEW.md` — publication and legal-claim controls.
5. `SPEC_DECISIONS.md` and versioned technical contracts — recorded technical decisions and requirements.
6. [Execution Status](EXECUTION_STATUS.md) and acceptance matrix — current verified state and gate evidence.
7. Architecture, deployment, security, operations, and forensic specifications — requirements and methods, not proof of implementation.
8. Historical audits, dated plans, progress snapshots, and old handoffs — preserved traceability; not active instructions.

Any conflict is resolved in favor of the higher document. The charter supersedes older execution ordering and handoff instructions; it does not silently change founder product decisions.

## 8. Change Control

Material changes to scope, commercial rules, or integrity guarantees require an explicit owner decision recorded in this file and in `SPEC_DECISIONS.md`. Day-to-day implementation decisions do not.
