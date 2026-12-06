from __future__ import annotations

from hashlib import sha256

import pytest

from app.capture_protocols import (
    DEFAULT_CAPTURE_PROTOCOL,
    FAOS_CAPTURE_PROTOCOL,
    LEGACY_CAPTURE_PROTOCOL,
    HISTORICAL_16_V1_CAPTURE_PROTOCOL,
    resolve_capture_protocol,
    INCIDENT_DOCUMENT_CAPTURE_PROTOCOL,
    require_implemented_protocol,
)
from app.damage_localization import DamageLocalizationError, DamageRegion, DamageObservationAdapter, zone_for_slot
from app.evidence_manifest import ManifestEntry, build_manifest, verify_manifest
from app.capture_workflow import CaptureWorkflow, LocalDraftStore

EXPECTED_16 = (
    "00_front_exterior", "01_front_right_exterior", "02_right_side_exterior", "03_rear_right_exterior",
    "04_rear_exterior", "05_rear_left_exterior", "06_left_side_exterior", "07_front_left_exterior",
    "08_wheel_front_left", "09_wheel_front_right", "10_wheel_rear_right", "11_wheel_rear_left",
    "12_cabin_front_airbags", "13_instrument_cluster_odometer", "14_physical_vin",
    "15_license_and_insurance_docs",
)


EXPECTED_FAOS_16=("00_front_exterior","01_front_right_exterior","02_right_side_exterior","03_rear_right_exterior","04_rear_exterior","05_rear_left_exterior","06_left_side_exterior","07_front_left_exterior","08_front_left_structural","09_front_right_structural","10_rear_right_structural","11_rear_left_structural","12_front_cabin_restraints","13_rear_cabin_restraints","14_instrument_cluster_telemetry","15_vehicle_identity_vin")

def _entries(slots):
    return tuple(
        ManifestEntry(f"artifact-{index}", slot, sha256(f"bytes-{index}".encode()).hexdigest())
        for index, slot in enumerate(slots, start=1)
    )


def test_historical_16_v1_contract_remains_immutable():
    protocol = resolve_capture_protocol(HISTORICAL_16_V1_CAPTURE_PROTOCOL)
    assert protocol.version == "claims2car-16-v1"
    assert protocol.status == "implemented"
    assert protocol.slots == EXPECTED_16
    assert len(protocol.descriptions) == 16

@pytest.mark.parametrize(
    ("slot", "zone"),
    [
        ("front", "front"), ("front_left", "front"), ("driver_side", "side"),
        ("rear_left", "rear"), ("rear", "rear"), ("rear_right", "rear"),
        ("passenger_side", "side"), ("front_right", "front"),
    ],
)
def test_frozen_12_v1_exterior_slots_map_to_broad_vehicle_zones(slot, zone):
    assert zone_for_slot(slot, DEFAULT_CAPTURE_PROTOCOL) == zone



def test_legacy_12_v1_remains_selectable_and_unchanged():
    protocol = resolve_capture_protocol(LEGACY_CAPTURE_PROTOCOL)
    assert protocol.version == "claims2car-12-v1"
    assert protocol.status == "implemented"
    assert protocol.slots == (
        "vin_ocr", "doc_ocr", "front", "front_left", "driver_side", "rear_left",
        "rear", "rear_right", "passenger_side", "front_right", "interior_front",
        "undercarriage_engine",
    )


def test_new_capture_workflow_defaults_to_frozen_12_v1():
    current = CaptureWorkflow("session-12")
    assert current.protocol_version == DEFAULT_CAPTURE_PROTOCOL
    assert current.pending_slots() == resolve_capture_protocol(DEFAULT_CAPTURE_PROTOCOL).slots
    assert len(current.pending_slots()) == 12


def test_local_draft_store_defaults_to_12_v1_contract():
    draft = LocalDraftStore({})
    assert draft.protocol_version == DEFAULT_CAPTURE_PROTOCOL
    with pytest.raises(Exception, match="UNKNOWN_SLOT"):
        draft.save_artifact("s", "front_center", "a", "a" * 64, 1)
    draft.save_artifact("s", "vin_ocr", "b", "b" * 64, 1)
    assert draft.resume()["capture_protocol_version"] == DEFAULT_CAPTURE_PROTOCOL


def test_manifest_digest_and_verification_bind_exact_protocol_version():
    slots16 = EXPECTED_16
    slots12 = resolve_capture_protocol(LEGACY_CAPTURE_PROTOCOL).slots
    manifest16 = build_manifest("session-16", _entries(slots16), HISTORICAL_16_V1_CAPTURE_PROTOCOL)
    manifest12 = build_manifest("session-12", _entries(slots12), LEGACY_CAPTURE_PROTOCOL)
    assert manifest16.shot_list_version == HISTORICAL_16_V1_CAPTURE_PROTOCOL
    assert manifest12.shot_list_version == LEGACY_CAPTURE_PROTOCOL
    assert len(manifest16.entries) == 16 and len(manifest12.entries) == 12
    bytes16 = {entry.artifact_id: f"bytes-{index}".encode() for index, entry in enumerate(manifest16.entries, start=1)}
    assert verify_manifest("session-16", manifest16, manifest16.digest(), bytes16)
    assert not verify_manifest("session-16", manifest12, manifest12.digest(), bytes16)


