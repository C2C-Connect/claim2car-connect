# Claim2Car Connect

**Working product mandate:** build a functioning, recoverable, demonstrable product. No vaporware, house-of-cards integrations, placeholders presented as features, or status-only deliverables.

## Current execution authority — 7 December 2026

- **Canonical repository:** `C2C-Connect/claim2car-connect` — `main` is the only active product line.
- **Current `main` HEAD:** `85a3d5928c17ac4e0f059f753ba3c35d154cc9db` (PR #220 merge — public NHTSA VIN-first intake and canonical VIN retention).
- **Active engineering milestone:** **First Proven Evidence Spine** (one connected transaction).
- **Overall Gavel M1 disposition:** **NOT ACCEPTED**.
- **Execution charter:** [Tangible Execution Charter & Thread Handoff](docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md)
- **Current verified status:** [Execution Status](docs/EXECUTION_STATUS.md)
- **Founder decisions (binding):** [Founder Decision Register](docs/FOUNDER_DECISIONS_2026-12-01.md)

### First Proven Evidence Spine (sole immediate product-delivery milestone)

One connected end-to-end journey on the same persistent incident identifier:

1. Authorized operator authenticates and creates a real session.
2. Bound consent is recorded (server-authoritative: who, what, when, disclosure + protocol + scope).
3. One required original-byte evidence slot is captured offline (claims2car-12-v1).
4. Evidence + metadata synchronize when connectivity returns.
5. Server independently verifies the bytes, recomputes the hash, and seals the record.
6. Application (and server) can be restarted.
7. Authorized reviewer retrieves the original bytes, independently verifies the hash match, and records an attributable decision.

**Evidence of Completion rule:** No artifact, no milestone completion. Independent hash comparison required: SHA256(original bytes) must equal SHA256(retrieved bytes). Client-supplied hashes do not count as proof.

**Status language (strict):** Implemented → Verified → Deployed → Field-qualified → Accepted. These are never interchangeable.

### Product and evidence invariants

- Gavel new-case capture protocol: frozen **claims2car-12-v1**. 16-v1/16-v2 remain historical/readback compatibility only.
- Preserve original evidence bytes. Server-side digests prove byte consistency, not scene authenticity.
- PostgreSQL 16 + PostGIS is the authoritative persistence target.
- Consent must be server-enforced and bound to exact disclosure, protocol, purpose, and document scope.
- Human review remains authoritative for consequential decisions.
- No live dispatch or payment activation without separate authorization and completed gates.
- No owner/participant cash incentives (permanently prohibited).

### Commercial model (Founder Decision Register)

| Party | Rule |
|-------|------|
| Dealer | $375 per accepted and delivered lead |
| Repair shop | $275 per accepted and delivered lead |
| Tow operation | $100 total ($50 driver + $50 company) on completed delivery |

### Device policy

Company-issued 11-inch iPad Pro with LiDAR. BYOD prohibited. Device qualification is required before field use.

### What counts as progress

A plan, specification, mockup, placeholder, synthetic demonstration, green CI badge, branch, PR, commit, or documentation update is not by itself a delivered product capability. Every completion claim must identify the exact repository, branch, commit, changed behavior, exact-head tests and artifacts, failures/limitations, deployment revision/environment, and field/acceptance status separately.

**Tests verify product behavior; they are not the product.**

### Authoritative references

- [Founder Decision Register](docs/FOUNDER_DECISIONS_2026-12-01.md) — binding product, commercial, device, and protocol decisions
- [Tangible Execution Charter](docs/TANGIBLE_EXECUTION_CHARTER_2026-12-02.md)
- [Execution Status](docs/EXECUTION_STATUS.md)
- [Acceptance Matrix](docs/acceptance/ACCEPTANCE_MATRIX.md)
- [Project Governance](docs/GOVERNANCE.md)

Older dated checkpoints, prior “next task” statements, and historical audits are retained for traceability. They are historical snapshots only and are not active instructions where they conflict with the current authority above.
