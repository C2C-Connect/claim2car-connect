-- Tenant-isolated incident documents with encrypted originals and encrypted OCR derivatives.
-- Documents are sidecars on the existing persistent claim session; no capture slots change.
ALTER TABLE faos.events DROP CONSTRAINT events_kind_check;
ALTER TABLE faos.events ADD CONSTRAINT events_kind_check CHECK(kind IN (
 'SESSION_CREATED','CONSENT_RECORDED','VEHICLE_RECORDED',
 'ARTIFACT_REGISTERED','QUALITY_RECORDED','MANIFEST_SEALED',
 'REVIEW_RECORDED','SESSION_ABORTED',
 'INCIDENT_INTAKE_CONSENT_RECORDED','INCIDENT_INTAKE_RECORDED',
 'VEHICLE_DECODE_CONSENT_RECORDED','VEHICLE_PROFILE_DECODED',
 'VEHICLE_RECALLS_ENRICHED','ARTIFACT_QUALITY_ANALYZED',
 'CAPTURE_EXCEPTION_RECORDED','CAPTURE_EXCEPTION_RESOLVED',
 'CAPTURE_SESSION_PAUSED','CAPTURE_SESSION_RESUMED',
 'ARTIFACT_INTEGRITY_FAILURE_RECORDED','DAMAGE_ASSESSMENT_REPORT_GENERATED',
 'CONSENT_INACTIVE_QUEUE_PURGE_REPORTED',
 'CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED',
 'CONSENT_ARTIFACT_DELETION_COMPLETED',
 'CONSENT_ARTIFACT_DELETION_RETRY_SCHEDULED',
 'CONSENT_ARTIFACT_DELETION_ATTENTION_REQUIRED',
 'EVIDENCE_SPINE_SEALED','EVIDENCE_SPINE_REVIEW_RECORDED',
 'INCIDENT_DOCUMENT_CONSENT_RECORDED','INCIDENT_DOCUMENT_REGISTERED',
 'INCIDENT_DOCUMENT_OCR_COMPLETED','INCIDENT_DOCUMENT_EXTRACTION_CORRECTED',
 'INCIDENT_DOCUMENT_EXTRACTION_ACCESSED'
));

