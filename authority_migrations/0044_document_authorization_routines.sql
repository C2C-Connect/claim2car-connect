-- Database-authoritative identity and authorization for active incident-document operations.
-- This migration is additive: historical migration bytes remain unchanged.

-- Keep untrusted roles from creating shadow objects in public, including on
-- PostgreSQL installations where PUBLIC historically had CREATE on that schema.
REVOKE CREATE ON SCHEMA public FROM PUBLIC,faos_app,faos_writer;
DO $public_schema_privileges$
BEGIN
 IF has_schema_privilege('faos_app','public','CREATE')
    OR has_schema_privilege('faos_writer','public','CREATE') THEN
  RAISE EXCEPTION 'UNTRUSTED_PUBLIC_SCHEMA_CREATE';
 END IF;
END
$public_schema_privileges$;

-- The full parent key intentionally includes nullable owner_actor_id. Document rows
-- always provide a non-NULL owner, so a document can only reference an actually
-- owner-bound persistent claim case. NO ACTION prevents deletion/reassignment from
-- silently orphaning encrypted evidence.
ALTER TABLE faos.claim_cases
 ADD CONSTRAINT claim_cases_document_parent_uq
 UNIQUE(tenant_id,capture_session_id,claim_id,owner_actor_id);
ALTER TABLE faos.claim_case_documents
 ADD CONSTRAINT claim_case_documents_session_fk
 FOREIGN KEY(tenant_id,session_id)
 REFERENCES faos.sessions(tenant_id,session_id)
 ON UPDATE NO ACTION ON DELETE NO ACTION;
ALTER TABLE faos.claim_case_documents
 ADD CONSTRAINT claim_case_documents_claim_owner_fk
 FOREIGN KEY(tenant_id,session_id,claim_id,owner_actor_id)
 REFERENCES faos.claim_cases(tenant_id,capture_session_id,claim_id,owner_actor_id)
 ON UPDATE NO ACTION ON DELETE NO ACTION;

