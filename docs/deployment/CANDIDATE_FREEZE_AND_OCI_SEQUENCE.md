# Candidate freeze and OCI integrated staging sequence

**Authority:** Tangible Execution Charter + [PERSISTENT_STAGING_GO_NO_GO](../release/PERSISTENT_STAGING_GO_NO_GO.md) + [infra/oci/staging/README](../../infra/oci/staging/README.md)  
**Frozen candidate SHA:** `eeb7d8b8b0e1e92fc1a353949fad80f6a1e18086`  
**Includes:** 12-v1 evidence spine, VIN path, consent binding, PWA shell, offline shell service worker (`/sw.js`)

This document is the executable order for G7. It is **not** evidence that G7 has passed.

## Honest blocker status (as of 7 Dec 2026)

| Prerequisite | Status |
|--------------|--------|
| Application code on `main` | Present at frozen SHA |
| Terraform / Run Command / publish workflows in repo | Present |
| GitHub `oci-staging` / `oci-staging-apply` environment secrets | **Must be verified by owner in Settings → Environments** |
| OCIR publish ever completed for this repo | **No workflow_dispatch runs recorded for publish workflow** |
| OCI compute / PostGIS / evidence volume provisioned | **Not evidenced** |
| Agent ability to complete deploy without secrets | **Cannot** — protected environments require owner-configured credentials |

Until secrets and OCI resources exist, any claim of “staging deployed” is false.

## Sequence (owner-operated; do not skip)

### 0. Preflight in GitHub Settings → Environments

Confirm both `oci-staging` and `oci-staging-apply` contain required secrets/variables listed in `infra/oci/staging/README.md` (OCI API keys, compartment/VCN/subnet/image OCIDs, OCIR, optional Vault secret OCID, state bucket vars).  
`oci-staging-apply` must have required reviewers configured.

### 1. Bootstrap Terraform state bucket (once)

Workflow: **Bootstrap private OCI Terraform state bucket (manual)**  
Path: `.github/workflows/oci-state-bucket-bootstrap.yml`  
Run from `main`. Record run ID.

### 2. Plan infrastructure (no apply)

Workflow: **OCI staging infrastructure plan (manual, no apply)**  
Review resource counts and cost. Do not treat plan as deployment.

### 3. Apply infrastructure (guarded)

Workflow: **OCI staging apply (manual, guarded)**  
Input: `confirm_apply=yes`  
Requires `oci-staging-apply` environment approval.  
After apply: format/mount volumes by stable OCI device identity; install PostGIS on DB volume; evidence at `/var/lib/claim2car/evidence` owned by UID 10001; reboot persistence check.

### 4. Publish immutable image for frozen SHA

Workflow: **Publish integrated Claim2Car image to OCIR (manual)**  
Must publish **exact** commit `eeb7d8b8b0e1e92fc1a353949fad80f6a1e18086` (or a later main SHA only after re-freezing this document).  
Retain output: `image-tag@sha256:<digest>`.

### 5. Deploy to private instance

Workflow: **Deploy integrated Claim2Car image to private OCI staging (manual)**  
Inputs: `confirm_deploy=yes`, immutable image ref from step 4.  
Verify `/health/build` returns the frozen revision and `runtime_mode=integrated`.  
Verify `/health/ready` is ready (DB + evidence mount).

### 6. Staging acceptance runner

Run `scripts/oci_staging_capture_acceptance.py` (or documented staging acceptance path) against the **deployed** endpoint.  
Retain one same-session proof chain:

- persistent incident / session id  
- bound consent  
- VIN  
- all 12 original-byte slots + server hashes  
- full manifest digest  
- post-restart retrieval / hash match  
- reviewer decision  
- deletion / reconciliation artifacts  

### 7. Physical iPad qualification

Execute [IPAD_PHYSICAL_QUALIFICATION.md](../runbooks/IPAD_PHYSICAL_QUALIFICATION.md) against the **deployed** staging URL only.

## Record after completion

Update [EXECUTION_STATUS.md](../EXECUTION_STATUS.md) with:

- image digest  
- workflow run IDs  
- `/health/build` payload  
- acceptance artifact hashes  
- iPad qualification result  

**Do not mark M1 ACCEPTED until G7 and G8 are PASS with evidence.**
