from __future__ import annotations

import importlib.util
import json
import base64
import subprocess
import unittest
import textwrap
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/oci_staging_runcommand_deploy.py"
spec = importlib.util.spec_from_file_location("oci_runcommand_deploy", SCRIPT)
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


def _decode_command_payload(script_text: str) -> list[str]:
    payload_line = next(line for line in script_text.splitlines() if line.startswith("payload="))
    encoded = payload_line.split("=", 1)[1].strip("'")
    return json.loads(base64.b64decode(encoded))


def _valid_env():
    commit = "a" * 40
    return {
        "OCI_COMPARTMENT_OCID": "ocid1.compartment.oc1..compartment",
        "OCI_STAGING_INSTANCE_OCID": "ocid1.instance.oc1..instance",
        "OCI_REGISTRY": "us-chicago-1.ocir.io",
        "OCIR_NAMESPACE": "namespace",
        "OCIR_REPOSITORY": "claim2car",
        "OCI_OCIR_AUTH_SECRET_OCID": "ocid1.vaultsecret.oc1..secret",
        "C2C_IMAGE_REF": f"us-chicago-1.ocir.io/namespace/claim2car:sha-{commit}@sha256:" + "b" * 64,
        "C2C_POSTGRES_IMAGE": "docker.io/postgis/postgis:16-3.5@sha256:" + "c" * 64,
        "C2C_DEPLOY_SCRIPT_SHA256": "d" * 64,
    }


def test_runcommand_deploy_rejects_missing_input_mapping_value():
    env = _valid_env()
    del env["OCI_STAGING_INSTANCE_OCID"]
    with unittest.TestCase().assertRaisesRegex(ValueError, "Missing required deployment input"):
        deploy.validate_inputs(env)


def test_runcommand_deploy_rejects_invalid_source_script_checksum():
    env = _valid_env()
    env["C2C_DEPLOY_SCRIPT_SHA256"] = "not-a-sha256"
    with unittest.TestCase().assertRaisesRegex(ValueError, "lowercase SHA-256"):
        deploy.validate_inputs(env)


def test_runcommand_deploy_validates_exact_ocir_repository_and_digest():
    values = deploy.validate_inputs(_valid_env())
    assert values["C2C_IMAGE_COMMIT"] == "a" * 40


def test_runcommand_deploy_rejects_non_chicago_registry():
    env = _valid_env()
    env["OCI_REGISTRY"] = "eu-frankfurt-1.ocir.io"
    env["C2C_IMAGE_REF"] = env["C2C_IMAGE_REF"].replace("us-chicago-1.ocir.io", "eu-frankfurt-1.ocir.io")
    with unittest.TestCase().assertRaisesRegex(ValueError, "Chicago OCIR"):
        deploy.validate_inputs(env)


def test_runcommand_deploy_rejects_image_from_wrong_repository():
    env = _valid_env()
    env["C2C_IMAGE_REF"] = env["C2C_IMAGE_REF"].replace("/claim2car:", "/attacker-repo:")
    with unittest.TestCase().assertRaisesRegex(ValueError, "configured OCIR repo"):
        deploy.validate_inputs(env)


def test_runcommand_deploy_rejects_unpinned_database_image():
    env = _valid_env()
    env["C2C_POSTGRES_IMAGE"] = "us-chicago-1.ocir.io/namespace/postgres:latest"
    with unittest.TestCase().assertRaisesRegex(ValueError, "pinned by digest"):
        deploy.validate_inputs(env)


def test_runcommand_deploy_rejects_database_image_from_untrusted_registry():
    env = _valid_env()
    env["C2C_POSTGRES_IMAGE"] = "attacker.example/db@sha256:" + "c" * 64
    with unittest.TestCase().assertRaisesRegex(ValueError, "official docker.io/postgis/postgis"):
        deploy.validate_inputs(env)


def test_runcommand_deploy_rejects_non_postgis_public_image():
    env = _valid_env()
    env["C2C_POSTGRES_IMAGE"] = "docker.io/library/postgres:16@sha256:" + "c" * 64
    with unittest.TestCase().assertRaisesRegex(ValueError, "official docker.io/postgis/postgis"):
        deploy.validate_inputs(env)


def test_runcommand_payload_is_secret_free_and_shell_safe():
    values = deploy.validate_inputs(_valid_env())
    text = deploy.build_command_text(values)
    decoded_args = _decode_command_payload(text)
    assert "sudo -n /usr/local/sbin/claim2car-staging-deploy" in text
    assert values["OCI_OCIR_AUTH_SECRET_OCID"] in decoded_args
    assert values["C2C_IMAGE_REF"] in decoded_args
    assert values["OCIR_NAMESPACE"] in decoded_args
    assert values["OCIR_REPOSITORY"] in decoded_args
    assert values["OCI_OCIR_AUTH_SECRET_OCID"] not in text
    assert "OCI_REGISTRY_TOKEN" not in text
    assert "auth_token" not in text
    assert len(text.encode()) <= 4096


