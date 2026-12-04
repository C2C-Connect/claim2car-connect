> **Implementation/evidence boundary — 2 December 2026:** The [Tangible Execution Charter](TANGIBLE_EXECUTION_CHARTER_2026-12-02.md) governs delivery and proof. This legal/publication register remains the source for external-claim controls; implementation, CI, synthetic tests, or a generated report do not establish counsel approval, field validity, admissibility, or production authorization.

# Claim2Car Claims, Legal Review & Publication Register

**Effective:** 27 November 2026  
**Authority:** Current product calibration and owner-approved M1 boundary.  
**Purpose:** Track external claims and legal/commercial publication approvals. This file is not legal advice or evidence of counsel approval.

## Status vocabulary
- **PROPOSED:** idea or target only.
- **SPECIFIED:** contract/requirement exists.
- **IMPLEMENTED-UNVERIFIED:** code exists; behavior not fully verified.
- **TESTED:** named automated tests passed on an exact commit.
- **VALIDATED:** evaluated against representative evidence/ground truth with documented method and limitations.
- **COUNSEL-REVIEWED:** reviewed by qualified counsel for the stated use and jurisdiction.
- **APPROVED:** explicit authorized approval for the stated audience and use.
- **WITHDRAWN / PROHIBITED:** must not appear as an active product capability or claim.

## 1. Governing claim rules
Every outward-facing numeric, forensic, legal, safety, performance, compliance, AI, valuation, commercial or payment claim must identify: exact wording; audience; owner; source/version; definition/scope; evidence and test method; environment/sample size; results/error rates; limitations/failure modes; independent reviewer; approval date; status. A code path, synthetic test, hash, score, model output or green CI run is not validation.

Use qualified language such as “designed to support,” “intended to preserve,” or “will be evaluated for” until the evidence supports stronger wording.

## 2. Active M1 claims and controls

| Claim / feature | Current status | Publication rule |
|---|---|---|
| Original-byte preservation and SHA-256 verification | Software components implemented/tested; post-merge and operational storage verification remain | State exactly which bytes and verification boundary are covered. Hashes do not prove scene truth, capture time/location, identity or admissibility. |
| Persistent event chain and manifest registration | PR #185 merged; current main is `3ee88aa022efb12a2d428ab31f91721eb41bfbcc`; the combined-status query returned no entries for that exact SHA | Describe as tamper-evident under stated threat model, not immutable or independently notarized. |
| Evidence Measurement and Substantiation Contract v1.0.0 | PR #195 open/draft; exact-head automated contract checks reported green | Contract schema only; no claim of actual camera calibration, LiDAR accuracy, physical metrology or model validation. |
| Frozen Gavel 12-v1 capture protocol | PR #206 aligned the versioned 12-v1 contract/default across active software layers; physical-device/roadside qualification remains open | Describe exact 12-v1 slots, completeness accounting, exceptions and retakes. Historical 16-v1/16-v2 are readback-only; never claim every view is safe or obtainable. |
| Browser offline queue encryption and consent purge | Browser/CI evidence exists; PR #208 adds atomic tenant/session tombstones and a client-reported purge acknowledgement. No WORM/secure enclave or field qualification | Do not call IndexedDB immutable or physically tamper-proof; a browser report is not proof of deletion on other devices, profiles or backups. |
| Consent withdrawal and inactive-session purge | PR #196 is merged with durable original-artifact deletion intent/receipts; PR #201 adds report-carrier deletion; PR #208 adds browser-scoped local purge reporting. Server retry/alerting, derivatives, backup/PITR, other offline devices and legal holds remain open | Do not promise global/immediate deletion across derivatives, backups and offline devices. The PR #208 event is client-reported, not device attestation. |
| Human review | Controlled software workflow exists; field/operational acceptance pending | State reviewer scope and evidence available; do not imply expert certification unless actually performed. |

## 3. AI, physics, measurement and vehicle claims