CREATE TABLE faos.incident_documents (
 tenant_id uuid NOT NULL,
 session_id text NOT NULL,
 claim_id uuid NOT NULL,
 document_id uuid NOT NULL,
 request_id uuid NOT NULL,
 document_type text NOT NULL CHECK(document_type IN ('insurance_card','vehicle_registration','drivers_license','other')),
 side text NOT NULL CHECK(side IN ('front','back','single')),
 mime_type text NOT NULL CHECK(mime_type IN ('image/jpeg','image/png','image/webp','image/heic')),
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 storage_sha256 text NOT NULL CHECK(storage_sha256 ~ '^[0-9a-f]{64}$'),
 byte_length integer NOT NULL CHECK(byte_length BETWEEN 1 AND 10485760),
 storage_key text NOT NULL CHECK(length(storage_key) BETWEEN 1 AND 512),
 original_nonce bytea CHECK(original_nonce IS NULL OR octet_length(original_nonce)=12),
 wrapped_data_key bytea CHECK(wrapped_data_key IS NULL OR octet_length(wrapped_data_key)>=48),
 wrap_nonce bytea CHECK(wrap_nonce IS NULL OR octet_length(wrap_nonce)=12),
 encryption_key_id text NOT NULL CHECK(length(encryption_key_id) BETWEEN 1 AND 160),
 uploaded_by text NOT NULL CHECK(length(trim(uploaded_by)) BETWEEN 1 AND 128),
 status text NOT NULL DEFAULT 'ACTIVE' CHECK(status IN ('ACTIVE','DELETE_PENDING','DELETED')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 deleted_at timestamptz,
 PRIMARY KEY(tenant_id,session_id,document_id),
 UNIQUE(tenant_id,session_id,request_id),
 FOREIGN KEY(tenant_id,session_id) REFERENCES faos.sessions(tenant_id,session_id),
 FOREIGN KEY(tenant_id,claim_id) REFERENCES faos.claim_cases(tenant_id,claim_id),
 CHECK((status='DELETED' AND deleted_at IS NOT NULL AND wrapped_data_key IS NULL
        AND original_nonce IS NULL AND wrap_nonce IS NULL)
    OR (status<>'DELETED' AND deleted_at IS NULL AND wrapped_data_key IS NOT NULL
        AND original_nonce IS NOT NULL AND wrap_nonce IS NOT NULL))
);
CREATE INDEX incident_documents_claim_idx
 ON faos.incident_documents(tenant_id,claim_id,created_at DESC);
ALTER TABLE faos.incident_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE faos.incident_documents FORCE ROW LEVEL SECURITY;
CREATE POLICY incident_documents_app_tenant ON faos.incident_documents
 TO faos_app USING(tenant_id=faos.tenant_id());
CREATE POLICY incident_documents_writer_tenant ON faos.incident_documents
 TO faos_writer USING(tenant_id=faos.tenant_id()) WITH CHECK(tenant_id=faos.tenant_id());
REVOKE ALL ON faos.incident_documents FROM PUBLIC,faos_app,faos_writer;
GRANT SELECT ON faos.incident_documents TO faos_app;
GRANT SELECT,INSERT,UPDATE ON faos.incident_documents TO faos_writer;

CREATE TABLE faos.incident_document_extractions (
 tenant_id uuid NOT NULL,
 session_id text NOT NULL,
 document_id uuid NOT NULL,
 extraction_id uuid NOT NULL,
 revision integer NOT NULL CHECK(revision>=1),
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 engine text NOT NULL CHECK(engine='PaddleOCR'),
 engine_version text NOT NULL CHECK(length(engine_version) BETWEEN 1 AND 40),
 extraction_status text NOT NULL CHECK(extraction_status IN ('OCR_COMPLETED','HUMAN_CORRECTED')),
 nonce bytea NOT NULL CHECK(octet_length(nonce)=12),
 ciphertext bytea NOT NULL CHECK(octet_length(ciphertext)>=16),
 created_by text NOT NULL CHECK(length(trim(created_by)) BETWEEN 1 AND 128),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 is_current boolean NOT NULL DEFAULT true,
 PRIMARY KEY(tenant_id,session_id,document_id,revision),
 UNIQUE(tenant_id,extraction_id),
 FOREIGN KEY(tenant_id,session_id,document_id)
   REFERENCES faos.incident_documents(tenant_id,session_id,document_id)
);
CREATE UNIQUE INDEX incident_document_one_current_extraction
 ON faos.incident_document_extractions(tenant_id,session_id,document_id)
 WHERE is_current;
ALTER TABLE faos.incident_document_extractions ENABLE ROW LEVEL SECURITY;
ALTER TABLE faos.incident_document_extractions FORCE ROW LEVEL SECURITY;
CREATE POLICY incident_document_extractions_app_tenant ON faos.incident_document_extractions
 TO faos_app USING(tenant_id=faos.tenant_id());
CREATE POLICY incident_document_extractions_writer_tenant ON faos.incident_document_extractions
 TO faos_writer USING(tenant_id=faos.tenant_id()) WITH CHECK(tenant_id=faos.tenant_id());
REVOKE ALL ON faos.incident_document_extractions FROM PUBLIC,faos_app,faos_writer;
GRANT SELECT ON faos.incident_document_extractions TO faos_app;
GRANT SELECT,INSERT,UPDATE,DELETE ON faos.incident_document_extractions TO faos_writer;
GRANT SELECT,INSERT,UPDATE ON faos.incident_documents TO faos_writer;

CREATE TABLE faos.incident_document_deletion_outbox (
 tenant_id uuid NOT NULL,
 session_id text NOT NULL,
 document_id uuid NOT NULL,
 withdrawal_event_id text NOT NULL,
 requested_by text NOT NULL CHECK(length(trim(requested_by)) BETWEEN 1 AND 128),
 requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 attempt_count integer NOT NULL DEFAULT 0 CHECK(attempt_count>=0),
 status text NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','DELETED','ALREADY_ABSENT')),
 next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 lease_token uuid,
 lease_expires_at timestamptz,
 last_error_code text CHECK(last_error_code IS NULL OR last_error_code IN ('ARTIFACT_STORAGE_UNAVAILABLE','DELETION_ATTEMPT_FAILED')),
 attention_required_at timestamptz,
 completed_at timestamptz,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,session_id,document_id),
 FOREIGN KEY(tenant_id,session_id,document_id)
   REFERENCES faos.incident_documents(tenant_id,session_id,document_id),
 FOREIGN KEY(tenant_id,session_id,withdrawal_event_id)
   REFERENCES faos.events(tenant_id,session_id,event_id),
 CHECK((lease_token IS NULL)=(lease_expires_at IS NULL)),
 CHECK((status='PENDING' AND completed_at IS NULL) OR
       (status IN ('DELETED','ALREADY_ABSENT') AND completed_at IS NOT NULL))
);
CREATE INDEX incident_document_deletion_due_idx
 ON faos.incident_document_deletion_outbox(tenant_id,next_attempt_at,requested_at)
 WHERE status='PENDING';
