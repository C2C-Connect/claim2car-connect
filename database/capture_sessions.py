"""Tenant-authorized capture session journal operations.

Server-owned credentials/DSNs and PostgreSQL RLS are required. Session creation
is only a synthetic draft; consent and evidence methods live in
`database.capture_evidence` and require explicitly configured roles/storage.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
from uuid import UUID
import psycopg
from psycopg.conninfo import conninfo_to_dict
from app.identity import CredentialResolver
from database.journal import tenant_transaction
from app.capture_protocols import DEFAULT_CAPTURE_PROTOCOL, LEGACY_CAPTURE_PROTOCOL, validate_protocol_version

logger = logging.getLogger(__name__)

class CaptureAuthorizationError(PermissionError):
    pass
class CaptureStorageUnavailable(RuntimeError):
    pass
class CaptureSessionNotFound(LookupError):
    pass
class CaptureSessionConflict(ValueError):
    pass

@dataclass(frozen=True)
class CaptureSession:
    session_id: str
    tenant_id: str
    created_by: str
    created_at: str
    created: bool
    scope: str = 'controlled-test'
    claim_id: str | None = None
    owner_actor_id: str | None = None
    capture_protocol_version: str = DEFAULT_CAPTURE_PROTOCOL

PROFILE_SQL = """
SELECT session_user::text,current_user::text,r.rolsuper,r.rolbypassrls,
 r.rolcreaterole,r.rolcreatedb,r.rolreplication,
 pg_has_role(current_user,'faos_app','MEMBER'),
 EXISTS(SELECT 1 FROM pg_roles p WHERE p.rolname IN
 ('postgres','faos_writer','faos_migrator','faos_fixture','faos_deletion_worker','c2c_deletion_worker','rds_superuser')
 AND pg_has_role(current_user,p.oid,'MEMBER')),
 has_schema_privilege(current_user,'faos','CREATE') OR has_schema_privilege(current_user,'public','CREATE'),
 EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='faos' AND pg_has_role(current_user,c.relowner,'MEMBER'))
