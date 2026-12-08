"""PostgreSQL integration tests for tenant-scoped consent deletion retries."""
import base64
from datetime import datetime, timezone
import hashlib
import os
import time
from io import BytesIO
import tempfile
import unittest
from unittest.mock import patch
import uuid

import psycopg
from PIL import Image
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.artifact_storage import ArtifactKey, ArtifactNotFound, ArtifactStorageUnavailable, OriginalByteStore
from database.incident_documents import IncidentDocumentService
from app.capture_protocols import DEFAULT_CAPTURE_PROTOCOL
from app.domain_events import DomainEvent, EventJournal
from app.evidence_manifest import CANONICAL_SLOTS
from app.identity import ActorBinding, Credential, CredentialResolver
from app.consent_deletion_worker import ConsentDeletionWorker, run_forever
from database.capture_evidence import CaptureEvidenceService, OriginalArtifactDeletionPending, load_disclosure_contract
from database.capture_sessions import CaptureSessionStore
from database.claim_cases import ClaimCaseStore
from database.journal import tenant_transaction


class ConsentDeletionWorkerIntegration(unittest.TestCase):
    def setUp(self):
        import test_tenant_authority_integration as fixtures

        self.f = fixtures.TenantAuthorityIntegration()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.tokens = ["A" * 43, "B" * 43]
        self.owner_tokens = ["C" * 43, "D" * 43]
        self.dsns = {}
        credentials = []
        for index, role in enumerate(self.f.roles):
            password = uuid.uuid4().hex
            self.f.admin.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(role), sql.Literal(password))
            )
            self.dsns[role] = make_conninfo(
                self.f.admin.info.dsn, dbname=self.f.db, user=role, password=password
            )
            tenant_id = uuid.UUID(self.f.tenants[index])
            credentials.append(Credential(
                hashlib.sha256(self.tokens[index].encode()).hexdigest(),
                ActorBinding(f"capture-actor-{index}", tenant_id, role),
                int(time.time()) + 3600,
            ))
            credentials.append(Credential(
                hashlib.sha256(self.owner_tokens[index].encode()).hexdigest(),
                ActorBinding(f"claim-owner-{index}", tenant_id, role, "owner"),
                int(time.time()) + 3600,
            ))
        self.store = CaptureSessionStore(CredentialResolver(credentials), self.dsns)
        self.claim_cases = ClaimCaseStore(self.store)
        self.worker_connections = {}
        self.worker_roles = []
        for index, tenant_id in enumerate(self.f.tenants):
            self.worker_connections[index] = self._create_worker_connection(tenant_id)
        self.tempdirs = []

    def tearDown(self):
        for connection in self.worker_connections.values():
            connection.close()
        for role in self.worker_roles:
            self.f.seed.execute("DELETE FROM faos.tenant_login_bindings WHERE role_name=%s", (role,))
            self.f.admin.execute(sql.SQL("REVOKE faos_deletion_worker FROM {}").format(sql.Identifier(role)))
            self.f.admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        for tempdir in self.tempdirs:
            tempdir.cleanup()

    def auth(self, index=0):
        return "Bearer " + self.tokens[index]

    def owner_auth(self, index=0):
        return "Bearer " + self.owner_tokens[index]

    def _create_worker_connection(self, tenant_id):
        role = "deletion_worker_" + uuid.uuid4().hex[:12]
        password = uuid.uuid4().hex
        self.f.admin.execute(
            sql.SQL(
                "CREATE ROLE {} LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOBYPASSRLS PASSWORD {}"
            ).format(sql.Identifier(role), sql.Literal(password))
        )
        self.f.admin.execute(
            sql.SQL("GRANT faos_deletion_worker TO {}").format(sql.Identifier(role))
        )
        self.f.seed.execute(
            """
            INSERT INTO faos.tenant_login_bindings(role_oid,role_name,tenant_id,enabled)
            SELECT oid,rolname,%s::uuid,true FROM pg_roles WHERE rolname=%s
            """,
            (tenant_id, role),
        )
        self.worker_roles.append(role)
        dsn = make_conninfo(self.f.admin.info.dsn, dbname=self.f.db, user=role, password=password)
        return psycopg.connect(dsn, autocommit=True, connect_timeout=5)

    def _create_withdrawn_artifact(self, index, byte_store, *, fail_owner_delete=False):
        claim = self.claim_cases.create(
            self.auth(index),
            claim_id=str(uuid.uuid4()),
            request_id=str(uuid.uuid4()),
        )
        service = CaptureEvidenceService(self.store, byte_store, "P" * 43)
        disclosure, disclosure_sha256 = load_disclosure_contract()
        service.record_consent(
            self.owner_auth(index), claim.capture_session_id,
            request_id=uuid.uuid4(), accepted=True, scope="capture_review",
            capture_protocol_version=DEFAULT_CAPTURE_PROTOCOL,
            disclosure_version=disclosure["disclosure_version"],
            disclosure_sha256=disclosure_sha256,
        )
        service.record_vehicle(
            self.auth(index), claim.capture_session_id,
            request_id=uuid.uuid4(), vin="1HGCM82633A004352",
        )
        raw = b"synthetic-consent-deletion-worker-artifact"
        digest = hashlib.sha256(raw).hexdigest()
        artifact_id = uuid.uuid4()
        service.register_artifact(
            self.auth(index), claim.capture_session_id,
            request_id=uuid.uuid4(), artifact_id=artifact_id,
            slot=CANONICAL_SLOTS[0],
            payload_base64=base64.b64encode(raw).decode("ascii"),
            sha256_hex=digest,
        )
        key = ArtifactKey(uuid.UUID(self.f.tenants[index]), uuid.UUID(claim.capture_session_id), artifact_id)
        if fail_owner_delete:
            original_delete = byte_store.delete

            def fail_once(object_key):
                byte_store.delete = original_delete
                raise ArtifactStorageUnavailable("synthetic transient deletion failure")

            byte_store.delete = fail_once
        with self.assertRaises(OriginalArtifactDeletionPending):
            service.record_consent(
                self.owner_auth(index), claim.capture_session_id,
                request_id=uuid.uuid4(), accepted=False, scope="capture_review",
            )
        return claim.capture_session_id, artifact_id, key

    def _make_store(self):
        tempdir = tempfile.TemporaryDirectory()
        self.tempdirs.append(tempdir)
        store = OriginalByteStore(tempdir.name)
        return store

    def _make_worker(self, index, store):
        worker = ConsentDeletionWorker(
            self.worker_connections[index],
            self.f.tenants[index],
            store,
            batch_size=25,
            lease_seconds=300,
        )
        worker.verify_runtime_identity()
        return worker

    def test_document_consent_withdrawal_deletes_encrypted_original_and_extractions(self):
        byte_store = self._make_store()
        claim = self.claim_cases.create(
            self.auth(0), claim_id=str(uuid.uuid4()), request_id=str(uuid.uuid4()),
        )
        capture = CaptureEvidenceService(self.store, byte_store, "P" * 43)
        disclosure, disclosure_sha = load_disclosure_contract()
        capture.record_consent(
            self.owner_auth(0), claim.capture_session_id, request_id=uuid.uuid4(),
            accepted=True, scope="capture_review",
            capture_protocol_version=DEFAULT_CAPTURE_PROTOCOL,
            disclosure_version=disclosure["disclosure_version"],
            disclosure_sha256=disclosure_sha,
        )
        documents = IncidentDocumentService(self.store, byte_store)
        with patch.dict(os.environ, {
            "C2C_DOCUMENT_KEK_BASE64": base64.b64encode(b"D" * 32).decode(),
            "C2C_DOCUMENT_KEK_ID": "synthetic-vault-key-v1",
        }):
            documents.record_consent(
                self.owner_auth(0), claim.capture_session_id,
                request_id=uuid.uuid4(), accepted=True,
            )
            image = Image.new("RGB", (16, 16), color=(120, 40, 20))
            buffer = BytesIO()
            image.save(buffer, format="JPEG")
            raw = buffer.getvalue()
            document_id = uuid.uuid4()
            upload = documents.upload(
                self.auth(0), claim.capture_session_id,
                request_id=uuid.uuid4(), document_id=document_id,
                document_type="insurance_card", side="front",
                mime_type="image/jpeg", original_bytes=raw,
                sha256_hex=hashlib.sha256(raw).hexdigest(),
            )
            self.assertEqual(upload["status"], "ACTIVE")
            tenant = uuid.UUID(self.f.tenants[0])
            key = ArtifactKey(tenant, uuid.UUID(claim.capture_session_id), document_id)
            row = self.f.seed.execute(
                """SELECT source_sha256,storage_sha256,wrapped_data_key,wrap_nonce,encryption_key_id
                     FROM faos.incident_documents
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s""",
                (self.f.tenants[0], claim.capture_session_id, str(document_id)),
            ).fetchone()
            self.assertNotEqual(row[2], b"")
            self.assertNotEqual(byte_store.get(key, expected_sha256=row[1]), raw)
            receipt = documents.record_consent(
                self.owner_auth(0), claim.capture_session_id,
                request_id=uuid.uuid4(), accepted=False,
            )
            self.assertEqual(receipt["documents_queued_for_deletion"], 1)
            self.assertEqual(receipt["deletion_status"], "QUEUED_FOR_BACKGROUND_WORKER")
            summary = self._make_worker(0, byte_store).run_once()
            self.assertEqual(summary["incident_documents_claimed"], 1)
            self.assertEqual(summary["incident_documents_deleted"], 1)
            with self.assertRaises(ArtifactNotFound):
                byte_store.get(key, expected_sha256=row[1])
            deleted = self.f.seed.execute(
                """SELECT status,wrapped_data_key,original_nonce,wrap_nonce,deleted_at
                     FROM faos.incident_documents
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s""",
                (self.f.tenants[0], claim.capture_session_id, str(document_id)),
            ).fetchone()
            self.assertEqual(deleted[0], "DELETED")
            self.assertEqual(deleted[1:4], (None, None, None))
            self.assertIsNotNone(deleted[4])
            self.assertEqual(self.f.seed.execute(
                """SELECT count(*) FROM faos.incident_document_extractions
                    WHERE tenant_id=%s AND session_id=%s AND document_id=%s""",
                (self.f.tenants[0], claim.capture_session_id, str(document_id)),
            ).fetchone()[0], 0)

    def test_run_forever_exits_on_database_connection_loss(self):
        class BrokenWorker:
            def run_once(self):
                raise psycopg.OperationalError("synthetic connection loss")

        with self.assertRaises(psycopg.OperationalError):
            run_forever(BrokenWorker(), poll_seconds=1)

    def test_worker_retries_pending_deletion_and_records_append_only_events(self):
        byte_store = self._make_store()
        session_id, artifact_id, key = self._create_withdrawn_artifact(0, byte_store, fail_owner_delete=True)
        self.f.seed.execute(
            """
            UPDATE faos.original_artifact_deletion_outbox
               SET next_attempt_at=clock_timestamp()-interval '1 second'
             WHERE tenant_id=%s::uuid AND session_id=%s AND artifact_id=%s::uuid
            """,
            (self.f.tenants[0], session_id, str(artifact_id)),
        )

        summary = self._make_worker(0, byte_store).run_once()
        self.assertEqual(summary["claimed"], 1)
        self.assertEqual(summary["deleted"], 1)
        self.assertEqual(summary["retry_scheduled"], 0)
        with self.assertRaises(ArtifactNotFound):
            byte_store.get(key, expected_sha256=hashlib.sha256(b"synthetic-consent-deletion-worker-artifact").hexdigest())

        row = self.f.seed.execute(
            """
            SELECT status,attempt_count,lease_token,lease_expires_at
              FROM faos.original_artifact_deletion_outbox
             WHERE tenant_id=%s::uuid AND session_id=%s AND artifact_id=%s::uuid
            """,
            (self.f.tenants[0], session_id, str(artifact_id)),
        ).fetchone()
        self.assertEqual(row[0], "DELETED")
        self.assertEqual(row[1], 2)
        self.assertIsNone(row[2])
        self.assertIsNone(row[3])

        rows = self.f.seed.execute(
            """
            SELECT session_id,event_id,sequence,kind,actor,occurred_at,reason,payload_json,schema_version
              FROM faos.events WHERE tenant_id=%s::uuid AND session_id=%s ORDER BY sequence
            """,
            (self.f.tenants[0], session_id),
        ).fetchall()
        events = [DomainEvent(*row[0:9]) for row in rows]
        journal = EventJournal.replay(session_id, events)
        self.assertTrue(any(event.kind == "CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED" for event in journal.events))
        self.assertTrue(any(event.kind == "CONSENT_ARTIFACT_DELETION_COMPLETED" for event in journal.events))

    def test_worker_lease_prevents_duplicate_claim_and_expired_lease_is_reclaimed(self):
        byte_store = self._make_store()
        session_id, artifact_id, key = self._create_withdrawn_artifact(0, byte_store, fail_owner_delete=True)
        self.f.seed.execute(
            """
            UPDATE faos.original_artifact_deletion_outbox
               SET next_attempt_at=clock_timestamp()-interval '1 second'
             WHERE tenant_id=%s::uuid AND session_id=%s AND artifact_id=%s::uuid
            """,
            (self.f.tenants[0], session_id, str(artifact_id)),
        )
        first_conn = self.worker_connections[0]
        with tenant_transaction(first_conn, self.f.tenants[0]):
            first = first_conn.execute(
                """
                SELECT session_id,artifact_id,attempt_count,lease_token
                  FROM faos.claim_pending_original_artifact_deletions_for_worker(%s::uuid,10,300)
                """,
                (self.f.tenants[0],),
            ).fetchone()
        self.assertIsNotNone(first)
        old_token = first[3]

        second_worker = self._make_worker(0, byte_store)
        self.assertEqual(second_worker.run_once()["claimed"], 0)

        self.f.seed.execute(
            """
            UPDATE faos.original_artifact_deletion_outbox
               SET lease_expires_at=clock_timestamp()-interval '1 second'
             WHERE tenant_id=%s::uuid AND session_id=%s AND artifact_id=%s::uuid
            """,
            (self.f.tenants[0], session_id, str(artifact_id)),
        )
        reclaimed = second_worker.run_once()
        self.assertEqual(reclaimed["claimed"], 1)
        self.assertEqual(reclaimed["deleted"], 1)
        with tenant_transaction(first_conn, self.f.tenants[0]):
            with self.assertRaises(psycopg.errors.RaiseException):
                first_conn.execute(
                    """
                    SELECT * FROM faos.complete_original_artifact_deletion_attempt(
                        %s::uuid,%s::text,%s::uuid,%s::uuid,'DELETED',NULL
                    )
                    """,
                    (self.f.tenants[0], session_id, str(artifact_id), old_token),
                )
        with self.assertRaises(ArtifactNotFound):
            byte_store.get(key, expected_sha256=hashlib.sha256(b"synthetic-consent-deletion-worker-artifact").hexdigest())

    def test_worker_retries_storage_failure_with_backoff_and_attention_signal(self):
        byte_store = self._make_store()
        session_id, artifact_id, _key = self._create_withdrawn_artifact(0, byte_store, fail_owner_delete=True)
        self.f.seed.execute(
            """
            UPDATE faos.original_artifact_deletion_outbox
               SET attempt_count=4,next_attempt_at=clock_timestamp()-interval '1 second'
             WHERE tenant_id=%s::uuid AND session_id=%s AND artifact_id=%s::uuid
            """,
            (self.f.tenants[0], session_id, str(artifact_id)),
        )
        missing_root = OriginalByteStore(self.tempdirs[0].name + "/missing")
        worker = self._make_worker(0, missing_root)
        summary = worker.run_once()
        self.assertEqual(summary["claimed"], 1)
        self.assertEqual(summary["retry_scheduled"], 1)
        self.assertEqual(summary["attention_required"], 1)
        row = self.f.seed.execute(
            """
            SELECT status,attempt_count,next_attempt_at,attention_required_at,last_error_code
              FROM faos.original_artifact_deletion_outbox
             WHERE tenant_id=%s::uuid AND session_id=%s AND artifact_id=%s::uuid
            """,
            (self.f.tenants[0], session_id, str(artifact_id)),
        ).fetchone()
        self.assertEqual(row[0], "PENDING")
        self.assertEqual(row[1], 5)
        self.assertGreater(row[2], datetime.now(timezone.utc))
        self.assertIsNotNone(row[3])
        self.assertEqual(row[4], "ARTIFACT_STORAGE_UNAVAILABLE")
        self.assertEqual(worker.run_once()["claimed"], 0)

    def test_definer_functions_use_writer_role_with_event_journal_access(self):
        privileges = self.f.seed.execute(
            "SELECT has_table_privilege('faos_writer','faos.events','SELECT'),"
            "has_table_privilege('faos_writer','faos.events','INSERT'),"
            "has_table_privilege('faos_writer','faos.events','REFERENCES')"
        ).fetchone()
        self.assertEqual(privileges, (True, True, True))
        self.assertTrue(
            self.f.seed.execute("SELECT has_schema_privilege('faos_writer','faos','USAGE')").fetchone()[0]
        )
        with tenant_transaction(self.f.seed, self.f.tenants[0]):
            self.f.seed.execute("SET LOCAL ROLE faos_writer")
            self.assertEqual(self.f.seed.execute("SELECT current_user").fetchone()[0], "faos_writer")
            self.f.seed.execute(
                "SELECT tenant_id,session_id,event_id,sequence,kind,actor,occurred_at,payload_json,"
                "previous_hash,entry_hash,hash_version FROM faos.events WHERE tenant_id=%s LIMIT 1",
                (self.f.tenants[0],),
            ).fetchall()
        owners = self.f.seed.execute(
            """
            SELECT p.proname,pg_get_userbyid(p.proowner),p.prosecdef
              FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
             WHERE n.nspname='faos' AND p.proname IN (
               'claim_pending_original_artifact_deletions_for_worker',
               'append_consent_deletion_event'
             )
             ORDER BY p.proname
            """
        ).fetchall()
        self.assertEqual(
            owners,
            [
                ("append_consent_deletion_event", "faos_writer", True),
                ("claim_pending_original_artifact_deletions_for_worker", "faos_writer", True),
            ],
        )

    def test_worker_is_tenant_scoped_and_has_no_direct_table_access(self):
        store0 = self._make_store()
        store1 = self._make_store()
        session0, artifact0, _ = self._create_withdrawn_artifact(0, store0, fail_owner_delete=True)
        session1, artifact1, _ = self._create_withdrawn_artifact(1, store1, fail_owner_delete=True)
        for tenant, session_id, artifact_id in (
            (self.f.tenants[0], session0, artifact0),
            (self.f.tenants[1], session1, artifact1),
        ):
            self.f.seed.execute(
                """
                UPDATE faos.original_artifact_deletion_outbox
                   SET next_attempt_at=clock_timestamp()-interval '1 second'
                 WHERE tenant_id=%s::uuid AND session_id=%s AND artifact_id=%s::uuid
                """,
                (tenant, session_id, str(artifact_id)),
            )
        worker0 = self._make_worker(0, store0)
        worker1 = self._make_worker(1, store1)
        self.assertEqual(worker0.run_once()["deleted"], 1)
        status0 = self.f.seed.execute(
            "SELECT status FROM faos.original_artifact_deletion_outbox WHERE tenant_id=%s::uuid AND session_id=%s",
            (self.f.tenants[0], session0),
        ).fetchone()[0]
        status1 = self.f.seed.execute(
            "SELECT status FROM faos.original_artifact_deletion_outbox WHERE tenant_id=%s::uuid AND session_id=%s",
            (self.f.tenants[1], session1),
        ).fetchone()[0]
        self.assertEqual(status0, "DELETED")
        self.assertEqual(status1, "PENDING")
        self.assertEqual(worker1.run_once()["deleted"], 1)
        with tenant_transaction(self.worker_connections[0], self.f.tenants[0]):
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                with self.worker_connections[0].transaction():
                    self.worker_connections[0].execute("SELECT * FROM faos.original_artifact_deletion_outbox").fetchall()
            direct_event_privileges = self.worker_connections[0].execute(
                """
                SELECT has_table_privilege(session_user,'faos.events','SELECT'),
                       has_table_privilege(session_user,'faos.events','REFERENCES')
                """
            ).fetchone()
            self.assertEqual(direct_event_privileges, (False, False))
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                with self.worker_connections[0].transaction():
                    self.worker_connections[0].execute("SELECT * FROM faos.events").fetchall()
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                with self.worker_connections[0].transaction():
                    self.worker_connections[0].execute(
                        "UPDATE faos.events SET kind=kind WHERE tenant_id=%s::uuid",
                        (self.f.tenants[0],),
                    )
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                with self.worker_connections[0].transaction():
                    self.worker_connections[0].execute(
                        "DELETE FROM faos.events WHERE tenant_id=%s::uuid",
                        (self.f.tenants[0],),
                    )


if __name__ == "__main__":
    unittest.main()