ALTER TABLE faos.incident_document_deletion_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE faos.incident_document_deletion_outbox FORCE ROW LEVEL SECURITY;
CREATE POLICY incident_document_deletion_writer_tenant ON faos.incident_document_deletion_outbox
 TO faos_writer USING(tenant_id=faos.tenant_id()) WITH CHECK(tenant_id=faos.tenant_id());
REVOKE ALL ON faos.incident_document_deletion_outbox FROM PUBLIC,faos_app,faos_writer;
GRANT SELECT,INSERT,UPDATE ON faos.incident_document_deletion_outbox TO faos_writer;

CREATE FUNCTION faos.register_incident_document(
 p_tenant uuid,p_session text,p_claim uuid,p_document uuid,p_request uuid,
 p_type text,p_side text,p_mime text,p_source_sha text,p_storage_sha text,
 p_length integer,p_storage_key text,p_original_nonce bytea,p_wrapped_key bytea,
 p_wrap_nonce bytea,p_key_id text,p_actor text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp AS $$
DECLARE owner_id text; creator_id text; capture_consent jsonb; document_consent jsonb; existing faos.incident_documents%ROWTYPE;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH'; END IF;
 IF NOT pg_has_role(session_user,'faos_app','MEMBER') THEN RAISE EXCEPTION 'INCIDENT_DOCUMENT_APP_REQUIRED'; END IF;
 IF p_type NOT IN ('insurance_card','vehicle_registration','drivers_license','other')
 OR p_side NOT IN ('front','back','single') OR p_mime NOT IN ('image/jpeg','image/png','image/webp')
 OR p_source_sha !~ '^[0-9a-f]{64}$' OR p_storage_sha !~ '^[0-9a-f]{64}$'
 OR p_length NOT BETWEEN 1 AND 10485760 OR octet_length(p_original_nonce)<>12
 OR octet_length(p_wrap_nonce)<>12 OR octet_length(p_wrapped_key)<48
 OR p_key_id IS NULL OR length(p_key_id) NOT BETWEEN 1 AND 160
 OR p_actor IS NULL OR length(trim(p_actor)) NOT BETWEEN 1 AND 128 THEN
  RAISE EXCEPTION 'INVALID_INCIDENT_DOCUMENT_METADATA';
 END IF;
 SELECT owner_actor_id,created_by INTO owner_id,creator_id FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND claim_id=p_claim AND capture_session_id=p_session FOR UPDATE;
 IF owner_id IS NULL OR p_actor NOT IN (owner_id,creator_id) THEN
  RAISE EXCEPTION 'INCIDENT_DOCUMENT_UPLOAD_AUTHORITY_DENIED';
 END IF;
 SELECT payload_json::jsonb INTO capture_consent FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 SELECT payload_json::jsonb INTO document_consent FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND kind='INCIDENT_DOCUMENT_CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF capture_consent->>'accepted' IS DISTINCT FROM 'true'
 OR capture_consent->>'owner_actor_id' IS DISTINCT FROM owner_id
 OR capture_consent->>'scope' IS DISTINCT FROM 'capture_review'
 OR capture_consent->>'disclosure_version' IS DISTINCT FROM 'disclosure-v1'
 OR document_consent->>'accepted' IS DISTINCT FROM 'true'
 OR document_consent->>'owner_actor_id' IS DISTINCT FROM owner_id
 OR document_consent->>'scope' IS DISTINCT FROM 'incident_documents'
 OR document_consent->>'disclosure_version' IS DISTINCT FROM 'incident-documents-v1' THEN
  RAISE EXCEPTION 'ACTIVE_INCIDENT_DOCUMENT_CONSENT_REQUIRED';
 END IF;
 SELECT * INTO existing FROM faos.incident_documents
  WHERE tenant_id=p_tenant AND session_id=p_session AND request_id=p_request;
 IF FOUND THEN
  IF existing.document_id=p_document AND existing.source_sha256=p_source_sha
   AND existing.storage_sha256=p_storage_sha AND existing.document_type=p_type
   AND existing.side=p_side AND existing.mime_type=p_mime THEN RETURN 'DUPLICATE'; END IF;
  RAISE EXCEPTION 'INCIDENT_DOCUMENT_IDEMPOTENCY_CONFLICT';
 END IF;
 INSERT INTO faos.incident_documents(
  tenant_id,session_id,claim_id,document_id,request_id,document_type,side,mime_type,
  source_sha256,storage_sha256,byte_length,storage_key,original_nonce,wrapped_data_key,
  wrap_nonce,encryption_key_id,uploaded_by
 ) VALUES(p_tenant,p_session,p_claim,p_document,p_request,p_type,p_side,p_mime,
  p_source_sha,p_storage_sha,p_length,p_storage_key,p_original_nonce,p_wrapped_key,
  p_wrap_nonce,p_key_id,p_actor);
 RETURN 'ACCEPTED';
END $$;

CREATE FUNCTION faos.save_incident_document_extraction(
 p_tenant uuid,p_session text,p_document uuid,p_extraction uuid,p_source_sha text,
 p_engine text,p_engine_version text,p_status text,p_nonce bytea,p_ciphertext bytea,p_actor text
) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp AS $$
DECLARE owner_id text; uploader_id text; creator_id text; next_revision integer; existing_revision integer;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH'; END IF;
 IF NOT pg_has_role(session_user,'faos_app','MEMBER') THEN RAISE EXCEPTION 'INCIDENT_DOCUMENT_APP_REQUIRED'; END IF;
 IF p_engine<>'PaddleOCR' OR p_status NOT IN ('OCR_COMPLETED','HUMAN_CORRECTED')
 OR p_source_sha !~ '^[0-9a-f]{64}$' OR p_engine_version IS NULL OR length(p_engine_version) NOT BETWEEN 1 AND 40
 OR octet_length(p_nonce)<>12 OR octet_length(p_ciphertext)<16
 OR p_actor IS NULL OR length(trim(p_actor)) NOT BETWEEN 1 AND 128 THEN RAISE EXCEPTION 'INVALID_INCIDENT_DOCUMENT_EXTRACTION'; END IF;
 SELECT c.owner_actor_id,d.uploaded_by,c.created_by INTO owner_id,uploader_id,creator_id FROM faos.incident_documents d
 JOIN faos.claim_cases c ON c.tenant_id=d.tenant_id AND c.claim_id=d.claim_id
 WHERE d.tenant_id=p_tenant AND d.session_id=p_session AND d.document_id=p_document
 AND d.status='ACTIVE' AND d.source_sha256=p_source_sha FOR UPDATE OF d;
 IF owner_id IS NULL OR p_actor NOT IN (owner_id,uploader_id,creator_id) THEN RAISE EXCEPTION 'INCIDENT_DOCUMENT_NOT_ACTIVE'; END IF;
 IF NOT EXISTS(SELECT 1 FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session
   AND e.kind='CONSENT_RECORDED' AND e.actor=owner_id
   AND e.payload_json::jsonb->>'accepted'='true'
   AND e.payload_json::jsonb->>'owner_actor_id'=owner_id
   AND e.payload_json::jsonb->>'scope'='capture_review'
   AND e.sequence=(SELECT max(sequence) FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session AND kind='CONSENT_RECORDED')) THEN
  RAISE EXCEPTION 'ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session
   AND e.kind='INCIDENT_DOCUMENT_CONSENT_RECORDED' AND e.actor=owner_id
   AND e.payload_json::jsonb->>'accepted'='true'
   AND e.payload_json::jsonb->>'scope'='incident_documents'
   AND e.payload_json::jsonb->>'disclosure_version'='incident-documents-v1'
   AND e.sequence=(SELECT max(sequence) FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session AND kind='INCIDENT_DOCUMENT_CONSENT_RECORDED')) THEN
  RAISE EXCEPTION 'ACTIVE_INCIDENT_DOCUMENT_CONSENT_REQUIRED';
 END IF;
 IF p_status='HUMAN_CORRECTED' AND p_actor IS DISTINCT FROM owner_id THEN
  RAISE EXCEPTION 'INCIDENT_DOCUMENT_OWNER_CORRECTION_REQUIRED';
 END IF;
 SELECT revision INTO existing_revision FROM faos.incident_document_extractions
  WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document AND extraction_id=p_extraction;
 IF FOUND THEN
  IF EXISTS(SELECT 1 FROM faos.incident_document_extractions WHERE tenant_id=p_tenant
      AND session_id=p_session AND document_id=p_document AND extraction_id=p_extraction
      AND source_sha256=p_source_sha AND extraction_status=p_status) THEN
   RETURN existing_revision;
  END IF;
  RAISE EXCEPTION 'INCIDENT_DOCUMENT_EXTRACTION_IDEMPOTENCY_CONFLICT';
 END IF;
 UPDATE faos.incident_document_extractions SET is_current=false
  WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document AND is_current;
 SELECT COALESCE(max(revision),0)+1 INTO next_revision FROM faos.incident_document_extractions
  WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document;
 INSERT INTO faos.incident_document_extractions(
  tenant_id,session_id,document_id,extraction_id,revision,source_sha256,engine,engine_version,
  extraction_status,nonce,ciphertext,created_by,is_current
 ) VALUES(p_tenant,p_session,p_document,p_extraction,next_revision,p_source_sha,p_engine,p_engine_version,
  p_status,p_nonce,p_ciphertext,p_actor,true);
 RETURN next_revision;
