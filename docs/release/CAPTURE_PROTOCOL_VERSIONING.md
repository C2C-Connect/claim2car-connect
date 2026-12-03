> **Execution update — 2 December 2026:** The frozen new-case protocol remains `claims2car-12-v1`. The next required implementation is server-enforced binding of consent to the exact disclosure version, protocol version, purpose, and document-capture scope. Follow the [Tangible Execution Charter](../TANGIBLE_EXECUTION_CHARTER_2026-12-02.md); this versioning specification does not itself prove consent binding is complete.

# Capture Protocol Versioning and Session Identity

**Current owner decision (2026-12-01):** The frozen Gavel baseline is `claims2car-12-v1`. New Gavel capture must use this version. The earlier 16-v1 default decision recorded in the historical implementation record below is superseded. No 16-point protocol may be used for new Gavel sessions without a new explicit owner-approved version, disclosure and workflow changes, cross-layer contract parity, and device/operator qualification.

**Current implementation status (2026-12-01):** PR #206 is merged. New Gavel claim cases default to `claims2car-12-v1`; backend, API registry, integrated UI, guided-capture/controller, manifest and reviewer paths share the exact 12 slot IDs/order. The API and PostgreSQL authority function reject new 16-v1/16-v2 Gavel claim cases. Historical 16-v1/16-v2 sessions remain readable under their immutable versions. Exact PR-head verification passed 17/17 checks; M1 remains NOT ACCEPTED.

## Historical 16-v1 decision and implementation record (superseded 2026-12-01)

## Historical canonical 16-v1 contract (immutable; not current Gavel default)

The following 16 slots are required in this exact order:

| Order | Slot ID | Evidence purpose |
|---:|---|---|
| 00 | `00_front_exterior` | Front-facing vehicle framing |
| 01 | `01_front_right_exterior` | Front-right 45° quarter view |
| 02 | `02_right_side_exterior` | Right-side profile |
| 03 | `03_rear_right_exterior` | Rear-right 45° quarter view |
| 04 | `04_rear_exterior` | Rear-facing vehicle framing |
| 05 | `05_rear_left_exterior` | Rear-left 45° quarter view |
| 06 | `06_left_side_exterior` | Left-side profile |
| 07 | `07_front_left_exterior` | Front-left 45° quarter view |
| 08 | `08_wheel_front_left` | Front-left wheel assembly |
| 09 | `09_wheel_front_right` | Front-right wheel assembly |
| 10 | `10_wheel_rear_right` | Rear-right wheel assembly |
| 11 | `11_wheel_rear_left` | Rear-left wheel assembly |
| 12 | `12_cabin_front_airbags` | Front cabin/dashboard and visible airbag indicators |
| 13 | `13_instrument_cluster_odometer` | Odometer and warning-light evidence |
| 14 | `14_physical_vin` | Readable physical VIN plate/sticker |
| 15 | `15_license_and_insurance_docs` | Driver's license and insurance-card documentation |

The machine-readable contract and exact descriptions are authoritative. Cross-layer implementations must preserve the same slot IDs and order.

## Interpretation and analysis boundary

- Slots **00–07** are the eight exterior perspectives and are the only 16-v1 slots eligible as inputs to crush-physics geometry.
- Slots **08–15** are wheel, cabin/airbag, odometer, VIN, and document evidence. They must not be treated as crush-physics geometry or used to infer impact-zone geometry.
- A slot's presence proves only that the corresponding evidence item was captured and recorded. It does not, by itself, prove damage, causation, vehicle identity, ownership, coverage, liability, or legal authenticity.
- Preserve original bytes, session/protocol binding, actor/tenant attribution, timestamps, ordered manifest identity, and retry/conflict semantics. A replacement is explicit supersession, not silent mutation.
- Roadside safety takes priority over completing the checklist. Pause, skip, or abort behavior must not delay emergency response, police, traffic control, stabilization, loading, or scene clearance.

## 12-v1 baseline contract (current owner decision; code parity implemented)

The machine-readable contract in `contracts/shot-list.json` defines these 12 slots in exact order:

`vin_ocr`, `doc_ocr`, `front`, `front_left`, `driver_side`, `rear_left`, `rear`, `rear_right`, `passenger_side`, `front_right`, `interior_front`, `undercarriage_engine`.

PR #206 aligned the frontend controller, guided workflow, API registry, integrated workbench, manifest builder and reviewer path to this contract. Do not translate, rename, or reinterpret historical 12-v1 evidence as 16-v1.

