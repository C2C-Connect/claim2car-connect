# Residual Crush & Calibration — Phase 1 Contract

**Status:** Architecture + schema substrate. Not field-qualified. Not metric product truth.

## Why this exists

`physics-indicators-v1` consumes a depth `d`. On a tow scene, **LiDAR/monocular range to the damaged surface is not residual crush**.

\[
 d_{\mathrm{residual}} = z_{\mathrm{damaged}} - z_{\mathrm{reference}}
\]

Without a reference geometry strategy, feeding raw range into the indicators module misnames the measurement and inflates confidence.

## Reference geometry tiers (roadmap)

| Tier | Strategy | Notes |
|------|----------|-------|
| 1 | Local boundary plane / spline | Fit undamaged adjacent structure (A-pillar, roof rail, undamaged fender edge) |
| 2 | Bilateral symmetry + ICP | Scan undamaged opposite side; register to damaged side (strong for corner hits) |
| 3 | Parametric body-class mesh prior | VIN/body-class silhouette aligned to capture |
| Fallback | Manual operator depth | Explicit `depthSource=manual` / `estimate`; already supported by indicators |

Implement in order; each tier must carry `reference_strategy` on every residual-crush artifact.

## Depth sensor reality (Apple dToF)

Clearcoat, metallic flake, chrome, and black paint cause multipath and dropouts, especially in direct sun. Phase 1 calibration **must** expand beyond distance × lighting:

**Matrix axes**

- Distance / standoff bands
- Lighting: overcast, shade, sun_direct, night_artificial
- Surface finish: matte, glossy_white, glossy_black_metallic, chrome

**Hard pre-flight gate (when sensor path is live)**

- RGB sharpness / glare (existing quality direction)
- Depth confidence-map density above a device-specific floor for the active zone

Low confidence density → block or force manual/estimate path; do not silently publish “metric” residual crush.

## Calibration kit (issued M4 11" fleet)

Before trusting any envelope:

1. Known-dimension reference objects at multiple standoffs
2. Controlled crush fixtures (or known residual profiles)
3. Full distance × lighting × finish matrix on the **same** SKU issued to tow units
4. Record error envelopes and `calibration_envelope_id`
5. Golden-vector checks for any fusion math (NaN, negative, unit guards)

Homogeneous MDM kiosk deployment remains mandatory so envelopes transfer across the fleet.

## Schema

See `app/web/assets/physics/residual_crush_input_v0.json`.

- All metric fields interval-ready `[min, max]`
- Provenance: sensor, reference strategy, finish, lighting, device SKU, envelope id
- Feeds `physics-indicators-v1` only when an explicit residual value is supplied; until then operators use manual/estimate depth

## Product boundary

| Allowed now | Not allowed until validation packet |
|-------------|-------------------------------------|
| Schema + contract on main | Claiming cm-class residual crush in UI as truth |
| Manual/estimate depth into indicators | Volumetric cm³ as product output |
| Shadow logging of experimental depth | Auto total-loss or routing from depth |
| Confidence gate design | Skipping surface-finish calibration |

## Relationship to later phases

- Phase 2 reduced-order elements need **residual** crush profiles, not raw range
- Phase 3 JC element evaluation inherits the same measurement honesty
- Dual-model (CRASH3-style vs JC) shadow disagreement remains a Phase 3–4 validation filter

## Exit criteria for “Phase 1 measurement ready”

- [ ] Residual = damaged − reference implemented for at least Tier 1 or 2 on M4 SKU
- [ ] Calibration matrix executed; envelopes published with id
- [ ] Confidence-map density gate enforced on live sensor path
- [ ] Residual artifacts hashed into evidence spine with full provenance
- [ ] Indicators consume residual `d` with `depthSource` reflecting true origin
- [ ] No product copy claims court-ready structural proof from depth alone
