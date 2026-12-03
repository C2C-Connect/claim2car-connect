# Claim2Car Connect

**Working product mandate:** build a functioning, recoverable, demonstrable product. No vaporware, house-of-cards integrations, placeholders presented as features, or status-only deliverables.

## Current execution authority — 2 December 2026

- **Execution charter:** [Tangible Execution Charter & Thread Handoff](docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md)
- **Current verified status:** [Execution Status](docs/EXECUTION_STATUS.md)
- **Active engineering milestone:** **Gavel M1 Recovery & Field Qualification**
- **Current main:** `b0f3ec4795cb41010094826351e4d3ef40dab170`
- **Product-code baseline:** `f56e74c767e4290ba31bf80506c49a201298c0a8` (PR #208; PR #209 is documentation-only)
- **Overall M1 disposition:** **NOT ACCEPTED**
- **Current implementation increment:** [PR #210 — tenant-scoped consent deletion worker](https://github.com/C2C-Connect/claim2car-connect/pull/210), draft and not yet verified. Its latest inspected head `62185f02b476135bbda90dedb137f04329363886` has failing database-authority, full-suite, and legacy database workflow results. Fix exact-head failures before merge.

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

## Active execution order

1. Verify and complete the deletion worker (PR #210).
2. Bind server consent to disclosure/protocol/document scope.
3. Prove backup, restore, and deletion reconciliation.
4. Consolidate operator/reviewer UI; bring report functionality into the canonical root application.
5. Qualify the founder's 11-inch M5 iPad Pro, 512GB, on the full workflow.
6. Deploy integrated staging through the guarded OCI architecture.
7. Execute controlled M1 acceptance with retained artifacts.

The [Tangible Execution Charter](docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md) defines each step's exit criteria and hard boundaries.

## Authoritative references

- [Founder Decision Register](docs/FOUNDER_DECISIONS_2026-12-01.md) — binding product, commercial, device, and protocol decisions.
- [Project Governance](docs/GOVERNANCE.md) — authority, change control, and security invariants.
- [Acceptance Matrix](docs/acceptance/ACCEPTANCE_MATRIX.md) — gates and evidence.
- [OCI Integrated Staging Runbook](docs/deployment/oci-integrated-staging.md) — guarded staging target; not evidence of a deployment.
- [Legal Review Register](docs/LEGAL_REVIEW.md) — external-claim and publication boundaries.
- [Forensic Substantiation Specification](docs/forensics/COMPLETE_FORENSIC_SUBSTANTIATION_SPEC.md) — requirements/reference, not implementation proof.

Dated audits, prior handoffs, early progress markers, and old milestone documents are retained for traceability. They are historical snapshots, not current product status or execution instructions.