@pytest.mark.parametrize(
    ("slot", "zone"),
    [
        ("00_front_exterior", "front"),
        ("01_front_right_exterior", "front"),
        ("02_right_side_exterior", "side"),
        ("03_rear_right_exterior", "rear"),
        ("04_rear_exterior", "rear"),
        ("05_rear_left_exterior", "rear"),
        ("06_left_side_exterior", "side"),
        ("07_front_left_exterior", "front"),
    ],
)
def test_16_v1_exterior_slots_map_to_vehicle_zones_for_observation(slot, zone):
    assert zone_for_slot(slot, HISTORICAL_16_V1_CAPTURE_PROTOCOL) == zone
    region = DamageRegion(slot, 0.1, 0.1, 0.4, 0.4, "dent", 0.9,
                          protocol_version=HISTORICAL_16_V1_CAPTURE_PROTOCOL)
    assert DamageObservationAdapter().to_observation(region).zone == zone


@pytest.mark.parametrize("slot", EXPECTED_16[8:])
def test_16_v1_wheel_cabin_odometer_vin_and_documents_are_not_exterior_damage_views(slot):
    assert zone_for_slot(slot, HISTORICAL_16_V1_CAPTURE_PROTOCOL) is None
    region = DamageRegion(slot, 0.1, 0.1, 0.4, 0.4, "dent", 0.9,
                          protocol_version=HISTORICAL_16_V1_CAPTURE_PROTOCOL)
    with pytest.raises(DamageLocalizationError, match="NOT_AN_EXTERIOR_SLOT"):
        DamageObservationAdapter().to_observation(region)


def test_faos_16_v2_contract_matches_manual_target_categories_and_is_versioned():
    protocol=resolve_capture_protocol(FAOS_CAPTURE_PROTOCOL)
    assert protocol.version == "claims2car-16-v2"
    assert protocol.status == "implemented"
    assert protocol.slots == EXPECTED_FAOS_16
    assert len(protocol.descriptions) == 16
    assert protocol.slots[:8] == EXPECTED_16[:8]
    assert protocol.slots[8:12] == ("08_front_left_structural", "09_front_right_structural", "10_rear_right_structural", "11_rear_left_structural")
    assert protocol.slots[12:14] == ("12_front_cabin_restraints", "13_rear_cabin_restraints")
    assert protocol.slots[14:] == ("14_instrument_cluster_telemetry", "15_vehicle_identity_vin")
    manifest = build_manifest("faos-v2-session", _entries(protocol.slots), FAOS_CAPTURE_PROTOCOL)
    assert manifest.shot_list_version == FAOS_CAPTURE_PROTOCOL
    assert len(manifest.entries) == 16

@pytest.mark.parametrize("slot",EXPECTED_FAOS_16[8:])
def test_faos_16_v2_non_exterior_slots_are_not_damage_geometry(slot):
    assert zone_for_slot(slot, FAOS_CAPTURE_PROTOCOL) is None
    region = DamageRegion(slot, 0.1, 0.1, 0.4, 0.4, "dent", 0.9, protocol_version=FAOS_CAPTURE_PROTOCOL)
    with pytest.raises(DamageLocalizationError, match="NOT_AN_EXTERIOR_SLOT"):
        DamageObservationAdapter().to_observation(region)

def test_faos_16_v2_exterior_slots_keep_vehicle_zone_mapping():
    assert zone_for_slot("00_front_exterior", FAOS_CAPTURE_PROTOCOL) == "front"
    assert zone_for_slot("02_right_side_exterior", FAOS_CAPTURE_PROTOCOL) == "side"
    assert zone_for_slot("04_rear_exterior", FAOS_CAPTURE_PROTOCOL) == "rear"



def test_incident_document_protocol_is_defined_but_cannot_start_a_session_yet():
    protocol = resolve_capture_protocol(INCIDENT_DOCUMENT_CAPTURE_PROTOCOL)
    assert protocol.status == "defined-not-enabled"
    assert len(protocol.slots) == 14
    assert protocol.slots[:4] == (
        "vin_ocr", "insurance_card", "vehicle_registration", "driver_license",
    )
    assert protocol.slots[-2:] == ("interior_restraints", "instrument_cluster_odometer")
    with pytest.raises(ValueError, match="CAPTURE_PROTOCOL_NOT_IMPLEMENTED"):
        require_implemented_protocol(INCIDENT_DOCUMENT_CAPTURE_PROTOCOL)


def test_document_consent_contract_is_exact_and_bound_to_new_disabled_protocol():
    from database.capture_evidence import CAPTURE_CONSENT_CONTRACTS
    contract = CAPTURE_CONSENT_CONTRACTS[INCIDENT_DOCUMENT_CAPTURE_PROTOCOL]
    assert contract["disclosure_version"] == "incident-documents-v1"
    assert contract["capture_purpose"] == "incident_evidence_capture"
    assert contract["document_scope"] == [
        "driver_license", "insurance_card", "vehicle_registration",
    ]
    legacy = CAPTURE_CONSENT_CONTRACTS["claims2car-12-v1"]
    assert legacy["document_scope"] == ["legacy_doc_ocr"]
    assert legacy["disclosure_version"] == "disclosure-v1"
