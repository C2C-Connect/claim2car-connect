# Claim2Car — iPad Field Readiness Standard

**Effective:** 7 December 2026  
**Authority:** Tangible Execution Charter + this document  
**Target device (owner decision):** 11-inch M5 iPad Pro, 512 GB (founder-owned prototype qualification device)  
**Canonical surface:** `app/web` (root application). `/prototype` remains non-canonical until consolidated.

> **Measurement rule for every task completion**  
> Before any work is marked done, answer: **Is this ready for the system to use on the target iPad under real operating conditions?**  
> If the answer is not an evidence-backed YES against the applicable gates below, the task is not complete.  
> Synthetic CI, green badges, or desktop browser passes do **not** satisfy field readiness.

---

## 1. Purpose

This document is the single yardstick used to decide whether a product increment is usable on the field device. It does not expand M1 scope. It does not authorize live participant use, payments, or dispatch.

M1 remains **NOT ACCEPTED** until every applicable gate has objective evidence in the required environment.

---

## 2. Definition of “Ready for the system to use”

A capability is ready for iPad system use only when **all** of the following are true for that capability:

1. **Implemented** on the canonical application path (`app/web` + supporting server contracts).
2. **Tested** on the exact identified commit (unit/integration/browser where applicable).
3. **Device-exercised** on the target iPad (or an explicitly approved equivalent) under realistic network and handling conditions, with retained artifacts.
4. **Limitations recorded** (what still fails, what is advisory only, what is not proven).
5. **Not claimed beyond evidence** (no “field-ready” language without the device record).

Until the device exercise and retained artifacts exist, the answer to the measurement question is **NO**.

---

## 3. Target device and environment assumptions

| Item | Value |
|------|--------|
| Device | 11-inch M5 iPad Pro, 512 GB |
| OS | Current stable iPadOS at time of qualification (record exact build) |
| Browser | Safari (primary). Chrome/other only as secondary observation |
| Network | Cellular + Wi-Fi transitions, including brief loss |
| Orientation | Portrait primary; landscape must not break capture |
| Input | Touch only; no reliance on hover or precise pointer |
| Camera | Device rear camera via `<input type="file" accept="image/*" capture="environment">` or equivalent |
| Storage | Safari IndexedDB for offline queue; token held only in memory |

Lower-cost iPad A16 variants may be used for early prototyping but **do not** replace the recorded M5 qualification without an explicit owner decision change.

---

## 4. Readiness gates (measure every completion against these)

### G1 — Installability & shell (PWA baseline)
- [ ] Web App Manifest present and linked (`manifest.webmanifest` or equivalent).
- [ ] Theme color, icons, and display mode suitable for home-screen add.
- [ ] Viewport uses `viewport-fit=cover`; safe-area insets respected for home indicator / notch.
- [ ] Top bar and primary controls remain reachable with one hand in portrait.
- [ ] No critical content hidden behind the home indicator or status bar.

**Current status (7 Dec 2026):** Manifest and safe-area improvements landed in this baseline. **Not yet device-qualified.**

### G2 — Touch & interaction
- [ ] Primary actions have minimum ~44×44 pt touch targets.
- [ ] File/camera controls are large enough and labeled for gloved or hurried use.
- [ ] No hover-only affordances required for core workflow.
- [ ] Focus and error states remain visible under outdoor / bright conditions (contrast).

**Current status:** Partial (CSS min-heights and larger controls present). **Not device-qualified.**

### G3 — Capture protocol (frozen `claims2car-12-v1`)
- [ ] All required slots render and accept camera/file input on iPad Safari.
- [ ] Original bytes are queued to IndexedDB before network attempt.
- [ ] FIFO retry with stable artifact/request IDs works after airplane-mode → reconnect.
- [ ] Token re-entry recovers encrypted queue (token never persisted).
- [ ] Safety-exception path is reachable and does not falsely seal missing required views.
- [ ] Operator advisory quality checks are clearly labeled non-authoritative.

