-- Separate encrypted incident-document sidecar. It is not a claims2car-12-v1 slot.
-- All document bytes and OCR/corrected values are encrypted before PostgreSQL writes.
ALTER TABLE faos.events DROP CONSTRAINT events_kind_check;
ALTER TABLE faos.events ADD CONSTRAINT events_kind_check CHECK(kind IN (
 'SESSION_CREATED','CONSENT_RECORDED','VEHICLE_RECORDED',
 'ARTIFACT_REGISTERED','QUALITY_RECORDED','MANIFEST_SEALED',
 'REVIEW_RECORDED','SESSION_ABORTED',
 'INCIDENT_INTAKE_CONSENT_RECORDED','INCIDENT_INTAKE_RECORDED',
 'VEHICLE_DECODE_CONSENT_RECORDED','VEHICLE_PROFILE_DECODED',
 'VEHICLE_RECALLS_ENRICHED','ARTIFACT_QUALITY_ANALYZED',
 'INCIDENT_DOCUMENT_CONSENT_RECORDED','INCIDENT_DOCUMENT_CAPTURED',
 'INCIDENT_DOCUMENT_OCR_COMPLETED','INCIDENT_DOCUMENT_OCR_RETRY_FAILED','INCIDENT_DOCUMENT_REVIEWED',
 'CAPTURE_EXCEPTION_RECORDED','CAPTURE_EXCEPTION_RESOLVED',
 'CAPTURE_SESSION_PAUSED','CAPTURE_SESSION_RESUMED',
 'ARTIFACT_INTEGRITY_FAILURE_RECORDED','DAMAGE_ASSESSMENT_REPORT_GENERATED',
 'CONSENT_INACTIVE_QUEUE_PURGE_REPORTED',
 'CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED',
 'CONSENT_ARTIFACT_DELETION_COMPLETED',
 'CONSENT_ARTIFACT_DELETION_RETRY_SCHEDULED',
 'CONSENT_ARTIFACT_DELETION_ATTENTION_REQUIRED',
 'EVIDENCE_SPINE_SEALED','EVIDENCE_SPINE_REVIEW_RECORDED'
));

CREATE TABLE faos.claim_case_documents (
 tenant_id uuid NOT NULL,
 session_id text NOT NULL,
 claim_id uuid NOT NULL,
 document_id uuid NOT NULL,
 request_id uuid NOT NULL,
 owner_actor_id text NOT NULL CHECK(length(btrim(owner_actor_id)) BETWEEN 1 AND 128),
 document_type text NOT NULL CHECK(document_type IN ('insurance_card','vehicle_registration','drivers_license')),
 side text NOT NULL CHECK(side IN ('front','back','single')),
 mime_type text NOT NULL CHECK(mime_type IN ('image/jpeg','image/png','image/webp')),
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 source_byte_length integer NOT NULL CHECK(source_byte_length BETWEEN 1 AND 10485760),
 source_nonce bytea NOT NULL CHECK(octet_length(source_nonce)=12),
 source_ciphertext bytea NOT NULL,
 extraction_nonce bytea NOT NULL CHECK(octet_length(extraction_nonce)=12),
 extraction_ciphertext bytea NOT NULL,
 encryption_key_id text NOT NULL CHECK(length(btrim(encryption_key_id)) BETWEEN 1 AND 128),
 ocr_engine text NOT NULL CHECK(ocr_engine IN ('PaddleOCR','NONE')),
 ocr_engine_version text,
 ocr_status text NOT NULL CHECK(ocr_status IN ('OCR_COMPLETED','OCR_UNAVAILABLE')),
 review_status text NOT NULL DEFAULT 'PENDING_HUMAN_REVIEW'
   CHECK(review_status IN ('PENDING_HUMAN_REVIEW','HUMAN_REVIEWED')),
 reviewed_by text,
 reviewed_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,session_id,document_id),
 UNIQUE(tenant_id,session_id,request_id),
 CHECK((review_status='PENDING_HUMAN_REVIEW' AND reviewed_by IS NULL AND reviewed_at IS NULL)
    OR (review_status='HUMAN_REVIEWED' AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
);

CREATE INDEX claim_case_documents_session_idx
 ON faos.claim_case_documents(tenant_id,session_id,created_at,document_id);

ALTER TABLE faos.claim_case_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE faos.claim_case_documents FORCE ROW LEVEL SECURITY;
CREATE POLICY claim_case_documents_tenant_isolation ON faos.claim_case_documents
 USING (tenant_id=faos.tenant_id())
 WITH CHECK (tenant_id=faos.tenant_id());

REVOKE ALL ON TABLE faos.claim_case_documents FROM PUBLIC,faos_app,faos_writer;
GRANT SELECT,INSERT ON faos.claim_case_documents TO faos_app;
GRANT UPDATE(source_nonce,source_ciphertext,extraction_nonce,extraction_ciphertext,encryption_key_id,ocr_engine,ocr_engine_version,ocr_status,review_status,reviewed_by,reviewed_at,updated_at) ON faos.claim_case_documents TO faos_app;
GRANT SELECT,INSERT,UPDATE,DELETE ON faos.claim_case_documents TO faos_writer;

-- Consent withdrawal removes encrypted source bytes and all encrypted derivatives
-- from the live database in the same transaction as the append-only consent event.
-- No plaintext PII is placed in the event journal.
CREATE OR REPLACE FUNCTION faos.purge_incident_documents_on_withdrawal()
RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $function$
DECLARE payload jsonb;
BEGIN
 -- This trigger is installed on the append-only journal, but it must be
 -- transparent to every event except the two consent event families that can
 -- withdraw document-processing authority. In particular, do not cast or
 -- inspect payload_json for ordinary evidence events: integrity tests and
 -- historical records may intentionally contain malformed payload bytes.
 IF NEW.kind NOT IN ('CONSENT_RECORDED','INCIDENT_DOCUMENT_CONSENT_RECORDED') THEN
  RETURN NEW;
 END IF;
 IF faos.tenant_id() IS NULL OR NEW.tenant_id IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 payload:=NEW.payload_json::jsonb;
 IF NEW.kind='CONSENT_RECORDED' AND payload->>'accepted'='false'
    AND payload->>'scope'='capture_review'
    AND NEW.actor=payload->>'owner_actor_id' THEN
  DELETE FROM faos.claim_case_documents
   WHERE tenant_id=NEW.tenant_id AND session_id=NEW.session_id;
 ELSIF NEW.kind='INCIDENT_DOCUMENT_CONSENT_RECORDED' AND payload->>'accepted'='false'
    AND payload->>'scope'=concat('incident_document:',payload->>'document_type')
    AND NEW.actor=payload->>'owner_actor_id' THEN
  DELETE FROM faos.claim_case_documents
   WHERE tenant_id=NEW.tenant_id AND session_id=NEW.session_id
     AND document_type=payload->>'document_type'
     AND owner_actor_id=payload->>'owner_actor_id';
 END IF;
 RETURN NEW;
END
$function$;

-- Create the trigger while the migration principal owns the function and has
-- EXECUTE permission; then transfer execution to the narrow writer role.
CREATE TRIGGER claim_case_documents_withdrawal_purge
AFTER INSERT ON faos.events
FOR EACH ROW EXECUTE FUNCTION faos.purge_incident_documents_on_withdrawal();

REVOKE ALL ON FUNCTION faos.purge_incident_documents_on_withdrawal() FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.purge_incident_documents_on_withdrawal() OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;
