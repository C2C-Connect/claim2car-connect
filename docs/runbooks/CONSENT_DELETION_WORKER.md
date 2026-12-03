# Consent artifact deletion worker runbook

## Purpose and boundary

The worker retries server-side deletion of original evidence artifacts that were queued after consent withdrawal. The outbox may include registered original images and generated damage-assessment report artifacts.

It does **not** delete:
- browser-local IndexedDB data on disconnected devices or other browser profiles;
- backups, PITR snapshots, or independently retained replicas;
- derivatives or exports that are not represented in the current outbox;
- carrier, dealer, repair-shop, or other third-party copies.

A completed outbox row is evidence that the configured artifact store reported the object deleted or already absent. It is not proof of global erasure.

## Security model

- Run one worker identity per tenant. The database login is bound to exactly one tenant through `faos.tenant_login_bindings`.
- The login is a member of `faos_deletion_worker`, not `faos_app` or `faos_writer`.
- The worker role is non-superuser and non-BYPASSRLS. It has no direct privileges on the deletion outbox.
- The worker has no direct access to either the deletion outbox or event journal. All event reads and writes are performed through narrow tenant-scoped SECURITY DEFINER functions.
- Claim, completion, and append-only event writes remain behind narrow tenant-scoped SECURITY DEFINER functions.
- Never place the worker DSN in the API's `runtime.env` or capture-runtime JSON. Use the separate root-owned `deletion-worker.env` file (mode 0600).
- Never run with a database administrator, migration, or table-owner credential.

## Required configuration

- `C2C_DELETION_WORKER_DATABASE_URL`: tenant-bound worker login DSN.
- `C2C_DELETION_WORKER_TENANT_ID`: tenant UUID bound to that login.
- `C2C_ARTIFACT_STORAGE_ROOT`: the same persistent evidence root mounted by the API.
- Optional: `C2C_DELETION_WORKER_BATCH_SIZE` (1–100, default 25), `C2C_DELETION_WORKER_LEASE_SECONDS` (30–3600, default 300), `C2C_DELETION_WORKER_POLL_SECONDS` (1–3600, default 15).

The worker refuses a missing, non-directory, or symlinked storage root. The container entrypoint must additionally verify mount ownership and permissions. Do not create a new empty directory to make a missing evidence volume appear healthy.

## Run modes

One batch, suitable for controlled verification:

```bash
python -m app.consent_deletion_worker --once
```

Continuous polling, for a separately supervised worker process:

```bash
python -m app.consent_deletion_worker --loop
```

The process exits non-zero if its database connection is lost. Configure the external supervisor/container runtime with restart-on-failure and bounded backoff, and alert on repeated restarts. The current OCI staging deploy script provisions the worker credential file but does not launch a worker container. Do not describe retries as active in staging until a separately supervised process is deployed and its health is verified.

## Processing and retry behavior

1. The worker claims only PENDING rows for its bound tenant whose retry time has arrived and whose lease is absent or expired.
2. PostgreSQL uses row locks with `SKIP LOCKED`; each claim receives a unique lease token and expiry.
3. Storage deletion occurs outside the database transaction.
4. Completion is accepted only with the current lease token and while the associated consent remains inactive.
5. A successful delete becomes `DELETED`; an already absent artifact becomes `ALREADY_ABSENT`.
6. A storage or processing failure remains `PENDING`, records an error code, clears the lease, and schedules exponential retry beginning at 30 seconds, capped at 24 hours.
7. After five failed attempts, the database records an attention-required timestamp and append-only event. The worker emits a structured warning signal. This is not an external notification; connect the signal/log to the approved monitoring system before production use.

If the worker crashes after deleting bytes but before recording completion, the lease eventually expires. A later attempt sees the artifact as absent and safely completes the outbox row. Do not manually clear leases or mark rows complete to silence an alert.

## Verification and troubleshooting

- Check that the worker process is running with the expected immutable image and tenant-specific environment file.
- Check structured logs for `deletion_worker_identity_verified`, `deletion_worker_cycle_completed`, `deletion_worker_cycle_failed`, and attention-required counts.
- Confirm the worker is using the same persistent evidence mount as the API. A different or empty mount can produce false deletion outcomes and is a release blocker.
- For `ARTIFACT_STORAGE_UNAVAILABLE`, verify the volume is mounted, writable by the worker UID, and not a symlink; then allow the scheduled retry.
- For repeated `DELETION_ATTEMPT_FAILED`, inspect the exception category and storage path health without copying artifact bytes or personal data into logs.
- For lease-loss errors, do not force completion. Another worker may have reclaimed the job; the current lease token is authoritative.
- For tenant-context or role failures, stop the worker and correct its tenant-bound login. Never work around the error by granting BYPASSRLS or table-owner access.

## Release gate

This worker's code and database contract are not evidence of deployment. Before real participant data:
- deploy a separately supervised worker process with the same durable evidence mount as the API;
- verify worker restart, lease expiry/reclaim, and deletion completion in persistent staging;
- verify backup/PITR retention and restore behavior separately;
- verify operational alert routing and an owner-visible deletion status;
- complete physical-device/MDM and full offline-recovery qualification.

M1 remains NOT ACCEPTED until the complete acceptance matrix passes.
