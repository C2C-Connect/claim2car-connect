# Claim2Car Execution Status — 7 December 2026 (post-PR #224)

**Authority:** [Tangible Execution Charter & Thread Handoff](TANGIBLE_EXECUTION_CHARTER_2026-12-02.md)  
**Canonical repository:** `C2C-Connect/claim2car-connect`  
**Latest product implementation merge:** PR #224 — `b1ce23dc8fc8156ce3a219012c870eb6fa1fc5f1`  
**Overall Gavel M1:** **NOT ACCEPTED**.

## Mainline implementation record

- **PR #220** — merged at `85a3d5928c17ac4e0f059f753ba3c35d154cc9db`: public NHTSA vPIC VIN decode, VIN validation, and canonical VIN retention.
- **PR #222** — merged at `32234dc36f2959f39ab71914105e503a406c7fd5`: complete 12-v1 full-session manifest/sealing implementation, separately labeled one-artifact partial seal, explicit server-enforced consent binding, reviewer retrieval/decision path, migration 0040, and staging acceptance harness.
- **PR #224** — merged at `b1ce23dc8fc8156ce3a219012c870eb6fa1fc5f1`: iPad/Safari shell metadata, Web App Manifest route and first-party SVG icon, safe-area/touch-first styling, integrated-runtime manifest route tests, and iPad readiness gates.
- **PR #223** — closed as superseded; its pre-#222 branch was not merged.

## Exact-head verification record

Tested PR #224 candidate: `2172e88ac5694c057665314b4af8a1fdc4addc80`  
Squash merge: `b1ce23dc8fc8156ce3a219012c870eb6fa1fc5f1`

**13/13 unique workflow types passed; zero failures.**

- Full suite: 1,170 passed, 7 deselected, 250 subtests passed, 61 warnings.
  - Workflow run: `47955620108`
  - Evidence artifact: `full-suite-evidence`, artifact ID `16121890229`
  - SHA-256: `fd2d08275bc05f2f4221df68d70a443c1296a64fe2b98f6e23e1a9e35bda7be3`
- Database authority cutover: 434 discovered / 434 executed / 434 successful; zero errors, failures, or skips; all 14 technical criteria passed.
  - Workflow run: `47955620321`
  - Evidence artifact: `acceptance-baseline-diagnostics`, artifact ID `16121173207`
  - SHA-256: `8c97e5e2bacab97586b71b53d5a29e505b9280cc891905a5b1d80a2b52af54e8`
  - Environment classification: isolated synthetic PostgreSQL 16.4 + PostGIS 3.4.3.
  - DB technical-gate acceptance applies only to that isolated diagnostic environment; it is not Gavel M1 acceptance.
- Integrated runtime container smoke: passed, including non-root/volume checks, integrated route/security checks, and ARM64 image build without publishing.
  - Workflow run: `47955594679`
- Browser IndexedDB, offline guided capture, VIN, FastAPI, restricted container, controlled synthetic demonstration, and legacy database workflows: passed.

## Capability status

| Capability | Implemented | CI / synthetic verified | Persistent staging | Physical iPad | Accepted |
|---|---:|---:|---:|---:|---:|
| NHTSA VIN / canonical VIN retention | Yes | Yes | No | No | No |
| Server-bound consent gate | Yes | Yes | No | No | No |
| Single-artifact partial evidence seal | Yes | Yes | No | No | No |
| Full claims2car-12-v1 manifest/seal | Yes | Yes | No | No | No |
| Original-byte retrieval and reviewer decision path | Yes | Yes | No | No | No |
| iPad/Safari PWA shell and manifest route | Yes | Yes | No | No | No |
| Persistent OCI staging | — | — | **Not deployed** | — | No |
| Complete field journey | — | — | Not demonstrated | **Not qualified** | No |
| Overall Gavel M1 | — | — | — | — | **NOT ACCEPTED** |

## Important distinction: the two manifests

- **Forensic evidence manifest:** the authoritative full-session `claims2car-12-v1` manifest and seal delivered by PR #222.
- **PWA Web App Manifest:** `app/web/manifest.webmanifest`, served by the integrated runtime at `/manifest.webmanifest` after PR #224. Its icon is SVG and actual iPadOS home-screen icon rendering remains unverified.

