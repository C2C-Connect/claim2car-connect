> **Current status — 2 December 2026:** OCI remains a selected target, not a completed deployment. The current M1 sequence requires deletion-worker verification, server-enforced consent binding, and witnessed backup/recovery before integrated staging. Follow the [Tangible Execution Charter](../TANGIBLE_EXECUTION_CHARTER_2026-12-02.md) and [Execution Status](../EXECUTION_STATUS.md); this runbook is deployment procedure/reference only.

# OCI Integrated Staging Runbook

**Status note (2026-11-27):** This runbook is a technical reference; integrated staging has not been deployed or accepted. Current priorities and verified repository state are in [Execution Handoff](../EXECUTION_HANDOFF.md) and [Execution Status](../EXECUTION_STATUS.md).


**Target:** Oracle Cloud Infrastructure, region `us-chicago-1`  
**Status:** selected target; infrastructure deployment not yet completed  
**Data scope:** synthetic staging only

## 1. Architecture decision

OCI is the selected infrastructure target for Claim2Car's integrated staging environment. The application authority database must be PostgreSQL 16 with PostGIS. The previously configured OCI MySQL DB System is not compatible with the required PostgreSQL/PostGIS schema, row-level security, migration runner, and database authority checks; do not point Claim2Car at that MySQL instance.

The provider-neutral restricted container remains a CI-only containment check. The integrated application image is `Dockerfile.integrated`; it is not the restricted health-only image.

## 2. Existing foundation and boundaries

Before provisioning, run the manual **OCI staging private-network ingress audit (read-only)** workflow from `main` using the exact private subnet OCID and expected VCN OCID. It reads the subnet and every attached security list and fails if the subnet is not private, VCN identity differs, inventory is incomplete, or any ingress source is unrestricted IPv4/IPv6. After provisioning, also supply the exact NSG OCIDs attached to the staging VNIC using the optional comma-separated input; it verifies each NSG belongs to the expected VCN and fails closed on unrestricted CIDR ingress or unsupported NSG-source ingress rules. The audit does not mutate OCI. Remediate findings through a separately approved OCI change, then rerun the audit and retain its result.

The owner has already created an OCI tenancy/compartment foundation and a private VCN/subnet with NAT and Oracle-services egress. Exact OCIDs, private CIDRs, API keys, and resource identifiers are intentionally not stored in this public repository.

A private VCN DNS name is not a public internet domain. The integrated runtime currently binds its host port to `127.0.0.1`; direct VCN/VPN traffic cannot reach it. Until a separately reviewed reverse-proxy/TLS ingress is implemented, access the staging app only through OCI Bastion SSH port-forwarding to the loopback listener. Do not configure `app_ingress_cidrs` to expose port 8000; an NSG allow rule alone cannot override the loopback bind. Public claimant/operator access requires a separately approved public domain, TLS certificate, and ingress design.

Before provisioning or exposing any compute instance, review the security lists and restrict administrative ingress. Do not leave broad SSH ingress in place. Prefer Bastion/VPN administration and no public IP on the application/database host.

## 3. Target service layout

- **Compute:** one private OCI Compute instance for the first controlled staging slice. Use an Always Free-eligible shape only if the account/region confirms eligibility and capacity. Do not silently substitute a paid shape.
- **Application:** build the integrated image from `Dockerfile.integrated`; run as non-root UID 10001.
- **Database:** PostgreSQL 16 with PostGIS, separate migration and least-privilege runtime identities, RLS/forced policies, and the accepted migration inventory through 0026. Add pgRouting only where the routing subsystem requires it; dispatch remains disabled.
- **Evidence storage:** a dedicated persistent block volume mounted exactly at `/var/lib/claim2car/evidence`, owned by UID 10001 and not shared across replicas. The integrated readiness probe requires this exact root to be a mount point and to pass a write/fsync/remove/directory-fsync probe.
- **Database storage:** persistent database data volume, separate from the evidence volume.
- **Secrets:** OCI Vault or an approved secret manager for database credentials, runtime actor tokens, VIN pepper, internal service token, and OCIR credentials. Never put raw tokens, private keys, or OCIDs in source files.
- **Image registry:** create or confirm an OCI Container Registry repository; publish immutable commit-tagged images.
- **Backups:** database backups plus evidence-volume backups to encrypted OCI Object Storage with retention/versioning. Perform a restore rehearsal and reconcile the restored database manifest references to the restored original bytes.

## 4. Deployment sequence