## Database identity and manifest binding

- Authority migration `0018_capture_protocol_session_binding.sql` originally added `faos.sessions.capture_protocol_version`, backfilled historical sessions as 12-v1, and defaulted new sessions to 16-v1. Migration `0034_gavel_12_v1_default.sql` supersedes that default with claims2car-12-v1 for future sessions only.
- The session protocol version is immutable after creation.
- New session-creation events record the protocol version; readback verifies that the event and immutable session column agree.
- Authority migration `0019_manifest_root_protocol_binding.sql` permits both version IDs and enforces that each registered manifest root matches the protocol version on its owning session.
- Root registration also verifies tenant context, the persisted seal event, manifest digest, schema version, and protocol version. A mismatch fails closed.
- The application, API registry, operator workbench, browser controller, manifest builder, and reviewer path must use the same version-specific contract.

## Registry state

| Protocol | Current owner decision | Live code state at 2026-12-01 |
|---|---|---|
| `claims2car-12-v1` | Required Gavel baseline for new sessions | Active default; cross-layer contract parity verified by PR #206 CI |
| `claims2car-16-v1` | Historical protocol; not authorized for new Gavel sessions | Historical readback supported; disabled for new Gavel claim cases |
| `claims2car-16-v2` | Historical/controlled-test protocol only; not authorized for new Gavel sessions | Historical readback supported; disabled for new Gavel claim cases |

## Verification and remaining release boundaries

The contract has executable parity tests for the exact 12-v1 slot list, historical 16-v1/16-v2 immutability, manifest digest binding, and protocol-specific localization. PR #206 also verifies database-level default enforcement and historical protocol readback. These tests do not establish device/field qualification.

This does not establish persistent deployment or field acceptance. Real-participant use remains gated by owner identity proofing, legally reviewed disclosure for the full 16-slot collection (including license and insurance documentation), qualified-device testing, roadside field validation, persistent storage/backup/restore, operational ownership, and the applicable release approvals. The provider-neutral restricted health-only container is not an integrated product deployment.

## Non-negotiable compatibility rules

1. New Gavel sessions use the owner-approved 12-v1 baseline after cross-layer parity and default-selection fixes are merged and verified.
2. Existing sessions retain their immutable protocol version; historical 16-v1/16-v2 sessions are never relabelled.
3. Every manifest root must match the protocol version of its owning session.
4. Historical 12-v1 manifests and digests remain unchanged.
5. No 12-v1 slot may be silently substituted for a missing 16-v1 slot.
6. Only slots 00–07 may feed crush-physics geometry; slots 08–15 are evidence-only for that analysis path.
7. Conflicting retries, supersession, consent withdrawal, and recovery remain explicit and auditable.


## Historical FAOS 16-v2 additive protocol (not current Gavel default)

The owner-supplied FAOS target is now represented by a separate `claims2car-16-v2` contract. It is implemented and selectable for controlled capture, but **does not replace the default 16-v1** until the corresponding disclosure, rollout, and field qualification are reviewed. The immutable 16-v1 and 12-v1 slot IDs remain supported.

The v2 contract maps the 16 positions as follows:

- 00–07: eight exterior perspectives, unchanged.
- 08–11: four accessible structural corner views (front-left, front-right, rear-right, rear-left). Operators must remain in safe standing positions; no crawling under or approaching an unsupported vehicle. If unsafe/unavailable, use the explicit exception workflow.
- 12–13: front and rear cabin/restraint perspectives.
- 14–15: instrument-cluster telemetry and physical VIN/vehicle-identity frame. VIN identity is not damage geometry.
- License/insurance documentation is supplemental and is not a mandatory v2 capture slot; obtain it only when separately necessary and consented.

The registry exposes v2 as a selectable version. New sessions remain defaulted to v1 in this increment. Authority migration 0027 permits v2 while preserving the existing default and historical session protocol identity. V2 non-exterior slots are excluded from damage-zone localization/physics input.


## Merged implementation checkpoint (2026-11-22)

PR #165 is merged at main `1f18668b2d9f1cc4e19b49e16c1e66c1313fc116`. Tested PR head `766c0bc99e319e830c626c1fa8d7cacdf1822e9d` passed all required workflows: 1026 passed, 31 warnings, 208 subtests passed. Migration 0027 permits v2 while retaining v1 default and historical protocol IDs. V2 is selectable for controlled testing, not field-qualified. Current v2 slots include a VIN identity image in the second telemetry/identity position; the two-telemetry-frame manual target remains a tracked discrepancy.
