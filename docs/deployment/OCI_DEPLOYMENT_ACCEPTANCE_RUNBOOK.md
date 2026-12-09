# OCI Deployment Acceptance Runbook

## Objective
Produce operational evidence required for M1 acceptance.

## Phase 0 Candidate Freeze
Record:
- Commit SHA
- Branch
- Build Timestamp
- Approver

## Phase 1 Image Publication
Retain:
- OCI registry screenshot
- Image digest
- Build logs

Acceptance:
- Immutable image available.

## Phase 2 OCI Deployment
Record:
- Instance identifiers
- Deployment identifiers
- Runtime configuration references

Acceptance:
- Runtime healthy.

## Phase 3 Health Validation
Validate:
- API
- Database
- Storage
- Authentication

Retain logs and screenshots.

## Phase 4 End-to-End Acceptance Session
Execute:
- Authentication
- Case creation
- Consent
- VIN decode
- 12-v1 collection
- Manifest seal

Retain:
- Session ID
- Manifest digest

## Phase 5 Restart Validation
Restart runtime.

Verify:
- Session survives
- Evidence survives
- Manifest survives

## Phase 6 Reviewer Validation
Execute reviewer workflow.

Retain:
- Reviewer identity
- Reviewer decision
- Generated artifacts

## Phase 7 Deletion and Reconciliation
Execute withdrawal workflow.

Retain:
- Tombstone proof
- Reconciliation proof

## Phase 8 Backup and Restore
Create backup.
Restore backup.

Verify evidence integrity.

## Physical iPad Qualification
Record:
- Hardware model
- iPadOS version
- Safari version

Execute:
- Home screen install
- Airplane mode capture
- Reconnect sync
- Full 12-v1 flow
- Reviewer validation

## Final Acceptance Package
Required artifacts:
- Commit SHA
- Image digest
- Deployment evidence
- Session evidence
- Manifest evidence
- Reviewer evidence
- Recovery evidence
- Device qualification evidence
- Acceptance signoff