**Current status:** Software-verified offline queue exists. **End-to-end airplane-mode + iPad Safari exercise is NOT DONE.**

### G4 — Consent & authority
- [ ] Disclosure version is server-served and bound on the consent event.
- [ ] Owner consent cannot be granted by the operator credential alone.
- [ ] Withdrawal purges local queue on this browser and reports acknowledgement; limits of other-device erasure are disclosed.
- [ ] Capture is rejected when consent/disclosure/protocol/scope do not match server contract.

**Current status:** Partial server paths exist. Full server-enforced disclosure binding remains an open charter step. **Not field-qualified.**

### G5 — Connectivity & recovery
- [ ] Visible queue status: pending / uploading / synced / failed.
- [ ] Interrupted upload resumes without duplicate originals (idempotency).
- [ ] Clock skew / conflict behavior is defined and tested.
- [ ] Clear operator messaging when IndexedDB or WebCrypto is unavailable.

**Current status:** Core queue logic present. Full recovery matrix on iPad **NOT DONE.**

### G6 — Reviewer path on same device class
- [ ] Reviewer can open a sealed session, retrieve hash-verified originals, and record an attributable decision.
- [ ] Works under the same Safari / network conditions used for capture.

**Current status:** Software path exists. **Not device-qualified.**

### G7 — Staging & supervision (environment, not just browser)
- [ ] Persistent integrated staging is deployed (API + PostgreSQL/PostGIS + object storage + supervised deletion worker).
- [ ] Exact image digest / SHA of the build under test is recorded.
- [ ] Backup / restore / deletion-reconciliation drill has a witnessed report.

**Current status:** **NOT ESTABLISHED.** CI and local/synthetic containers do not satisfy this gate.

### G8 — Physical qualification record
- [ ] Exact device model identifier, iPadOS build, Safari version recorded.
- [ ] Full 12-v1 workflow exercised (consent → capture → offline → sync → seal → review → withdrawal sample).
- [ ] Failures, usability notes, and limitations retained as artifacts.
- [ ] Owner (or designated approver) signs the qualification record.

**Current status:** **NOT STARTED.**

---

## 5. How to use this standard on every task

When closing any PR, issue, or handoff that touches capture, offline, consent, UI, or deployment:

1. State the exact commit SHA.
2. Answer the measurement question for each applicable gate (G1–G8).
3. Mark each gate: **PASS / FAIL / NOT RUN / NOT APPLICABLE** with evidence link or explicit “no device run yet”.
4. Never promote a gate to PASS on synthetic evidence alone when the gate requires device or staging.

Example closing statement (template):

```
iPad readiness impact:
- G1 Installability: PARTIAL (manifest landed; device install not exercised)
- G3 Capture protocol: NOT RUN on target iPad
- G7 Staging: NOT ESTABLISHED
- Overall “ready for system use on iPad?”: NO
```

---

## 6. Explicit non-claims (do not erode these)

- This baseline does **not** make M1 accepted.
- This baseline does **not** authorize real-participant evidence.
- This baseline does **not** claim LiDAR, volumetric crush, autonomous adjudication, live payment, or live dispatch.
- Browser IndexedDB + AES-GCM is **not** WORM and is **not** a field-qualified durability guarantee.
- A green CI run is **not** device qualification.

---

## 7. Immediate next actions that move the needle

1. Land First Proven Evidence Spine (current product increment) with exact-head verification.
2. Complete server-enforced consent/disclosure binding.
3. Exercise the full offline → reconnect path on the actual M5 iPad Pro and retain the record.
4. Deploy guarded persistent staging with supervised deletion worker.
5. Execute controlled M1 acceptance against the acceptance matrix using this readiness standard as the device lens.

Until G3, G7, and G8 have real evidence, the honest answer to “Is it ready for the system to use?” remains **NO**.