FROM pg_roles r WHERE r.rolname=current_user
"""

class CaptureSessionStore:
    def __init__(self,resolver,dsn_by_role):
        if not isinstance(resolver,CredentialResolver):
            raise ValueError('INVALID_CAPTURE_CONFIGURATION')
        self._resolver=resolver
        self._dsns=dict(dsn_by_role)
        if any(not isinstance(k,str) or not isinstance(v,str) or not v for k,v in self._dsns.items()):
            raise ValueError('INVALID_CAPTURE_CONFIGURATION')

    @contextmanager
    def _authorized(self,authorization):
        actor=self._resolver.resolve(authorization)
        dsn=self._dsns.get(actor.database_role)
        if dsn is None:
            raise CaptureStorageUnavailable('CAPTURE_STORAGE_UNAVAILABLE')
        try:
            configured_user=conninfo_to_dict(dsn).get('user')
        except (psycopg.Error,TypeError,ValueError):
            raise CaptureStorageUnavailable('CAPTURE_STORAGE_UNAVAILABLE') from None
        if configured_user!=actor.database_role:
            raise CaptureAuthorizationError('CAPTURE_AUTHORITY_DENIED')
        try:
            with psycopg.connect(dsn,autocommit=True,connect_timeout=5,options='-c statement_timeout=5000 -c lock_timeout=3000') as conn:
                expected=(actor.database_role,actor.database_role,False,False,False,False,False,True,False,False,False)
                if conn.execute(PROFILE_SQL).fetchone()!=expected:
                    raise CaptureAuthorizationError('CAPTURE_AUTHORITY_DENIED')
                with tenant_transaction(conn,actor.tenant_id):
                    if conn.execute('SELECT faos.tenant_id()').fetchone()[0]!=actor.tenant_id:
                        raise CaptureAuthorizationError('CAPTURE_AUTHORITY_DENIED')
                    database_actor=conn.execute('SELECT faos.actor_id(),faos.actor_role()').fetchone()
                    if database_actor!=(actor.actor_id,actor.actor_role):
                        raise CaptureAuthorizationError('DATABASE_ACTOR_BINDING_MISMATCH')
                    yield conn,actor
        except psycopg.errors.RaiseException as error:
            code=getattr(getattr(error,'diag',None),'message_primary',None) or 'DATABASE_AUTHORITY_ERROR'
            if code in {
                'TENANT_CONTEXT_MISMATCH','DATABASE_ACTOR_BINDING_REQUIRED','DATABASE_ACTOR_BINDING_MISMATCH',
                'OWNER_IDENTITY_REQUIRED','OWNER_CLAIM_BINDING_REQUIRED','REVIEWER_IDENTITY_REQUIRED',
                'INCIDENT_DOCUMENT_AUTHORITY_DENIED','DOCUMENT_OWNER_REQUIRED','DOCUMENT_OWNER_CONSENT_REQUIRED',
                'ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED','ACTIVE_DOCUMENT_PROCESSING_CONSENT_REQUIRED',
                'CAPTURE_AUTHORITY_DENIED',
            }:
                raise CaptureAuthorizationError(code) from None
            if code in {'SESSION_NOT_FOUND','INCIDENT_DOCUMENT_NOT_FOUND'}:
                raise CaptureSessionNotFound(code) from None
            if code in {
                'IDEMPOTENCY_CONFLICT','CONFLICTING_EVENT_DUPLICATE','SEQUENCE_CONFLICT',
                'DOCUMENT_SOURCE_CHANGED_DURING_OCR','DOCUMENT_SOURCE_CHANGED_DURING_REVIEW',
                'INCIDENT_DOCUMENT_DISCLOSURE_BINDING_MISMATCH','INCIDENT_DOCUMENT_DISCLOSURE_UNAVAILABLE',
                'PERSISTENT_CLAIM_CASE_REQUIRED','DOCUMENT_ENCRYPTION_KEY_VERSION_UNAVAILABLE',
                'INVALID_DOCUMENT_OCR_UPDATE','INVALID_CONFIRMED_DOCUMENT_FIELDS',
                'UNSUPPORTED_CONFIRMED_DOCUMENT_FIELD','DOCUMENT_SOURCE_INTEGRITY_FAILURE',
            }:
                raise CaptureSessionConflict(code) from None
            logger.warning('capture database routine failed (sqlstate=%s,exception=%s)',
                           error.sqlstate or 'UNKNOWN',type(error).__name__)
            raise CaptureStorageUnavailable('CAPTURE_STORAGE_UNAVAILABLE') from None
        except psycopg.Error as error:
            logger.warning('capture database operation failed (sqlstate=%s,exception=%s)',
                           error.sqlstate or 'UNKNOWN',type(error).__name__)
            raise CaptureStorageUnavailable('CAPTURE_STORAGE_UNAVAILABLE') from None

    @staticmethod
    def _identifier(value):
        try:
            return str(UUID(str(value)))
        except (ValueError,TypeError,AttributeError):
            raise ValueError('INVALID_CAPTURE_SESSION_ID') from None

    @staticmethod
    def _read(conn,actor,session_id,created=False):
        row=conn.execute('SELECT e.actor,e.occurred_at,e.event_id,e.kind,e.payload_json,e.schema_version,'
                         'c.claim_id,c.owner_actor_id,s.capture_protocol_version FROM faos.sessions s '
                         'LEFT JOIN faos.events e ON e.tenant_id=s.tenant_id '
                         'AND e.session_id=s.session_id AND e.sequence=1 '
                         'LEFT JOIN faos.claim_cases c ON c.tenant_id=s.tenant_id '
                         'AND c.capture_session_id=s.session_id '
                         'WHERE s.tenant_id=%s AND s.session_id=%s',(actor.tenant_id,session_id)).fetchone()
        if row is None:
            raise CaptureSessionNotFound('CAPTURE_SESSION_NOT_FOUND')
        try:
            payload=json.loads(row[4])
        except (ValueError,TypeError):
            raise CaptureSessionConflict('UNMANAGED_CAPTURE_SESSION') from None
        controlled_payloads = (
            {'synthetic':True} if row[8] == LEGACY_CAPTURE_PROTOCOL else None,
            {'capture_protocol_version':row[8],'synthetic':True},
        )
        if (row[2]=='capture-created' and row[3]=='SESSION_CREATED' and row[5]=='0.1'
                and payload in controlled_payloads):
            return CaptureSession(session_id,str(actor.tenant_id),row[0],row[1],created,'controlled-test',None,None,row[8])
        claim_payloads = (
            {'claim_id':str(row[6]),'synthetic':False} if row[8] == LEGACY_CAPTURE_PROTOCOL and row[6] is not None else None,
            {'capture_protocol_version':row[8],'claim_id':str(row[6]),'synthetic':False} if row[6] is not None else None,
        )
        if (row[2]=='claim-created' and row[3]=='SESSION_CREATED' and row[5]=='0.1'
                and row[6] is not None and payload in claim_payloads):
            return CaptureSession(session_id,str(actor.tenant_id),row[0],row[1],created,
                                  'persistent-claim-case',str(row[6]),row[7],row[8])
        raise CaptureSessionConflict('UNMANAGED_CAPTURE_SESSION')

    def create(self,authorization,session_id,*,protocol_version=DEFAULT_CAPTURE_PROTOCOL):
        session_id=self._identifier(session_id)
        protocol_version=validate_protocol_version(protocol_version)
        with self._authorized(authorization) as (conn,actor):
            if actor.actor_role not in ('operator','supervisor'):
                raise CaptureAuthorizationError('OPERATOR_IDENTITY_REQUIRED')
            inserted=conn.execute('INSERT INTO faos.sessions(tenant_id,session_id,capture_protocol_version) VALUES (%s,%s,%s) '
                                  'ON CONFLICT DO NOTHING RETURNING session_id',(actor.tenant_id,session_id,protocol_version)).fetchone() is not None
            if inserted:
                timestamp=datetime.now(timezone.utc).isoformat()
                result=conn.execute('SELECT faos.append_event(%s::uuid,%s::text,%s::text,%s::bigint,%s::text,%s::text,%s::text,%s::text,%s::text,%s::text)',
                                    (actor.tenant_id,session_id,'capture-created',1,'SESSION_CREATED',actor.actor_id,timestamp,'controlled test capture session','{"capture_protocol_version":"'+protocol_version+'","synthetic":true}','0.1')).fetchone()[0]
                if result!='ACCEPTED':
                    raise RuntimeError('CAPTURE_CREATION_FAILED')
            result=self._read(conn,actor,session_id,created=inserted)
            if result.capture_protocol_version != protocol_version:
                raise CaptureSessionConflict('CAPTURE_PROTOCOL_VERSION_MISMATCH')
            return result

    def list_owned(self,authorization,*,limit=100):
        """List only the authenticated operator's own controlled capture drafts."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('INVALID_CAPTURE_SESSION_LIMIT')
        with self._authorized(authorization) as (conn,actor):
            if actor.actor_role not in ('operator','supervisor'):
                raise CaptureAuthorizationError('OPERATOR_IDENTITY_REQUIRED')
            rows=conn.execute(
                'SELECT s.session_id FROM faos.sessions s '
                'JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.session_id '
                'AND e.sequence=1 '
                "WHERE s.tenant_id=%s AND e.actor=%s AND e.event_id='capture-created' "
                "AND e.kind='SESSION_CREATED' "
                'ORDER BY e.occurred_at DESC,s.session_id DESC LIMIT %s',
                (actor.tenant_id,actor.actor_id,limit),
            ).fetchall()
            return [self._read(conn,actor,self._identifier(row[0])) for row in rows]

    def get(self,authorization,session_id):
        session_id=self._identifier(session_id)
        with self._authorized(authorization) as (conn,actor):
            return self._read(conn,actor,session_id)
