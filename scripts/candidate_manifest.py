import argparse, hashlib, json, subprocess
from pathlib import Path
REQUIRED = ['requirements.txt', 'requirements-database.txt', 'database/__init__.py', 'database/bootstrap.sql', 'database/migrate.py', 'database/journal.py', 'migrations/0001_tenant_registry.sql', 'migrations/0002_event_journal.sql', 'tests/database/seed.sql', 'tests/database/test_journal_integration.py', 'tests/database/test_adapter_validation.py', 'tests/database/test_remaining_integration.py', 'tests/database/test_access_hardening.py', 'tests/database/test_completion_coverage.py', 'tests/database/test_migration_preflight.py', 'tests/database/test_migration_controls_integration.py', 'scripts/candidate_manifest.py', 'scripts/run_database_acceptance.sh', 'scripts/run_guarded_database_acceptance.sh', 'scripts/run_counted_tests.py', 'compose.database-tests.yml', 'app/domain_events.py', 'app/synthetic_evidence.py', 'app/evidence_manifest.py', 'contracts/shot-list.json', 'database/readback.py', 'tests/database/test_event_contract_regression.py', 'tests/database/test_process_recovery.py', 'tests/database/test_tenant_context_regression.py', 'tests/database/verify_gates.py', '.github/workflows/database-smoke-run.yml', 'database/migration_plan.py', 'tests/database/test_migration_plan.py', 'tests/database/test_candidate_manifest.py', 'tests/database/test_counted_runner.py', 'tests/database/test_schema_integrity.py', 'tests/database/test_evidence_finalizer.py', 'migrations/0003_completion_lock.sql', 'tests/database/test_completion_lock.py', 'tests/database/test_locked_evaluation.py', 'migrations/0004_manifest_roots.sql', 'tests/database/test_manifest_roots.py', 'database/eligibility.py', 'tests/database/test_registered_completion.py', 'migrations/0005_completion_receipts.sql', 'tests/database/test_completion_receipts.py', 'database/completion.py', 'tests/database/test_atomic_completion.py', 'tests/database/test_completion_concurrency.py', 'database/receipts.py', 'tests/database/test_receipt_inspection.py', 'tests/database/test_identity_bound_prototype.py', 'database/tenant_authority_candidate.sql', 'tests/database/test_tenant_authority_integration.py', 'tests/database/test_tenant_authority_vertical_slice.py']
REQUIRED += ['database/authority_migrate.py', 'authority_migrations/0008_tenant_login_authority.sql', 'scripts/database_authority_diagnostics.py', '.github/workflows/database-acceptance-diagnostics.yml']
REQUIRED += ['authority_migrations/0009_integer_financial_ledger.sql', 'database/financial_ledger.py']
REQUIRED += ['app/main.py','requirements-api.txt','tests/api/test_health.py','scripts/api_health_acceptance.py','scripts/run_database_acceptance.sh','.github/workflows/api-foundation.yml','docs/api-foundation.md']
REQUIRED += ['app/identity.py','tests/database/test_identity_boundary.py']
REQUIRED += ['authority_migrations/0027_capture_protocol_16_v2.sql','authority_migrations/0019_manifest_root_protocol_binding.sql','tests/database/test_database_authority_diagnostics.py']
REQUIRED += ['authority_migrations/0020_collision_lifecycle_record.sql','database/collision_lifecycle.py','tests/database/test_collision_lifecycle_integration.py']
REQUIRED += ['authority_migrations/0021_collision_claim_link.sql']
REQUIRED += ['app/capture_protocols.py','contracts/shot-list-16-v1.json', 'contracts/shot-list-16-v2.json','frontend/src/modules/capture/guided_workflow.mjs','frontend/src/modules/capture/slice2_workbench_controller.mjs','frontend/tests/slice2_workbench.test.mjs','tests/contracts/test_capture_protocol_registry.py','tests/api/test_integrated_runtime.py','app/web/index.html','app/web/assets/app.js']

REQUIRED += ['database/capture_sessions.py','tests/database/test_capture_sessions_integration.py']

REQUIRED += ['app/capture_api.py','tests/api/test_capture_api.py']

REQUIRED += ['frontend/src/modules/capture/vin.mjs','frontend/src/modules/capture/vin.d.mts','frontend/tests/vin.test.mjs','.github/workflows/frontend-vin-core.yml']

