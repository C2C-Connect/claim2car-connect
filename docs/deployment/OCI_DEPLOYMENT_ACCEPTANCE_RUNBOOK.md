# OCI Deployment Acceptance Runbook

## Phase 0 - Candidate Selection
Record:
- Commit SHA
- Branch
- Build timestamp

## Phase 1 - Image Publish
Retain:
- Image tag
- Immutable digest
- Publish logs

Acceptance:
- Image visible in OCIR

## Phase 2 - OCI Deployment
Deploy immutable digest.

Retain:
- Instance identifiers
- Deployment logs

Acceptance:
- Runtime healthy

## Phase 3 - Health Validation
Verify:
- API
- Database
- Storage

## Phase 4 - Full 12-v1 Journey
Retain:
- Session ID
- Manifest digest
- Evidence records

Acceptance:
- Manifest sealed

## Phase 5 - Restart Validation
Restart runtime.

Acceptance:
- Session, evidence and manifest remain available.

## Phase 6 - Reviewer Validation
Retain:
- Reviewer retrieval proof
- Reviewer decision event

## Phase 7 - Deletion/Reconciliation Validation
Retain:
- Withdrawal event
- Reconciliation evidence

## Phase 8 - Backup and Restore
Retain:
- Backup artifact
- Restore logs

Acceptance:
- Evidence restored without integrity loss.

## Final Acceptance Package
- Commit SHA
- Image digest
- Deployment logs
- Session ID
- Manifest digest
- Reviewer evidence
- Recovery evidence
- Device qualification evidence