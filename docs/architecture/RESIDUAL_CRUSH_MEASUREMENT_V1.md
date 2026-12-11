# Residual Crush Measurement v1

**Implementation status:** executable, provenance-bound interval calculation.  
**Field qualification:** NOT ESTABLISHED.  
**Product authority:** no structural-failure or total-loss authority.

## Implemented behavior

`backend/app/physics/residual_crush_measurement_v1.py` computes the signed
reference-relative displacement:

`d_residual = z_damaged - z_reference`

Both surface coordinates must use the same coordinate frame and a positive
inward local-surface-normal convention. The result is interval-valued and uses
conservative interval subtraction. The supplied calibration envelope's
maximum absolute difference error expands both ends of the interval.

The live calibrated path currently accepts Tier 1 local boundary plane or
Tier 2 bilateral symmetry / ICP reference strategies. It rejects unsupported
strategies, mismatched coordinate frames, mismatched device SKU, surface
finish, lighting, out-of-range standoff, and insufficient depth-confidence
density.

Every result retains references to the damaged-surface artifact, reference
artifact, and calibration artifact. An experimental calibration envelope
produces `EXPERIMENTAL_ONLY` and `metric_eligible=false`. A caller-supplied
validated envelope produces `ENVELOPE_BOUND_NOT_FIELD_QUALIFIED`; the code does
not independently validate or certify the envelope. `metric_eligible` remains
false for every result until physical device qualification and independent
acceptance occur outside this module.

## Explicit boundaries

- Raw LiDAR range is not residual crush.
- This module does not implement LiDAR capture, point-cloud registration, or
  calibration-matrix execution on the physical iPad.
- It does not infer volume, absorbed energy, fracture probability, structural
  failure, fault, or total loss.
- No field accuracy claim is made until a device-specific calibration packet
  is executed and independently accepted.
- Do not feed this result into an adjudication or commercial-routing decision.

## Acceptance evidence still required for field qualification

1. M5 device-specific known-dimension and controlled-profile calibration.
2. Distance × lighting × surface-finish matrix with retained raw observations.
3. Independently reviewed error envelope and calibration artifact.
4. Physical iPad capture and confidence-density behavior.
5. Evidence-spine attachment of the exact measurement inputs and result.