END $$;

CREATE FUNCTION faos.enqueue_incident_document_deletions(
 p_tenant uuid,p_session text,p_owner text,p_withdrawal_event_id text
) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp AS $$
DECLARE withdrawal faos.events%ROWTYPE; doc record; inserted integer; total integer:=0;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH'; END IF;
 IF p_owner IS NULL OR length(trim(p_owner)) NOT BETWEEN 1 AND 128 THEN RAISE EXCEPTION 'INVALID_DOCUMENT_WITHDRAWAL'; END IF;
 SELECT * INTO withdrawal FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session
  AND event_id=p_withdrawal_event_id AND actor=p_owner
  AND kind IN ('CONSENT_RECORDED','INCIDENT_DOCUMENT_CONSENT_RECORDED')
  AND actor=p_owner AND payload_json::jsonb->>'owner_actor_id'=p_owner
  AND payload_json::jsonb->>'accepted'='false';
 IF NOT FOUND THEN RAISE EXCEPTION 'DOCUMENT_WITHDRAWAL_EVENT_REQUIRED'; END IF;
 IF withdrawal.kind='CONSENT_RECORDED' AND NOT EXISTS(
  SELECT 1 FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session
  AND kind='CONSENT_RECORDED' AND actor=p_owner AND payload_json::jsonb->>'accepted'='false'
  AND sequence=(SELECT max(sequence) FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session AND kind='CONSENT_RECORDED')
 ) THEN RAISE EXCEPTION 'LATEST_CAPTURE_WITHDRAWAL_REQUIRED'; END IF;
 IF withdrawal.kind='INCIDENT_DOCUMENT_CONSENT_RECORDED' AND NOT EXISTS(
  SELECT 1 FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session
  AND kind='INCIDENT_DOCUMENT_CONSENT_RECORDED' AND actor=p_owner
  AND payload_json::jsonb->>'accepted'='false'
  AND sequence=(SELECT max(sequence) FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session AND kind='INCIDENT_DOCUMENT_CONSENT_RECORDED')
 ) THEN RAISE EXCEPTION 'LATEST_DOCUMENT_WITHDRAWAL_REQUIRED'; END IF;
 FOR doc IN SELECT document_id FROM faos.incident_documents
  WHERE tenant_id=p_tenant AND session_id=p_session AND status='ACTIVE'
  ORDER BY document_id FOR UPDATE
 LOOP
  INSERT INTO faos.incident_document_deletion_outbox(tenant_id,session_id,document_id,withdrawal_event_id,requested_by)
  VALUES(p_tenant,p_session,doc.document_id,p_withdrawal_event_id,p_owner)
  ON CONFLICT(tenant_id,session_id,document_id) DO NOTHING;
  GET DIAGNOSTICS inserted=ROW_COUNT; total:=total+inserted;
  UPDATE faos.incident_documents SET status='DELETE_PENDING',updated_at=clock_timestamp()
   WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=doc.document_id AND status='ACTIVE';
 END LOOP;
 RETURN total;
