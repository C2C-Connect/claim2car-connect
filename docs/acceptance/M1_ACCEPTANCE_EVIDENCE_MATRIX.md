# Claim2Car M1 Acceptance Evidence Matrix

Purpose: establish objective pass/fail evidence for M1 acceptance.

## Acceptance States
- Not Started
- Implemented
- Verified
- Integrated
- Operational
- Accepted

## Gate 1: Authentication, Case Initiation, Session Persistence
Evidence required:
- Authenticated operator proof
- Case ID and persistence proof
- Session restart and recovery proof

## Gate 2: Consent and VIN Provenance
Evidence required:
- Disclosure version
- Consent binding
- VIN validation
- vPIC lookup evidence
- Consent withdrawal workflow evidence

## Gate 3: Evidence Collection
Evidence required:
- 12-v1 protocol completion
- Original-byte preservation
- Manifest digest
- Manifest seal

## Gate 4: Offline, Idempotency, Integrity
Evidence required:
- Offline capture
- IndexedDB persistence
- Sync and replay validation
- Hash verification
- Tenant isolation tests

## Gate 5: Independent Review
Evidence required:
- Reviewer authorization
- Original retrieval
- Reviewer decision event
- Report artifacts

## Gate 6: Persistence and Recovery
Evidence required:
- OCI deployment proof
- Restart proof
- Backup proof
- Restore proof
- Deletion reconciliation proof

## Physical Device Qualification
Required evidence:
- Device inventory
- iPadOS version
- Safari version
- Home-screen install proof
- Airplane-mode capture proof
- Reconnect proof
- Reviewer workflow proof

## Acceptance Rule
M1 is accepted only when all gates pass and required evidence is retained.