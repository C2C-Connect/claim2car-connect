> **CURRENT EXECUTION OVERRIDE — 3 December 2026:** Follow the [Tangible Execution Charter](../TANGIBLE_EXECUTION_CHARTER_2026-12-02.md) and [Execution Status](../EXECUTION_STATUS.md). PR #210's deletion-worker source implementation is merged and synthetic-tested; the worker is not deployed or supervised. The remaining order is server-enforced consent/disclosure binding → backup/recovery → UI consolidation → M5 iPad qualification → guarded OCI integrated staging (including supervised worker deployment) → controlled M1 acceptance. M1 is **NOT ACCEPTED**. This checklist is a gate definition, not evidence that a gate has passed.

# Claim2Car Persistent Staging and Rollout Go/No-Go

**Historical priority note (2026-11-23; superseded):** See the current execution charter above.


**Scope:** integrated persistent staging first; supervised field pilot and commercial production are separate later decisions. This checklist operationalizes the nine release gates in the CTO Master Execution Plan. It does not award acceptance automatically.

## Candidate and integration strategy

- [ ] Freeze one exact candidate commit SHA and record its parent/base, build revision, PRs, and artifact digests.
- [ ] Inventory the complete diff against `main`; identify migrations, API/schema changes, security boundaries, feature flags, and rollback implications.
- [ ] Obtain independent review of each mergeable increment. A self-authored check or green CI run is not an independent review.
- [ ] Require current-head CI for the exact candidate SHA. Reject stale checks, missing required lanes, and unexplained skips.
- [ ] Inspect job- and step-level conclusions. In particular, distinguish provider-neutral restricted-container verification from actual OCI integrated deployment.
- [ ] Preserve a rollback point and document the migration/data-compatibility strategy before any persistent environment is changed.

### PR #29 / PR #31 scope decision

At the audit baseline, PR #29 represented 224 commits and 93 changed files ahead of `main`. That is too broad to treat as one low-risk production merge. PR #31 was a 20-commit, 13-file Slice 2 increment, but it is stacked on PR #29's implementation branch rather than based on `main`. The stack is useful for review isolation; it is not yet a sequence of independently mergeable mainline releases.

**Required strategy:** inventory PR #29's 93-file diff and partition it into dependency-ordered, independently reviewable slices. For each slice, create or retarget a branch based on the latest accepted mainline SHA, carry only that slice's changes, run its own CI and review, and merge in dependency order. Keep PR #31's workbench increment attached to the prerequisite runtime/API/security changes it actually depends on. Do not merge the 224-commit branch wholesale merely because its checks pass.

Suggested dependency order:
1. Governance, commercial prohibitions, route/security controls, runtime topology and architecture decisions.
2. Database authority/migrations, tenant-scoped capture persistence, evidence lifecycle and API contracts.
3. Operator/reviewer workbench and capture protocol version binding.
4. Persistent integrated staging, operational observability, backup/restore and recovery.
5. Qualified-device and roadside field validation, legal/partner approval and supervised pilot.
6. Marketplace, dispatch, carrier, Square settlement and other commercial workflows only after their prerequisites and separate authorization.

This is a dependency plan, not a claim that all listed slices are already implemented or accepted.

## Gate A — Governance and commercial rules

- [ ] Dealer fee is $375 per accepted/delivered dealer lead; the obligation is not created merely by packet receipt or expression of interest.
- [ ] Repair-shop fee is $275 per accepted/delivered repair-shop lead.
- [ ] Towing-operation compensation is $100 total per completed tow, split $50 driver / $50 tow company; Pay to Play charge occurs upon vehicle delivery to destination.
- [ ] No cash, gift card, referral reward or other compensation is offered to an accident-involved participant.
- [ ] Internal obligations, provider charge confirmation, driver/company allocation, settlement and reconciliation are separately evidenced; no live payment, dispatch, external distribution or consequential AI behavior is enabled by a synthetic demo or CI result.
- [ ] Legal/public product claims match the actual implementation and evidence.

**Current known controls:** the approved policy is $375/$275 per accepted-and-delivered lead, $100 total towing-operation compensation split $50/$50, and Pay to Play charged at destination delivery; individual accident-participant incentives are prohibited. Automated ledger/provider execution and live partner workflows remain unproven.

## Gate B — Security, identity, tenant authority and evidence integrity