END $$;

CREATE FUNCTION faos.claim_pending_incident_document_deletions_for_worker(
 p_tenant uuid,p_limit integer DEFAULT 25,p_lease_seconds integer DEFAULT 300
) RETURNS TABLE(session_id text,document_id uuid,requested_by text,attempt_count integer,lease_token uuid)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp AS $$
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH'; END IF;
 IF NOT pg_has_role(session_user,'faos_deletion_worker','MEMBER') THEN RAISE EXCEPTION 'DELETION_WORKER_ROLE_REQUIRED'; END IF;
 IF current_user<>'faos_writer' OR p_limit NOT BETWEEN 1 AND 100 OR p_lease_seconds NOT BETWEEN 30 AND 3600 THEN
  RAISE EXCEPTION 'INVALID_DOCUMENT_DELETION_CLAIM'; END IF;
 RETURN QUERY
 WITH candidates AS (
  SELECT d.tenant_id,d.session_id,d.document_id FROM faos.incident_document_deletion_outbox d
  WHERE d.tenant_id=p_tenant AND d.status='PENDING' AND d.next_attempt_at<=clock_timestamp()
   AND (d.lease_expires_at IS NULL OR d.lease_expires_at<=clock_timestamp())
  ORDER BY d.next_attempt_at,d.requested_at,d.document_id LIMIT p_limit FOR UPDATE SKIP LOCKED
 )
 UPDATE faos.incident_document_deletion_outbox d
 SET attempt_count=d.attempt_count+1,lease_token=gen_random_uuid(),
     lease_expires_at=clock_timestamp()+make_interval(secs=>p_lease_seconds),
     updated_at=clock_timestamp()
 FROM candidates c WHERE d.tenant_id=c.tenant_id AND d.session_id=c.session_id AND d.document_id=c.document_id
 RETURNING d.session_id,d.document_id,d.requested_by,d.attempt_count,d.lease_token;