-- The disclosure returned to clients and checked against every consent-bearing
-- operation is provisioned as exact source-byte version/hash by this migration.
CREATE TABLE faos.incident_document_disclosure_registry(
 disclosure_version text PRIMARY KEY CHECK(length(btrim(disclosure_version)) BETWEEN 1 AND 64),
 disclosure_sha256 text NOT NULL CHECK(disclosure_sha256 ~ '^[0-9a-f]{64}$'),
 disclosure_json jsonb NOT NULL CHECK(jsonb_typeof(disclosure_json)='object'),
 active boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX incident_document_disclosure_one_active_uq
 ON faos.incident_document_disclosure_registry(active) WHERE active;
ALTER TABLE faos.incident_document_disclosure_registry ENABLE ROW LEVEL SECURITY;
ALTER TABLE faos.incident_document_disclosure_registry FORCE ROW LEVEL SECURITY;
CREATE POLICY writer_incident_document_disclosure_registry
 ON faos.incident_document_disclosure_registry TO faos_writer USING(true) WITH CHECK(true);
REVOKE ALL ON faos.incident_document_disclosure_registry FROM PUBLIC,faos_app,faos_writer;
GRANT SELECT ON faos.incident_document_disclosure_registry TO faos_writer;
INSERT INTO faos.incident_document_disclosure_registry(
 disclosure_version,disclosure_sha256,disclosure_json,active
) VALUES(
 'incident-document-v1',
 'e8bf3dc25fa3f7497130480eb4bb93946ebabfbe8f229a44c009197bbf774489',
 $disclosure${
  "disclosure_version":"incident-document-v1",
  "title":"Claim2Car supplemental incident-document processing",
  "sections":[
   "This is a separate permission for the selected document category only: insurance card, vehicle registration, or driver's license. It does not change the frozen claims2car-12-v1 capture protocol.",
   "If you consent, the selected document image is sent to Claim2Car's private OCR worker. The original image and OCR text, confidence scores, and text-region coordinates are encrypted before they are stored with this incident.",
   "OCR may misread names, numbers, dates, addresses, policy details, vehicle identifiers, or other text. OCR suggestions are not verified facts. An authorized human must review and confirm any value before it is used.",
   "This feature does not contact DMV, DPS, insurers, credit bureaus, or other external identity or coverage databases. It does not automatically share the document or extracted information with insurers, repair facilities, dealerships, or other partners.",
   "Access is limited to authorized users working on this incident under the applicable tenant and case permissions. Document access is not a general-purpose identity lookup.",
   "You may decline or withdraw this permission. Withdrawal purges the selected document category's encrypted records from the live application database in the same transaction as the withdrawal event. Encrypted database-backup copies may remain until those backups expire; immediate backup erasure is not promised.",
   "This feature does not establish document authenticity, identity, insurance coverage, vehicle ownership, legal status, or claim eligibility. Any such determination requires separate authoritative verification.",
   "Prototype restriction: do not upload real participant identity or insurance documents until Claim2Car's legal/privacy review, retention schedule, backup-erasure policy, and production secret-management controls are approved. Use synthetic documents in the iPad prototype."
  ]
 }$disclosure$::jsonb,true
);

-- Replace the historical caller-actor contract additively. Every append now binds
-- the journal actor to the current login's enabled database actor binding. Consent
-- and review event families also require an appropriate trusted database role.
CREATE OR REPLACE FUNCTION faos.append_event(p_tenant uuid,p_session text,p_id text,p_sequence bigint,
 p_kind text,p_actor text,p_time text,p_reason text,p_payload text,p_version text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $append$
DECLARE old faos.events%ROWTYPE; r faos.events%ROWTYPE; last_sequence bigint;
        previous text; computed text; expected bigint;
        trusted_actor text:=faos.actor_id(); trusted_role text:=faos.actor_role();
        payload jsonb;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
   RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF trusted_actor IS NULL OR trusted_role IS NULL OR p_actor IS DISTINCT FROM trusted_actor THEN
   RAISE EXCEPTION 'DATABASE_ACTOR_BINDING_REQUIRED';
 END IF;
 IF p_kind IN ('CONSENT_RECORDED','INCIDENT_DOCUMENT_CONSENT_RECORDED') THEN
   IF trusted_role IS DISTINCT FROM 'owner' THEN RAISE EXCEPTION 'OWNER_IDENTITY_REQUIRED'; END IF;
   payload:=p_payload::jsonb;
   IF payload->>'owner_actor_id' IS DISTINCT FROM trusted_actor THEN
     RAISE EXCEPTION 'OWNER_IDENTITY_REQUIRED';
   END IF;
   IF EXISTS(SELECT 1 FROM faos.claim_cases c
      WHERE c.tenant_id=p_tenant AND c.capture_session_id=p_session)
      AND NOT EXISTS(SELECT 1 FROM faos.claim_cases c
      WHERE c.tenant_id=p_tenant AND c.capture_session_id=p_session
        AND c.owner_actor_id=trusted_actor) THEN
     RAISE EXCEPTION 'OWNER_CLAIM_BINDING_REQUIRED';
   END IF;
 END IF;
 IF p_kind='REVIEW_RECORDED' AND trusted_role NOT IN ('reviewer','supervisor') THEN
   RAISE EXCEPTION 'REVIEWER_IDENTITY_REQUIRED';
 END IF;
 IF p_kind='INCIDENT_DOCUMENT_REVIEWED' AND trusted_role NOT IN ('owner','operator','supervisor') THEN
   RAISE EXCEPTION 'INCIDENT_DOCUMENT_AUTHORITY_DENIED';
 END IF;
 PERFORM 1 FROM faos.sessions WHERE tenant_id=p_tenant AND session_id=p_session FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'SESSION_NOT_FOUND'; END IF;
 previous := faos.event_chain_genesis_hash(p_tenant,p_session);
 expected := 1;
 FOR r IN SELECT * FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session ORDER BY sequence LOOP
   IF r.sequence IS DISTINCT FROM expected THEN RAISE EXCEPTION 'EVENT_SEQUENCE_GAP_OR_REORDER'; END IF;
   IF r.hash_version IS DISTINCT FROM 'event-hash-v1' THEN RAISE EXCEPTION 'UNSUPPORTED_EVENT_HASH_VERSION'; END IF;
   IF r.previous_hash IS DISTINCT FROM previous THEN RAISE EXCEPTION 'PREVIOUS_HASH_MISMATCH'; END IF;
   computed := faos.event_chain_entry_hash(r.tenant_id,r.session_id,r.event_id,r.sequence,
     r.kind,r.actor,r.occurred_at,r.reason,r.payload_json,r.schema_version,previous);
   IF computed IS DISTINCT FROM r.entry_hash THEN RAISE EXCEPTION 'EVENT_HASH_MISMATCH'; END IF;
   previous := computed; expected := expected+1;
 END LOOP;
 last_sequence := expected-1;
 SELECT * INTO old FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session AND event_id=p_id;
 IF FOUND THEN
   IF ROW(old.sequence,old.kind,old.actor,old.occurred_at,old.reason,old.payload_json,old.schema_version)
     IS DISTINCT FROM ROW(p_sequence,p_kind,p_actor,p_time,p_reason,p_payload,p_version)
   THEN RAISE EXCEPTION 'CONFLICTING_EVENT_DUPLICATE'; END IF;
   RETURN 'DUPLICATE';
 END IF;
 IF p_sequence IS DISTINCT FROM last_sequence+1 THEN RAISE EXCEPTION 'SEQUENCE_CONFLICT'; END IF;
 computed := faos.event_chain_entry_hash(p_tenant,p_session,p_id,p_sequence,p_kind,p_actor,
   p_time,p_reason,p_payload,p_version,previous);
 INSERT INTO faos.events(tenant_id,session_id,event_id,sequence,kind,actor,occurred_at,
   reason,payload_json,schema_version,previous_hash,entry_hash,hash_version)
 VALUES(p_tenant,p_session,p_id,p_sequence,p_kind,p_actor,p_time,p_reason,p_payload,p_version,
   previous,computed,'event-hash-v1');
 RETURN 'ACCEPTED';
END
$append$;
REVOKE ALL ON FUNCTION faos.append_event(uuid,text,text,bigint,text,text,text,text,text,text) FROM PUBLIC;
GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.append_event(uuid,text,text,bigint,text,text,text,text,text,text) OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;
GRANT EXECUTE ON FUNCTION faos.append_event(uuid,text,text,bigint,text,text,text,text,text,text) TO faos_app;

-- Replace the legacy hard-coded deletion-worker actor. Owner retries are attributed
-- to the bound owner login; background deletion events require the dedicated worker
-- login to resolve to its explicitly provisioned supervisor identity.
CREATE OR REPLACE FUNCTION faos.append_consent_deletion_event(
 p_tenant uuid,p_session text,p_event_id text,p_kind text,p_reason text,p_payload text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $deletion_event$
DECLARE next_sequence bigint; event_time text; trusted_actor text; trusted_role text;
        latest_actor text; latest_payload jsonb;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF NOT (pg_has_role(session_user,'faos_app','MEMBER')
         OR pg_has_role(session_user,'faos_deletion_worker','MEMBER')) THEN
  RAISE EXCEPTION 'DELETION_EVENT_CALLER_REQUIRED';
 END IF;
 IF p_kind IS NULL OR p_kind NOT IN (
   'CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED',
   'CONSENT_ARTIFACT_DELETION_COMPLETED',
   'CONSENT_ARTIFACT_DELETION_RETRY_SCHEDULED',
   'CONSENT_ARTIFACT_DELETION_ATTENTION_REQUIRED'
 ) OR p_event_id IS NULL OR btrim(p_event_id)=''
   OR p_reason IS NULL OR btrim(p_reason)=''
   OR p_payload IS NULL OR jsonb_typeof(p_payload::jsonb)<>'object' THEN
  RAISE EXCEPTION 'INVALID_CONSENT_DELETION_EVENT';
 END IF;
 trusted_actor:=faos.actor_id();
 trusted_role:=faos.actor_role();
 IF trusted_actor IS NULL OR trusted_role IS NULL THEN
  RAISE EXCEPTION 'DATABASE_ACTOR_BINDING_REQUIRED';
 END IF;
 IF pg_has_role(session_user,'faos_deletion_worker','MEMBER') THEN
  IF trusted_actor IS DISTINCT FROM 'system:consent-deletion-worker'
     OR trusted_role IS DISTINCT FROM 'supervisor' THEN
   RAISE EXCEPTION 'DELETION_WORKER_IDENTITY_REQUIRED';
  END IF;
 ELSE
  IF trusted_role IS DISTINCT FROM 'owner' THEN
   RAISE EXCEPTION 'OWNER_IDENTITY_REQUIRED';
  END IF;
 END IF;
 PERFORM 1 FROM faos.sessions
  WHERE tenant_id=p_tenant AND session_id=p_session FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'SESSION_NOT_FOUND'; END IF;
 SELECT e.actor,e.payload_json::jsonb INTO latest_actor,latest_payload
 FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session
   AND e.kind='CONSENT_RECORDED' ORDER BY e.sequence DESC LIMIT 1;
 IF NOT FOUND THEN RAISE EXCEPTION 'CONSENT_NOT_INACTIVE'; END IF;
 IF pg_has_role(session_user,'faos_deletion_worker','MEMBER') THEN
  IF latest_actor IS DISTINCT FROM (latest_payload->>'owner_actor_id') THEN
   RAISE EXCEPTION 'CONSENT_NOT_INACTIVE';
  END IF;
 ELSIF latest_actor IS DISTINCT FROM trusted_actor THEN
  RAISE EXCEPTION 'CONSENT_NOT_INACTIVE';
 END IF;
 IF latest_payload->>'accepted' IS DISTINCT FROM 'false'
    OR latest_payload->>'owner_actor_id' IS DISTINCT FROM latest_actor
    OR latest_payload->>'scope' IS DISTINCT FROM 'capture_review' THEN
  RAISE EXCEPTION 'CONSENT_NOT_INACTIVE';
 END IF;
 SELECT COALESCE(max(e.sequence),0)+1 INTO next_sequence FROM faos.events e
  WHERE e.tenant_id=p_tenant AND e.session_id=p_session;
 event_time:=to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
 RETURN faos.append_event(p_tenant,p_session,p_event_id,next_sequence,
  p_kind,trusted_actor,event_time,p_reason,p_payload,'0.1');
END $deletion_event$;

-- Shared internal assertion is executable only by the non-login writer owner of
-- the public routines. It checks canonical parentage, trusted actor/role, active
-- capture consent, granular consent, and the active disclosure hash/version.
CREATE FUNCTION faos.document_assert_access(
 p_tenant uuid,p_session text,p_document_type text,p_require_document_consent boolean
) RETURNS TABLE(parent_claim_id uuid,parent_owner_actor_id text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $assert$
DECLARE trusted_actor text:=faos.actor_id(); trusted_role text:=faos.actor_role();
        creator text; owner_id text; latest_capture_seq bigint; capture_payload jsonb;
        latest_document_seq bigint; document_payload jsonb; disclosure faos.incident_document_disclosure_registry%ROWTYPE;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF trusted_actor IS NULL OR trusted_role IS NULL THEN RAISE EXCEPTION 'DATABASE_ACTOR_BINDING_REQUIRED'; END IF;
 IF p_document_type IS NOT NULL AND p_document_type NOT IN ('insurance_card','vehicle_registration','drivers_license') THEN
  RAISE EXCEPTION 'INVALID_DOCUMENT_CLASSIFICATION';
 END IF;
 SELECT c.claim_id,c.owner_actor_id,c.created_by INTO parent_claim_id,owner_id,creator
 FROM faos.claim_cases c WHERE c.tenant_id=p_tenant AND c.capture_session_id=p_session FOR UPDATE;
 IF NOT FOUND OR owner_id IS NULL THEN RAISE EXCEPTION 'PERSISTENT_CLAIM_CASE_REQUIRED'; END IF;
 IF trusted_role='owner' THEN
  IF trusted_actor IS DISTINCT FROM owner_id THEN RAISE EXCEPTION 'DOCUMENT_OWNER_REQUIRED'; END IF;
 ELSIF trusted_role IN ('operator','supervisor') THEN
  IF trusted_actor IS DISTINCT FROM creator THEN RAISE EXCEPTION 'CAPTURE_AUTHORITY_DENIED'; END IF;
 ELSE RAISE EXCEPTION 'INCIDENT_DOCUMENT_AUTHORITY_DENIED';
 END IF;
 SELECT e.sequence,e.payload_json::jsonb INTO latest_capture_seq,capture_payload
 FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.kind='CONSENT_RECORDED'
 ORDER BY e.sequence DESC LIMIT 1;
 IF NOT FOUND OR capture_payload->>'accepted' IS DISTINCT FROM 'true'
   OR capture_payload->>'owner_actor_id' IS DISTINCT FROM owner_id
   OR capture_payload->>'scope' IS DISTINCT FROM 'capture_review'
   OR NOT EXISTS(SELECT 1 FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session
       AND e.kind='CONSENT_RECORDED' AND e.sequence=latest_capture_seq AND e.actor=owner_id) THEN
  RAISE EXCEPTION 'ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED';
 END IF;
 IF p_require_document_consent THEN
  SELECT e.sequence,e.payload_json::jsonb INTO latest_document_seq,document_payload
  FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session
    AND e.kind='INCIDENT_DOCUMENT_CONSENT_RECORDED'
    AND e.payload_json::jsonb->>'document_type'=p_document_type
  ORDER BY e.sequence DESC LIMIT 1;
  SELECT * INTO disclosure FROM faos.incident_document_disclosure_registry d WHERE d.active;
  IF NOT FOUND OR latest_document_seq IS NULL OR latest_document_seq<=latest_capture_seq
    OR document_payload->>'accepted' IS DISTINCT FROM 'true'
    OR document_payload->>'owner_actor_id' IS DISTINCT FROM owner_id
    OR document_payload->>'scope' IS DISTINCT FROM ('incident_document:'||p_document_type)
    OR document_payload->>'disclosure_version' IS DISTINCT FROM disclosure.disclosure_version
    OR document_payload->>'disclosure_sha256' IS DISTINCT FROM disclosure.disclosure_sha256
    OR NOT EXISTS(SELECT 1 FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session
       AND e.kind='INCIDENT_DOCUMENT_CONSENT_RECORDED' AND e.sequence=latest_document_seq AND e.actor=owner_id) THEN
   RAISE EXCEPTION 'ACTIVE_DOCUMENT_PROCESSING_CONSENT_REQUIRED';
  END IF;
 END IF;
 parent_owner_actor_id:=owner_id;
 RETURN NEXT;
END $assert$;

CREATE FUNCTION faos.document_append_event(
 p_tenant uuid,p_session text,p_event_id text,p_kind text,p_reason text,p_payload jsonb
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $event$
DECLARE next_sequence bigint;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id()
    OR faos.actor_id() IS NULL THEN RAISE EXCEPTION 'DATABASE_ACTOR_BINDING_REQUIRED'; END IF;
 PERFORM 1 FROM faos.sessions s WHERE s.tenant_id=p_tenant AND s.session_id=p_session FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'SESSION_NOT_FOUND'; END IF;
 SELECT COALESCE(max(e.sequence),0)+1 INTO next_sequence FROM faos.events e
  WHERE e.tenant_id=p_tenant AND e.session_id=p_session;
 RETURN faos.append_event(
  p_tenant,p_session,p_event_id,next_sequence,p_kind,faos.actor_id(),
  to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
  p_reason,faos.canonical_event_jsonb(p_payload),'0.1');
END $event$;

CREATE FUNCTION faos.document_current_disclosure()
RETURNS TABLE(disclosure_version text,disclosure_sha256 text,disclosure jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $disclosure$
BEGIN
 IF faos.tenant_id() IS NULL OR faos.actor_id() IS NULL OR faos.actor_role() IS NULL THEN
  RAISE EXCEPTION 'DATABASE_ACTOR_BINDING_REQUIRED';
 END IF;
 RETURN QUERY SELECT d.disclosure_version,d.disclosure_sha256,d.disclosure_json
  FROM faos.incident_document_disclosure_registry d WHERE d.active;
END $disclosure$;

CREATE FUNCTION faos.document_record_consent(
 p_tenant uuid,p_session text,p_request uuid,p_document_type text,p_accepted boolean,
 p_disclosure_version text,p_disclosure_sha256 text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $consent$
DECLARE owner_id text; disclosure faos.incident_document_disclosure_registry%ROWTYPE;
        payload jsonb; v_event_id text; old faos.events%ROWTYPE; result text;
BEGIN
 SELECT a.parent_owner_actor_id INTO owner_id
  FROM faos.document_assert_access(p_tenant,p_session,NULL,false) a;
 IF faos.actor_role() IS DISTINCT FROM 'owner' OR faos.actor_id() IS DISTINCT FROM owner_id THEN
  RAISE EXCEPTION 'DOCUMENT_OWNER_CONSENT_REQUIRED';
 END IF;
 IF p_request IS NULL OR p_document_type NOT IN ('insurance_card','vehicle_registration','drivers_license')
    OR p_accepted IS NULL THEN RAISE EXCEPTION 'INVALID_INCIDENT_DOCUMENT_CONSENT'; END IF;
 SELECT * INTO disclosure FROM faos.incident_document_disclosure_registry d WHERE d.active;
 IF NOT FOUND THEN RAISE EXCEPTION 'INCIDENT_DOCUMENT_DISCLOSURE_UNAVAILABLE'; END IF;
 IF p_accepted AND (p_disclosure_version IS DISTINCT FROM disclosure.disclosure_version
    OR p_disclosure_sha256 IS DISTINCT FROM disclosure.disclosure_sha256) THEN
  RAISE EXCEPTION 'INCIDENT_DOCUMENT_DISCLOSURE_BINDING_MISMATCH';
 END IF;
 v_event_id:='incident-document-consent:'||p_request::text;
 payload:=jsonb_build_object('accepted',p_accepted,'owner_actor_id',owner_id,
  'document_type',p_document_type,'disclosure_version',disclosure.disclosure_version,
  'disclosure_sha256',disclosure.disclosure_sha256,
  'scope','incident_document:'||p_document_type,'request_id',p_request::text);
 SELECT * INTO old FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.event_id=v_event_id;
 IF FOUND THEN
  IF old.kind IS DISTINCT FROM 'INCIDENT_DOCUMENT_CONSENT_RECORDED'
    OR old.actor IS DISTINCT FROM faos.actor_id()
    OR old.payload_json::jsonb IS DISTINCT FROM payload THEN RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT'; END IF;
  RETURN 'DUPLICATE';
 END IF;
 result:=faos.document_append_event(p_tenant,p_session,v_event_id,'INCIDENT_DOCUMENT_CONSENT_RECORDED',
  'owner recorded granular incident document processing consent',payload);
 RETURN result;
END $consent$;

CREATE FUNCTION faos.document_authorize_capture(p_tenant uuid,p_session text,p_document_type text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $authorize$
BEGIN
 PERFORM a.parent_claim_id
  FROM faos.document_assert_access(p_tenant,p_session,p_document_type,true) a;
 RETURN true;
END $authorize$;

CREATE FUNCTION faos.document_capture(
 p_tenant uuid,p_session text,p_claim uuid,p_document uuid,p_request uuid,
 p_document_type text,p_side text,p_mime_type text,p_source_sha256 text,p_source_byte_length integer,
 p_source_nonce bytea,p_source_ciphertext bytea,p_extraction_nonce bytea,p_extraction_ciphertext bytea,
 p_encryption_key_id text,p_ocr_engine text,p_ocr_engine_version text,p_ocr_status text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $capture$
DECLARE parent_claim uuid; owner_id text; existing faos.claim_case_documents%ROWTYPE;
        result text; payload jsonb;
BEGIN
 SELECT a.parent_claim_id,a.parent_owner_actor_id INTO parent_claim,owner_id
  FROM faos.document_assert_access(p_tenant,p_session,p_document_type,true) a;
 IF p_claim IS DISTINCT FROM parent_claim OR p_document IS NULL OR p_request IS NULL
   OR p_side NOT IN ('front','back','single')
   OR p_mime_type NOT IN ('image/jpeg','image/png','image/webp')
   OR p_source_sha256 !~ '^[0-9a-f]{64}$' OR p_source_byte_length NOT BETWEEN 1 AND 10485760
   OR octet_length(p_source_nonce)<>12 OR p_source_ciphertext IS NULL
   OR octet_length(p_extraction_nonce)<>12 OR p_extraction_ciphertext IS NULL
   OR length(btrim(p_encryption_key_id)) NOT BETWEEN 1 AND 128
   OR p_ocr_engine NOT IN ('PaddleOCR','NONE')
   OR p_ocr_status NOT IN ('OCR_COMPLETED','OCR_UNAVAILABLE')
   OR (p_ocr_status='OCR_COMPLETED' AND (p_ocr_engine<>'PaddleOCR' OR p_ocr_engine_version IS NULL))
   OR (p_ocr_status='OCR_UNAVAILABLE' AND (p_ocr_engine<>'NONE' OR p_ocr_engine_version IS NOT NULL)) THEN
  RAISE EXCEPTION 'INVALID_INCIDENT_DOCUMENT_CAPTURE';
 END IF;
 SELECT * INTO existing FROM faos.claim_case_documents d
  WHERE d.tenant_id=p_tenant AND d.session_id=p_session AND d.request_id=p_request FOR UPDATE;
 IF FOUND THEN
  IF existing.document_id=p_document AND existing.claim_id=p_claim
     AND existing.owner_actor_id=owner_id AND existing.document_type=p_document_type
     AND existing.side=p_side AND existing.mime_type=p_mime_type
     AND existing.source_sha256=p_source_sha256 AND existing.source_byte_length=p_source_byte_length THEN
   RETURN 'DUPLICATE';
  END IF;
  RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT';
 END IF;
 INSERT INTO faos.claim_case_documents(
  tenant_id,session_id,claim_id,document_id,request_id,owner_actor_id,document_type,side,
  mime_type,source_sha256,source_byte_length,source_nonce,source_ciphertext,
  extraction_nonce,extraction_ciphertext,encryption_key_id,ocr_engine,ocr_engine_version,ocr_status
 ) VALUES(p_tenant,p_session,p_claim,p_document,p_request,owner_id,p_document_type,p_side,
  p_mime_type,p_source_sha256,p_source_byte_length,p_source_nonce,p_source_ciphertext,
  p_extraction_nonce,p_extraction_ciphertext,p_encryption_key_id,p_ocr_engine,p_ocr_engine_version,p_ocr_status);
 payload:=jsonb_build_object('document_id',p_document::text,'request_id',p_request::text,
  'document_type',p_document_type,'side',p_side,'source_sha256',p_source_sha256,
  'source_byte_length',p_source_byte_length,'mime_type',p_mime_type,
  'encryption_key_id',p_encryption_key_id,'ocr_status',p_ocr_status);
 result:=faos.document_append_event(p_tenant,p_session,'incident-document-captured:'||p_request::text,
  'INCIDENT_DOCUMENT_CAPTURED','encrypted incident document source registered',payload);
 IF result NOT IN ('ACCEPTED','DUPLICATE') THEN RAISE EXCEPTION 'INCIDENT_DOCUMENT_EVENT_NOT_ACCEPTED'; END IF;
 IF p_ocr_status='OCR_COMPLETED' THEN
  payload:=jsonb_build_object('document_id',p_document::text,'request_id',p_request::text,
   'source_sha256',p_source_sha256,'engine',p_ocr_engine,'engine_version',p_ocr_engine_version,
   'field_extraction_status','TEXT_BLOCKS_ONLY','identity_verification_status','NOT_PERFORMED');
  result:=faos.document_append_event(p_tenant,p_session,'incident-document-ocr:'||p_request::text,
   'INCIDENT_DOCUMENT_OCR_COMPLETED',
   'private OCR completed; extraction remains encrypted and human review required',payload);
  IF result NOT IN ('ACCEPTED','DUPLICATE') THEN RAISE EXCEPTION 'INCIDENT_DOCUMENT_EVENT_NOT_ACCEPTED'; END IF;
 END IF;
 RETURN 'ACCEPTED';
END $capture$;

CREATE FUNCTION faos.document_list(p_tenant uuid,p_session text)
RETURNS TABLE(document_id uuid,document_type text,side text,mime_type text,source_sha256 text,
 source_byte_length integer,ocr_status text,review_status text,created_at timestamptz,reviewed_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $list$
DECLARE owner_id text; d record;
BEGIN
 SELECT a.parent_owner_actor_id INTO owner_id
  FROM faos.document_assert_access(p_tenant,p_session,NULL,false) a;
 FOR d IN SELECT x.document_id,x.document_type,x.side,x.mime_type,x.source_sha256,
    x.source_byte_length,x.ocr_status,x.review_status,x.created_at,x.reviewed_at
   FROM faos.claim_case_documents x WHERE x.tenant_id=p_tenant AND x.session_id=p_session
    AND x.owner_actor_id=owner_id ORDER BY x.created_at,x.document_id LOOP
  PERFORM a.parent_claim_id FROM faos.document_assert_access(p_tenant,p_session,d.document_type,true) a;
  document_id:=d.document_id; document_type:=d.document_type; side:=d.side;
  mime_type:=d.mime_type; source_sha256:=d.source_sha256; source_byte_length:=d.source_byte_length;
  ocr_status:=d.ocr_status; review_status:=d.review_status; created_at:=d.created_at; reviewed_at:=d.reviewed_at;
  RETURN NEXT;
 END LOOP;
END $list$;

CREATE FUNCTION faos.document_read(p_tenant uuid,p_session text,p_document uuid)
RETURNS TABLE(claim_id uuid,owner_actor_id text,document_type text,side text,mime_type text,
 source_sha256 text,source_byte_length integer,source_nonce bytea,source_ciphertext bytea,
 extraction_nonce bytea,extraction_ciphertext bytea,encryption_key_id text,ocr_status text,
 review_status text,created_at timestamptz,reviewed_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $read$
DECLARE d faos.claim_case_documents%ROWTYPE;
BEGIN
 SELECT * INTO d FROM faos.claim_case_documents x WHERE x.tenant_id=p_tenant
  AND x.session_id=p_session AND x.document_id=p_document;
 IF NOT FOUND THEN RETURN; END IF;
 PERFORM a.parent_claim_id FROM faos.document_assert_access(p_tenant,p_session,d.document_type,true) a;
 IF d.owner_actor_id IS DISTINCT FROM (SELECT a.parent_owner_actor_id
      FROM faos.document_assert_access(p_tenant,p_session,NULL,false) a) THEN RETURN; END IF;
 RETURN QUERY SELECT d.claim_id,d.owner_actor_id,d.document_type,d.side,d.mime_type,
  d.source_sha256,d.source_byte_length,d.source_nonce,d.source_ciphertext,
  d.extraction_nonce,d.extraction_ciphertext,d.encryption_key_id,d.ocr_status,
  d.review_status,d.created_at,d.reviewed_at;
END $read$;

CREATE FUNCTION faos.document_retry_failure(
 p_tenant uuid,p_session text,p_document uuid,p_request uuid,p_source_sha256 text,p_failure_code text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $failure$
DECLARE d faos.claim_case_documents%ROWTYPE; v_event_id text; payload jsonb; old faos.events%ROWTYPE;
BEGIN
 SELECT * INTO d FROM faos.claim_case_documents x WHERE x.tenant_id=p_tenant
  AND x.session_id=p_session AND x.document_id=p_document FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'INCIDENT_DOCUMENT_NOT_FOUND'; END IF;
 PERFORM a.parent_claim_id FROM faos.document_assert_access(p_tenant,p_session,d.document_type,true) a;
 IF d.source_sha256 IS DISTINCT FROM p_source_sha256 THEN RAISE EXCEPTION 'DOCUMENT_SOURCE_CHANGED_DURING_OCR'; END IF;
 IF p_request IS NULL THEN RAISE EXCEPTION 'INVALID_DOCUMENT_RETRY_REQUEST'; END IF;
 v_event_id:='incident-document-ocr-retry-failed:'||p_request::text;
 payload:=jsonb_build_object('document_id',p_document::text,'request_id',p_request::text,
  'source_sha256',p_source_sha256,'failure_code',left(p_failure_code,96));
 SELECT * INTO old FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.event_id=v_event_id;
 IF FOUND THEN
  IF old.kind='INCIDENT_DOCUMENT_OCR_RETRY_FAILED' AND old.actor=faos.actor_id()
    AND old.payload_json::jsonb=payload THEN RETURN 'DUPLICATE'; END IF;
  RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT';
 END IF;
 RETURN faos.document_append_event(p_tenant,p_session,v_event_id,'INCIDENT_DOCUMENT_OCR_RETRY_FAILED',
  'private OCR retry failed; encrypted original retained for a later retry',payload);
END $failure$;

CREATE FUNCTION faos.document_retry_complete(
 p_tenant uuid,p_session text,p_document uuid,p_request uuid,p_source_sha256 text,
 p_source_nonce bytea,p_source_ciphertext bytea,p_extraction_nonce bytea,p_extraction_ciphertext bytea,
 p_encryption_key_id text,p_engine_version text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $retry$
DECLARE d faos.claim_case_documents%ROWTYPE; v_event_id text; payload jsonb; old faos.events%ROWTYPE;
BEGIN
 SELECT * INTO d FROM faos.claim_case_documents x WHERE x.tenant_id=p_tenant
  AND x.session_id=p_session AND x.document_id=p_document FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'INCIDENT_DOCUMENT_NOT_FOUND'; END IF;
 PERFORM a.parent_claim_id FROM faos.document_assert_access(p_tenant,p_session,d.document_type,true) a;
 IF d.source_sha256 IS DISTINCT FROM p_source_sha256 THEN RAISE EXCEPTION 'DOCUMENT_SOURCE_CHANGED_DURING_OCR'; END IF;
 IF d.ocr_status='OCR_COMPLETED' THEN RETURN 'ALREADY_COMPLETED'; END IF;
 IF p_request IS NULL THEN RAISE EXCEPTION 'INVALID_DOCUMENT_RETRY_REQUEST'; END IF;
 v_event_id:='incident-document-ocr-retry:'||p_request::text;
 payload:=jsonb_build_object('document_id',p_document::text,'request_id',p_request::text,
  'source_sha256',p_source_sha256,'engine','PaddleOCR','engine_version',p_engine_version,
  'field_extraction_status','TEXT_BLOCKS_ONLY','identity_verification_status','NOT_PERFORMED','retry',true);
 SELECT * INTO old FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.event_id=v_event_id;
 IF FOUND THEN
  IF old.kind='INCIDENT_DOCUMENT_OCR_COMPLETED' AND old.actor=faos.actor_id()
     AND old.payload_json::jsonb=payload THEN RETURN 'DUPLICATE'; END IF;
  RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT';
 END IF;
 IF octet_length(p_source_nonce)<>12 OR p_source_ciphertext IS NULL
   OR octet_length(p_extraction_nonce)<>12 OR p_extraction_ciphertext IS NULL
   OR length(btrim(p_encryption_key_id)) NOT BETWEEN 1 AND 128
   OR length(btrim(p_engine_version)) NOT BETWEEN 1 AND 64 THEN
  RAISE EXCEPTION 'INVALID_DOCUMENT_OCR_UPDATE';
 END IF;
 UPDATE faos.claim_case_documents SET source_nonce=p_source_nonce,source_ciphertext=p_source_ciphertext,
  extraction_nonce=p_extraction_nonce,extraction_ciphertext=p_extraction_ciphertext,
  encryption_key_id=p_encryption_key_id,ocr_engine='PaddleOCR',ocr_engine_version=p_engine_version,
  ocr_status='OCR_COMPLETED',review_status='PENDING_HUMAN_REVIEW',reviewed_by=NULL,reviewed_at=NULL,
  updated_at=clock_timestamp()
 WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document;
 RETURN faos.document_append_event(p_tenant,p_session,v_event_id,'INCIDENT_DOCUMENT_OCR_COMPLETED',
  'private OCR retry completed; prior confirmed values preserved and renewed human review required',payload);
END $retry$;

CREATE FUNCTION faos.document_review(
 p_tenant uuid,p_session text,p_document uuid,p_request uuid,p_source_sha256 text,
 p_source_nonce bytea,p_source_ciphertext bytea,p_extraction_nonce bytea,p_extraction_ciphertext bytea,
 p_encryption_key_id text,p_reviewed_by text,p_field_names text[],p_field_digest_key_id text,p_fields_hmac text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $review$
DECLARE d faos.claim_case_documents%ROWTYPE; v_event_id text; payload jsonb; old faos.events%ROWTYPE;
BEGIN
 SELECT * INTO d FROM faos.claim_case_documents x WHERE x.tenant_id=p_tenant
  AND x.session_id=p_session AND x.document_id=p_document FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'INCIDENT_DOCUMENT_NOT_FOUND'; END IF;
 PERFORM a.parent_claim_id FROM faos.document_assert_access(p_tenant,p_session,d.document_type,true) a;
 IF d.source_sha256 IS DISTINCT FROM p_source_sha256 THEN RAISE EXCEPTION 'DOCUMENT_SOURCE_CHANGED_DURING_REVIEW'; END IF;
 IF p_reviewed_by IS DISTINCT FROM faos.actor_id() THEN RAISE EXCEPTION 'DATABASE_ACTOR_BINDING_REQUIRED'; END IF;
 IF p_request IS NULL OR p_field_names IS NULL OR cardinality(p_field_names)>32
   OR p_fields_hmac !~ '^[0-9a-f]{64}$' OR length(btrim(p_field_digest_key_id)) NOT BETWEEN 1 AND 128
   OR octet_length(p_source_nonce)<>12 OR p_source_ciphertext IS NULL
   OR octet_length(p_extraction_nonce)<>12 OR p_extraction_ciphertext IS NULL
   OR length(btrim(p_encryption_key_id)) NOT BETWEEN 1 AND 128 THEN
  RAISE EXCEPTION 'INVALID_CONFIRMED_DOCUMENT_FIELDS';
 END IF;
 IF EXISTS(SELECT 1 FROM unnest(p_field_names) AS f(name)
    WHERE f.name NOT IN ('insurer','policy_number','named_insured','effective_date','expiration_date',
      'vehicle_vin','vehicle_year','vehicle_make','vehicle_model','registered_owner','license_plate',
      'registration_state','full_name','license_number','issuing_state','date_of_birth','address')) THEN
  RAISE EXCEPTION 'UNSUPPORTED_CONFIRMED_DOCUMENT_FIELD';
 END IF;
 v_event_id:='incident-document-reviewed:'||p_request::text;
 payload:=jsonb_build_object('document_id',p_document::text,'request_id',p_request::text,
  'document_type',d.document_type,'source_sha256',p_source_sha256,
  'field_names',to_jsonb(p_field_names),'field_digest_key_id',p_field_digest_key_id,
  'confirmed_fields_hmac',p_fields_hmac,'review_status','HUMAN_REVIEWED');
 SELECT * INTO old FROM faos.events e WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.event_id=v_event_id;
 IF FOUND THEN
  IF old.kind='INCIDENT_DOCUMENT_REVIEWED' AND old.actor=faos.actor_id()
    AND old.payload_json::jsonb=payload THEN RETURN 'DUPLICATE'; END IF;
  RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT';
 END IF;
 UPDATE faos.claim_case_documents SET source_nonce=p_source_nonce,source_ciphertext=p_source_ciphertext,
  extraction_nonce=p_extraction_nonce,extraction_ciphertext=p_extraction_ciphertext,
  encryption_key_id=p_encryption_key_id,review_status='HUMAN_REVIEWED',reviewed_by=faos.actor_id(),
  reviewed_at=clock_timestamp(),updated_at=clock_timestamp()
 WHERE tenant_id=p_tenant AND session_id=p_session AND document_id=p_document;
 RETURN faos.document_append_event(p_tenant,p_session,v_event_id,'INCIDENT_DOCUMENT_REVIEWED',
  'human-confirmed incident document fields recorded encrypted',payload);
END $review$;

-- Additively replace the 0013 owner-binding routine: its only authorized caller
-- may bind the trusted owner identity from the current enabled database login.
CREATE OR REPLACE FUNCTION faos.bind_claim_case_owner(p_tenant uuid,p_session text,p_owner text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $owner$
DECLARE current_owner text; trusted_actor text:=faos.actor_id();
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF trusted_actor IS NULL OR faos.actor_role() IS DISTINCT FROM 'owner'
   OR p_owner IS DISTINCT FROM trusted_actor THEN RAISE EXCEPTION 'OWNER_IDENTITY_REQUIRED'; END IF;
 IF p_session IS NULL THEN RAISE EXCEPTION 'INVALID_CLAIM_CASE_OWNER'; END IF;
 UPDATE faos.claim_cases SET owner_actor_id=trusted_actor
  WHERE tenant_id=p_tenant AND capture_session_id=p_session
    AND (owner_actor_id IS NULL OR owner_actor_id=trusted_actor)
  RETURNING owner_actor_id INTO current_owner;
 IF FOUND THEN RETURN 'BOUND'; END IF;
 SELECT owner_actor_id INTO current_owner FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND capture_session_id=p_session;
 IF NOT FOUND THEN RETURN 'NOT_CLAIM_CASE'; END IF;
 IF current_owner=trusted_actor THEN RETURN 'BOUND'; END IF;
 RETURN 'CONFLICT';
END $owner$;

-- Keep routines callable only through fixed signatures, owned by faos_writer.
REVOKE ALL ON FUNCTION faos.document_assert_access(uuid,text,text,boolean) FROM PUBLIC,faos_app;
REVOKE ALL ON FUNCTION faos.document_append_event(uuid,text,text,text,text,jsonb) FROM PUBLIC,faos_app;
REVOKE ALL ON FUNCTION faos.document_current_disclosure() FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.document_record_consent(uuid,text,uuid,text,boolean,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.document_authorize_capture(uuid,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.document_capture(uuid,text,uuid,uuid,uuid,text,text,text,text,integer,bytea,bytea,bytea,bytea,text,text,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.document_list(uuid,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.document_read(uuid,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.document_retry_failure(uuid,text,uuid,uuid,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.document_retry_complete(uuid,text,uuid,uuid,text,bytea,bytea,bytea,bytea,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.document_review(uuid,text,uuid,uuid,text,bytea,bytea,bytea,bytea,text,text,text[],text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.bind_claim_case_owner(uuid,text,text) FROM PUBLIC;

GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.document_assert_access(uuid,text,text,boolean) OWNER TO faos_writer;
ALTER FUNCTION faos.document_append_event(uuid,text,text,text,text,jsonb) OWNER TO faos_writer;
ALTER FUNCTION faos.document_current_disclosure() OWNER TO faos_writer;
ALTER FUNCTION faos.document_record_consent(uuid,text,uuid,text,boolean,text,text) OWNER TO faos_writer;
ALTER FUNCTION faos.document_authorize_capture(uuid,text,text) OWNER TO faos_writer;
ALTER FUNCTION faos.document_capture(uuid,text,uuid,uuid,uuid,text,text,text,text,integer,bytea,bytea,bytea,bytea,text,text,text,text) OWNER TO faos_writer;
ALTER FUNCTION faos.document_list(uuid,text) OWNER TO faos_writer;
ALTER FUNCTION faos.document_read(uuid,text,uuid) OWNER TO faos_writer;
ALTER FUNCTION faos.document_retry_failure(uuid,text,uuid,uuid,text,text) OWNER TO faos_writer;
ALTER FUNCTION faos.document_retry_complete(uuid,text,uuid,uuid,text,bytea,bytea,bytea,bytea,text,text) OWNER TO faos_writer;
ALTER FUNCTION faos.document_review(uuid,text,uuid,uuid,text,bytea,bytea,bytea,bytea,text,text,text[],text,text) OWNER TO faos_writer;
ALTER FUNCTION faos.bind_claim_case_owner(uuid,text,text) OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;
GRANT EXECUTE ON FUNCTION faos.document_assert_access(uuid,text,text,boolean) TO faos_writer;
GRANT EXECUTE ON FUNCTION faos.document_append_event(uuid,text,text,text,text,jsonb) TO faos_writer;
GRANT EXECUTE ON FUNCTION faos.document_current_disclosure() TO faos_app;
GRANT EXECUTE ON FUNCTION faos.document_record_consent(uuid,text,uuid,text,boolean,text,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.document_authorize_capture(uuid,text,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.document_capture(uuid,text,uuid,uuid,uuid,text,text,text,text,integer,bytea,bytea,bytea,bytea,text,text,text,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.document_list(uuid,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.document_read(uuid,text,uuid) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.document_retry_failure(uuid,text,uuid,uuid,text,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.document_retry_complete(uuid,text,uuid,uuid,text,bytea,bytea,bytea,bytea,text,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.document_review(uuid,text,uuid,uuid,text,bytea,bytea,bytea,bytea,text,text,text[],text,text) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.bind_claim_case_owner(uuid,text,text) TO faos_app;

REVOKE ALL ON TABLE faos.claim_case_documents FROM PUBLIC,faos_app;
REVOKE UPDATE(source_nonce,source_ciphertext,extraction_nonce,extraction_ciphertext,encryption_key_id,
 ocr_engine,ocr_engine_version,ocr_status,review_status,reviewed_by,reviewed_at,updated_at)
 ON TABLE faos.claim_case_documents FROM faos_app;
GRANT SELECT,INSERT,UPDATE,DELETE ON faos.claim_case_documents TO faos_writer;
