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
