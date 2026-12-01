-- Freeze new Gavel sessions on the founder-approved 12-v1 capture baseline.
-- Existing 16-v1/16-v2 sessions remain immutable and readable.
ALTER TABLE faos.sessions
 ALTER COLUMN capture_protocol_version SET DEFAULT 'claims2car-12-v1';

CREATE OR REPLACE FUNCTION faos.create_claim_case(
 p_tenant uuid,p_claim uuid,p_request uuid,p_actor text,p_session text,
 p_protocol_version text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE
 existing faos.claim_cases%ROWTYPE;
 created_session text;
 append_result text;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_claim IS NULL OR p_request IS NULL OR p_session IS NULL OR p_actor IS NULL
 OR length(trim(p_actor)) NOT BETWEEN 1 AND 128
 OR p_protocol_version IS DISTINCT FROM 'claims2car-12-v1' THEN
  RAISE EXCEPTION 'CAPTURE_PROTOCOL_NOT_APPROVED_FOR_NEW_SESSIONS';
 END IF;
 SELECT * INTO existing FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND request_id=p_request;
 IF FOUND THEN
  IF existing.claim_id=p_claim AND existing.created_by=p_actor
     AND existing.capture_session_id IS NOT NULL THEN
   RETURN 'DUPLICATE';
  END IF;
  RETURN 'CONFLICT';
 END IF;
 INSERT INTO faos.sessions(tenant_id,session_id,capture_protocol_version)
 VALUES(p_tenant,p_session,p_protocol_version)
 ON CONFLICT DO NOTHING
 RETURNING session_id INTO created_session;
 IF NOT FOUND THEN RETURN 'CONFLICT'; END IF;
 INSERT INTO faos.claim_cases(
  tenant_id,claim_id,request_id,created_by,capture_session_id
 ) VALUES(p_tenant,p_claim,p_request,p_actor,p_session);
 SELECT faos.append_event(
  p_tenant,p_session,'claim-created',1,'SESSION_CREATED',p_actor,
  to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
  'persistent claim capture session created',
  '{"capture_protocol_version":"' || p_protocol_version || '","claim_id":"' || p_claim::text || '","synthetic":false}','0.1'
 ) INTO append_result;
 IF append_result IS DISTINCT FROM 'ACCEPTED' THEN
  RAISE EXCEPTION 'CLAIM_CAPTURE_SESSION_CREATION_FAILED';
 END IF;
 RETURN 'ACCEPTED';
EXCEPTION WHEN unique_violation THEN
 SELECT * INTO existing FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND request_id=p_request;
 IF FOUND AND existing.claim_id=p_claim AND existing.created_by=p_actor
    AND existing.capture_session_id IS NOT NULL THEN
  RETURN 'DUPLICATE';
 END IF;
 RETURN 'CONFLICT';
END $$;

-- Application roles cannot create new sessions under an unapproved 16-point
-- protocol. Privileged migration/fixture roles may still construct historical
-- synthetic records for compatibility tests; production application paths may not.
CREATE OR REPLACE FUNCTION faos.enforce_gavel_new_session_protocol()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,faos,pg_temp
AS $$
BEGIN
 IF NEW.capture_protocol_version IS DISTINCT FROM 'claims2car-12-v1'
    AND current_user NOT IN ('postgres','faos_migrator','faos_fixture') THEN
  RAISE EXCEPTION 'CAPTURE_PROTOCOL_NOT_APPROVED_FOR_NEW_SESSIONS';
 END IF;
 RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION faos.enforce_gavel_new_session_protocol() FROM PUBLIC;
DROP TRIGGER IF EXISTS sessions_gavel_new_protocol_gate ON faos.sessions;
CREATE TRIGGER sessions_gavel_new_protocol_gate
 BEFORE INSERT ON faos.sessions
 FOR EACH ROW EXECUTE FUNCTION faos.enforce_gavel_new_session_protocol();