The dynamic 12-v1 slot builder already requests rear-camera capture using `capture=environment`; Safari controls the actual picker presentation. The new work did not create a parallel capture implementation.

## Remaining execution work — same M1 objective

1. Publish the exact `main` integrated ARM64 image to OCIR using the protected manual publish workflow and retain its immutable digest reference.
2. Deploy that exact digest to private OCI staging using the protected manual deploy workflow and complete the environment approval. Verify required OCI/OCIR secrets and variables through the workflow preflight; do not expose secret values in repository records.
3. Run the 12-v1 staging acceptance runner against the deployed revision. Retain one same-session proof chain: persistent incident ID, bound consent, VIN, all 12 original-byte slots, server-computed hashes, full manifest digest, post-restart retrieval/hash match, reviewer decision, and deletion/reconciliation artifacts.
4. Qualify the deployed application on the target physical iPad: Safari install, camera, offline capture, reconnect, sync, restart, retrieval, and reviewer flow.
5. Complete the evidence-linked report, dealer acceptance, commercial obligation, and remaining formal M1 acceptance gates.

The protected workflows are manual by design. No image has been published to OCIR and no OCI staging deployment is recorded as complete. The connected GitHub interface in this session exposes repository and workflow inspection but no manual workflow-dispatch operation; no protected action or approval was bypassed.

## Policy and safety boundaries

- Frozen new-case protocol: `claims2car-12-v1`. 16-v1/16-v2 remain historical/readback compatibility only.
- Broad `doc_ocr` and typed insurance-card, registration, and driver's-license OCR remain deferred.
- The legal basis and operational restrictions for evidence collection without full owner authorization remain unresolved; no real-participant use until approved.
- No live dispatch, live payment, payout activation, or automated fault determination.
- Original-byte hash consistency does not prove scene authenticity, liability, ownership, or causation.
- Human review remains authoritative.
- PostgreSQL 16 + PostGIS remains the persistence authority.

## Continuity instruction

Do not restart a historical repository audit or build a competing prototype. Continue from the merged `main` implementation. The next unfinished operation is the protected OCI publish/deploy sequence, followed by observable staging proof and physical iPad qualification. Keep Implemented, Verified, Deployed, Field-qualified, and Accepted as separate statuses.


## Incident-document subsystem — PR #226

**Implementation state:** Code is integrated into the existing capture API, tenant event journal, database authority migrations, and iPad workbench on the PR #226 branch. Migration `0042_encrypted_incident_documents.sql` adds the separate `faos.claim_case_documents` sidecar; the frozen `claims2car-12-v1` slot manifest and capture semantics are unchanged.

**Implemented:** Separate insurance-card, vehicle-registration, and driver's-license image uploads; AES-256-GCM encryption of original bytes and OCR extraction; versioned keyring; owner consent per document type; live-row deletion on document or capture consent withdrawal; private stateless PaddleOCR worker; source-image hash verification in the iPad UI; unconfirmed field suggestions and human confirmation; OCR retry from the encrypted original; append-only capture/OCR/review/retry events; RLS and column-level privilege restrictions; ARM64 worker build and paired-image staging deployment/rollback wiring.

**Not claimed:** OCR does not establish identity, authenticity, coverage, ownership, or entitlement. It does not automatically update canonical identity fields or query DMV/DPS/insurer systems. Documents are online-only and are not put in the offline evidence queue. Backup/PITR copies may persist until expiry.

**Release blockers:** Final PR-head workflows and migration/RLS matrix must pass; OCI staging has not been deployed. Before real-participant PII activation, the disclosure/retention/deletion language requires legal approval, runtime secrets must move from the root-only staging file to OCI Vault, and a controlled batch key-re-encryption/retirement procedure must be established. The separate consent-deletion worker remains separately supervised. Physical iPad qualification remains pending.

**Evidence discipline:** A green workflow is verification only; it does not award production readiness, M1 acceptance, legal approval, or field qualification. Do not mark this component deployed or accepted without the actual migration, image publish, protected staging deployment, and on-device qualification evidence.
