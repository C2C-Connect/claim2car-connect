# Operational Knowledge Transfer Checklist

## Purpose
Eliminate single-person operational dependency.

## Deployment Knowledge
Document:
- Build process
- Publish process
- OCI deployment process
- Rollback process
- Recovery process

Required Result:
A second engineer can deploy without assistance.

## Infrastructure Knowledge
Document:
- OCI resources
- Network architecture
- Runtime architecture
- Storage architecture
- Database architecture

Required Result:
A second engineer can rebuild the environment.

## Secrets Inventory
Document:
- Secret name
- Purpose
- Rotation owner
- Storage location

Do not store secret values.

## Recovery Knowledge
Document:
- Backup process
- Restore process
- Recovery validation process

Required Result:
A second engineer can perform recovery.

## Device Qualification Knowledge
Document:
- Supported hardware
- Supported iPadOS versions
- Supported browser versions
- Qualification procedure

Required Result:
A second engineer can execute qualification testing.

## Acceptance Knowledge
Document:
- M1 evidence package
- Acceptance authority
- Signoff requirements

Required Result:
Acceptance is repeatable and independent of tribal knowledge.

## Bus Factor Test
Pass Condition:
An engineer unfamiliar with the original implementation can perform deployment, recovery, qualification, and acceptance using documentation only.

Failure Condition:
Any step requires undocumented verbal knowledge.