def test_build_command_text_preserves_validated_argument_order():
    values = deploy.validate_inputs(_valid_env())
    text = deploy.build_command_text(values)
    payload_line = next(line for line in text.splitlines() if line.startswith("payload="))
    encoded = payload_line.split("=", 1)[1].strip("'")
    parsed = json.loads(base64.b64decode(encoded))
    assert parsed == [
        values["C2C_IMAGE_COMMIT"], values["C2C_IMAGE_REF"],
        values["C2C_DEPLOY_SCRIPT_SHA256"], values["C2C_POSTGRES_IMAGE"],
        values["OCI_REGISTRY"], values["OCI_OCIR_AUTH_SECRET_OCID"],
        values["OCIR_NAMESPACE"], values["OCIR_REPOSITORY"],
    ]
    assert 'sudo -n /usr/local/sbin/claim2car-staging-deploy "${deploy_args[@]}"' in text




def test_submit_command_sends_text_content_and_exact_instance_target(tmp_path):
    values = deploy.validate_inputs(_valid_env())
    script_text = deploy.build_command_text(values)
    output = subprocess.CompletedProcess([], 0, stdout="ocid1.instanceagentcommand.oc1..command\n", stderr="")
    captured = {}

    def fake_cli(args):
        content_file = Path(args[args.index("--content") + 1].removeprefix("file://"))
        target_file = Path(args[args.index("--target") + 1].removeprefix("file://"))
        captured["content"] = json.loads(content_file.read_text())
        captured["target"] = json.loads(target_file.read_text())
        captured["content_mode"] = content_file.stat().st_mode & 0o777
        captured["target_mode"] = target_file.stat().st_mode & 0o777
        return output

    with patch.object(deploy, "_run_cli", side_effect=fake_cli) as run:
        command_id = deploy.submit_command(values, script_text)
    assert command_id == "ocid1.instanceagentcommand.oc1..command"
    assert captured["content"]["source"]["sourceType"] == "TEXT"
    decoded_args = _decode_command_payload(captured["content"]["source"]["text"])
    assert values["OCI_OCIR_AUTH_SECRET_OCID"] in decoded_args
    assert values["OCI_OCIR_AUTH_SECRET_OCID"] not in captured["content"]["source"]["text"]
    assert "OCI_REGISTRY_TOKEN" not in captured["content"]["source"]["text"]
    assert "auth_token" not in captured["content"]["source"]["text"]
    assert captured["target"] == {"instanceId": values["OCI_STAGING_INSTANCE_OCID"]}
    assert captured["content_mode"] == 0o600 and captured["target_mode"] == 0o600
    args = run.call_args.args[0]
    assert args[args.index("--timeout-in-seconds") + 1] == "1800"


def test_poll_command_returns_success_for_exact_command_id():
    values = deploy.validate_inputs(_valid_env())
    response = subprocess.CompletedProcess(
        [], 0, stdout=json.dumps({"data": [{"command-id": "wanted", "lifecycle-state": "SUCCEEDED"}]}), stderr=""
    )
    with patch.object(deploy, "_run_cli", return_value=response), patch.object(deploy.time, "sleep"):
        assert deploy.poll_command(values, "wanted", timeout=1, interval=0) == "SUCCEEDED"



def test_poll_command_supports_sdk_camel_case_response_fields():
    values = deploy.validate_inputs(_valid_env())
    response = subprocess.CompletedProcess(
        [], 0, stdout=json.dumps({"data": [{"commandId": "wanted", "lifecycleState": "SUCCEEDED"}]}), stderr=""
    )
    with patch.object(deploy, "_run_cli", return_value=response), patch.object(deploy.time, "sleep"):
        assert deploy.poll_command(values, "wanted", timeout=1, interval=0) == "SUCCEEDED"


def test_poll_command_fails_closed_for_failed_execution():
    values = deploy.validate_inputs(_valid_env())
    response = subprocess.CompletedProcess(
        [], 0, stdout=json.dumps({"data": [{"command-id": "wanted", "lifecycle-state": "FAILED"}]}), stderr=""
    )
    with patch.object(deploy, "_run_cli", return_value=response), patch.object(deploy.time, "sleep"):
        with unittest.TestCase().assertRaisesRegex(RuntimeError, "FAILED"):
            deploy.poll_command(values, "wanted", timeout=1, interval=0)


def test_poll_timeout_attempts_forced_command_cancel():
    values = deploy.validate_inputs(_valid_env())
    output = subprocess.CompletedProcess([], 0, stdout="", stderr="")
    with patch.object(deploy, "_run_cli", return_value=output) as run, patch.object(deploy.time, "monotonic", return_value=0):
        with unittest.TestCase().assertRaisesRegex(TimeoutError, "timed out"):
            deploy.poll_command(values, "wanted", timeout=0, interval=0)
    cancel_args = run.call_args.args[0]
    assert "cancel" in cancel_args and "--force" in cancel_args


