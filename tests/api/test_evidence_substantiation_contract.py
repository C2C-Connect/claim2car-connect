from unittest import TestCase
from uuid import uuid4

from pydantic import ValidationError

from app.evidence_substantiation import EvidenceSubstantiationContract
from app.capture_protocols import resolve_capture_protocol


def envelope():
    session_id, acquisition_id, artifact_id = uuid4(), uuid4(), uuid4()
    measurement_id, inference_id = uuid4(), uuid4()
    return {
        "contract_version": "1.2.0",
        "session_id": str(session_id),
        "capture_protocol_version": "claims2car-12-v1",
        "capture_slots": [{"slot_id": slot, "status": "SAFETY_EXCEPTION", "reason_code": "NOT_IN_FIXTURE"} for slot in resolve_capture_protocol().slots],
        "acquisitions": [{
            "acquisition_id": str(acquisition_id),
            "artifact": {
                "artifact_id": str(artifact_id), "sha256": "a" * 64, "byte_length": 128,
                "mime_type": "image/jpeg", "role": "ORIGINAL",
            },
            "modality": "IMAGE", "captured_at_utc": "2026-11-26T12:00:00Z",
            "time_source": "DEVICE_CLOCK", "actor_id": "operator-1", "device_id": "tablet-1",
            "raw_unmodified": True, "sensor_metadata": {"orientation": "landscape"},
            "camera_calibration_status": "PRESENT", "camera_calibration_uncertainty_flags": [],
            "camera_calibration": {
                "camera_model": "qualified-camera-profile", "image_width_px": 4032, "image_height_px": 3024,
                "intrinsics_3x3": [1, 0, 0, 0, 1, 0, 0, 0, 1],
                "distortion_coefficients": [0.01, -0.02], "calibration_source": "device-capture-api",
                "source_api": "AVFoundation.AVCameraCalibrationData", "calibration_error_px": 0.2,
            },
        }],
        "quality_assessments": [{
            "quality_id": str(uuid4()), "artifact_id": str(artifact_id),
            "metric": "LAPLACIAN_VARIANCE", "observed_value": 125.0, "comparator": "GTE",
            "threshold_policy_id": "image-quality-v1", "threshold_policy_version": "1.0.0",
            "threshold_values": [100.0], "result": "PASS", "method_version": "opencv-4.x",
            "advisory_only": True,
        }],
        "measurements": [{
            "measurement_id": str(measurement_id), "source_acquisition_ids": [str(acquisition_id)],
            "method_id": "test-distance-method", "method_version": "0.1.0", "value": 2.4,
            "unit": "m", "coordinate_frame": "vehicle-frame-v1",
            "uncertainty": {"kind": "BOUNDED_INTERVAL", "lower_bound": 2.3, "upper_bound": 2.5},
            "calibration_acquisition_ids": [], "limitations": ["synthetic fixture only"],
        }],
        "inferences": [{
            "inference_id": str(inference_id), "input_acquisition_ids": [str(acquisition_id)],
            "input_measurement_ids": [str(measurement_id)], "method_id": "test-inference",
            "method_version": "0.1.0", "proposition": "A bounded test proposition",
            "result": "inconclusive in synthetic fixture", "status": "INCONCLUSIVE",
            "confidence": None, "confidence_calibrated": False, "decision_eligibility": "M1_ELIGIBLE", "assumptions": [],
            "alternatives": ["alternative explanation"], "missing_inputs": [],
            "source_references": ["synthetic-fixture://reference"],
        }],
        "decisions": [{
            "decision_id": str(uuid4()), "input_inference_ids": [str(inference_id)],
            "action": "HUMAN_REVIEW", "reason_codes": ["INSUFFICIENT_TELEMETRY"],
            "decided_by": "reviewer-1", "decided_at_utc": "2026-11-26T12:05:00Z", "time_source": "SERVER_RECEIPT",
        }],
        "custody": {
            "event_chain_tip_sha256": "b" * 64, "event_chain_tip_sequence": 17,
            "hash_chain_version": "faos-chain-v1", "manifest_sha256": "c" * 64,
            "merkle_root_sha256": "d" * 64, "merkle_tree_version": "faos-merkle-v1",
            "merkle_leaf_count": 16, "hash_algorithm": "SHA-256",
            "serialization_version": "faos-event-v1", "storage_claim": "APPEND_ONLY_EVENT_LEDGER",
            "certification_status": "NOT_CERTIFIED",
        },
    }