END $$;

CREATE FUNCTION faos.complete_incident_document_deletion_attempt(
 p_tenant uuid,p_session text,p_document uuid,p_lease uuid,p_outcome text,p_error text
) RETURNS TABLE(status text,next_attempt_at timestamptz,attention_required boolean)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp AS $$
DECLARE job faos.incident_document_deletion_outbox%ROWTYPE; delay_seconds integer; attention boolean:=false;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH'; END IF;
 IF NOT pg_has_role(session_user,'faos_deletion_worker','MEMBER') OR current_user<>'faos_writer' THEN
  RAISE EXCEPTION 'DELETION_WORKER_ROLE_REQUIRED'; END IF;
 IF p_outcome NOT IN ('DELETED','ALREADY_ABSENT','FAILED') OR
    (p_outcome='FAILED' AND p_error NOT IN ('ARTIFACT_STORAGE_UNAVAILABLE','DELETION_ATTEMPT_FAILED')) OR
    (p_outcome<>'FAILED' AND p_error IS NOT NULL) THEN RAISE EXCEPTION 'INVALID_DOCUMENT_DELETION_RESULT'; END IF;
 SELECT * INTO job FROM faos.incident_document_deletion_outbox
  WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document FOR UPDATE;
 IF NOT FOUND OR job.status<>'PENDING' OR job.lease_token IS DISTINCT FROM p_lease THEN
  RAISE EXCEPTION 'DELETION_LEASE_LOST'; END IF;
 IF p_outcome IN ('DELETED','ALREADY_ABSENT') THEN
  UPDATE faos.incident_document_deletion_outbox SET status=p_outcome,completed_at=clock_timestamp(),
   last_error_code=NULL,lease_token=NULL,lease_expires_at=NULL,updated_at=clock_timestamp()
   WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document;
  UPDATE faos.incident_documents SET status='DELETED',wrapped_data_key=NULL,original_nonce=NULL,wrap_nonce=NULL,
   deleted_at=clock_timestamp(),updated_at=clock_timestamp()
   WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document;
  DELETE FROM faos.incident_document_extractions
   WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document;
 ELSE
  delay_seconds:=LEAST(86400,30*power(2,LEAST(job.attempt_count-1,11))::integer);
  attention:=job.attempt_count>=5 AND NOT EXISTS(SELECT 1 FROM faos.incident_document_deletion_outbox
    WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document AND attention_required_at IS NOT NULL);
  UPDATE faos.incident_document_deletion_outbox SET status='PENDING',last_error_code=p_error,
   next_attempt_at=clock_timestamp()+make_interval(secs=>delay_seconds),
   attention_required_at=CASE WHEN attention THEN clock_timestamp() ELSE attention_required_at END,
   lease_token=NULL,lease_expires_at=NULL,updated_at=clock_timestamp()
   WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document;
 END IF;
 RETURN QUERY SELECT d.status,d.next_attempt_at,attention FROM faos.incident_document_deletion_outbox d
  WHERE d.tenant_id=p_tenant AND d.session_id=p_session AND d.document_id=p_document;
