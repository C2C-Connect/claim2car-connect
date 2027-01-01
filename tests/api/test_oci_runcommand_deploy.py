import base64
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "oci_staging_runcommand_deploy.py"
SPEC = importlib.util.spec_from_file_location("c2c_oci_runcommand_deploy", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def _inputs():
    commit = "a" * 40
    return {
        "OCI_COMPARTMENT_OCID": "ocid1.compartment.oc1..synthetic",
        "OCI_STAGING_INSTANCE_OCID": "ocid1.instance.oc1..synthetic",
        "OCI_REGISTRY": "us-chicago-1.ocir.io",
        "OCIR_NAMESPACE": "synthetic",
        "OCIR_REPOSITORY": "claim2car",
        "OCI_OCIR_AUTH_SECRET_OCID": "ocid1.vaultsecret.oc1..synthetic",
        "C2C_IMAGE_REF": f"us-chicago-1.ocir.io/synthetic/claim2car:sha-{commit}@sha256:" + "b" * 64,
        "C2C_OCR_IMAGE_REF": f"us-chicago-1.ocir.io/synthetic/claim2car-ocr:sha-{commit}-ocr@sha256:" + "c" * 64,
        "C2C_POSTGRES_IMAGE": "docker.io/postgis/postgis:16-3.4@sha256:" + "d" * 64,
        "C2C_DEPLOY_SCRIPT_SHA256": "e" * 64,
    }


def test_runcommand_requires_matching_digest_pinned_api_and_ocr_images():
    values = MODULE.validate_inputs(_inputs())
    assert values["C2C_IMAGE_COMMIT"] == "a" * 40
    invalid = _inputs()
    invalid["C2C_OCR_IMAGE_REF"] = invalid["C2C_OCR_IMAGE_REF"].replace("a" * 40, "f" * 40)
    try:
        MODULE.validate_inputs(invalid)
    except ValueError as error:
        assert "matching commit" in str(error)
    else:
        raise AssertionError("mismatched OCR worker commit accepted")


def test_runcommand_payload_contains_both_images_and_source_pinned_script():
    values = MODULE.validate_inputs(_inputs())
    command = MODULE.build_command_text(values)
    encoded = command.split("payload='", 1)[1].split("'", 1)[0]
    args = json.loads(base64.b64decode(encoded))
    assert len(args) == 9
    assert args[0] == "a" * 40
    assert args[1] == values["C2C_IMAGE_REF"]
    assert args[2] == values["C2C_OCR_IMAGE_REF"]
    assert args[3] == values["C2C_DEPLOY_SCRIPT_SHA256"]
    assert 'eq 9' in command
    assert len(command.encode()) <= 4096