class EvidenceSubstantiationContractTests(TestCase):
    def assert_contract_error(self, data, message):
        with self.assertRaisesRegex(ValidationError, message):
            EvidenceSubstantiationContract.model_validate(data)

    def test_contract_accepts_distinct_layers_and_explicit_uncertainty(self):
        model = EvidenceSubstantiationContract.model_validate(envelope())
        self.assertEqual(model.contract_version, "1.2.0")
        self.assertTrue(model.acquisitions[0].raw_unmodified)
        self.assertTrue(model.quality_assessments[0].advisory_only)
        self.assertEqual(model.measurements[0].uncertainty.kind, "BOUNDED_INTERVAL")
        self.assertEqual(model.inferences[0].status, "INCONCLUSIVE")
        self.assertEqual(model.decisions[0].action, "HUMAN_REVIEW")
        self.assertEqual(model.custody.certification_status, "NOT_CERTIFIED")

    def test_original_artifact_cannot_claim_a_derivative_transformation(self):
        data = envelope()
        data["acquisitions"][0]["artifact"]["transformation_id"] = "rectify-v1"
        self.assert_contract_error(data, "ORIGINAL_MUST_NOT_HAVE_TRANSFORMATION")

    def test_derivative_requires_parent_and_transformation(self):
        data = envelope()
        artifact = data["acquisitions"][0]["artifact"]
        artifact["role"] = "DERIVATIVE"
        artifact["parent_artifact_id"] = None
        self.assert_contract_error(data, "DERIVATIVE_REQUIRES_PARENT_AND_TRANSFORMATION")

    def test_acquisition_time_must_be_explicit_utc(self):
        data = envelope()
        data["acquisitions"][0]["captured_at_utc"] = "2026-11-26T12:00:00-06:00"
        self.assert_contract_error(data, "CAPTURE_TIMESTAMP_MUST_BE_UTC")

    def test_measurement_must_reference_known_acquisition(self):
        data = envelope()
        data["measurements"][0]["source_acquisition_ids"] = [str(uuid4())]
        self.assert_contract_error(data, "MEASUREMENT_REFERENCES_UNKNOWN_ACQUISITION")

    def test_inference_cannot_publish_uncalibrated_probability(self):
        data = envelope()
        data["inferences"][0]["confidence"] = 0.67
        data["inferences"][0]["confidence_calibrated"] = False
        self.assert_contract_error(data, "UNCALIBRATED_CONFIDENCE_FORBIDDEN")

    def test_abstention_requires_a_missing_input_reason(self):
        data = envelope()
        data["inferences"][0]["status"] = "ABSTAINED"
        data["inferences"][0]["missing_inputs"] = []
        self.assert_contract_error(data, "ABSTENTION_REQUIRES_MISSING_INPUT_REASON")

    def test_decision_cannot_reference_unknown_inference(self):
        data = envelope()
        data["decisions"][0]["input_inference_ids"] = [str(uuid4())]
        self.assert_contract_error(data, "DECISION_REFERENCES_UNKNOWN_INFERENCE")

    def test_qualified_certification_requires_certifier_and_certificate_artifact(self):
        data = envelope()
        data["custody"]["certification_status"] = "CERTIFIED_BY_QUALIFIED_PERSON"
        data["custody"]["certification_basis"] = "FRE_902_14"
        self.assert_contract_error(data, "QUALIFIED_CERTIFICATION_REQUIRES_BASIS_CERTIFIER_AND_CERTIFICATE")

    def test_raw_original_must_remain_unmodified(self):
        data = envelope()
        data["acquisitions"][0]["raw_unmodified"] = False
        self.assert_contract_error(data, "ORIGINAL_ACQUISITION_MUST_BE_UNMODIFIED")

    def test_quality_assessment_must_reference_a_registered_original_or_derivative(self):
        data = envelope()
        data["quality_assessments"][0]["artifact_id"] = str(uuid4())
        self.assert_contract_error(data, "QUALITY_REFERENCES_UNKNOWN_ARTIFACT")

    def test_merkle_root_requires_tree_version_and_leaf_count(self):
        data = envelope()
        data["custody"]["merkle_leaf_count"] = None
        self.assert_contract_error(data, "MERKLE_ROOT_REQUIRES_TREE_VERSION_AND_LEAF_COUNT")

    def test_browser_calibration_absence_is_explicit(self):
        data = envelope()
        acquisition = data["acquisitions"][0]
        acquisition["camera_calibration"] = None
        acquisition["camera_calibration_status"] = "UNAVAILABLE_BROWSER_SANDBOX"
        acquisition["camera_calibration_uncertainty_flags"] = ["INTRINSICS_UNAVAILABLE", "DISTORTION_UNAVAILABLE"]
        model = EvidenceSubstantiationContract.model_validate(data)
        self.assertIsNone(model.acquisitions[0].camera_calibration)

    def test_present_calibration_requires_sensor_payload(self):
        data = envelope()
        data["acquisitions"][0]["camera_calibration"] = None
        with self.assertRaisesRegex(ValidationError, "CALIBRATION_PRESENT_REQUIRES_SENSOR_PAYLOAD"):
            EvidenceSubstantiationContract.model_validate(data)

    def test_absent_calibration_requires_uncertainty_flags(self):
        data = envelope()
        acquisition = data["acquisitions"][0]
        acquisition["camera_calibration"] = None
        acquisition["camera_calibration_status"] = "UNAVAILABLE_BROWSER_SANDBOX"
        acquisition["camera_calibration_uncertainty_flags"] = []
        with self.assertRaisesRegex(ValidationError, "CALIBRATION_ABSENCE_REQUIRES_UNCERTAINTY_FLAGS"):
            EvidenceSubstantiationContract.model_validate(data)

    def test_capture_slots_must_match_frozen_12_v1(self):
        data = envelope()
        data["capture_slots"][0]["slot_id"] = "invented_slot"
        with self.assertRaisesRegex(ValidationError, "CAPTURE_SLOTS_MUST_MATCH_CLAIMS2CAR_12_V1_EXACTLY"):
            EvidenceSubstantiationContract.model_validate(data)

    def test_safety_exception_slot_requires_reason(self):
        data = envelope()
        data["capture_slots"][0]["reason_code"] = None
        with self.assertRaisesRegex(ValidationError, "NON_CAPTURED_SLOT_REQUIRES_REASON_AND_NO_ARTIFACT"):
            EvidenceSubstantiationContract.model_validate(data)

    def test_captured_slot_artifact_must_resolve(self):
        data = envelope()
        data["capture_slots"][0] = {"slot_id": "vin_ocr", "status": "CAPTURED", "artifact_id": str(uuid4())}
        with self.assertRaisesRegex(ValidationError, "CAPTURE_SLOT_REFERENCES_UNKNOWN_ARTIFACT"):
            EvidenceSubstantiationContract.model_validate(data)


    def test_certified_timestamp_must_be_valid_utc(self):
        data = envelope()
        data["custody"].update({
            "certification_status": "CERTIFIED_BY_QUALIFIED_PERSON",
            "certification_basis": "FRE_902_14",
            "certifier_identity": "qualified-reviewer",
            "certificate_artifact_id": str(uuid4()),
            "certifier_qualification_reference": "qualification://reviewer",
            "certified_at_utc": "yesterday",
        })
        self.assert_contract_error(data, "INVALID_CAPTURE_TIMESTAMP")

    def test_metric_measurement_requires_calibration_or_explicit_limitation(self):
        data = envelope()
        data["measurements"][0]["limitations"] = []
        self.assert_contract_error(data, "METRIC_MEASUREMENT_REQUIRES_CALIBRATION_OR_LIMITATION")

    def test_inference_requires_evidence_inputs(self):
        data = envelope()
        data["inferences"][0]["input_acquisition_ids"] = []
        data["inferences"][0]["input_measurement_ids"] = []
        data["inferences"][0]["source_references"] = []
        self.assert_contract_error(data, "INFERENCE_REQUIRES_EVIDENCE_INPUTS")

    def test_derivative_parent_must_be_registered(self):
        data = envelope()
        artifact = data["acquisitions"][0]["artifact"]
        artifact.update({"role": "DERIVATIVE", "parent_artifact_id": str(uuid4()), "transformation_id": "rectify-v1"})
        data["acquisitions"][0]["raw_unmodified"] = False
        self.assert_contract_error(data, "DERIVATIVE_PARENT_ARTIFACT_NOT_REGISTERED")

    def test_contract_and_protocol_versions_are_required(self):
        data = envelope()
        data.pop("contract_version")
        self.assert_contract_error(data, "contract_version")
        data = envelope()
        data.pop("capture_protocol_version")
        self.assert_contract_error(data, "capture_protocol_version")

    def test_quality_assessment_cannot_be_non_advisory(self):
        data = envelope()
        data["quality_assessments"][0]["advisory_only"] = False
        self.assert_contract_error(data, "advisory_only")

    def test_duplicate_record_ids_are_rejected(self):
        data = envelope()
        duplicate = dict(data["acquisitions"][0])
        data["acquisitions"].append(duplicate)
        self.assert_contract_error(data, "DUPLICATE_ACQUISITION_ID")

    def test_research_only_inference_cannot_drive_m1_decision(self):
        data = envelope()
        data["inferences"][0]["decision_eligibility"] = "RESEARCH_ONLY"
        self.assert_contract_error(data, "RESEARCH_ONLY_INFERENCE_CANNOT_DRIVE_M1_DECISION")

    def test_contract_models_are_deeply_frozen_and_collections_are_immutable(self):
        data = envelope()
        data["acquisitions"][0]["sensor_metadata"] = {
            "orientation": "landscape",
            "nested": {"flags": ["calibrated", "device-reported"]},
        }
        model = EvidenceSubstantiationContract.model_validate(data)
        with self.assertRaises(ValidationError):
            model.session_id = uuid4()
        with self.assertRaises(AttributeError):
            model.capture_slots.append(model.capture_slots[0])
        metadata = model.acquisitions[0].sensor_metadata
        with self.assertRaises(TypeError):
            metadata["orientation"] = "portrait"
        with self.assertRaises(TypeError):
            metadata |= {"extra": "caller-mutated"}
        with self.assertRaises(TypeError):
            metadata["nested"]["source"] = "caller-mutated"
        with self.assertRaises(AttributeError):
            metadata["nested"]["flags"].append("caller-mutated")
        serialized = model.model_dump(mode="json")
        self.assertEqual(
            serialized["acquisitions"][0]["sensor_metadata"]["nested"]["flags"],
            ["calibrated", "device-reported"],
        )

    def test_cloud_worm_claim_is_not_available_in_application_contract(self):
        data = envelope()
        data["custody"]["storage_claim"] = "CLOUD_WORM_VERIFIED"
        with self.assertRaises(ValidationError):
            EvidenceSubstantiationContract.model_validate(data)
 
    def test_derivative_cannot_reference_itself_as_parent(self):
        data = envelope()
        artifact = data["acquisitions"][0]["artifact"]
        artifact.update({"role": "DERIVATIVE", "parent_artifact_id": artifact["artifact_id"], "transformation_id": "crop-v1"})
        data["acquisitions"][0]["raw_unmodified"] = False
        self.assert_contract_error(data, "DERIVATIVE_PARENT_CANNOT_BE_SELF")

    def test_merkle_tree_version_must_not_be_empty(self):
        data = envelope()
        data["custody"]["merkle_tree_version"] = ""
        self.assert_contract_error(data, "string_too_short")

    def test_qualitative_uncertainty_cannot_claim_coverage_probability(self):
        data = envelope()
        data["measurements"][0]["uncertainty"] = {
            "kind": "QUALITATIVE_LIMITATION", "limitation": "visual estimate only",
            "coverage_probability": 0.95,
        }
        self.assert_contract_error(data, "QUALITATIVE_LIMITATION_REQUIRED")

    def test_decision_requires_timestamp_source(self):
        data = envelope()
        data["decisions"][0].pop("time_source")
        self.assert_contract_error(data, "time_source")

    def test_decision_reason_codes_cannot_be_blank(self):
        data = envelope()
        data["decisions"][0]["reason_codes"] = ["   "]
        self.assert_contract_error(data, "DECISION_REASON_CODE_MUST_BE_NONEMPTY")

    def test_derivative_lineage_cycle_is_rejected(self):
        data = envelope()
        first = data["acquisitions"][0]
        second = dict(first)
        first_artifact = first["artifact"]
        second_artifact_id = str(uuid4())
        first_artifact.update({"role": "DERIVATIVE", "parent_artifact_id": second_artifact_id, "transformation_id": "crop-v1"})
        first["raw_unmodified"] = False
        second["acquisition_id"] = str(uuid4())
        second["artifact"] = {
            **first_artifact, "artifact_id": second_artifact_id,
            "parent_artifact_id": first_artifact["artifact_id"],
        }
        second["raw_unmodified"] = False
        data["acquisitions"].append(second)
        self.assert_contract_error(data, "DERIVATIVE_LINEAGE_CYCLE")

    def test_image_acquisition_must_explicitly_state_calibration_availability(self):
        data = envelope()
        data["acquisitions"][0]["camera_calibration_status"] = "NOT_APPLICABLE"
        with self.assertRaisesRegex(ValidationError, "CAMERA_CALIBRATION_STATUS_REQUIRED_FOR_IMAGE_ACQUISITION"):
            EvidenceSubstantiationContract.model_validate(data)
