# Founder Decision Register — 1 December 2026

**Status:** Active and binding  
**Owner:** Founder  
**Effective date:** 2026-12-01  
**Scope:** Commercial model, operator compensation, capture-device policy, capture-protocol baseline, and execution authority.

This register records the founder's current decisions. It supersedes conflicting values and unresolved-decision language in earlier plans, governance files, README checkpoints, specifications, prototypes, and historical PR descriptions. Historical records may retain their original wording when clearly labeled as historical; they must not be treated as current product requirements.

## 1. Commercial model

| Party / event | Current rule |
|---|---|
| Dealer | Flat **$375** per accepted and delivered lead. |
| Repair shop | Flat **$275** per accepted and delivered lead. |
| Towing operation | Claim2Car pays **$100 total** for the completed towing operation: **$50 to the tow-truck driver** and **$50 to the tow company**. |
| Tow-company payment method | The tow company/operator must keep a valid payment method on file under the **Pay to Play** model. |
| Pay to Play charge trigger | Charge the stored payment method when the vehicle is delivered to its destination. |

A lead being created, offered, viewed, or accepted in a UI is not by itself proof of delivery or payment. Record the relevant delivery event, provider result, obligation, charge, payout, and reconciliation as distinct states. A provider API response or local obligation record must not be represented as settled funds without the corresponding provider confirmation and reconciliation evidence.

## 2. Accident-involved person compensation

**Permanently prohibited.** No payment, gift card, referral reward, cash incentive, rebate, or other compensation may be offered or paid to an accident-involved vehicle owner, driver, claimant, or other accident participant for consent, evidence capture, lead creation, referral, or participation. The historical $80 proposal is prohibited and must not be revived under another label or payment path.

This prohibition does not prohibit the separately defined $50 tow-truck-driver compensation for completed towing work. The tow driver is compensated as part of the towing operation, not as an accident-involved participant.

## 3. Capture device policy

- Use standardized, **company-issued 11-inch iPad Pro devices with LiDAR** for operator capture.
- **BYOD is prohibited.** Personal phones, personal tablets, and other operator-owned devices are not an approved capture path.
- Rollout is controlled through company-issued devices and managed enrollment. Do not treat a device as qualified merely because its marketing specifications list LiDAR.
- Record hardware model, OS version, camera/sensor capabilities, and device-management identity only from trustworthy device or management sources. Do not invent fallback values such as a model generation or OS version when the device does not report them.
- LiDAR-derived measurements remain out of M1 decision authority until separately calibrated, qualified, and accepted.

## 4. Capture-protocol baseline

- The current frozen Gavel capture baseline is **claims2car-12-v1**.
- Do not silently substitute a 16-point protocol, alter slot order, relabel historical evidence, or reinterpret an existing session.
- Any future 16-point protocol requires a separately approved, immutable protocol version, explicit disclosure and workflow changes, cross-layer contract parity, and device/operator qualification before use.
- Historical 16-v1 and 16-v2 implementations may remain in the repository for audit and compatibility. Their presence does not authorize them as the active default for new Gavel sessions.
- The exact 12-v1 slot contract must be identical across the backend, API registry, integrated workbench, frontend controllers, manifest builder, and reviewer path. PR #206 has implemented this parity and made 12-v1 the default for new Gavel claim cases. Historical 16-v1/16-v2 remain immutable/readable but are disabled for new Gavel claim cases.

## 5. Evidence and decision authority

- Human review remains the authority for consequential damage findings and disposition.
- Fee-based ranking remains disabled pending legal and governance review.
- Integrity hashes establish byte consistency, not truth of scene, identity, provenance, or legal admissibility.
- Do not claim automatic total-loss, fraud, causation, structural-safety, or roadworthiness decisions from unvalidated models or scores.
- Preserve the distinction between acquisition, measurement, inference, and decision.

## 6. Execution and release boundaries

The founder has granted standing authorization for engineering work to be implemented, committed, merged, and deployed without routine per-change approval. Work must still be performed through isolated branches, tests, exact-revision verification, and evidence-based release reporting.

This authorization does not make an unconfigured environment deployable, establish partner/legal permissions, supply missing provider credentials, qualify a physical device, or validate real-world performance. Do not use real participant evidence or activate live money movement or dispatch until the corresponding operational, security, privacy, legal, and partner prerequisites are actually satisfied. Continue independently on all work that does not depend on those gates.

## 7. Implementation status after PR #206

The current implementation checkpoint is main SHA `e7cf343a77a749fec57bdca8357181fd6b25a158`. PR #206 merged the frozen Gavel protocol convergence and passed all 17 exact-head CI checks.

1. **Protocol default:** new Gavel claim cases default to `claims2car-12-v1`. The API and PostgreSQL authority function reject new 16-v1/16-v2 Gavel claim cases.
2. **Cross-layer contract:** backend, API registry, integrated workbench, guided workflow, operator controller, manifest builder, localization adapter and reviewer path use the same 12-v1 slot IDs/order.
3. **Historical compatibility:** existing 16-v1/16-v2 sessions retain their original protocol identity and remain readable. No historical evidence is relabelled.
4. **Device provenance:** invented iPad model/OS fallback values have been removed from the operator controller. Missing device/MDM metadata remains absent until reported by a trustworthy source.
5. **Verification:** PR #206 exact-head checks passed 17/17. Full suite: 1,098 passed, 7 deselected, 41 warnings, 229 subtests. Database authority: 420/420 counted tests and DB-01–DB-14 14/14 PASS in synthetic isolated PostgreSQL.
6. **Remaining release boundary:** Gavel M1 remains **NOT ACCEPTED**. Device/MDM qualification, physical roadside validation, full consent/evidence recovery, backup/restore, offline-device acknowledgements, and persistent integrated staging remain open. No real-participant evidence, live dispatch, or live money movement is authorized by these CI results.

The above verification is code/test evidence only. It does not establish legal admissibility, field performance, device qualification, partner authorization, deployment, or commercial activation.

## 8. Precedence

For the decisions in this register, this 2026-12-01 owner register takes precedence over older plans and conflicting repository documentation. The M1 acceptance matrix and technical contracts continue to define required evidence and tests, except where they conflict with the owner's current decisions above. Record future changes here and in the relevant decision/acceptance documents.
