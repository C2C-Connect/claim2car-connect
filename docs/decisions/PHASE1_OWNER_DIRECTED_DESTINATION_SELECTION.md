# Phase 1 owner-directed destination selection

**Status:** Founder-approved product scope; implementation in progress  
**Effective:** 8 December 2026  
**Applies to:** Gavel roadside intake and San Antonio Phase 1 pilot

This document records the founder's explicit scope change. It supersedes older Phase 1 exclusions of repair-shop destination paths, dealership destination paths, and owner destination selection. It does not authorize live dispatch, partner lead delivery, payment collection, or payment settlement.

## 1. Scene workflow

1. The tow operator completes the Gavel intake and the frozen `claims2car-12-v1` evidence-capture workflow at the scene.
2. After intake is complete, an authorized assessment produces a **preliminary routing category** with a recorded confidence, assessment version, evidence references, limitations, and accountable actor.
3. If the authorized assessment classifies the vehicle as **likely total loss**, the owner-facing directory presents verified, participating dealerships.
4. If the authorized assessment classifies the vehicle as **likely repairable**, the owner-facing directory presents verified, participating repair shops.
5. **Tow to home** is always presented as an owner choice, regardless of assessment category.
6. The operator hands the company iPad to the accident-involved owner or other authorized vehicle decision-maker. The owner—not the operator—makes the destination choice at the scene.
7. Before the platform records a completed selection, the owner must affirmatively acknowledge the current, versioned platform terms and disclosures and select one destination.
8. The platform records the actor, incident/claim/session, vehicle reference, assessment reference and version, selected destination, partner identity when applicable, exact terms version and digest, affirmative acceptance, timestamp, and available location evidence.
9. Selection, tow authorization, repair authorization, partner acceptance, dispatch, delivery, lead delivery, and financial settlement remain distinct states and records.

## 2. Preliminary assessment boundary

The routing category controls which partner directory category is shown; it is not a final total-loss adjudication, repairability guarantee, safety determination, repair estimate, insurer decision, or legal authorization. A reviewer-authorized, confidence-qualified classification must be grounded in recorded evidence and disclose uncertainty and limitations. If the assessment is missing, stale, unsupported, or indeterminate, the platform must not guess: present only the always-available Tow to home option and an explicit unavailable/needs-review state for partner directories.

A raw physics or vision score, threshold, or model output is not sufficient by itself to create a total-loss or repairability decision. The authorized assessment process and its provenance must be explicit.

## 3. Owner autonomy and operator separation

- The operator's capture workspace contains no destination selection, partner recommendation, paid placement, ranking control, or destination preselection.
- The operator may hand over the device but may not select, recommend, rank, or influence a destination.
- The owner-facing view must not expose operator controls.
- Partner ordering must be neutral and explainable (for example, distance then name); paid ranking is disabled.
- The owner may choose any displayed participating partner or Tow to home. A preliminary category does not compel a destination.

## 4. Terms, consent, and authorizations

Platform terms acceptance is a separate, explicit, version-bound event. It must not be represented as or substituted for:
- legal tow authorization or consent to tow;
- repair authorization or permission to perform work;
- evidence-capture consent or consent to process unrelated personal documents;
- insurer/claim assignment, waiver, or surrender of owner rights.

Declining platform participation must not change the towing treatment or the owner's lawful choices. The UI must explain the effect of the platform terms before the owner accepts. No destination selection is complete without the affirmative owner action and server-persisted acknowledgment.

## 5. Directory integrity

Only real, verified, active, participating dealerships and repair shops may be displayed. No synthetic/demo partner, invented address, placeholder listing, or unverified partner is eligible for a live owner directory. Each partner record requires a verified identity, category, service location, active participation status, and verification provenance. If no eligible partner exists, show a truthful empty state; never fabricate options.

## 6. Data and lifecycle requirements

- Partner directory records are tenant-scoped and server-authorized.
- Assessment category, confidence, evidence references, limitations, model/rule version, reviewer actor, and recorded time are immutable once used by a destination selection.
- Destination selection is append-only and idempotent; replaying the same request returns the original result, while a changed payload under the same idempotency key conflicts.
- Owner identity must be bound to the incident by the existing owner-consent/claim-owner binding process; the browser cannot assert an owner identity.
- A home address is sensitive personal information. It must be encrypted at rest, purpose-limited, and unavailable to partners or operators except where an explicitly authorized downstream tow workflow requires it. Do not place a plaintext home address in the append-only event journal.
- Selection does not itself authorize partner disclosure, dispatch, or payment. Those require their own explicit, separately governed states and release gates.

## 7. Explicit non-goals for this increment

This scope change does not authorize:
- live dispatch or automated tow assignment;
- partner lead transmission or disclosure of owner data;
- live payment, charging, payout, or settlement;
- paid partner ranking;
- automatic total-loss, repairability, fault, causation, structural-safety, or roadworthiness adjudication;
- bypassing M1 staging, device qualification, privacy, or acceptance gates.

## 8. Acceptance evidence for the component

The owner-directed destination-selection component is not complete until the canonical integrated application demonstrates, against persistent PostgreSQL authority:

1. A sealed, completed Gavel intake is the prerequisite.
2. A reviewer-authorized, confidence-qualified assessment determines the visible partner category; no assessment or indeterminate assessment never guesses.
3. The eligible directory contains only verified active participating partners; inactive, unverified, wrong-category, and cross-tenant records are excluded.
4. Tow to home is always visible.
5. Operator identity cannot read or mutate owner selection.
6. An owner-bound identity can view the choices and make exactly one attributable selection.
7. Current terms version and digest are presented and affirmative acceptance is required server-side.
8. Stale terms, missing acceptance, wrong owner, cross-tenant access, replay conflict, invalid partner/category, and incomplete intake are rejected.
9. Selection is append-only and linked to the assessment and incident; tow authorization, partner acceptance, dispatch, delivery, and payment remain separate.
10. Home-address data is encrypted at rest and excluded from journals, logs, and ordinary partner directory responses.
11. The actual iPad scene handoff works without exposing destination controls to the operator.
12. No live dispatch, partner transmission, or payment occurs as a side effect of selection.

Passing automated tests alone does not establish deployment, field qualification, or overall M1 acceptance.
