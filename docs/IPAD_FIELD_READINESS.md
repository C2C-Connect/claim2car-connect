# Claim2Car — iPad Field Readiness

**Effective:** 11 December 2026  
**Canonical application:** `app/web`  
**Target qualification device:** founder-owned 11-inch iPad Pro with LiDAR, 512 GB; record the exact hardware model identifier from the device or trusted MDM before qualification. Do not infer a model generation.  
**Product protocol:** frozen `claims2car-12-v1`

## Readiness rule

A code change is not field-qualified merely because it is implemented or CI passes. A capability is field-qualified only after it has been exercised on the identified physical device under realistic network and handling conditions, with retained evidence.

Overall M1 remains **NOT ACCEPTED**. This document does not authorize real-participant evidence collection, live payments, or dispatch.

**Current software baseline:** main 82a9f40850ade13f1b7a72ee9583421b4a8dadf0 (PR #243 merge; PR #240 acceptance/runbook documents also merged). Exact-main push verification completed all 13 listed workflows successfully; full suite: **1,201 passed, 7 deselected, 250 subtests, 61 warnings** ([run](https://github.com/C2C-Connect/claim2car-connect/actions/runs/48698474569)). PR #243 adds a standalone library that is not wired into the M1 capture/seal path; its tests use synthetic byte fixtures and do not establish physical capture authenticity or trusted timestamping. This is software verification only and does not change any physical-device gate below.

## Gate status

| Gate | Current status | Evidence / remaining work |
|---|---|---|
| G1 — Installability and shell | **PARTIAL — implemented, not device-qualified** | Web manifest at `/manifest.webmanifest`; SVG icon; Apple mobile metadata; viewport-fit; safe-area layout; minimal service worker (`/sw.js`) caches the application shell for offline reopen. Verify Add to Home Screen, icon, and offline shell load on the actual iPad. |
| G2 — Touch and interaction | **IMPLEMENTED — not device-qualified** | Coarse-pointer controls target 48 pt, file controls 52 pt, and consent/quality checkboxes 24 pt. Verify touch behavior, outdoor contrast, orientation, and gloved use on device. |
| G3 — Capture protocol | **SOFTWARE-VERIFIED — not field-qualified** | Canonical UI renders the server-provided frozen 12-v1 slots. Dynamic file inputs request the rear camera with `capture=environment`. IndexedDB encrypted queue and offline guided capture have CI coverage. Actual Safari camera, airplane-mode capture, and reconnect are not yet witnessed. |
| G4 — Consent and authority | **IMPLEMENTED — staging/field proof outstanding** | Server consent records bind explicit acknowledgement to disclosure version and SHA-256, protocol, scope, actor, and server timestamp. Evidence/VIN operations fail closed when the required acknowledgement is absent or mismatched. Persistent staging and legal-policy review remain outstanding. |
| G5 — Connectivity and recovery | **SOFTWARE-VERIFIED — not field-qualified** | Encrypted IndexedDB queue and retry paths exist. Service worker caches the UI shell only; evidence upload remains network-bound and is never intercepted by the worker. Verify interruption, retry, token re-entry, queue status, and restart behavior on Safari/iPad. |
| G6 — Reviewer path | **IMPLEMENTED — staging/field proof outstanding** | Reviewer retrieval and attributable decision paths are in the canonical application. Verify the same deployed incident and originals after server restart, then exercise the reviewer workflow on the device class. |
| G7 — Persistent staging | **NOT ESTABLISHED** | Deploy the exact main image to protected OCI staging with PostgreSQL/PostGIS, persistent original-byte storage, and supervised deletion worker. Record image digest and deployment revision; run restart, backup/restore, and deletion-reconciliation witnesses. |
| G8 — Physical qualification | **NOT STARTED** | Record device model, iPadOS build, Safari version, network conditions, complete 12-v1 journey, retained artifacts, failures, and owner sign-off. |

## Important technical boundaries

- The manifest references a real SVG icon. No claim is made that iPadOS has rendered the home-screen icon correctly until device verification.
- A minimal service worker caches the application shell (HTML/CSS/JS/manifest/icon). It does **not** intercept `/api` or health routes. Evidence uploads continue to use the IndexedDB queue and live network path.
- Browser IndexedDB encryption is not WORM storage and is not a field-qualified durability guarantee.
- Camera capture hints are browser-controlled. Safari may offer camera or photo-library choices; the application cannot force a particular native picker presentation.
- Original-byte hash matching establishes byte consistency, not scene authenticity, ownership, liability, or causation.
- Human review remains authoritative. Automated quality/vision output is advisory only.

## Qualification procedure

1. Install the deployed, digest-pinned application on the identified iPad using Safari Add to Home Screen.
2. Record iPad model identifier, iPadOS build, Safari version, orientation, and cellular/Wi-Fi state.
3. Authenticate using a provisioned test operator credential; create one persistent incident and record its session UUID.
4. Load the server disclosure and obtain the separately provisioned owner actor's explicit acknowledgement. Do not substitute operator acknowledgement.
5. Validate VIN and confirm the incident retains the canonical VIN provenance.
6. Capture all twelve required 12-v1 slots using the rear camera or approved photo selection. Preserve original bytes.
7. Disable connectivity, capture at least one required slot, verify durable local queue state, restore connectivity, and synchronize. Also verify the shell still loads offline via the service worker.
8. Verify server-computed original-byte hashes and the complete 12-v1 manifest digest.
9. Restart the application and server; retrieve originals and independently compare hashes.
10. Authenticate as an authorized reviewer, record a decision, and verify its actor, timestamp, session, and persistence.
11. Exercise the controlled consent-withdrawal/deletion path and retain the deletion/reconciliation evidence.
12. Record failures and limitations; obtain owner sign-off only if every applicable gate has evidence.

## Policy blockers

- Broad `doc_ocr` and typed insurance-card, registration, and driver's-license extraction remain deferred.
- The legal basis and operating restrictions for evidence collection without full owner authorization must be resolved before real-participant use.
- No live payment, payout, dispatch, or automated fault determination is activated by this readiness work.

**Current answer to “ready for system use on the iPad?”: NO.** The shell improvements (including offline shell SW) are implemented; persistent staging and physical-device qualification remain open.
