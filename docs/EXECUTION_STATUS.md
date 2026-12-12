# Claim2Car Execution Status — 12 December 2026

**Canonical repository:** `C2C-Connect/claim2car-connect`  
**Canonical branch:** `main`  
**Verified main baseline:** `82a9f40850ade13f1b7a72ee9583421b4a8dadf0`  
**Overall Gavel M1:** **NOT ACCEPTED**  
**Pilot authorization:** **RED**

This document separates merged implementation, automated verification, deployed operation, physical-device qualification, and formal acceptance. These are distinct states and must not be conflated.

## Verified mainline implementation

The following increments are merged on the verified main baseline:

- **PR #220 — VIN validation and NHTSA vPIC enrichment.** VIN validation and asynchronous enrichment are implemented; capture is not gated on enrichment.
- **PR #222 — 12-v1 session manifest and sealing path.** Session manifest/sealing, consent binding, and reviewer-path implementation are present.
- **PR #224 — iPad/Safari PWA shell.** The browser application foundation is present; this is not proof of qualification on the physical M5 iPad.
- **PR #239 — DARCI mechanics v2 provenance result contract.** Provenance-bearing result envelopes are merged; this does not validate field measurements or confer adjudication authority.
- **PR #242 — high-assurance image-quality gate.** The high-assurance gate implementation is merged; synthetic verification is not physical camera qualification.
- **PR #243 — sequential SHA-256 artifact chain and master-session seal.** Sequential artifact chaining and deterministic session sealing are merged. This is tamper evidence relative to the trusted server journal, not camera authenticity, trusted timestamping, or external notarization.

The frozen new-case capture protocol remains `claims2car-12-v1`. Historical protocols remain compatibility paths; they do not replace the M1 default.

## Exact-main automated verification

For main commit `82a9f40850ade13f1b7a72ee9583421b4a8dadf0`, the latest inspected push-triggered Actions snapshot contained **13 completed workflow runs, all successful**, including:

- Full test suite
- Database authority cutover verification
- Legacy database component verification
- Browser IndexedDB evidence queue verification
- Offline guided capture workflow tests
- Integrated runtime container smoke
- Frontend VIN and transport verification
- Controlled demonstration (synthetic)

This is exact-main automated evidence only. It does not establish a persistent staging deployment, a complete retained operational journey, physical-device qualification, or M1 acceptance.

## Staging runner scope — important acceptance boundary

`scripts/oci_staging_capture_acceptance.py` is a synthetic, loopback-only API acceptance runner. It creates a synthetic case, uploads deterministic synthetic originals for all twelve `claims2car-12-v1` slots directly over HTTP, seals and checks the manifest, retrieves and hashes originals as a reviewer, records an attributable `NOTE_ONLY` decision, restarts the application container, repeats retrieval checks, verifies tamper rejection, and withdraws consent to verify deletion of the synthetic originals.

**It does not exercise the browser's encrypted IndexedDB queue, airplane-mode capture, or reconnect synchronization.** Those behaviors have separate automated browser/queue test lanes, but they must also be exercised against the deployed staging revision before the operational offline/sync requirement can be accepted. Do not treat a PASS from the API runner as proof of offline-device recovery or physical iPad qualification.

## Open pull requests — do not count as installed

- **PR #244 — high-assurance quality gate on the controlled demonstration path:** open; not merged. Its synthetic demonstration path is not field or physical-device qualification.
- **PR #245 — provenance-bound residual-crush measurement v1:** open; not merged. The inspected exact-head Actions run has a failed Full test suite workflow while the other inspected workflows succeeded. This component remains outside M1 acceptance and does not claim metric eligibility; physical M5 calibration and independent qualification remain absent.
- Other open feature and synchronization PRs are not part of the M1 acceptance claim unless explicitly brought into the M1 dependency path and verified.

## M1 acceptance evidence

The repository's `docs/acceptance/M1_ACCEPTANCE_EVIDENCE_REGISTER.md` currently lists **26 acceptance requirements**, all OPEN, with evidence locations and verification dates still TBD.

The requirements cover:

1. Authenticated operator and case/session lifecycle.
2. Consent binding, refusal, VIN provenance, and withdrawal.
3. Complete 12-v1 capture, original-byte preservation, manifest generation, and seal.
4. Offline capture, IndexedDB persistence, reconnect sync, duplicate protection, tamper rejection, and tenant isolation.
5. Reviewer authorization, original evidence retrieval, attributable decision, and artifact generation.
6. OCI deployment, restart recovery, backup/restore, and deletion reconciliation.

No requirement may be marked Accepted without retained objective evidence. A passing CI run or synthetic demonstration is not a substitute.

## Remaining M1 work — operational proof, not feature expansion

The critical path is now to prove the existing evidence spine in a persistent environment:

1. **Publish an immutable integrated ARM64 application image to OCIR.** Retain the image digest and build provenance.
2. **Provision and apply private OCI staging infrastructure** only after the configured environment, network exposure, capacity/quota, and cost have been reviewed. Infrastructure code and a successful plan are not an applied deployment.
3. **Deploy the digest-pinned image** with persistent PostgreSQL 16/PostGIS and evidence storage. Verify service health and storage attachment.
4. **Execute and retain the complete 12-v1 operational journey:** authorized operator, server-bound consent, all required capture slots, original-byte registration, offline queue and reconnect synchronization, server verification/seal, app restart, independent reviewer retrieval, byte/hash match, and attributable reviewer decision.
5. **Prove recovery and lifecycle controls:** restart persistence, backup and restore, tenant isolation, consent withdrawal, and deletion reconciliation.
6. **Qualify the physical M5 iPad** for Safari installation, camera capture, offline behavior, synchronization, restart, and reviewer handoff.
7. **Populate every applicable AE register row with retained evidence**, then complete witnessed acceptance and Founder sign-off.

Do not represent a staging deployment, device qualification, or acceptance as complete until the corresponding evidence exists.

## Scope and authority boundaries

- No live dispatch, payment, payout activation, or automated fault/total-loss determination is authorized by this status.
- Physics outputs remain advisory and separately governed. No unvalidated calculation becomes a verdict or commercial routing authority.
- Original evidence bytes remain authoritative; derived OCR, image descriptors, and measurement outputs must not overwrite originals.
- Consent and withdrawal controls remain server-enforced requirements.
- No physical M5 calibration or field measurement qualification is claimed here.

## Current conclusion

**The software foundation is materially implemented and exact-main CI is green. M1 is still NOT ACCEPTED because persistent deployment, retained end-to-end operational proof, recovery evidence, physical-device qualification, and completed acceptance records are not yet demonstrated.**

The next milestone is not another broad feature. It is the first retained, restart-surviving 12-v1 evidence journey in persistent staging.
