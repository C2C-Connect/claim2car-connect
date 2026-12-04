# Evidence Measurement and Substantiation Contract v1.2.0

**Status:** executable server contract; controlled M1 intake boundary  
**Server authority:** `app/evidence_substantiation.py`  
**TypeScript mirror:** `frontend/src/modules/evidence/evidence_substantiation_v1.d.mts`  
**Regression tests:** `tests/api/test_evidence_substantiation_contract.py`

Version 1.2.0 supersedes 1.1.0. It preserves the frozen `claims2car-12-v1` capture protocol and adds required decision timestamp provenance, non-empty decision reason codes, stricter custody and uncertainty validation, and acyclic derivative lineage. The Pydantic model is authoritative; the TypeScript declaration is a compile-time mirror only. Unknown fields are rejected. A schema change that affects interpretation or required fields must receive a new contract version.

## Frozen M1 capture protocol

New M1 cases use `claims2car-12-v1`. The contract validates the exact ordered 12-slot list from `app.capture_protocols.resolve_capture_protocol()`:

`vin_ocr`, `doc_ocr`, `front`, `front_left`, `driver_side`, `rear_left`, `rear`, `rear_right`, `passenger_side`, `front_right`, `interior_front`, `undercarriage_engine`.

Historical 16-point protocols remain read/readback compatibility only. A slot is `CAPTURED`, `SAFETY_EXCEPTION`, or `NOT_APPLICABLE`; non-captured slots require a reason and captured slots must resolve to an acquired artifact. Roadside safety exceptions and pause/abort behavior are valid recorded outcomes. The contract does not authorize expanded document collection or broader OCR extraction beyond the separately approved disclosure and consent scope.

## Layer contract

| Layer | Record | Required boundary |
|---|---|---|
| Acquisition | `AcquisitionRecord` / `ArtifactReference` | Identify original bytes by artifact ID, SHA-256, byte length and MIME type; record actor, device, UTC capture time and time source. Originals must be declared unmodified. A derivative requires a registered parent and transformation ID. Self-parenting, cyclic lineage and duplicate record IDs are rejected. |
| Sensor metadata | `CameraCalibration` | Preserve camera model, dimensions, intrinsics, distortion, calibration source/API and error only when actually supplied by the capture API. Native iOS may record AVFoundation calibration when present. Browser fallback records absence and uncertainty explicitly; calibration must never be fabricated. |
| Acquisition quality | `QualityAssessment` | Record metric, method version and versioned threshold policy. Quality is advisory only; it does not rewrite originals, certify measurement accuracy, establish damage, or authorize a decision. |
| Measurement | `MeasurementRecord` / `Uncertainty` | Link source acquisitions, method/version, units, coordinate frame and uncertainty. Metric measurements require calibration references or explicit limitations. A qualitative limitation cannot claim numeric coverage probability. |
| Inference | `InferenceRecord` | Link at least one source acquisition or measurement and retain method/version, proposition, result, assumptions, alternatives, missing inputs, source references and vehicle applicability. Confidence is rejected unless marked calibrated. Abstention requires a missing-input reason. |
| Decision | `DecisionRecord` | Link one or more inferences; record actor, UTC decision time, an explicit time source, and non-empty reason codes. Research-only inferences cannot drive M1 decisions. Human review and abstention remain available; the contract does not authorize payment, dispatch or marketplace action. |
| Custody | `CustodyAttestation` | Bind event-chain tip, sequence, hash-chain version and manifest digest. A Merkle root must include a non-empty tree version and positive leaf count. The default storage claim is `APPEND_ONLY_EVENT_LEDGER`, not physical WORM. |

## Non-negotiable invariants

1. Original media bytes are never rectified, cropped, annotated, recompressed or model-processed in place. Every derivative is a separate artifact with parent ID and transformation ID; the derivative graph must be acyclic.
2. Timestamps are UTC values with explicit source labels. A device clock is not a trusted timestamp.
3. Sensor presence is not sensor qualification. Preserve calibration only when a supported acquisition path actually supplies it.
4. Pixel-to-metric, stand-off, point-cloud surface and other measurements must identify method, coordinate frame, calibration/reference inputs and uncertainty. If absent, record a limitation or abstain.
5. A model vote is not a calibrated probability. Uncalibrated confidence is rejected; missing, conflicting or out-of-domain inputs should produce an inconclusive result or abstention and human review.
6. Quality assessments are advisory. They cannot be promoted into verified findings or used to infer absence/presence of damage.
7. Research-only inference records cannot be inputs to M1 decisions. Physics, localized stress, velocity/energy and Shannon deformation-entropy work remains detached research/shadow telemetry.
8. The local client outbox and PostgreSQL event journal are an append-only event ledger, not physical WORM. Cloud WORM archival is a separate infrastructure requirement and must be independently provisioned and verified before any product claim.
9. Certification fields describe a process; the schema does not certify the system, qualify a person, establish a trusted timestamp, provide external notarization or determine legal admissibility. FRE 902(13)/(14) status requires a named qualified certifier, basis, qualification reference, certificate artifact and UTC certification time.

## M1 acceptance boundary

M1 may use acquisition and custody records for controlled intake, original preservation, consent/identity linkage, offline synchronization, server verification and reviewer retrieval. Image quality remains advisory. Measurement and inference structures preserve lineage and uncertainty, but LiDAR volumetric crush measurement, CRASH3 outcome adjudication, structural-yield decisions, autonomous repair/total-loss decisions, live payment and dispatch are not M1 acceptance criteria.

## Verification limits

The contract tests validate schema invariants and reference resolution only. They do not validate camera calibration, image-quality thresholds, metric accuracy, model performance, physical WORM controls, backup/restore, field-device qualification or legal sufficiency. Server-side SHA-256 recomputation, manifest verification and tamper rejection must be proven by their separate integration tests; a digest proves byte equality to that digest, not authenticity of the original capture.
