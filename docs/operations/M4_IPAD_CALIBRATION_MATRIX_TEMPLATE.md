# M4 iPad Pro Calibration Matrix Template

**Device SKU:** 11-inch iPad Pro (M4) — fleet standard  
**Purpose:** Record depth/residual measurement error envelopes before promoting any sensor depth into product language.  
**Status:** Template only. Fill during lab sessions; store results under controlled ops records (not as marketing claims).

## Session header

| Field | Value |
|-------|-------|
| Date | |
| Operator | |
| Device serial / asset tag | |
| iPadOS version | |
| App / shell build | |
| Ambient notes | |

## Matrix cells

For each combination, record measured vs known residual (or object size), bias, and spread.

### Standoff bands (example)

- 0.5 m · 1.0 m · 1.5 m · 2.0 m

### Lighting

- overcast · shade · sun_direct · night_artificial

### Surface finish

- matte · glossy_white · glossy_black_metallic · chrome

### Per-cell log

| standoff_m | lighting | finish | known_m | measured_m | bias_m | notes | confidence_density |
|------------|----------|--------|---------|------------|--------|-------|--------------------|
| | | | | | | | |

## Confidence gate trial

| Zone size | Min density that still tracks known object | Fail mode observed |
|-----------|--------------------------------------------|--------------------|
| | | |

## Fixtures used

- Known box / plate dimensions:
- Controlled crush fixture id:
- Bilateral symmetry trial vehicle (if any):

## Envelope summary (fill after full matrix)

| Envelope id | Max |bias| (m) | 95% span (m) | Conditions included | Signed off |
|-------------|---------------|--------------|---------------------|------------|
| | | | | |

## Non-claims

Completed rows do not by themselves authorize product total-loss language. Promotion requires the Phase 1 exit criteria in `docs/architecture/RESIDUAL_CRUSH_AND_CALIBRATION_PHASE1.md`.
