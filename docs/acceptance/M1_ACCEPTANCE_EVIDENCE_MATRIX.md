# Claim2Car M1 Acceptance Evidence Authority Framework

## Purpose
This document defines the evidence required to declare M1 Accepted. Code, tests, CI, documentation, or implementation status alone do not constitute acceptance.

## Acceptance States
- Not Started
- Implemented
- Verified
- Integrated
- Operational
- Accepted

## Executive Acceptance Rule
M1 is Accepted only when:
- Gates 1-6 are passed
- Required evidence is retained
- OCI staging evidence exists
- Physical iPad qualification is completed
- Recovery validation has been witnessed

## Gate 1 - Authentication, Case Initiation, Session Persistence
### AE-1.1 Authenticated Operator
Evidence:
- Screenshot
- Actor identity
- Timestamp
Pass: authenticated operator proven.

### AE-1.2 Case Creation
Evidence:
- Case ID
- Persistence verification
Pass: case survives retrieval.

### AE-1.3 Session Recovery
Evidence:
- Session ID
- Restart proof
Pass: session survives restart.

## Gate 2 - Consent and VIN Provenance
### AE-2.1 Consent Binding
Evidence:
- Disclosure version
- Timestamp
- Consent record

### AE-2.2 Refusal Handling
Evidence:
- Workflow blocked
- Audit event

### AE-2.3 VIN Provenance
Evidence:
- VIN validation
- vPIC lookup
- Canonical storage proof

### AE-2.4 Consent Withdrawal
Evidence:
- Tombstone event
- Reconciliation event

## Gate 3 - Evidence Collection
### AE-3.1 Protocol Completion
Evidence:
- 12-v1 completion record

### AE-3.2 Original Byte Preservation
Evidence:
- Upload hash
- Storage hash
- Retrieval hash

### AE-3.3 Manifest Generation
Evidence:
- Manifest digest

### AE-3.4 Manifest Seal
Evidence:
- Seal event

## Gate 4 - Offline, Idempotency and Integrity
### AE-4.1 Offline Capture
### AE-4.2 IndexedDB Persistence
### AE-4.3 Reconnect Sync
### AE-4.4 Duplicate Protection
### AE-4.5 Tamper Rejection
### AE-4.6 Tenant Isolation
For each item record evidence, logs, screenshots, and pass/fail outcome.

## Gate 5 - Independent Review
### AE-5.1 Reviewer Authorization
### AE-5.2 Evidence Retrieval
### AE-5.3 Reviewer Decision Recording
### AE-5.4 Artifact Generation
Each requires retained evidence and attribution.

## Gate 6 - Persistence and Recovery
### AE-6.1 OCI Deployment
### AE-6.2 Runtime Restart Recovery
### AE-6.3 Backup Validation
### AE-6.4 Restore Validation
### AE-6.5 Deletion Reconciliation
Gate 6 is not complete without witnessed evidence.

## Physical Device Qualification Matrix
Required:
- Device Model
- iPadOS Version
- Safari Version
- Home Screen Install
- Airplane Mode Capture
- Reconnect Synchronization
- Full 12-v1 Journey
- Reviewer Validation

## Acceptance Package
Retain:
- Session IDs
- Manifest Digests
- Deployment Logs
- Recovery Logs
- Reviewer Artifacts
- Device Qualification Evidence
- Acceptance Signoff