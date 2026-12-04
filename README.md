# Current governing calibration — 30 November 2026

> **Authority notice:** This is the current project calibration. Older dated checkpoints and “next task” statements below this notice are retained as history only. They are not active instructions where they conflict with this notice, the Foundational Vision & Technical White Paper, the M1 acceptance matrix, the merged acceptance registry and the current [Release Gate Crosswalk](docs/acceptance/RELEASE_GATE_CROSSWALK.md), or a newer exact-head verified checkpoint.
# Current owner decisions and execution checkpoint — 1 December 2026
# Claim2Car Connect

**Working product mandate:** build a functioning, recoverable, demonstrable product. No vaporware, house-of-cards integrations, placeholders presented as features, or status-only deliverables.

## Current execution authority — 3 December 2026

- **Execution charter:** [Tangible Execution Charter & Thread Handoff](docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md)
- **Current verified status:** [Execution Status](docs/EXECUTION_STATUS.md)
- **Active engineering milestone:** **Gavel M1 Recovery & Field Qualification**
- **Product-code baseline:** `99fe2e972cb4f15bee984feb52d53dd2ae988ae6` (PR #210 merge; later documentation-only commits may advance the main ref)
- **Overall M1 disposition:** **NOT ACCEPTED**
- **Completed software increment:** [PR #210 — tenant-scoped consent deletion worker](https://github.com/C2C-Connect/claim2car-connect/pull/210), merged as `99fe2e9`. Its exact candidate head `285ce6ae6e8a1d5b69c457c69ec825da482347c6` passed 18/18 workflow runs. The worker is not yet deployed or supervised in staging.
- **Immediate implementation increment:** PR #213 — evidence substantiation contract v1.1 (owner-directed sequencing update). **Next after contract merge:** server-enforced consent/disclosure binding.

## What counts as progress

A plan, specification, mockup, placeholder, synthetic demonstration, green CI badge, branch, PR, commit, documentation update, or deployment script is not by itself a delivered product capability. Every completion claim must identify the exact repository, branch, commit, changed behavior, exact-head tests and artifacts, failures/limitations, deployment revision/environment, and field/acceptance status separately.

**Tests verify product behavior; they are not the product.** NOT RUN is not PASS. Synthetic is not field acceptance. A passing component test is not an integrated workflow. M1 remains NOT ACCEPTED until all applicable gates have objective evidence in their required environment.

- **Canonical product repository:** `C2C-Connect/claim2car-connect`; `main` is the only active product line. Historical/prototype repositories and branches are reference material, not alternate sources of truth.
- **Product:** a controlled evidence acquisition and substantiation platform for the accident-response ecosystem. Its differentiator is traceability from original observation through measurement and inference to an authorized decision.
- **Governing evidence architecture:** **Acquisition → Measurement → Inference → Decision**. Preserve original bytes; make derivatives traceable; attach methods, versions, units, calibration and uncertainty; abstain when inputs are insufficient; human-authorize consequential decisions.
- **Architecture direction:** React/Capacitor capture client; FastAPI modular monolith; PostgreSQL/PostGIS transactional authority; durable object storage; background workers/outbox. Do not introduce a parallel ledger or polyglot database without a demonstrated need.
- **M1 boundary:** authorized intake, consent and actor attribution; versioned 16-point capture accounting with safety exceptions/retakes and legacy interpretation; original-byte preservation; offline synchronization; server-side verification; authorized reviewer retrieval and attributable human decision.
- **M1 exclusions:** LiDAR volumetric crush measurement, autonomous structural/yield adjudication, CRASH3 outcome verdicts, collision causation, roadworthiness, repair authorization, total-loss decisions, payments, dispatch and marketplace. These remain separate research or release-gated workstreams.
- **Live repository checkpoint (30 Nov 2026):** `C2C-Connect/claim2car-connect` main is `c6c32e075feab0b6f776aab55bab861d1ce9b32e` (PR #200 squash merge). PR #196 is merged at `20f8d2c0828ba3e4f31e171f3c3aaf11185dc18a`; PR #187 and PR #199 are also merged.
- **Exact post-merge verification:** 13/13 workflow types successful on the actual main commit; full suite 1,083 passed / 7 deselected; counted database suite 420/420; DB-01–DB-14 accepted 14/14. PR #200 persists server-detected MIME type and signature status in append-only artifact events and rechecks the original bytes during seal/review. This verifies database and component behavior, not overall M1 acceptance or field qualification.
- **PR #201 work branch:** `feat/evidence-linked-damage-assessment-rebased` ports the evidence-linked damage-assessment PDF/JSON pipeline onto current main and adds typed derived-artifact storage plus a separate RLS-protected, retryable consent-withdrawal deletion outbox. It is not yet a PR, merged or verified. The authority migration inventory and isolation diagnostics are being extended to 33 migrations and 19 tenant-scoped tables / 380 assertions.
- **PR #186:** remains open on an older base and is not mergeable. Do not merge it as-is: its report cleanup was synchronous and did not use the durable deletion outbox. The useful report-rendering implementation is being ported and corrected in draft PR #202.
- **Other open work:** PR #194 and #195 remain draft proposals; PR #188 is an infrastructure proposal only. No persistent integrated staging deployment is established.
- **Release truth:** M1 is not accepted; no physical-device field qualification, persistent integrated staging deployment, real participant evidence, live payment, or dispatch activation is established. Do not claim otherwise.
- **Device decision:** exact iPad baseline and whether LiDAR is an M1 requirement remain unresolved pending device-specific qualification. Standardized managed fleet is the intended operating model; hardware capability is not assumed from marketing specifications.
- **Commercial planning:** dealer fee $375 on qualified close; shop fee $275 on recorded acceptance per current planning documents; operator amount $110 carried forward but payout trigger/eligibility/ledger remain unresolved; owner cash incentive is excluded. No live payment or payout logic until its release and contract gates pass.
- **Claims discipline:** no “legally conclusive,” “tamper-proof,” automatic admissibility, universal sub-centimeter accuracy, validated physics/AI verdict, guaranteed financial outcome, or zero-liability claims. Integrity, provenance, authenticity, reliability and sufficiency remain distinct.
- **Execution rule:** implement working product slices; tests verify functionality. Report exact commit, tests, pass/fail, incomplete items, deployment and operational status. Never equate a green CI run with field qualification, acceptance or deployment.
## Product and evidence invariants

- Canonical repository: `C2C-Connect/claim2car-connect`; `main` is the product source of truth.
- Gavel new-case capture protocol: frozen `claims2car-12-v1`; 16-v1/16-v2 remain historical/readback compatibility only.
- Preserve original evidence bytes; server-side digests and chains prove byte consistency/linkage, not scene authenticity.
- PostgreSQL 16 + PostGIS is the authoritative persistence target.
- Consent must be server-enforced and bound to exact disclosure, protocol, purpose, and document scope.
- Browser queue tombstones do not prove deletion from disconnected devices, backups/PITR, replicas, derivatives, or third-party copies.
- Human review remains authoritative. Do not claim images alone prove fault, severity, hidden damage, safety, or repair outcomes.
- No live dispatch or payment activation without separate authorization and completed gates.

## Remaining execution order

1. Bind server consent to exact disclosure version, protocol, purpose, and document scope.
2. Prove backup, restore, and deletion reconciliation.
3. Consolidate operator/reviewer UI; bring report functionality into the canonical root application.
4. Qualify the founder's 11-inch M5 iPad Pro, 512GB, on the full workflow.
5. Deploy integrated staging through the guarded OCI architecture, including a separately supervised deletion worker.
6. Execute controlled M1 acceptance with retained artifacts.

The deletion-worker source implementation and synthetic verification are complete; its staging deployment and supervision remain part of the integrated-staging step. The [Tangible Execution Charter](docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md) defines each step's exit criteria and hard boundaries.

## Authoritative references

- [Founder Decision Register](docs/FOUNDER_DECISIONS_2026-12-01.md) — binding product, commercial, device, and protocol decisions.
- [Project Governance](docs/GOVERNANCE.md) — authority, change control, and security invariants.
- [Acceptance Matrix](docs/acceptance/ACCEPTANCE_MATRIX.md) — gates and evidence.
- [OCI Integrated Staging Runbook](docs/deployment/oci-integrated-staging.md) — guarded staging target; not evidence of a deployment.
- [Legal Review Register](docs/LEGAL_REVIEW.md) — external-claim and publication boundaries.
- [Forensic Substantiation Specification](docs/forensics/COMPLETE_FORENSIC_SUBSTANTIATION_SPEC.md) — requirements/reference, not implementation proof.

Dated audits, prior handoffs, early progress markers, and old milestone documents are retained for traceability. They are historical snapshots, not current product status or execution instructions.
