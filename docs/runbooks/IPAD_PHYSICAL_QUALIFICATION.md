# iPad Physical Qualification Record — G8

**Purpose:** Single retained evidence packet for physical qualification of Claim2Car on the founder-owned target device.  
**Measurement rule:** A row is PASS only with retained evidence. NOT RUN is not PASS. Synthetic CI is not device qualification.

## Frozen candidate

| Field | Value |
|-------|--------|
| Repository | `C2C-Connect/claim2car-connect` |
| Candidate `main` SHA | `eeb7d8b8b0e1e92fc1a353949fad80f6a1e18086` |
| Notable contents | 12-v1 evidence spine; VIN path; consent binding; PWA shell; offline shell service worker |
| Deployed image digest | _fill after OCIR publish_ |
| Staging URL / host | _fill after private deploy_ |
| Staging `/health/build` revision | _must match candidate SHA_ |

## Device under test

| Field | Value |
|-------|--------|
| Model | 11-inch M5 iPad Pro, 512 GB |
| Model identifier (Settings → General → About) | |
| iPadOS build | |
| Safari version | |
| Network conditions tested | Wi-Fi / cellular / airplane transitions |
| Orientation | Portrait primary; landscape check |
| Date/time of run (local) | |
| Operator identity (test credential id only) | |
| Owner actor identity (test credential id only) | |
| Reviewer identity (test credential id only) | |

## Procedure checklist (execute in order)

Record PASS / FAIL / NOT RUN for each step. Attach screenshots, session UUIDs, digests, and notes under Evidence.

| # | Step | Result | Evidence |
|---|------|--------|----------|
| 1 | Open deployed staging URL in Safari; confirm `/health/build` revision matches candidate SHA | | |
| 2 | Safari → Share → Add to Home Screen; launch from home-screen icon | | |
| 3 | Confirm service worker registered (Safari Web Inspector or Application panel equivalent); shell loads after airplane mode toggle | | |
| 4 | Authenticate as provisioned **operator**; create persistent claim-case; record `claim_id` and `capture_session_id` | | |
| 5 | Authenticate as provisioned **owner**; load server disclosure; record consent bound to disclosure version + SHA-256 + protocol | | |
| 6 | Operator records validated VIN; note vPIC-derived make/model/year | | |
| 7 | Capture all **12** required `claims2car-12-v1` slots (rear camera preferred); confirm each shows uploaded/synced | | |
| 8 | Enable airplane mode; capture or queue at least one replacement/additional original if protocol allows retry; confirm local queue state | | |
| 9 | Restore connectivity; sync pending originals; confirm server hashes | | |
| 10 | Record advisory quality checks; seal **full** 12-v1 manifest; record `manifest_digest` | | |
| 11 | Restart Safari / relaunch home-screen app; reopen session; retrieve originals; independent SHA-256 match | | |
| 12 | Authenticate as **reviewer**; open sealed session; record attributable decision (disposition + rationale); record event id | | |
| 13 | Exercise consent withdrawal / local queue purge path; retain acknowledgement | | |
| 14 | List failures, usability issues, Safari quirks, and limitations | | |

## Captured identifiers (required for PASS)

```
capture_session_id:
claim_id:
consent_event_id:
manifest_digest:
review_event_id:
operator_notes:
```

## Gate outcomes for this run

| Gate | Result (PASS / FAIL / NOT RUN) | Notes |
|------|--------------------------------|-------|
| G1 Installability | | |
| G2 Touch | | |
| G3 Capture protocol | | |
| G4 Consent | | |
| G5 Connectivity / offline shell | | |
| G6 Reviewer path | | |
| G7 Staging (environment under test) | | Must be deployed staging, not laptop localhost |
| G8 Physical qualification | | This document |

## Sign-off

| Role | Name | Date | Signature / acknowledgement |
|------|------|------|------------------------------|
| Executor | | | |
| Owner / approver | | | |

**Overall “ready for system use on iPad?” after this run:** YES / NO  
(Only YES if every applicable gate above is PASS with retained evidence.)

## Explicit non-claims

- Completing this form does not authorize real-participant use, live payment, or dispatch.
- Localhost or CI results must not be entered as G7/G8 evidence.
- Advisory vision/quality output is never a PASS criterion for sealing or review.
