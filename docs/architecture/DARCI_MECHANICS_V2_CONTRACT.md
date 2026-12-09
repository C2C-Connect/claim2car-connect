# DARCI mechanics kernel v2 — measurement and substantiation contract

**Contract:** `darci-mechanics-v2`  
**Implementation:** `backend/app/physics/darci_measurement_v2.py`  
**Status:** Implemented calculation kernel; not field-qualified, not a vehicle appraisal, and not adjudication.

## Purpose

Provide a dimensionally correct, provenance-bound mechanics kernel that accepts supported inputs from acquisition and measurement systems. It replaces ambiguous force/stress/probability outputs with explicitly scoped engineering quantities.

This is an implementation contract, not a claim that Claim2Car currently has qualified collision inputs, calibrated residual-crush measurements, component material data, or a validated structural model.

## Governing distinctions

- Vehicle kinetic energy is energy in a stated reference frame. It is not automatically energy absorbed by one vehicle, one component, or one crush zone.
- Two-body relative translational kinetic energy uses reduced mass and closing speed. It is available relative energy before impact, not a vehicle-specific absorbed-energy allocation.
- F_avg = W/d is an average work-equivalent force only when W is the work allocated to the defined deformation mode/component and d is the corresponding displacement. It is not peak impact force.
- sigma_nom = F/A is nominal average stress over a defined loaded area. It is not local continuum stress in a rail, joint, weld, or member.
- r_y = sigma_nom/sigma_y is a dimensionless comparison, not a failure probability. It is meaningful only when stress and component-specific yield strength apply to the same component, condition, and loading direction.
- Peak acceleration requires a measured or reconstructed acceleration-time history. It cannot be inferred from average work-equivalent force divided by curb mass.
- No heuristic fracture probability, structural failure probability, total-loss probability, or total-loss decision is emitted by this kernel.

## Required measurement envelope

Every measured scalar must carry numeric value and explicit unit, method identifier/version, one or more source artifact references, and an explicitly supplied standard uncertainty. The v2 input type does not silently default uncertainty to zero. Spatial measurements additionally require coordinate frame and calibration reference/status.

Source references bind an artifact identifier to its SHA-256 digest and identify source type/description. Result envelopes preserve the complete source references (including digests), not just artifact IDs. Provenance-preserving result wrappers propagate first-order uncertainty for independent inputs and record that independence assumption. The hash establishes byte identity against the registered digest; it does not prove truth, capture time, capture location, or sensor calibration.

## Implemented equations

### Single-vehicle translational kinetic energy

E_k = 1/2 m v^2

Inputs: mass in kg and speed in m/s. The speed measurement must explicitly name its reference frame. Output is joules. The function does not infer energy absorbed in a collision.

### Two-body relative translational energy

E_rel = 1/2 mu v_rel^2, where mu = (m1 m2)/(m1 + m2)

Inputs: both masses in kg and closing speed in m/s. Output is joules in the two-body center-of-mass frame. The provenance-bearing result wrapper propagates first-order mass and closing-speed uncertainty under an explicit independence assumption and retains all distinct source digests. It does not allocate energy between vehicles or deformation zones.

### Average work-equivalent force

F_avg = W_component / d_component

Inputs: component/mode-allocated work in joules and corresponding deformation displacement in metres. Both records must identify the same component. The energy allocation must be independently supported. Total vehicle kinetic energy must not be passed as component work without an explicit, validated energy balance.

### Nominal average stress

sigma_nom,MPa = F_N / (A_m2 x 1,000,000)

The force and loaded-area records must identify the same component. The conversion is explicit: 1 MPa = 1,000,000 N/m^2. A force in newtons divided by area in square metres is pascals, not MPa.

### Yield ratio

r_y = sigma_nom,MPa / sigma_y,MPa

Material strength must be sourced to the specific component/material grade and applicable condition. The component-yield comparison requires matching component IDs for the stress measurement and material record, and retains the material source digest and uncertainty. Generic material-family constants are not component evidence.

### Johnson–Cook flow stress

sigma = [A + B epsilon_p^n] [1 + C ln(epsilon_dot/epsilon_dot_0)] [1 - (T*)^m]

The implementation requires explicit material parameters, plastic strain, strain rate in s^-1, reference strain rate in s^-1, and homologous temperature T* in [0,1]. The strain-hardening and thermal exponents must be positive; invalid or negative resulting flow stress is rejected. Road speed in km/h is not strain rate. The caller must establish model applicability and parameter provenance; evaluating the equation does not validate a component failure prediction. The provenance-bearing result wrapper also requires a caller-supplied combined output uncertainty from a material-test-specific uncertainty analysis, and the uncertainty analysis itself is retained as a source artifact; it deliberately does not invent constitutive-parameter uncertainty or covariance.

## Rejected input shortcuts

The v2 kernel rejects non-finite values, non-positive masses/areas/strengths/displacements, negative work/energy, missing source references, and invalid Johnson–Cook strain-rate/temperature inputs.

Prohibited:
- using one vehicle's road speed as collision closing speed without evidence and a stated reference frame;
- treating all vehicle kinetic energy as energy absorbed by one vehicle or zone;
- labeling W/d as peak force;
- labeling average force divided by mass as peak G;
- using generic zone cross-sectional areas as loaded areas;
- assigning generic material-family yield values to a specific component without a source;
- deriving strain rate from road speed;
- presenting hand-coded heuristic scores as calibrated probabilities.

## Relationship to existing code and product surface

The legacy backend/app/physics/darci.py implementation contains heuristic fields and assumptions from an earlier model. Its internal API route is marked deprecated and now returns explicit legacy/non-probability warnings. It is not the v2 mechanics authority and must not be used to make structural, total-loss, routing, payment, or safety decisions. Existing physics-indicators-v1 remains its separate, documented advisory product surface; this v2 kernel does not silently alter the frozen M1 claims2car-12-v1 capture contract.

Integration must pass provenance-bearing inputs into v2 and preserve result lineage in the session-scoped physics side-car. Until that integration and device/field validation are complete, this kernel is an implemented calculation library, not an operationally qualified instrument.

## Validation fixtures

Automated tests cover:
- 1,500 kg at 10 m/s = 75,000 J;
- two equal 1,500 kg masses at 10 m/s closing speed = 37,500 J relative energy;
- 75,000 J over 0.5 m = 150,000 N average work-equivalent force;
- 150,000 N over 0.01 m² = 15 MPa nominal average stress;
- 15 MPa / 300 MPa = 0.05 yield ratio;
- provenance requirements and invalid physical input rejection;
- two-body result uncertainty propagation, distinct-source retention and reference-frame requirement;
- Johnson–Cook result source retention (including the uncertainty budget), explicit combined uncertainty and unit guards;
- Johnson–Cook evaluation with explicit strain rate in s^-1.

Passing fixtures verifies arithmetic and input guards only. It does not establish field accuracy, material-model applicability, collision reconstruction validity, or forensic conclusions.
