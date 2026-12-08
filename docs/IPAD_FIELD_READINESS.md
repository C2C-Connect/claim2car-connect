# Claim2Car — iPad Field Readiness

**Effective:** 7 December 2026  
**Canonical application:** `app/web`  
**Target qualification device:** 11-inch M5 iPad Pro, 512 GB, per the current device decision  
**Product protocol:** frozen `claims2car-12-v1`

## Readiness rule

A code change is not field-qualified merely because it is implemented or CI passes. A capability is field-qualified only after it has been exercised on the identified physical device under realistic network and handling conditions, with retained evidence.

Overall M1 remains **NOT ACCEPTED**. This document does not authorize real-participant evidence collection, live payments, or dispatch.

## Gate status

| Gate | Current status | Evidence / remaining work |
|---|---|---|
| G1 — Installability and shell | **PARTIAL — implemented, not device-qualified** | Web manifest is served by the integrated runtime at `/manifest.webmanifest`; SVG app icon is served from `/assets/icon.svg`. Apple mobile metadata, viewport-fit, and safe-area layout are in the canonical shell. Verify Add to Home Screen and icon rendering on the actual iPad. |
| G2 — Touch and interaction | **IMPLEMENTED — not device-qualified** | Coarse-pointer controls target 48 pt, file controls 52 pt, and consent/quality checkboxes 24 pt. Verify touch behavior, outdoor contrast, orientation, and gloved use on device. |
| G3 — Capture protocol | **SOFTWARE-VERIFIED — not field-qualified** | Canonical UI renders the server-provided frozen 12-v1 slots. Dynamic file inputs request the rear camera with `capture=environment`. IndexedDB encrypted queue and offline guided capture have CI coverage. Actual Safari camera, airplane-mode capture, and reconnect are not yet witnessed. |
| G4 — Consent and authority | **IMPLEMENTED — staging/field proof outstanding** | Capture consent remains bound to disclosure version and SHA-256, protocol, scope, actor, and server timestamp. Insurance/registration/license documents have a separate owner consent and disclosure. Document upload/OCR fail closed without both active capture and document consent. Persistent staging and legal-policy review remain outstanding. |
| G5 — Connectivity and recovery | **SOFTWARE-VERIFIED — not field-qualified** | Encrypted IndexedDB queue and retry paths exist. Verify interruption, retry, token re-entry, queue status, and restart behavior on Safari/iPad. |
| G6 — Reviewer path | **IMPLEMENTED — staging/field proof outstanding** | Reviewer retrieval and attributable decision paths are in the canonical application. Verify the same deployed incident and originals after server restart, then exercise the reviewer workflow on the device class. |
| G7 — Persistent staging | **NOT ESTABLISHED** | Deploy the exact main API image and matching ARM64 private PaddleOCR worker to protected OCI staging with PostgreSQL/PostGIS, persistent encrypted-document storage, OCI Vault KEK/token secrets, and supervised document deletion worker. The guarded publisher/deployer now builds and starts both images; actual OCI Vault secret creation, host configuration, deployment, restart, backup/restore, and deletion-reconciliation witnesses remain outstanding. |
| G8 — Physical qualification | **NOT STARTED** | Record device model, iPadOS build, Safari version, network conditions, complete 12-v1 journey, retained artifacts, failures, and owner sign-off. |

## Important technical boundaries

- The manifest references a real SVG icon. No claim is made that iPadOS has rendered the home-screen icon correctly until device verification.
- No service worker/offline application-shell cache is claimed. The offline evidence queue is a browser-storage capability; reopening the application while fully offline is not yet qualified.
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
7. Disable connectivity, capture at least one required slot, verify durable local queue state, restore connectivity, and synchronize.
8. Verify server-computed original-byte hashes and the complete 12-v1 manifest digest.
9. Restart the application and server; retrieve originals and independently compare hashes.
10. Authenticate as an authorized reviewer, record a decision, and verify its actor, timestamp, session, and persistence.
11. Exercise the controlled consent-withdrawal/deletion path and retain the deletion/reconciliation evidence.
12. Record failures and limitations; obtain owner sign-off only if every applicable gate has evidence.

## Policy blockers

- The separate incident-document subsystem is implemented in code, including encrypted originals, private PaddleOCR extraction, encrypted fields, owner correction, and a consent-scoped deletion queue. It is not field-qualified or activated until OCI Vault secrets and the private OCR worker are deployed and the end-to-end deletion path is witnessed.
- The legal basis and operating restrictions for evidence collection without full owner authorization must be resolved before real-participant use.
- No live payment, payout, dispatch, or automated fault determination is activated by this readiness work.

**Current answer to “ready for system use on the iPad?”: NO.** The shell improvements are implemented; persistent staging and physical-device qualification remain open.