1. Confirm OCI resource IDs and account eligibility in the OCI Console; do not paste API keys or private keys into chat or commit them.
2. Tighten security-list ingress and confirm the private subnet's NAT/service-gateway routes.
3. Provision an eligible private compute instance and separate persistent database/evidence volumes. Record OCIDs in OCI-side inventory, not this repository.
4. Install the container runtime and mount volumes. Verify filesystem ownership and mount persistence across a reboot before starting the app.
5. Provision PostgreSQL 16/PostGIS; create migration/runtime roles and apply the repository's authoritative migration plan through migration 0026.
6. Provision runtime credentials through OCI Vault and create a dedicated synthetic staging tenant with distinct operator, owner, and reviewer identities.
7. Build and push the exact integrated image to OCIR; deploy the same SHA to the private compute host.
8. Verify `/health/live`, `/health/ready`, and `/health/build`; the readiness endpoint must fail if PostgreSQL or the persistent evidence mount is unavailable.
9. Run authenticated synthetic capture-to-review, restart the service, retrieve and hash-check the same original bytes, and run cross-tenant denial tests.
10. Back up PostgreSQL and evidence storage, restore to an isolated target, and verify manifest-to-original-byte consistency before declaring staging operational.

## 5. Square Sandbox configuration and webhook boundary

The merged payment integration is Sandbox-only. If testing checkout links, provision only Square Sandbox credentials and configure these environment variables through the protected runtime secret store: `SQUARE_ENVIRONMENT=sandbox`, `SQUARE_SANDBOX_ACCESS_TOKEN`, `SQUARE_SANDBOX_LOCATION_ID`, `SQUARE_SANDBOX_WEBHOOK_SIGNATURE_KEY`, and `SQUARE_SANDBOX_WEBHOOK_URL`. Checkout-link creation requires the access token and location; webhook signature verification requires the Sandbox environment, signature key, and exact notification URL. Never store these values in repository files, Terraform state, chat, or deployment summaries.

The private staging host has no public ingress. Square's provider webhook cannot reach it directly from the internet. Do not expose the webhook endpoint or open public ingress merely to test Sandbox delivery. Provider delivery requires a separately reviewed HTTPS relay/tunnel design and security controls; the current CI verifies signature validation, receipt persistence, reconciliation, tenant isolation, and failure cases with synthetic tests. No live payments or settlement are enabled.

## 6. Cost and release guardrails

- Use only resources confirmed as Always Free eligible unless the owner separately approves a paid resource.
- Review the OCI cost estimate before any apply/create action. Resource names containing “free” do not guarantee that every attached volume, network, load balancer, backup, or data-transfer operation is free.
- No production database, real claimant/vehicle evidence, live payments, external dispatch, or partner distribution is authorized by this staging runbook.
- The existing MySQL DB System must not be used as a PostgreSQL substitute.
- Do not expose the integrated service publicly until identity proofing, TLS, network ingress, security review, backup/restore, legal disclosure, and incident response controls pass.

## 7. Host bootstrap implementation

The Terraform instance metadata now supplies a cloud-init baseline that installs Podman and disk-inspection tools, creates the dedicated UID/GID 10001 runtime identity and storage mountpoints, and enables the Podman socket. It deliberately does not format or mount either block volume: device discovery must first reconcile the guest device to the exact OCI volume OCID. Once both volumes are mounted and owned by UID 10001, run `claim2car-host-preflight`. A successful cloud-init run alone is not proof that PostgreSQL, evidence persistence, or the application is operational.

## 8. Integrated-image publication (implemented; not a deployment)

A protected manual workflow is available at **Actions → Publish integrated Claim2Car image to OCIR (manual)**. It runs only from `main`, requires the explicit `confirm_publish=yes` input, and uses the protected `oci-staging` environment. It builds the integrated runtime from `Dockerfile.integrated` for `linux/arm64`, pushes an immutable commit-SHA tag to OCIR, and emits the image digest plus provenance/SBOM. The workflow does not create OCI resources, alter the private host, or deploy/run the image.

Configure the following environment values in GitHub's protected `oci-staging` environment before manually publishing:

| Type | Name | Purpose |
|---|---|---|
| Variable | `OCI_REGION` | OCI region (defaults to `us-chicago-1`) |
| Variable | `OCIR_NAMESPACE` | Registry tenancy namespace |
| Variable | `OCIR_REPOSITORY` | Existing OCIR repository path, e.g. `claim2car/staging-integrated` |
| Secret | `OCIR_USERNAME` | OCI registry login user in the exact OCI-required format |
| Secret | `OCIR_AUTH_TOKEN` | OCI registry auth token |

Create the OCIR repository first and ensure the registry user has only the needed repository push permissions. Do not use an OCI API private key or general tenancy administrator credential as the registry password. Configure environment protection/required approval for publishing. The workflow output is the immutable image reference/digest; deployment must pin the digest, not a mutable tag.

The image publish workflow is verified by the OCI infrastructure validation job. Publishing alone does not satisfy the staging deployment gates.

