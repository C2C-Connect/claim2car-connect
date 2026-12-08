"""Tenant-scoped retry worker for consent-withdrawal artifact deletion.

The worker login is bound to exactly one tenant and receives only EXECUTE on
narrow SECURITY DEFINER functions. It has no direct outbox/event table access.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys
import time
from uuid import UUID

import psycopg

from app.artifact_storage import ArtifactKey, ArtifactStorageUnavailable, OriginalByteStore
from app.domain_events import canonical_event_payload
from database.journal import tenant_transaction


LOGGER = logging.getLogger("claim2car.consent_deletion_worker")
WORKER_ROLE = "faos_deletion_worker"
WORKER_ACTOR = "system:consent-deletion-worker"


def _json_log(level: int, event: str, **fields) -> None:
    LOGGER.log(level, json.dumps({"event": event, **fields}, sort_keys=True, separators=(",", ":")))


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"WORKER_CONFIG_MISSING:{name}")
    return value


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


class ConsentDeletionWorker:
    def __init__(
        self,
        connection,
        tenant_id,
        byte_store: OriginalByteStore,
        *,
        batch_size: int = 25,
        lease_seconds: int = 300,
    ):
        self.connection = connection
        self.tenant_id = UUID(str(tenant_id))
        self.byte_store = byte_store
        if type(batch_size) is not int or not 1 <= batch_size <= 100:
            raise ValueError("INVALID_WORKER_BATCH_SIZE")
        if type(lease_seconds) is not int or not 30 <= lease_seconds <= 3600:
            raise ValueError("INVALID_WORKER_LEASE_SECONDS")
        self.batch_size = batch_size
        self.lease_seconds = lease_seconds

    def verify_runtime_identity(self) -> None:
        with tenant_transaction(self.connection, self.tenant_id):
            row = self.connection.execute(
                """
                SELECT session_user::text,
                       role.rolsuper,
                       role.rolbypassrls,
                       pg_has_role(session_user, 'faos_deletion_worker', 'MEMBER'),
                       faos.tenant_id()::text,
                       has_table_privilege(session_user, 'faos.original_artifact_deletion_outbox', 'SELECT'),
                       has_table_privilege(session_user, 'faos.original_artifact_deletion_outbox', 'INSERT'),
                       has_table_privilege(session_user, 'faos.original_artifact_deletion_outbox', 'UPDATE'),
                       has_table_privilege(session_user, 'faos.original_artifact_deletion_outbox', 'DELETE'),
                       has_table_privilege(session_user, 'faos.events', 'SELECT'),
                       has_table_privilege(session_user, 'faos.events', 'REFERENCES'),
                       has_table_privilege(session_user, 'faos.events', 'INSERT'),
                       has_table_privilege(session_user, 'faos.events', 'UPDATE'),
                       has_table_privilege(session_user, 'faos.events', 'DELETE')
                  FROM pg_roles role
                 WHERE role.rolname=session_user
                """
            ).fetchone()
        if row is None:
            raise RuntimeError("DELETION_WORKER_DATABASE_ROLE_UNKNOWN")
        (
            user, superuser, bypass_rls, worker_member, bound_tenant,
            can_select, can_insert, can_update, can_delete,
            can_read_events, can_reference_events, can_write_events, can_update_events, can_delete_events,
        ) = row
        if (
            superuser
            or bypass_rls
            or not worker_member
            or bound_tenant != str(self.tenant_id)
            or can_select
            or can_insert
            or can_update
            or can_delete
            or can_read_events
            or can_reference_events
            or can_write_events
            or can_update_events
            or can_delete_events
        ):
            raise RuntimeError("DELETION_WORKER_DATABASE_PRIVILEGE_INVALID")
        _json_log(logging.INFO, "deletion_worker_identity_verified", database_role=user)

    def _append_event(self, session_id: str, event_id: str, kind: str, reason: str, payload: dict) -> None:
        self.connection.execute(
            """
            SELECT faos.append_consent_deletion_event(
                %s::uuid,%s::text,%s::text,%s::text,%s::text,%s::text
            )
            """,
            (
                self.tenant_id,
                session_id,
                event_id,
                kind,
                reason,
                canonical_event_payload(payload),
            ),
        )

    def run_once(self) -> dict:
        with tenant_transaction(self.connection, self.tenant_id):
            jobs = self.connection.execute(
                """
                SELECT session_id,artifact_id,requested_by,withdrawal_event_id,
                       attempt_count,lease_token
                  FROM faos.claim_pending_original_artifact_deletions_for_worker(
                       %s::uuid,%s::integer,%s::integer
                  )
                """,
                (self.tenant_id, self.batch_size, self.lease_seconds),
            ).fetchall() or []

        summary = {
            "claimed": len(jobs),
            "deleted": 0,
            "already_absent": 0,
            "retry_scheduled": 0,
            "attention_required": 0,
            "lease_lost": 0,
        }

        for session_id, artifact_id, _requested_by, _withdrawal_event_id, attempt_count, lease_token in jobs:
            session_id = str(session_id)
            artifact_id = str(artifact_id)
            try:
                key = ArtifactKey(self.tenant_id, UUID(session_id), UUID(artifact_id))
                removed = self.byte_store.delete(key)
                outcome = "DELETED" if removed else "ALREADY_ABSENT"
                error_code = None
            except Exception as error:
                outcome = "FAILED"
                error_code = (
                    "ARTIFACT_STORAGE_UNAVAILABLE"
                    if isinstance(error, ArtifactStorageUnavailable)
                    else "DELETION_ATTEMPT_FAILED"
                )

            try:
                with tenant_transaction(self.connection, self.tenant_id):
                    result = self.connection.execute(
                        """
                        SELECT status,next_attempt_at,attention_required
                          FROM faos.complete_original_artifact_deletion_attempt(
                               %s::uuid,%s::text,%s::uuid,%s::uuid,%s::text,%s::text
                          )
                        """,
                        (
                            self.tenant_id,
                            session_id,
                            artifact_id,
                            lease_token,
                            outcome,
                            error_code,
                        ),
                    ).fetchone()
                    if result is None:
                        raise RuntimeError("DELETION_COMPLETION_RESULT_MISSING")
                    status, next_attempt_at, attention_required = result

                    attempt_payload = {
                        "artifact_id": artifact_id,
                        "attempt_count": int(attempt_count),
                        "error_code": error_code,
                        "execution_mode": "BACKGROUND_WORKER",
                        "outcome": outcome,
                    }
                    self._append_event(
                        session_id,
                        f"consent-deletion-attempt:{artifact_id}:{attempt_count}",
                        "CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED",
                        "consent withdrawal artifact deletion attempt recorded",
                        attempt_payload,
                    )

                    if status in ("DELETED", "ALREADY_ABSENT"):
                        result_payload = {
                            "artifact_id": artifact_id,
                            "attempt_count": int(attempt_count),
                            "status": status,
                        }
                        self._append_event(
                            session_id,
                            f"consent-deletion-completed:{artifact_id}",
                            "CONSENT_ARTIFACT_DELETION_COMPLETED",
                            "consent withdrawal artifact deletion completed",
                            result_payload,
                        )
                    else:
                        result_payload = {
                            "artifact_id": artifact_id,
                            "attempt_count": int(attempt_count),
                            "error_code": error_code,
                            "next_attempt_at": _iso(next_attempt_at),
                        }
                        self._append_event(
                            session_id,
                            f"consent-deletion-retry:{artifact_id}:{attempt_count}",
                            "CONSENT_ARTIFACT_DELETION_RETRY_SCHEDULED",
                            "consent withdrawal artifact deletion retry scheduled",
                            result_payload,
                        )

                    if attention_required:
                        attention_payload = {
                            "artifact_id": artifact_id,
                            "attempt_count": int(attempt_count),
                            "error_code": error_code,
                        }
                        self._append_event(
                            session_id,
                            f"consent-deletion-attention:{artifact_id}",
                            "CONSENT_ARTIFACT_DELETION_ATTENTION_REQUIRED",
                            "consent withdrawal artifact deletion requires operator attention",
                            attention_payload,
                        )
            except Exception as error:
                if "DELETION_LEASE_LOST" in str(error):
                    summary["lease_lost"] += 1
                    continue
                raise

            if status == "DELETED":
                summary["deleted"] += 1
            elif status == "ALREADY_ABSENT":
                summary["already_absent"] += 1
            else:
                summary["retry_scheduled"] += 1
            summary["attention_required"] += int(bool(attention_required))

        # Incident-document originals use their own consent-scoped outbox.
        # The same tenant-bound worker and persistent byte store process them;
        # plaintext OCR derivatives and wrapped data keys are removed atomically
        # with the durable deletion receipt.
        with tenant_transaction(self.connection, self.tenant_id):
            document_jobs = self.connection.execute(
                """
                SELECT session_id,document_id,requested_by,attempt_count,lease_token
                  FROM faos.claim_pending_incident_document_deletions_for_worker(
                       %s::uuid,%s::integer,%s::integer
                  )
                """,
                (self.tenant_id, self.batch_size, self.lease_seconds),
            ).fetchall() or []
        summary["incident_documents_claimed"] = len(document_jobs)
        summary["claimed"] += len(document_jobs)
        summary["incident_documents_deleted"] = 0
        summary["incident_documents_already_absent"] = 0
        summary["incident_documents_retry_scheduled"] = 0
        for session_id, document_id, _requested_by, attempt_count, lease_token in document_jobs:
            session_id = str(session_id)
            document_id = str(document_id)
            try:
                key = ArtifactKey(self.tenant_id, UUID(session_id), UUID(document_id))
                removed = self.byte_store.delete(key)
                outcome = "DELETED" if removed else "ALREADY_ABSENT"
                error_code = None
            except Exception as error:
                outcome = "FAILED"
                error_code = (
                    "ARTIFACT_STORAGE_UNAVAILABLE"
                    if isinstance(error, ArtifactStorageUnavailable)
                    else "DELETION_ATTEMPT_FAILED"
                )
            try:
                with tenant_transaction(self.connection, self.tenant_id):
                    result = self.connection.execute(
                        """
                        SELECT status,next_attempt_at,attention_required
                          FROM faos.complete_incident_document_deletion_attempt(
                               %s::uuid,%s::text,%s::uuid,%s::uuid,%s::text,%s::text
                          )
                        """,
                        (self.tenant_id, session_id, document_id, lease_token, outcome, error_code),
                    ).fetchone()
                    if result is None:
                        raise RuntimeError("INCIDENT_DOCUMENT_DELETION_COMPLETION_MISSING")
                    status, next_attempt_at, attention_required = result
                    self._append_event(
                        session_id,
                        f"incident-document-deletion-attempt:{document_id}:{attempt_count}",
                        "CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED",
                        "consent withdrawal incident document deletion attempt recorded",
                        {"artifact_id": document_id, "attempt_count": int(attempt_count),
                         "error_code": error_code, "execution_mode": "BACKGROUND_WORKER",
                         "outcome": outcome, "artifact_class": "INCIDENT_DOCUMENT"},
                    )
                    if status in ("DELETED", "ALREADY_ABSENT"):
                        self._append_event(
                            session_id,
                            f"incident-document-deletion-completed:{document_id}",
                            "CONSENT_ARTIFACT_DELETION_COMPLETED",
                            "consent withdrawal incident document deletion completed",
                            {"artifact_id": document_id, "attempt_count": int(attempt_count),
                             "status": status, "artifact_class": "INCIDENT_DOCUMENT"},
                        )
                    else:
                        self._append_event(
                            session_id,
                            f"incident-document-deletion-retry:{document_id}:{attempt_count}",
                            "CONSENT_ARTIFACT_DELETION_RETRY_SCHEDULED",
                            "consent withdrawal incident document deletion retry scheduled",
                            {"artifact_id": document_id, "attempt_count": int(attempt_count),
                             "error_code": error_code, "next_attempt_at": _iso(next_attempt_at),
                             "artifact_class": "INCIDENT_DOCUMENT"},
                        )
                    if attention_required:
                        self._append_event(
                            session_id,
                            f"incident-document-deletion-attention:{document_id}",
                            "CONSENT_ARTIFACT_DELETION_ATTENTION_REQUIRED",
                            "consent withdrawal incident document deletion requires operator attention",
                            {"artifact_id": document_id, "attempt_count": int(attempt_count),
                             "error_code": error_code, "artifact_class": "INCIDENT_DOCUMENT"},
                        )
            except Exception as error:
                if "DELETION_LEASE_LOST" in str(error):
                    summary["lease_lost"] += 1
                    continue
                raise
            if status in ("DELETED", "ALREADY_ABSENT"):
                summary["incident_documents_deleted"] += 1
                if status == "ALREADY_ABSENT":
                    summary["incident_documents_already_absent"] += 1
            else:
                summary["incident_documents_retry_scheduled"] += 1
            summary["attention_required"] += int(bool(attention_required))

        _json_log(logging.INFO, "deletion_worker_cycle_completed", **summary)
        if summary["attention_required"]:
            _json_log(
                logging.WARNING,
                "deletion_worker_attention_required",
                count=summary["attention_required"],
            )
        return summary


def run_forever(worker: ConsentDeletionWorker, *, poll_seconds: int = 15) -> None:
    if type(poll_seconds) is not int or not 1 <= poll_seconds <= 3600:
        raise ValueError("INVALID_WORKER_POLL_SECONDS")
    while True:
        try:
            summary = worker.run_once()
            if summary["claimed"] == 0:
                time.sleep(poll_seconds)
        except KeyboardInterrupt:
            _json_log(logging.INFO, "deletion_worker_stopping")
            return
        except (psycopg.OperationalError, psycopg.InterfaceError) as error:
            _json_log(
                logging.ERROR,
                "deletion_worker_database_connection_lost",
                error_code=type(error).__name__,
            )
            raise
        except Exception as error:
            _json_log(
                logging.ERROR,
                "deletion_worker_cycle_failed",
                error_code=getattr(error, "code", type(error).__name__),
            )
            time.sleep(poll_seconds)


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Tenant-scoped consent deletion retry worker")
    parser.add_argument("--once", action="store_true", help="process one batch and exit (default)")
    parser.add_argument("--loop", action="store_true", help="poll continuously")
    parser.add_argument("--batch-size", type=int, default=int(os.environ.get("C2C_DELETION_WORKER_BATCH_SIZE", "25")))
    parser.add_argument("--lease-seconds", type=int, default=int(os.environ.get("C2C_DELETION_WORKER_LEASE_SECONDS", "300")))
    parser.add_argument("--poll-seconds", type=int, default=int(os.environ.get("C2C_DELETION_WORKER_POLL_SECONDS", "15")))
    args = parser.parse_args(argv)
    if args.once and args.loop:
        parser.error("--once and --loop are mutually exclusive")

    dsn_file = os.environ.get("C2C_DELETION_WORKER_DATABASE_URL_FILE", "").strip()
    if dsn_file:
        secret_path = Path(dsn_file)
        if secret_path.is_symlink() or not secret_path.is_file():
            raise RuntimeError("DELETION_WORKER_DATABASE_SECRET_UNAVAILABLE")
        dsn = secret_path.read_text(encoding="utf-8").strip()
        if not dsn.startswith("postgresql://") or len(dsn) > 2048:
            raise RuntimeError("DELETION_WORKER_DATABASE_SECRET_INVALID")
    else:
        dsn = _required_env("C2C_DELETION_WORKER_DATABASE_URL")
    tenant_id = UUID(_required_env("C2C_DELETION_WORKER_TENANT_ID"))
    storage_root = Path(_required_env("C2C_ARTIFACT_STORAGE_ROOT"))
    if storage_root.is_symlink() or not storage_root.is_absolute() or not storage_root.is_dir():
        raise RuntimeError("ARTIFACT_STORAGE_ROOT_UNAVAILABLE")

    with psycopg.connect(
        dsn,
        autocommit=True,
        connect_timeout=5,
        options="-c statement_timeout=10000 -c lock_timeout=5000",
    ) as connection:
        worker = ConsentDeletionWorker(
            connection,
            tenant_id,
            OriginalByteStore(storage_root),
            batch_size=args.batch_size,
            lease_seconds=args.lease_seconds,
        )
        worker.verify_runtime_identity()
        if args.loop:
            run_forever(worker, poll_seconds=args.poll_seconds)
        else:
            worker.run_once()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        _json_log(logging.CRITICAL, "deletion_worker_startup_failed", error_code=getattr(error, "code", type(error).__name__))
        raise
