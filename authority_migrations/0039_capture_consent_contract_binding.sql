-- Bind NHTSA vPIC snapshot persistence to the exact capture consent
-- contract for the session protocol. Document collection and VIN decoding
-- remain distinct permissions.
CREATE OR REPLACE FUNCTION faos.record_vehicle_decode_snapshot(
 p_tenant uuid,p_vehicle uuid,p_session text,p_request uuid,
 p_provider text,p_api text,p_requested_at timestamptz,p_response_sha256 text,
 p_status text,p_error text,p_attributes jsonb,p_actor text,p_vin_hmac_sha256 text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp AS $$
DECLARE
 capture_actor text;
 capture_payload jsonb;
 decode_actor text;
 decode_payload jsonb;
 source_owner text;
 session_protocol text;
 capture_contract_valid boolean := false;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_provider IS DISTINCT FROM 'NHTSA_VPIC' OR p_api IS DISTINCT FROM 'DecodeVinValuesExtended'
    OR p_status NOT IN ('DECODED','PARTIAL','ERROR') OR p_requested_at IS NULL
    OR p_attributes IS NULL OR jsonb_typeof(p_attributes) IS DISTINCT FROM 'object'
    OR p_actor IS NULL OR length(trim(p_actor)) NOT BETWEEN 1 AND 128
    OR p_vin_hmac_sha256 IS NULL OR p_vin_hmac_sha256 !~ '^[0-9a-f]{64}$' THEN
  RAISE EXCEPTION 'INVALID_VEHICLE_PROFILE_SNAPSHOT';
 END IF;

 SELECT capture_protocol_version INTO session_protocol
   FROM faos.sessions
  WHERE tenant_id=p_tenant AND session_id=p_session
  FOR UPDATE;
 IF session_protocol IS NULL THEN
  RAISE EXCEPTION 'SESSION_NOT_FOUND';
 END IF;

 SELECT actor,payload_json::jsonb INTO capture_actor,capture_payload
   FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;

 IF capture_actor IS NOT NULL
    AND capture_payload->>'accepted'='true'
    AND capture_payload->>'scope'='capture_review'
    AND capture_payload->>'owner_actor_id'=capture_actor
    AND capture_payload->>'capture_protocol_version'=session_protocol THEN
  capture_contract_valid := CASE session_protocol
   WHEN 'claims2car-12-v1' THEN
    capture_payload->>'disclosure_version'='disclosure-v1'
    AND capture_payload->>'capture_purpose'='vehicle_condition_capture'
    AND capture_payload->'document_scope'='["legacy_doc_ocr"]'::jsonb
   WHEN 'claims2car-14-v1' THEN
    capture_payload->>'disclosure_version'='incident-documents-v1'
    AND capture_payload->>'capture_purpose'='incident_evidence_capture'
    AND capture_payload->'document_scope'='["driver_license","insurance_card","vehicle_registration"]'::jsonb
   ELSE false
  END;
 END IF;
 IF capture_contract_valid IS DISTINCT FROM true THEN
  RAISE EXCEPTION 'ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED';
 END IF;

 SELECT actor,payload_json::jsonb INTO decode_actor,decode_payload
   FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND kind='VEHICLE_DECODE_CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF decode_actor IS DISTINCT FROM capture_actor
    OR decode_payload->>'accepted' IS DISTINCT FROM 'true'
    OR decode_payload->>'scope' IS DISTINCT FROM 'nhtsa_vpic_decode'
    OR decode_payload->>'disclosure_version' IS DISTINCT FROM 'vehicle-decode-disclosure-v1' THEN
  RAISE EXCEPTION 'ACTIVE_VEHICLE_DECODE_CONSENT_REQUIRED';
 END IF;

 SELECT owner_actor_id INTO source_owner
   FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND vehicle_id=p_vehicle AND source_session_id=p_session
    AND owner_actor_id=capture_actor AND vin_hmac_sha256=p_vin_hmac_sha256 AND source_status='ACTIVE'
  FOR UPDATE;
 IF source_owner IS NULL THEN
  RAISE EXCEPTION 'ACTIVE_CONSENTED_VEHICLE_IDENTITY_REQUIRED';
 END IF;
 IF NOT EXISTS(
  SELECT 1 FROM faos.claim_cases
   WHERE tenant_id=p_tenant AND capture_session_id=p_session AND created_by=p_actor
 ) THEN
  RAISE EXCEPTION 'CAPTURE_AUTHORITY_DENIED';
 END IF;
 INSERT INTO faos.vehicle_decode_snapshots(
  tenant_id,vehicle_id,source_session_id,request_id,provider,provider_api,requested_at,response_sha256,
  decode_status,decode_error_code,attributes_json,recorded_by
 ) VALUES (
  p_tenant,p_vehicle,p_session,p_request,p_provider,p_api,p_requested_at,p_response_sha256,
  p_status,p_error,p_attributes,p_actor
 );
 RETURN 'ACCEPTED';
EXCEPTION WHEN unique_violation THEN
 RAISE EXCEPTION 'VEHICLE_PROFILE_REQUEST_CONFLICT';
END $$;

REVOKE ALL ON FUNCTION faos.record_vehicle_decode_snapshot(uuid,uuid,text,uuid,text,text,timestamptz,text,text,text,jsonb,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION faos.record_vehicle_decode_snapshot(uuid,uuid,text,uuid,text,text,timestamptz,text,text,text,jsonb,text,text) TO faos_app;
