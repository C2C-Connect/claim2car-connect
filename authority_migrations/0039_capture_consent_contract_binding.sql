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
 capture_event_id text;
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

 SELECT event_id,actor,payload_json::jsonb INTO capture_event_id,capture_actor,capture_payload
   FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;

 IF capture_actor IS NOT NULL
    AND capture_payload->>'accepted'='true'
    AND capture_payload->>'scope'='capture_review'
    AND capture_payload->>'owner_actor_id'=capture_actor
    AND capture_event_id IS NOT DISTINCT FROM ('consent:' || (capture_payload->>'request_id'))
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

-- Require the immutable seal to reference the exact preceding owner consent event.
CREATE OR REPLACE FUNCTION faos.register_manifest_root_from_capture(
 p_tenant uuid,
 p_session text,
 p_seal text,
 p_digest text,
 p_version text,
 p_actor text,
 p_request uuid
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,public,pg_temp
AS $capture_register$
DECLARE
 protocol text;
 seal_row faos.events%ROWTYPE;
 seal_payload jsonb;
 previous_capture_kind text;
 seal_ids text[];
 latest_ids text[];
 latest_count integer;
 unique_latest_count integer;
 expected_slots integer;
 expected_slot_names text[];
 expected_slot_set text[];
 latest_slots text[];
 existing_root boolean;
 consent_event_id text;
 consent_row faos.events%ROWTYPE;
 latest_consent_row faos.events%ROWTYPE;
 consent_payload jsonb;
 consent_contract_valid boolean := false;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_actor IS NULL OR length(trim(p_actor))=0 OR p_request IS NULL
    OR p_seal IS DISTINCT FROM 'seal:'||p_request::text THEN
  RAISE EXCEPTION 'INVALID_CAPTURE_SEAL_IDENTITY';
 END IF;
 PERFORM faos.lock_session_for_completion(p_tenant,p_session);
 SELECT capture_protocol_version INTO protocol
 FROM faos.sessions WHERE tenant_id=p_tenant AND session_id=p_session;
 IF NOT FOUND THEN RAISE EXCEPTION 'SESSION_NOT_FOUND'; END IF;
 IF protocol IS DISTINCT FROM p_version THEN RAISE EXCEPTION 'ROOT_PROTOCOL_SESSION_MISMATCH'; END IF;
 SELECT * INTO seal_row FROM faos.events
 WHERE tenant_id=p_tenant AND session_id=p_session AND event_id=p_seal;
 IF NOT FOUND THEN RAISE EXCEPTION 'SEAL_EVENT_NOT_FOUND'; END IF;
 IF seal_row.kind IS DISTINCT FROM 'MANIFEST_SEALED'
    OR seal_row.actor IS DISTINCT FROM p_actor THEN
  RAISE EXCEPTION 'CAPTURE_SEAL_ACTOR_OR_KIND_MISMATCH';
 END IF;
 seal_payload:=seal_row.payload_json::jsonb;
 IF jsonb_typeof(seal_payload->'consent_binding') IS DISTINCT FROM 'object' THEN
  RAISE EXCEPTION 'ROOT_CONSENT_BINDING_MISSING';
 END IF;
 IF jsonb_object_length(seal_payload->'consent_binding') IS DISTINCT FROM 6 THEN
  RAISE EXCEPTION 'ROOT_CONSENT_BINDING_INVALID';
 END IF;
 consent_event_id:=seal_payload->'consent_binding'->>'consent_event_id';
 IF consent_event_id IS NULL OR consent_event_id !~ '^consent:[0-9a-f-]{36}$'
    OR seal_payload->'consent_binding'->>'contract_sha256' IS NULL
    OR seal_payload->'consent_binding'->>'contract_sha256' !~ '^[0-9a-f]{64}$' THEN
  RAISE EXCEPTION 'ROOT_CONSENT_BINDING_INVALID';
 END IF;
 SELECT * INTO consent_row FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND event_id=consent_event_id;
 IF NOT FOUND OR consent_row.kind IS DISTINCT FROM 'CONSENT_RECORDED'
    OR consent_row.sequence >= seal_row.sequence THEN
  RAISE EXCEPTION 'ROOT_CONSENT_EVENT_NOT_FOUND';
 END IF;
 consent_payload:=consent_row.payload_json::jsonb;
 IF consent_row.actor IS DISTINCT FROM consent_payload->>'owner_actor_id'
    OR consent_payload->>'accepted' IS DISTINCT FROM 'true'
    OR consent_payload->>'scope' IS DISTINCT FROM 'capture_review'
    OR consent_event_id IS DISTINCT FROM ('consent:' || (consent_payload->>'request_id'))
    OR consent_payload->>'disclosure_version' IS DISTINCT FROM (seal_payload->'consent_binding'->>'disclosure_version')
    OR consent_payload->>'capture_protocol_version' IS DISTINCT FROM p_version
    OR consent_payload->>'capture_protocol_version' IS DISTINCT FROM (seal_payload->'consent_binding'->>'capture_protocol_version')
    OR consent_payload->>'capture_purpose' IS DISTINCT FROM (seal_payload->'consent_binding'->>'capture_purpose')
    OR consent_payload->'document_scope' IS DISTINCT FROM (seal_payload->'consent_binding'->'document_scope') THEN
  RAISE EXCEPTION 'ROOT_CONSENT_CONTRACT_MISMATCH';
 END IF;
 consent_contract_valid := CASE p_version
  WHEN 'claims2car-12-v1' THEN
   consent_payload->>'disclosure_version'='disclosure-v1'
   AND consent_payload->>'capture_purpose'='vehicle_condition_capture'
   AND consent_payload->'document_scope'='["legacy_doc_ocr"]'::jsonb
  WHEN 'claims2car-14-v1' THEN
   consent_payload->>'disclosure_version'='incident-documents-v1'
   AND consent_payload->>'capture_purpose'='incident_evidence_capture'
   AND consent_payload->'document_scope'='["driver_license","insurance_card","vehicle_registration"]'::jsonb
  ELSE false
 END;
 IF consent_contract_valid IS DISTINCT FROM true THEN
  RAISE EXCEPTION 'ROOT_CONSENT_CONTRACT_NOT_APPROVED';
 END IF;
 SELECT * INTO latest_consent_row FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF latest_consent_row.event_id IS DISTINCT FROM consent_event_id
    OR latest_consent_row.payload_json::jsonb->>'accepted' IS DISTINCT FROM 'true' THEN
  RAISE EXCEPTION 'ROOT_CAPTURE_CONSENT_NOT_ACTIVE';
 END IF;
 IF seal_payload->>'request_id' IS DISTINCT FROM p_request::text
    OR seal_payload->>'manifest_digest' IS DISTINCT FROM p_digest
    OR seal_payload->>'shot_list_version' IS DISTINCT FROM p_version
    OR seal_payload->>'schema_version' IS DISTINCT FROM '0.1'
    OR jsonb_typeof(seal_payload->'artifact_ids') IS DISTINCT FROM 'array' THEN
  RAISE EXCEPTION 'ROOT_SEAL_MISMATCH';
 END IF;
 SELECT kind INTO previous_capture_kind FROM faos.events
 WHERE tenant_id=p_tenant AND session_id=p_session AND sequence<seal_row.sequence
   AND kind NOT IN ('VEHICLE_DECODE_CONSENT_RECORDED','VEHICLE_PROFILE_DECODED')
 ORDER BY sequence DESC LIMIT 1;
 IF previous_capture_kind IS DISTINCT FROM 'QUALITY_RECORDED' THEN
  RAISE EXCEPTION 'QUALITY_REVIEW_REQUIRED_BEFORE_SEAL';
 END IF;
 expected_slot_names:=CASE protocol
  WHEN 'claims2car-16-v1' THEN ARRAY[
   '00_front_exterior','01_front_right_exterior','02_right_side_exterior','03_rear_right_exterior',
   '04_rear_exterior','05_rear_left_exterior','06_left_side_exterior','07_front_left_exterior',
   '08_wheel_front_left','09_wheel_front_right','10_wheel_rear_right','11_wheel_rear_left',
   '12_cabin_front_airbags','13_instrument_cluster_odometer','14_physical_vin','15_license_and_insurance_docs'
  ]
  WHEN 'claims2car-16-v2' THEN ARRAY[
   '00_front_exterior','01_front_right_exterior','02_right_side_exterior','03_rear_right_exterior',
   '04_rear_exterior','05_rear_left_exterior','06_left_side_exterior','07_front_left_exterior',
   '08_front_left_structural','09_front_right_structural','10_rear_right_structural','11_rear_left_structural',
   '12_front_cabin_restraints','13_rear_cabin_restraints','14_instrument_cluster_telemetry','15_vehicle_identity_vin'
  ]
  WHEN 'claims2car-12-v1' THEN ARRAY[
   'vin_ocr','doc_ocr','front','front_left','driver_side','rear_left',
   'rear','rear_right','passenger_side','front_right','interior_front','undercarriage_engine'
  ]
  WHEN 'claims2car-14-v1' THEN ARRAY[
   'vin_ocr','insurance_card','vehicle_registration','driver_license',
   'front','front_left','driver_side','rear_left','rear','rear_right',
   'passenger_side','front_right','interior_restraints','instrument_cluster_odometer'
  ]
  ELSE NULL
 END;
 IF expected_slot_names IS NULL THEN RAISE EXCEPTION 'UNSUPPORTED_CAPTURE_PROTOCOL'; END IF;
 expected_slots:=cardinality(expected_slot_names);
 SELECT array_agg(value ORDER BY value) INTO expected_slot_set
 FROM unnest(expected_slot_names) AS expected(value);
 SELECT array_agg(value ORDER BY value) INTO seal_ids
 FROM jsonb_array_elements_text(seal_payload->'artifact_ids') AS item(value);
 WITH latest AS (
  SELECT DISTINCT ON (payload_json::jsonb->>'slot') payload_json::jsonb AS payload
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session
    AND sequence<seal_row.sequence AND kind='ARTIFACT_REGISTERED'
  ORDER BY payload_json::jsonb->>'slot',sequence DESC
 )
 SELECT array_agg(payload->>'artifact_id' ORDER BY payload->>'artifact_id'),
        array_agg(payload->>'slot' ORDER BY payload->>'slot'),
        count(*),count(DISTINCT payload->>'artifact_id')
 INTO latest_ids,latest_slots,latest_count,unique_latest_count
 FROM latest;
 IF latest_count IS DISTINCT FROM expected_slots
    OR unique_latest_count IS DISTINCT FROM expected_slots
    OR cardinality(seal_ids) IS DISTINCT FROM expected_slots
    OR seal_ids IS DISTINCT FROM latest_ids
    OR latest_slots IS DISTINCT FROM expected_slot_set THEN
  RAISE EXCEPTION 'SEALED_ARTIFACT_SET_MISMATCH';
 END IF;
 SELECT EXISTS(SELECT 1 FROM faos.manifest_roots
   WHERE tenant_id=p_tenant AND session_id=p_session AND seal_event_id=p_seal)
 INTO existing_root;
 IF NOT existing_root AND seal_row.sequence IS DISTINCT FROM
   (SELECT max(sequence) FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session) THEN
  RAISE EXCEPTION 'SEAL_NOT_CURRENT_EVENT';
 END IF;
 RETURN faos.register_manifest_root(p_tenant,p_session,p_seal,p_digest,p_version);
END
$capture_register$;
    OR seal_payload->'consent_binding'->>'contract_sha256' !~ '^[0-9a-f]{64} IS DISTINCT FROM p_request::text
    OR seal_payload->>'manifest_digest' IS DISTINCT FROM p_digest
    OR seal_payload->>'shot_list_version' IS DISTINCT FROM p_version
    OR seal_payload->>'schema_version' IS DISTINCT FROM '0.1'
    OR jsonb_typeof(seal_payload->'artifact_ids') IS DISTINCT FROM 'array' THEN
  RAISE EXCEPTION 'ROOT_SEAL_MISMATCH';
 END IF;
 SELECT kind INTO previous_capture_kind FROM faos.events
 WHERE tenant_id=p_tenant AND session_id=p_session AND sequence<seal_row.sequence
   AND kind NOT IN ('VEHICLE_DECODE_CONSENT_RECORDED','VEHICLE_PROFILE_DECODED')
 ORDER BY sequence DESC LIMIT 1;
 IF previous_capture_kind IS DISTINCT FROM 'QUALITY_RECORDED' THEN
  RAISE EXCEPTION 'QUALITY_REVIEW_REQUIRED_BEFORE_SEAL';
 END IF;
 expected_slot_names:=CASE protocol
  WHEN 'claims2car-16-v1' THEN ARRAY[
   '00_front_exterior','01_front_right_exterior','02_right_side_exterior','03_rear_right_exterior',
   '04_rear_exterior','05_rear_left_exterior','06_left_side_exterior','07_front_left_exterior',
   '08_wheel_front_left','09_wheel_front_right','10_wheel_rear_right','11_wheel_rear_left',
   '12_cabin_front_airbags','13_instrument_cluster_odometer','14_physical_vin','15_license_and_insurance_docs'
  ]
  WHEN 'claims2car-16-v2' THEN ARRAY[
   '00_front_exterior','01_front_right_exterior','02_right_side_exterior','03_rear_right_exterior',
   '04_rear_exterior','05_rear_left_exterior','06_left_side_exterior','07_front_left_exterior',
   '08_front_left_structural','09_front_right_structural','10_rear_right_structural','11_rear_left_structural',
   '12_front_cabin_restraints','13_rear_cabin_restraints','14_instrument_cluster_telemetry','15_vehicle_identity_vin'
  ]
  WHEN 'claims2car-12-v1' THEN ARRAY[
   'vin_ocr','doc_ocr','front','front_left','driver_side','rear_left',
   'rear','rear_right','passenger_side','front_right','interior_front','undercarriage_engine'
  ]
  ELSE NULL
 END;
 IF expected_slot_names IS NULL THEN RAISE EXCEPTION 'UNSUPPORTED_CAPTURE_PROTOCOL'; END IF;
 expected_slots:=cardinality(expected_slot_names);
 SELECT array_agg(value ORDER BY value) INTO expected_slot_set
 FROM unnest(expected_slot_names) AS expected(value);
 SELECT array_agg(value ORDER BY value) INTO seal_ids
 FROM jsonb_array_elements_text(seal_payload->'artifact_ids') AS item(value);
 WITH latest AS (
  SELECT DISTINCT ON (payload_json::jsonb->>'slot') payload_json::jsonb AS payload
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session
    AND sequence<seal_row.sequence AND kind='ARTIFACT_REGISTERED'
  ORDER BY payload_json::jsonb->>'slot',sequence DESC
 )
 SELECT array_agg(payload->>'artifact_id' ORDER BY payload->>'artifact_id'),
        array_agg(payload->>'slot' ORDER BY payload->>'slot'),
        count(*),count(DISTINCT payload->>'artifact_id')
 INTO latest_ids,latest_slots,latest_count,unique_latest_count
 FROM latest;
 IF latest_count IS DISTINCT FROM expected_slots
    OR unique_latest_count IS DISTINCT FROM expected_slots
    OR cardinality(seal_ids) IS DISTINCT FROM expected_slots
    OR seal_ids IS DISTINCT FROM latest_ids
    OR latest_slots IS DISTINCT FROM expected_slot_set THEN
  RAISE EXCEPTION 'SEALED_ARTIFACT_SET_MISMATCH';
 END IF;
 SELECT EXISTS(SELECT 1 FROM faos.manifest_roots
   WHERE tenant_id=p_tenant AND session_id=p_session AND seal_event_id=p_seal)
 INTO existing_root;
 IF NOT existing_root AND seal_row.sequence IS DISTINCT FROM
   (SELECT max(sequence) FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session) THEN
  RAISE EXCEPTION 'SEAL_NOT_CURRENT_EVENT';
 END IF;
 RETURN faos.register_manifest_root(p_tenant,p_session,p_seal,p_digest,p_version);
END
$capture_register$; THEN
  RAISE EXCEPTION 'ROOT_CONSENT_BINDING_INVALID';
 END IF;
 SELECT * INTO consent_row FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND event_id=consent_event_id;
 IF NOT FOUND OR consent_row.kind IS DISTINCT FROM 'CONSENT_RECORDED'
    OR consent_row.sequence >= seal_row.sequence THEN
  RAISE EXCEPTION 'ROOT_CONSENT_EVENT_NOT_FOUND';
 END IF;
 consent_payload:=consent_row.payload_json::jsonb;
 IF consent_row.actor IS DISTINCT FROM consent_payload->>'owner_actor_id'
    OR consent_payload->>'accepted' IS DISTINCT FROM 'true'
    OR consent_payload->>'scope' IS DISTINCT FROM 'capture_review'
    OR consent_event_id IS DISTINCT FROM ('consent:' || (consent_payload->>'request_id'))
    OR consent_payload->>'disclosure_version' IS DISTINCT FROM (seal_payload->'consent_binding'->>'disclosure_version')
    OR consent_payload->>'capture_protocol_version' IS DISTINCT FROM p_version
    OR consent_payload->>'capture_protocol_version' IS DISTINCT FROM (seal_payload->'consent_binding'->>'capture_protocol_version')
    OR consent_payload->>'capture_purpose' IS DISTINCT FROM (seal_payload->'consent_binding'->>'capture_purpose')
    OR consent_payload->'document_scope' IS DISTINCT FROM (seal_payload->'consent_binding'->'document_scope') THEN
  RAISE EXCEPTION 'ROOT_CONSENT_CONTRACT_MISMATCH';
 END IF;
 consent_contract_valid := CASE p_version
  WHEN 'claims2car-12-v1' THEN
   consent_payload->>'disclosure_version'='disclosure-v1'
   AND consent_payload->>'capture_purpose'='vehicle_condition_capture'
   AND consent_payload->'document_scope'='["legacy_doc_ocr"]'::jsonb
  WHEN 'claims2car-14-v1' THEN
   consent_payload->>'disclosure_version'='incident-documents-v1'
   AND consent_payload->>'capture_purpose'='incident_evidence_capture'
   AND consent_payload->'document_scope'='["driver_license","insurance_card","vehicle_registration"]'::jsonb
  ELSE false
 END;
 IF consent_contract_valid IS DISTINCT FROM true THEN
  RAISE EXCEPTION 'ROOT_CONSENT_CONTRACT_NOT_APPROVED';
 END IF;
 SELECT * INTO latest_consent_row FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF latest_consent_row.event_id IS DISTINCT FROM consent_event_id
    OR latest_consent_row.payload_json::jsonb->>'accepted' IS DISTINCT FROM 'true' THEN
  RAISE EXCEPTION 'ROOT_CAPTURE_CONSENT_NOT_ACTIVE';
 END IF;
 IF seal_payload->>'request_id' IS DISTINCT FROM p_request::text
    OR seal_payload->>'manifest_digest' IS DISTINCT FROM p_digest
    OR seal_payload->>'shot_list_version' IS DISTINCT FROM p_version
    OR seal_payload->>'schema_version' IS DISTINCT FROM '0.1'
    OR jsonb_typeof(seal_payload->'artifact_ids') IS DISTINCT FROM 'array' THEN
  RAISE EXCEPTION 'ROOT_SEAL_MISMATCH';
 END IF;
 SELECT kind INTO previous_capture_kind FROM faos.events
 WHERE tenant_id=p_tenant AND session_id=p_session AND sequence<seal_row.sequence
   AND kind NOT IN ('VEHICLE_DECODE_CONSENT_RECORDED','VEHICLE_PROFILE_DECODED')
 ORDER BY sequence DESC LIMIT 1;
 IF previous_capture_kind IS DISTINCT FROM 'QUALITY_RECORDED' THEN
  RAISE EXCEPTION 'QUALITY_REVIEW_REQUIRED_BEFORE_SEAL';
 END IF;
 expected_slot_names:=CASE protocol
  WHEN 'claims2car-16-v1' THEN ARRAY[
   '00_front_exterior','01_front_right_exterior','02_right_side_exterior','03_rear_right_exterior',
   '04_rear_exterior','05_rear_left_exterior','06_left_side_exterior','07_front_left_exterior',
   '08_wheel_front_left','09_wheel_front_right','10_wheel_rear_right','11_wheel_rear_left',
   '12_cabin_front_airbags','13_instrument_cluster_odometer','14_physical_vin','15_license_and_insurance_docs'
  ]
  WHEN 'claims2car-16-v2' THEN ARRAY[
   '00_front_exterior','01_front_right_exterior','02_right_side_exterior','03_rear_right_exterior',
   '04_rear_exterior','05_rear_left_exterior','06_left_side_exterior','07_front_left_exterior',
   '08_front_left_structural','09_front_right_structural','10_rear_right_structural','11_rear_left_structural',
   '12_front_cabin_restraints','13_rear_cabin_restraints','14_instrument_cluster_telemetry','15_vehicle_identity_vin'
  ]
  WHEN 'claims2car-12-v1' THEN ARRAY[
   'vin_ocr','doc_ocr','front','front_left','driver_side','rear_left',
   'rear','rear_right','passenger_side','front_right','interior_front','undercarriage_engine'
  ]
  ELSE NULL
 END;
 IF expected_slot_names IS NULL THEN RAISE EXCEPTION 'UNSUPPORTED_CAPTURE_PROTOCOL'; END IF;
 expected_slots:=cardinality(expected_slot_names);
 SELECT array_agg(value ORDER BY value) INTO expected_slot_set
 FROM unnest(expected_slot_names) AS expected(value);
 SELECT array_agg(value ORDER BY value) INTO seal_ids
 FROM jsonb_array_elements_text(seal_payload->'artifact_ids') AS item(value);
 WITH latest AS (
  SELECT DISTINCT ON (payload_json::jsonb->>'slot') payload_json::jsonb AS payload
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session
    AND sequence<seal_row.sequence AND kind='ARTIFACT_REGISTERED'
  ORDER BY payload_json::jsonb->>'slot',sequence DESC
 )
 SELECT array_agg(payload->>'artifact_id' ORDER BY payload->>'artifact_id'),
        array_agg(payload->>'slot' ORDER BY payload->>'slot'),
        count(*),count(DISTINCT payload->>'artifact_id')
 INTO latest_ids,latest_slots,latest_count,unique_latest_count
 FROM latest;
 IF latest_count IS DISTINCT FROM expected_slots
    OR unique_latest_count IS DISTINCT FROM expected_slots
    OR cardinality(seal_ids) IS DISTINCT FROM expected_slots
    OR seal_ids IS DISTINCT FROM latest_ids
    OR latest_slots IS DISTINCT FROM expected_slot_set THEN
  RAISE EXCEPTION 'SEALED_ARTIFACT_SET_MISMATCH';
 END IF;
 SELECT EXISTS(SELECT 1 FROM faos.manifest_roots
   WHERE tenant_id=p_tenant AND session_id=p_session AND seal_event_id=p_seal)
 INTO existing_root;
 IF NOT existing_root AND seal_row.sequence IS DISTINCT FROM
   (SELECT max(sequence) FROM faos.events WHERE tenant_id=p_tenant AND session_id=p_session) THEN
  RAISE EXCEPTION 'SEAL_NOT_CURRENT_EVENT';
 END IF;
 RETURN faos.register_manifest_root(p_tenant,p_session,p_seal,p_digest,p_version);
END
$capture_register$;
GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.register_manifest_root_from_capture(uuid,text,text,text,text,text,uuid)
 OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;
REVOKE ALL ON FUNCTION faos.register_manifest_root_from_capture(uuid,text,text,text,text,text,uuid) FROM PUBLIC,faos_fixture;
GRANT EXECUTE ON FUNCTION faos.register_manifest_root_from_capture(uuid,text,text,text,text,text,uuid) TO faos_app;