END $$;

REVOKE ALL ON FUNCTION faos.register_incident_document(uuid,text,uuid,uuid,uuid,text,text,text,text,text,integer,text,bytea,bytea,bytea,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.save_incident_document_extraction(uuid,text,uuid,uuid,text,text,text,text,bytea,bytea,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.enqueue_incident_document_deletions(uuid,text,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.claim_pending_incident_document_deletions_for_worker(uuid,integer,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.complete_incident_document_deletion_attempt(uuid,text,uuid,uuid,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION faos.register_incident_document(uuid,text,uuid,uuid,uuid,text,text,text,text,text,integer,text,bytea,bytea,bytea,text,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.save_incident_document_extraction(uuid,text,uuid,uuid,text,text,text,text,bytea,bytea,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.enqueue_incident_document_deletions(uuid,text,text,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.claim_pending_incident_document_deletions_for_worker(uuid,integer,integer) TO faos_deletion_worker;
GRANT EXECUTE ON FUNCTION faos.complete_incident_document_deletion_attempt(uuid,text,uuid,uuid,text,text) TO faos_deletion_worker;
GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.register_incident_document(uuid,text,uuid,uuid,uuid,text,text,text,text,text,integer,text,bytea,bytea,bytea,text,text) OWNER TO faos_writer;
ALTER FUNCTION faos.save_incident_document_extraction(uuid,text,uuid,uuid,text,text,text,text,bytea,bytea,text) OWNER TO faos_writer;
ALTER FUNCTION faos.enqueue_incident_document_deletions(uuid,text,text,text) OWNER TO faos_writer;
ALTER FUNCTION faos.claim_pending_incident_document_deletions_for_worker(uuid,integer,integer) OWNER TO faos_writer;
ALTER FUNCTION faos.complete_incident_document_deletion_attempt(uuid,text,uuid,uuid,text,text) OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;