REQUIRED += ['frontend/src/modules/capture/vpic.mjs','frontend/src/modules/capture/vpic.d.mts','frontend/tests/vpic.test.mjs']

REQUIRED += ['frontend/src/modules/capture/vpic_transport.mjs','frontend/tests/vpic_transport.test.mjs','.github/workflows/vpic-live-lookup.yml']
REQUIRED += ['frontend/app/vehicle-lab.html','frontend/app/vehicle-lab.css','frontend/app/vehicle-lab.mjs','frontend/app/app.mjs','frontend/app/index.html']

REQUIRED += ['frontend/tests/vpic_transport.test.mjs']
REQUIRED += [
    'database/event_hash_chain.py',
    'tests/database/test_event_hash_chain_unit.py',
    'tests/database/test_event_hash_chain_integration.py',
    'authority_migrations/0028_persistent_event_hash_chain.sql',
    'tests/database/test_persisted_chain_readback.py',
]
REQUIRED += [
    'authority_migrations/0022_collision_vehicle_capture_link.sql',
    'authority_migrations/0023_consented_vehicle_profile.sql',
    'authority_migrations/0024_audited_capture_exceptions_pause_resume.sql',
    'app/vehicle_intelligence/__init__.py',
    'app/vehicle_intelligence/vpic.py',
    'tests/vehicle_intelligence/test_vpic.py',
    'contracts/vehicle-decode-disclosure-v1.json',
    'database/capture_evidence.py',
    'database/collision_lifecycle.py',
    'tests/database/test_capture_http_integration.py',
    'tests/database/test_collision_lifecycle_integration.py',
    'tests/database/test_database_authority_diagnostics.py',
    'tests/database/test_executable_gate_verifiers.py',
    'tests/database/test_migration_controls_integration.py',
    'tests/database/verify_gates.py',
    'scripts/database_authority_diagnostics.py',
    'contracts/m1_state_machine.py',
    'tests/contracts/test_m1_state_machine.py',
    'tests/database/test_completion_coverage.py',
    'app/capture_api.py',
    'app/domain_events.py',
    'app/synthetic_evidence.py',
    'docs/api-foundation.md',
    'README.md',
]

REQUIRED += ["authority_migrations/0029_manifest_root_chain_context_binding.sql","database/manifest_binding.py","authority_migrations/0030_runtime_manifest_registration.sql","authority_migrations/0031_faos_v2_manifest_root_protocol.sql","authority_migrations/0032_original_artifact_deletion_outbox.sql","authority_migrations/0037_damage_assessment_reports_and_derived_deletion.sql","authority_migrations/0038_derived_report_event_kind_compatibility.sql","database/capture_evidence.py","tests/api/test_capture_evidence_service.py","tests/database/test_capture_http_integration.py","tests/database/test_manifest_binding_hash_unit.py","Dockerfile","Dockerfile.integrated","Dockerfile.restricted-staging","app/artifact_storage.py","tests/api/test_artifact_storage.py","app/media_metadata.py","tests/api/test_media_metadata.py","backend/app/reports/damage_assessment.py","tests/dispatch/test_damage_assessment_pdf.py","docs/forensics/DAMAGE_ASSESSMENT_REPORT_IMPLEMENTATION.md","frontend/app/damage_report_builder.mjs","frontend/tests/damage_report_builder.test.mjs","frontend/app/styles.css",".github/workflows/frontend-guided-capture.yml"]