- [ ] Server derives actor, tenant, and role authority; no client-supplied tenant/role is trusted.
- [ ] PostgreSQL RLS/forced policies, role grants, internal service auth, and cross-tenant denial are verified against the exact candidate.
- [ ] Owner identity proofing/invitation and distinct consent credential lifecycle are implemented for the intended staging/pilot scope.
- [ ] Original bytes, manifest sealing, hashes, reviewer retrieval, tamper detection, consent withdrawal and deletion are tested end-to-end.
- [ ] Secrets are stored in the environment secret manager; raw tokens are never committed or embedded in runtime JSON.
- [ ] Route exposure and private ingress are verified from outside the service boundary.

**Current known blocker:** owner authentication/invitation and identity proofing remain incomplete; owner actor credentials are provisioned out-of-band.

## Gate C — Operator and reviewer product experience

- [x] Canonical protocol registry defines `claims2car-16-v1` as the enabled default and `claims2car-12-v1` as an explicit selectable legacy alternative.
- [x] Exact 16-v1 slot IDs/order and descriptions are owner-approved in `contracts/shot-list-16-v1.json`.
- [x] Protocol version is bound to each capture session and immutable manifest; historical 12-v1 sessions retain their original identity.
- [x] Browser/controller/API/backend contract parity is covered by protocol-specific tests for both versions.
- [ ] Real-device Safari/iPad qualification and roadside field validation remain outstanding.
- [ ] Roadside pause, unsafe-slot skip, scene abort, interruption recovery and sync are validated on supported physical devices.
- [ ] An authorized operator completes capture with consent and original-byte evidence; an independent reviewer retrieves it and records an attributable decision.

**Implementation and acceptance status:** PR #41 merged the owner-approved 16-v1 contract and cross-layer implementation. PR #47 merged migration 0019, binding registered manifest roots to the owning session protocol, at main commit `f3ba5b28eede44eff5fef70a6b5fda8b4358757f`. Its current-head CI passed 13/13 workflow types; the post-adoption database acceptance run awarded DB-01–DB-14 **14/14 PASS**, with overall database acceptance `ACCEPTED`. Independent review was explicitly waived by the owner for C2C-DB-AC-001 v1.0 and was NOT performed. The 16-v1 contract is the approved new-session default; 12-v1 remains the explicit historical/legacy alternative. Slots 00–07 alone may feed crush-physics geometry; slots 08–15 are evidence-only for that analysis path.

**Remaining product validation:** Safari/iPad/physical-device qualification, roadside interruption/recovery testing, and field validation remain outstanding. Database acceptance does not award those product or deployment gates.

## Gate D — Persistent data, storage, retention and recovery

- [ ] Dedicated PostgreSQL staging database exists with separate migration and runtime actor roles/DSNs.
- [ ] Authority migrations apply in order, rerun idempotently, and have a documented rollback/forward-repair plan.
- [ ] Persistent evidence storage is attached to the integrated service at the configured mount and survives container replacement/restart.
- [ ] Encryption, access controls, retention, consent withdrawal/deletion and object integrity are verified.
- [ ] Backup and restore are rehearsed; recovery point/time objectives and evidence reconciliation are recorded.
- [ ] Synthetic end-to-end capture, restart, reviewer retrieval, tamper rejection and deletion are repeated against the persistent staging services.

**Current known blocker:** no provisioned/verified OCI PostgreSQL/PostGIS database or evidence volume, encryption, or backup/restore evidence. The existing OCI MySQL DB System is not used for the application authority database.

## Gate E — Exact OCI integrated staging deployment

- [ ] OCI compute instance is identified in the existing private VCN/subnet, with no public IP by default and an approved Bastion/VPN administration path.
- [ ] PostgreSQL 16 with PostGIS is provisioned as the authority database; the existing MySQL DB System is not used for application data.
- [ ] Separate persistent storage is attached for PostgreSQL data and original evidence; the evidence volume is mounted at `/var/lib/claim2car/evidence` and writable by UID 10001.
- [ ] OCI Vault or another approved secret manager holds database credentials, runtime tokens, VIN pepper, internal service token, and registry credentials; no secrets are committed.
- [ ] An OCIR repository and pinned integrated image are available; deployment is bound to the approved `main` SHA.
- [ ] Private ingress, TLS, DNS, health checks, security-list rules, and one-replica filesystem-storage constraints are verified.
- [ ] Authority migrations succeed and the deployed `/health/build` reports the exact candidate SHA and integrated runtime mode.
- [ ] Post-deployment route/auth checks, evidence write/read, restart persistence, reviewer retrieval, negative tenant tests, backup and restore pass.
- [ ] Deployment record includes OCI resource identity (stored outside public source), timestamp, SHA, migration ledger, smoke results, logs, backup/restore evidence, and rollback reference.

