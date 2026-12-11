# Tow Operator Workflow — Priority 1 Spine Map

**Authority:** Tow Operator Workflow Cardinal Execution Doctrine
**Branch target:** `tow-operator-spine-p1`
**Baseline:** `82a9f40850ade13f1b7a72ee9583421b4a8dadf0`
**Status:** Mapping of existing production path to Priority 1. Not acceptance.

## Doctrine Stage → Production Implementation

| Doctrine stage | Production entry | Authoritative store / service | Notes |
|---|---|---|---|
| Operator authentication | `CredentialResolver` + `Authorization: Bearer` on every `/v1/*` route | `app/identity.py`, `CaptureSessionStore._authorized` | Role + tenant + database_role profile enforced |
| Incident / claim-case creation | `POST /v1/claim-cases` | `database/claim_cases.py` → provisions capture session with `scope=persistent-claim-case` | Preferred field path |
| Session identity | `POST/GET /v1/capture-sessions`, claim-case response `capture_session_id` | `faos.sessions` via `CaptureSessionStore` | Stable session UUID |
| Device / context | Session create payload + readiness | Session row + event journal | Device asset identity still open for MDM qualification |
| Disclosure presentation | `GET /v1/capture-disclosure` + `GET .../consent-context` | `contracts/disclosure-v1.json` + session binding | Exact version + sha256 required before consent |
| Consent Event 1 | `POST /v1/capture-sessions/{id}/consent` | `CaptureEvidenceService.record_consent` → journal event | Explicit acceptance; binds protocol + disclosure |
| Vehicle identification | `POST .../vehicle-reference` (+ optional `.../vehicle-profile`) | `CaptureEvidenceService.record_vehicle` + vPIC adapter | Original observation separate from decode; no invented fields |
| Durable state / readiness | `GET .../evidence-readiness` | Derived from journal + session | Server-authoritative gates for next steps |

## Operator UI surface (current)

Primary shell: `app/web/index.html` + `app/web/assets/app.js` (PWA).

Sequence currently driven by the shell:
1. Create persistent claim-case (or open existing).
2. Load session-specific consent context + disclosure.
3. Record explicit consent.
4. Proceed to vehicle / evidence (gated by readiness).

Frontend modules under `frontend/src/modules/capture/` (guided_workflow, slice2_workbench_controller, vin_*) support the same contracts; the integrated runtime serves the PWA shell as the operator entry point.

## Explicit non-claims (Priority 1)

- Persistent OCI staging deployment of this path: **not proven** on this branch.
- Physical iPad field qualification: **not proven**.
- High-assurance server-side quality evaluation: **not installed on main** (separate Priority 2 work).
- Consent Event 2, destination selection, packets, receiving, commercial, closeout: **out of Priority 1 scope**.

## Required proof for Priority 1 acceptance

1. Integrated automated test of claim-case → consent → vehicle → readiness on the live service contracts.
2. Persistent staging run of the same path.
3. Physical device qualification record (company-issued 11" iPad Pro).
4. Founder sign-off against the Car Rule.

Until those exist, Priority 1 remains **Implemented / Installed / Partially Connected / Not Accepted**.