| Claim / feature | Status | Required evidence before stronger claim |
|---|---|---|
| YOLO/SAM2/depth ensemble | Research/adapter scope; production weights and accuracy not established | Lawful representative dataset, independent labels, held-out evaluation, per-class metrics, calibration, subgroup analysis, drift and abstention. |
| 55/45 physics/AI consensus | Withdrawn as an unvalidated fixed weighting rule | Replace with separately versioned outputs and a validated evidence-dependent policy. |
| DARCI collision mechanics / CRASH3 | Research only; not M1 authority | Traceable inputs, units, assumptions, sensitivity, uncertainty, vehicle/material applicability and independent validation. |
| LiDAR volumetric crush / sub-centimeter accuracy | Deferred; device qualification and metrology validation absent | Exact device/OS, range/confidence, calibration, reference measurement and independent error study. |
| Acoustic tap / hidden weld fracture | Research-only; no validated diagnostic claim | Calibrated acquisition protocol, controlled reference specimens, qualified ground truth and false-positive/negative analysis. |
| ACV / repair-to-value / total loss | Not source-validated for consequential decisions | Licensed market sources, vehicle applicability, date/geography/comparables, versioned jurisdiction rules and qualified review. |
| OEM/CAPA parts and repair procedures | Current seed catalog is synthetic/test data, not authoritative OEM data | Licensed/source-backed records, vehicle applicability, supersession, effective dates and qualified technician review. |
| Collision causation / roadworthiness / hidden damage | Not established by image capture or current model outputs | Qualified reconstruction/inspection evidence and appropriate professional review; platform must abstain when evidence is insufficient. |

## 4. Legal, evidentiary and privacy review

- FRE 901 / 902(13) / 902(14) references: **pending qualified counsel review**. The platform does not self-certify admissibility. Any certification requires the actual qualified certifier, basis, certificate artifact, notice and procedure.
- Hash chains, Merkle roots, signatures, trusted timestamps and blockchain anchoring are distinct. No “blockchain proof” or independent notarization claim without a real, verified implementation and threat model.
- Consent language, representative authority, data purpose, recipient categories, retention, withdrawal, downstream copies, backup expiry and legal hold require counsel/privacy review before participant evidence or external distribution.
- SMS/email, recipient dossier sharing, location/navigation sharing and carrier delivery require channel- and recipient-specific authorization and legal review.
- Tax eligibility, lender payoff/APR, statutory total-loss thresholds and jurisdictional legal conclusions must not be inferred from VIN or generic fallback rules.

## 5. Commercial and payment rules

| Item | Planning position | Restriction |
|---|---|---|
| Dealer accepted/delivered lead fee | $375 per accepted and delivered dealer lead | Define contract, invoice, collection, refund and dispute semantics; do not infer implementation from the policy. |
| Repair-shop accepted/delivered lead fee | $275 per accepted and delivered repair-shop lead | Define contract, invoice, collection, refund and dispute semantics; do not infer implementation from the policy. |
| Towing-operation compensation | $100 total per completed tow, split $50 to driver and $50 to tow company; Pay to Play charge at destination delivery | Keep the internal obligation, provider charge, driver/company allocations, settlement and reconciliation distinct. Live payment remains unauthorized. |
| Vehicle-owner cash incentive | PROHIBITED / permanently excluded | No owner payout field, UI, API, report or settlement behavior. Historical references may exist only to document the prohibition. |
| Live Square/payment activity | NOT AUTHORIZED | Sandbox is not live readiness. Requires provider approval, ledger/reconciliation, security, legal and separate release authorization. |

## 6. Publication prohibitions until evidence and approval exist

Do not publish claims that Claim2Car:
- makes evidence “legally conclusive,” guarantees admissibility, eliminates liability or makes spoliation arguments unwinnable;
- creates “tamper-proof,” physically immutable or independently notarized evidence merely through hashes or IndexedDB;
- guarantees universal sub-centimeter LiDAR measurement or fixed sensor sample rates on all devices;
- determines hidden structural damage, collision causation, roadworthiness, repairability or total loss autonomously;
- produces validated AI probabilities from uncalibrated confidence scores or majority votes;
- guarantees ACV, tax eligibility, lender terms, settlement outcomes, revenue, margin or operator payouts;
- has deployed integrated staging, accepted field devices, active carrier delivery, live dispatch or production payments when those gates have not passed.

## 7. Approval record
No item is approved merely because it appears in this register. Record the reviewer, jurisdiction, audience, exact wording, source evidence, limitations, date and approval scope when counsel/owner approval is actually obtained.