def snapshot():
    root = Path(subprocess.check_output(['git','rev-parse','--show-toplevel']).decode().strip()).resolve()
    migration_dir = root / 'migrations'
    if migration_dir.is_symlink():
        raise ValueError('INVALID_CANDIDATE_PATH:migrations')
    names = set(REQUIRED)
    names.update(path.relative_to(root).as_posix() for path in migration_dir.glob('*.sql'))
    rows = []
    for name in sorted(names):
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError('INVALID_CANDIDATE_PATH:' + name)
        if not path.is_file():
            raise ValueError('REQUIRED_FILE_MISSING:' + name)
        data = path.read_bytes()
        rows.append({'path':name,'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)})
    return {'head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=root).decode().strip(),'files':rows}

def compare(first, second):
    if first != second:
        raise SystemExit('CANDIDATE_CHANGED_DURING_RUN')

REQUIRED += ['authority_migrations/0029_manifest_root_chain_context_binding.sql','database/manifest_binding.py',
            'authority_migrations/0030_runtime_manifest_registration.sql','authority_migrations/0031_faos_v2_manifest_root_protocol.sql',
            'authority_migrations/0032_original_artifact_deletion_outbox.sql','authority_migrations/0033_damage_assessment_report_and_deletion.sql','authority_migrations/0034_gavel_12_v1_default.sql','authority_migrations/0035_consent_withdrawal_queue_ack.sql','authority_migrations/0036_consent_deletion_worker.sql','database/capture_evidence.py','app/consent_deletion_worker.py',
            'tests/api/test_capture_evidence_service.py','tests/api/test_oci_private_runtime_bootstrap.py','scripts/oci_staging_runtime_bootstrap.py','docs/deployment/oci-private-runtime-bootstrap.md','tests/database/test_capture_http_integration.py','tests/database/test_consent_deletion_worker_integration.py','docs/runbooks/CONSENT_DELETION_WORKER.md']

REQUIRED += ['tests/database/test_manifest_binding_hash_unit.py']

REQUIRED += ['frontend/app/damage_report_builder.mjs','frontend/tests/damage_report_builder.test.mjs']

REQUIRED += ['frontend/app/styles.css','.github/workflows/frontend-guided-capture.yml']



REQUIRED += ['authority_migrations/0039_public_vpic_and_vin_retention.sql', 'authority_migrations/0040_single_artifact_evidence_spine.sql', 'database/capture_evidence.py', 'database/evidence_spine.py', 'database/collision_lifecycle.py', 'app/vehicle_intelligence/vpic.py', 'tests/database/test_capture_http_integration.py']

REQUIRED += ['authority_migrations/0043_owner_destination_selection.sql', 'database/destination_selection.py', 'app/capture_api.py', 'app/identity.py', 'scripts/database_authority_diagnostics.py', 'tests/database/test_database_authority_diagnostics.py', 'tests/database/test_identity_boundary.py', 'tests/database/test_migration_controls_integration.py', 'docs/runbooks/DB_ACTOR_BINDING.md']

REQUIRED += ['frontend/tests/public_vpic_m1_flow.test.mjs']
REQUIRED += ['authority_migrations/0041_vehicle_recall_enrichment_event.sql', 'app/vehicle_intelligence/recalls.py', 'tests/vehicle_intelligence/test_recalls.py']
REQUIRED += [
    'authority_migrations/0042_encrypted_incident_documents.sql',
    'contracts/incident-document-disclosure-v1.json',
    'database/incident_documents.py',
    'tests/api/test_incident_documents.py','tests/database/test_incident_documents_integration.py','tests/api/test_capture_api.py','tests/api/test_health.py',
    'tests/api/test_oci_runcommand_deploy.py','tests/api/test_oci_staging_runcommand_deploy.py',
    'workers/document_ocr/main.py','workers/document_ocr/Dockerfile','workers/document_ocr/requirements.txt','tests/api/test_document_ocr_worker.py',
    'app/capture_api.py','app/domain_events.py','app/main.py',
    'app/web/index.html','app/web/assets/app.js','app/web/assets/app.css','tests/test_ipad_shell_assets.py',
    'requirements-api.txt',
    'scripts/oci_staging_runtime_deploy.sh','scripts/oci_staging_runcommand_deploy.py',
    'infra/oci/staging/cloud-init.yaml',
    '.github/workflows/oci-staging-runtime-deploy.yml',
    '.github/workflows/oci-integrated-image-publish.yml',
    '.github/workflows/oci-ocr-worker-build.yml',
    'scripts/database_authority_diagnostics.py',
    'tests/database/test_migration_controls_integration.py',
    'tests/database/test_database_authority_diagnostics.py',
    'tests/database/test_executable_gate_verifiers.py',
    'docs/OPEN_SOURCE_INTELLIGENCE_TAPESTRY.md',
]

REQUIRED += ['authority_migrations/0044_document_authorization_routines.sql']

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['capture','compare'])
    parser.add_argument('first')
    parser.add_argument('second',nargs='?')
    args=parser.parse_args()
    if args.mode=='capture':
        Path(args.first).write_text(json.dumps(snapshot(),indent=2)+'\n',encoding='utf-8')
    else:
        if args.second is None:
            parser.error('compare requires two manifests')
        compare(json.loads(Path(args.first).read_text()), json.loads(Path(args.second).read_text()))