**Critical distinction:** the provider-neutral restricted-container CI is not an integrated deployment. OCI provisioning and private deployment automation are implemented in the repository (state-bucket bootstrap, plan/apply, immutable image publication, network audit, and private Run Command deployment), but no OCI compute instance, PostgreSQL/PostGIS service, evidence volume, backup/restore rehearsal, or successful integrated deployment is currently evidenced. The integrated `/health/ready` probe fails closed unless PostgreSQL is healthy and the evidence root is writable; `C2C_REQUIRE_PERSISTENT_EVIDENCE_MOUNT=true` additionally requires the exact evidence root to appear as a mount point in `/proc/self/mountinfo`. The implementation of a deployment workflow is not proof it has been executed.

## Gate F — Operations and support

- [ ] Named staging/pilot owner, on-call contact, escalation path and incident commander.
- [ ] Monitoring/alerts for API health, database availability, storage capacity, upload failures, queue age, authorization denials and integrity failures.
- [ ] Runbooks for outage, lost device, interrupted upload, duplicate claim, suspected tampering, consent withdrawal and data deletion.
- [ ] Operator/reviewer training, access revocation, audit review and support hours.
- [ ] Stop conditions and safe scene-abort procedure are rehearsed.

## Gate G — Legal and partner approvals

- [ ] Counsel approves disclosures, consent, retention/deletion, privacy notices and incident-intake scope.
- [ ] Incident-intake supplemental disclosure is approved before the feature is enabled.
- [ ] Dealer, repair-shop, carrier and other partner agreements cover exact data flows, fees, responsibilities and liability.
- [ ] Data-sharing and external distribution are disabled until the relevant agreement and approval exist.

**Current known blocker:** supplemental incident disclosure remains pending legal review; incident intake remains disabled by default.

## Gate H — Measurement and validation limits

- [ ] Capture-quality thresholds are calibrated on representative real-world evidence.
- [ ] Vision/physics/model accuracy, limitations, confidence and human-review boundaries are validated and documented.
- [ ] No advisory model output is represented as a final claim, safety, repair, liability or payment decision.
- [ ] Field/device tests record device/browser/OS, network conditions, failures, retries and evidence integrity.
- [ ] Unvalidated production weights or external data dependencies are not described as qualified.

## Gate I — Commercial activation (separate approval)

- [ ] Square sandbox flow is tested first: checkout/authorization, webhook signature, idempotency, refunds/voids, reconciliation and ledger posting.
- [ ] Live Square credentials are held only in the secret manager and supplied through the approved secure channel; never paste them into source or logs.
- [ ] Live settlement requires a separate explicit founder approval after legal, partner, ledger and operational gates pass.
- [ ] Dispatch and external carrier/partner distribution remain disabled until assignment, consent, location-sharing, cancellation, safety and audit controls are accepted.
- [ ] No accident-participant cash incentive. Current owner-approved commercial terms are dealer $375 and repair shop $275 per accepted/delivered lead, and $100 total towing-operation compensation split $50 driver / $50 tow company. Payment execution remains separately gated.

## Decision record

A release decision must record each gate as **PASS / FAIL / NOT RUN / NOT APPLICABLE**, with evidence URL, exact candidate SHA, reviewer/approver, timestamp and rationale. A gate is PASS only when its defined exit criteria and evidence are satisfied. NOT RUN is not PASS. A skipped job is not PASS. A synthetic test is not field acceptance. A workflow success is not deployment acceptance.

**Current disposition from the available evidence:** NO-GO for persistent integrated staging deployment until infrastructure/secrets/DB/storage prerequisites are actually provisioned and verified; NO-GO for real participant/field pilot until protocol, identity, legal, device and operational gates pass; NO-GO for live payments or dispatch until separately authorized. Continue implementation and synthetic verification on isolated branches.