## 9. State bucket bootstrap (implemented; not executed)

The manual workflow `Bootstrap private OCI Terraform state bucket (manual)` creates the state bucket if absent, or ensures versioning and visibility are configured if it already exists. It is restricted to `main` with `confirm_bootstrap=yes` and the `oci-staging` environment. The workflow verifies the resulting bucket reports `versioning=Enabled` and `public-access-type=NoPublicAccess`.

It requires `OCI_STATE_BUCKET`, `OCI_STATE_NAMESPACE`, `OCI_REGION`, and the OCI API credentials plus `OCI_COMPARTMENT_OCID` in the `oci-staging` environment. It does not create IAM policies or run Terraform. Before dispatch, grant the automation identity bucket creation and bucket/object inspection/update permissions in the selected compartment. Versioning has a storage cost; state artifacts are expected to remain small. The bucket has not been created from this session.

## 10. Terraform remote state (required before any apply)

The OCI staging stack uses Terraform's native OCI Object Storage backend. Run the state-bucket bootstrap workflow first to create the bucket; then restrict it to the automation identity and grant only the object permissions needed to read/write state and lock objects. The backend uses state locking; state files may contain sensitive resource data.

Set these variables in the protected `oci-staging` GitHub environment:

| Variable | Purpose |
|---|---|
| `OCI_STATE_BUCKET` | Existing, versioned Object Storage bucket for Terraform state |
| `OCI_STATE_NAMESPACE` | OCI Object Storage namespace |

The fixed state key is `claim2car/oci-staging.tfstate`. The plan workflow initializes the OCI backend using the runner's temporary key and standard `$HOME/.oci/config` profile; it does not pass API private-key material into Terraform backend configuration. The workflow still performs a plan only and rejects delete/replace actions. A backend bucket is a prerequisite; no state or infrastructure apply has been performed from this repository.

References: [Terraform OCI backend](https://developer.hashicorp.com/terraform/language/backend/oci) and [Oracle Object Storage state guidance](https://docs.oracle.com/en-us/iaas/Content/dev/terraform/object-storage-state.htm).

## 11. Guarded infrastructure apply (implemented; not executed)

The manual `OCI staging apply (manual, guarded)` workflow requires dispatch from `main` with `confirm_apply=yes`. It creates a plan, rejects any delete/replace actions, uploads the exact saved plan for one day, and only then reaches the `oci-staging-apply` environment gate. The apply job uses that saved plan—not a newly generated plan—and runs `terraform apply tfplan`. The workflow contains no destroy operation.

Configure the `oci-staging-apply` environment with the same required OCI credentials, Terraform variables, and state-bucket variables as `oci-staging`. Set required reviewers/environment protection there before enabling apply. The plan job also requires the `oci-staging` environment values. The saved plan artifact is sensitive and must be reviewed before approval. Confirm the plan is only for the approved private network, A1 Flex candidate, and bounded 200 GB aggregate volumes. Account eligibility/capacity and actual OCI pricing remain an owner-side check. No apply has been dispatched from this session.

## 12. Outstanding prerequisites and execution sequence

1. Confirm exact compartment, VCN, subnet, image, and OCIDs inside OCI; confirm Always Free compute and block-volume capacity in the selected region, or obtain explicit cost approval.
2. Configure GitHub protected environments `oci-staging` and `oci-staging-apply` separately; secrets/variables do not inherit. Add required reviewers to the apply environment.
3. Audit the existing subnet security lists with the read-only ingress-audit workflow. After compute is provisioned, verify the actual VNIC-attached NSG IDs in OCI Console and supply them to the audit; the workflow checks supplied NSG identity/VCN/rules but does not independently prove attachment.
4. Create and version the OCI Terraform state bucket; configure the state-bucket variables and narrowly scoped IAM access. Run the bootstrap and non-destructive plan workflows.
5. Review the exact plan, quota/free-tier/cost impact, resource counts, ingress, and non-destructive actions; apply only the saved plan through the protected approval gate.
6. Identify the database/evidence block devices by exact OCI volume OCIDs, run the guarded volume-mount helper, and pass `claim2car-host-preflight`. Verify persistent mounts after reboot.
7. Provision PostgreSQL 16/PostGIS, migration/runtime roles, runtime Vault credentials, and synthetic owner/operator/reviewer credentials.
8. Confirm/create OCIR repository, configure publishing/deployment secrets, publish the immutable ARM64 image, and deploy by private Run Command using the digest-pinned reference.
9. Verify health/build revision, authenticated capture/review, evidence write/read/hash after restart, cross-tenant denial, backup and restore; record evidence and rollback reference.

**Current disposition:** NO-GO for integrated staging deployment until the above prerequisites are provisioned and verified. Continue synthetic CI and implementation work without claiming a cloud deployment.