def test_cloud_init_enables_private_runcommand_without_broad_sudo():
    cloud_init=(ROOT/"infra/oci/staging/cloud-init.yaml").read_text()
    assert "oci-cli==3.96.3" in cloud_init
    assert "systemctl is-active --quiet oracle-cloud-agent" in cloud_init
    terraform=(ROOT/"infra/oci/staging/main.tf").read_text()
    assert '"Compute Instance Run Command"' in terraform
    assert 'desired_state = "ENABLED"' in terraform
    assert "ocarun ALL=(root) NOPASSWD: /usr/local/sbin/claim2car-staging-deploy" in cloud_init
    assert "NOPASSWD:ALL" not in cloud_init
    assert "ocir_auth_secret" in cloud_init or "secret-bundle get" in cloud_init
    assert '[[ "$registry" == "us-chicago-1.ocir.io" ]]' in cloud_init
    assert '"$registry/$namespace/$repository:"*' in cloud_init
    assert '"$db_image" == "docker.io/postgis/postgis:"*' in cloud_init
    assert "compare/${commit}...main" in cloud_init
    assert "Source commit is not an ancestor of main" in cloud_init


def test_terraform_runcommand_secret_access_is_scoped_to_secret_ocid():
    terraform=(ROOT/"infra/oci/staging/main.tf").read_text()
    variables=(ROOT/"infra/oci/staging/variables.tf").read_text()
    assert "enable_private_runcommand_deploy" in variables
    assert "target.secret.id = '${var.ocir_auth_secret_ocid}'" in terraform
    assert "target.secret.id = '${var.document_kek_secret_ocid}'" in terraform
    assert "target.secret.id = '${var.ocr_service_token_secret_ocid}'" in terraform
    assert "document_kek_secret_ocid" in variables
    assert "ocr_service_token_secret_ocid" in variables
    assert "in compartment id ${var.compartment_ocid}" in terraform
    assert "instance.id = '${oci_core_instance.staging.id}'" in terraform


def test_private_runtime_deploy_workflow_is_manual_main_only_and_secret_free():
    workflow=(ROOT/".github/workflows/oci-staging-runtime-deploy.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "github.ref == 'refs/heads/main' && inputs.confirm_deploy == 'yes'" in workflow
    assert "environment: oci-staging-apply" in workflow
    assert "OCI_OCIR_AUTH_SECRET_OCID" in workflow
    assert "OCI_REGISTRY_TOKEN" not in workflow
    assert "OCIR_AUTH_TOKEN" in workflow
    assert "docker login" in workflow and "password-stdin" in workflow
    assert "docker buildx imagetools inspect" in workflow
    assert "docker-config" in workflow
    assert "scripts/oci_staging_runcommand_deploy.py" in workflow
    assert "persist-credentials: false" in workflow
    assert "Remove temporary OCI API key and config" in workflow


def test_deploy_workflow_verifies_digest_before_remote_execution():
    workflow=(ROOT/".github/workflows/oci-staging-runtime-deploy.yml").read_text()
    assert workflow.index("docker buildx imagetools inspect") < workflow.index("Submit and verify private OCI Run Command deployment")
    assert "actual_digest" in workflow and "expected_digest" in workflow
    assert "OCIR_AUTH_TOKEN" in workflow
    assert "OCI_REGISTRY_TOKEN" not in workflow


def test_cloud_init_deploy_wrapper_has_valid_bash_syntax():
    cloud_init=(ROOT/"infra/oci/staging/cloud-init.yaml").read_text()
    section=cloud_init.split("path: /usr/local/sbin/claim2car-staging-deploy",1)[1]
    block=section.split("content: |",1)[1].split("\n  - path:",1)[0]
    script=textwrap.dedent(block)
    subprocess.run(["bash","-n"],input=script,text=True,check=True)

def test_publish_workflow_builds_matching_arm64_private_ocr_image():
    workflow=(ROOT/".github/workflows/oci-integrated-image-publish.yml").read_text()
    assert "workers/document_ocr/Dockerfile" in workflow
    assert "platforms: linux/arm64" in workflow
    assert "ocr-sha-" in workflow
    assert "OCR_DIGEST" in workflow
    assert "provenance: true" in workflow and "sbom: true" in workflow


def test_runtime_deploy_starts_private_ocr_and_tenant_bound_deletion_worker():
    script=(ROOT/"scripts/oci_staging_runtime_deploy.sh").read_text()
    assert "claim2car-ocr:8081" in script
    assert "claim2car-deletion-worker" in script
    assert "python -m app.consent_deletion_worker --loop" in script
    assert "C2C_DELETION_WORKER_DATABASE_URL_FILE" in script
    assert "C2C_DOCUMENT_KEK_KEYRING_FILE" in script
    assert "C2C_OCR_SERVICE_TOKEN_FILE" in script
    assert "OCI_DOCUMENT_KEK_SECRET_OCID" in script
    assert "OCI_OCR_SERVICE_TOKEN_SECRET_OCID" in script
    assert "last-worker-image-ref" in script
    assert "--network-alias claim2car-ocr" in script
    assert "--publish" not in script and "-p 8081" not in script

