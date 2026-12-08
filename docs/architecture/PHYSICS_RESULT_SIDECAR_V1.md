# Physics Result Side-car v1

**Module:** `physics-result-sidecar-v1`  
**Status:** Client-side advisory attachment. Not original evidence. Not adjudication.

## Purpose

Bind a versioned `physics-indicators-v1` result object to a capture session on-device so the computation is not a disposable UI event.

## Storage

- Database: `claim2car-physics-sidecar` (IndexedDB)
- Store: `indicator_results`
- Scope indexes: `(tenantId, actorId, sessionId)`
- **Separate** from `claim2car-evidence` original-byte queue

## Record fields

| Field | Role |
|-------|------|
| `recordId` | UUID |
| `sidecarVersion` | `physics-result-sidecar-v1` |
| `indicatorsVersion` | must match indicators module |
| `tenantId` / `actorId` / `sessionId` | scope |
| `attachedAt` | ISO timestamp |
| `canonicalJson` | quantized canonical serialization |
| `sha256` | SHA-256 of `canonicalJson` |
| `result` | full indicators payload |
| `disclaimer` | permanent advisory language |

## Non-claims

- Not a substitute for sealed original photo bytes
- Not WORM / not court proof by itself
- Not total-loss or commercial disposition
- Hash verifies payload integrity on this device; server-side evidence spine integration is a later increment

## Integration

- `physics_indicators_ui.mjs` may call `attach` when operator has an active session identity
- Listing supports operator review of prior advisory runs for the session
- Shell SW should cache this module for offline use
