# Physics Indicators v1 — Contract

**Module version:** `physics-indicators-v1`  
**Status:** Product advisory (offline). Not adjudication. Not field-qualified structural proof.

## Purpose

Provide a pure, offline, versioned structural **indicator** chain for Claim2Car Connect:

1. Kinetic energy \(E_k = \frac12 m v^2\)
2. Average work-energy force \(F = E_k / \max(d, 0.005)\)
3. Zone proxy stress \(\sigma = (F / A_{\mathrm{zone}}) \times 10^{-6}\) MPa
4. Yield ratio \(r_y = \sigma / \sigma_{\mathrm{yield}}\)
5. Elastic/plastic flag and `structuralConcern`

## Non-claims (permanent)

- Not a total-loss determination
- Not court-admissible structural proof by itself
- Not continuum stress in a rail or member
- Not measured impact speed (roadside \(v\) is assumed or banded)
- Not residual crush until Phase 1 reference geometry is qualified
- Does not override human review or commercial disposition

## Speed handling (Goji Labs hardening)

Roadside impact speed is almost never known. The module **must not** treat a single operator-entered \(v\) as ground truth.

Supported modes:

| Mode | Behavior |
|------|----------|
| `banded` (default) | Evaluate low / moderate / severe assumed closing-speed bands |
| `inverted` | Report minimum assumed \(\Delta v\) (and \(E_k\)) at which \(r_y = 1\) for the given \(d\) |
| `single_assumed` | One explicit assumed speed, labeled as assumed |

Default bands (kph): 15 / 40 / 70. Product language only — not measurements.

## Interval-ready schema

Materials and zone tables store numeric values as `{ "min": number, "max": number }`. Phase 0 uses point values (`min === max`). Later phases may widen envelopes without breaking the evidence schema.

Result objects expose `ry_interval` and quantized numerics for hashing.

## Deterministic hashing

Floats intended for the evidence spine must pass through `quantizeForHash` (default 6 decimal places) before canonical JSON serialization (`canonicalPayloadForHash`). This reduces IEEE-754 drift across iOS/WASM updates.

## Tables

- `app/web/assets/physics/materials-v1.json` — representative quasi-static yield (MPa)
- `app/web/assets/physics/zones-v1.json` — order-of-magnitude zone areas (m²)

Both are data, not code. Version strings are embedded in every result.

## Guards

- Mass clamp: 500–5000 kg
- Depth floor: 5 mm
- Low-impact sanity note: \(E_k < 20\,\mathrm{kJ}\) ∧ \(r_y < 0.5\) ∧ \(v < 25\,\mathrm{kph}\)
- Severe-impact guard: \(E_k > 400\,\mathrm{kJ}\) ∧ \(d > 0.40\,\mathrm{m}\) → forces `structuralConcern`

`structuralConcern` is true if any evaluated band has \(r_y > 1\) or the severe guard fires.

## Relationship to damage localization

`app/damage_localization.py` remains image-space only and refuses to invent physical depth or area. Phase 0 depth is operator-supplied (`depthSource`: manual | estimate | lidar placeholder | unknown). Metric residual crush is a later phase.

## Offline / iPad

Assets are listed in the PWA shell service worker (`claim2car-shell-v3`) so the module and tables load offline after one online visit on the issued iPad Pro fleet.

## Promotion boundary

This module may raise advisory `structuralConcern`. It may not silently drive dealer/shop routing or total-loss language. Promotion of stronger policy requires a named validation packet (fixtures + field sample + error bounds) under the unified physics plan Phases 1–4.
