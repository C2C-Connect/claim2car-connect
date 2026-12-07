-- M1: public NHTSA vPIC manufacturer-specification lookup does not require
-- a separate owner consent. Capture authorization and the session-bound VIN
-- record remain mandatory for incident persistence.
CREATE OR REPLACE FUNCTION faos.record_vehicle_decode_snapshot(
 p_tenant uuid,p_vehicle uuid,p_session text,p_request uuid,
 p_provider text,p_api text,p_requested_at timestamptz,p_response_sha256 text,
 p_status text,p_error text,p_attributes jsonb,p_actor text,p_vin_hmac_sha256 text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp AS $$
DECLARE capture_actor text; capture_payload jsonb; source_owner text;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_provider IS DISTINCT FROM 'NHTSA_VPIC'
    OR p_api IS DISTINCT FROM 'DecodeVinValuesExtended'
    OR p_status IS NULL OR p_status NOT IN ('DECODED','PARTIAL','ERROR')
    OR p_requested_at IS NULL
    OR p_attributes IS NULL OR jsonb_typeof(p_attributes) IS DISTINCT FROM 'object'
    OR p_actor IS NULL OR length(trim(p_actor)) NOT BETWEEN 1 AND 128
    OR p_vin_hmac_sha256 IS NULL OR p_vin_hmac_sha256 !~ '^[0-9a-f]{64}$' THEN
  RAISE EXCEPTION 'INVALID_VEHICLE_PROFILE_SNAPSHOT';
 END IF;
 SELECT actor,payload_json::jsonb
   INTO capture_actor,capture_payload
   FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF capture_actor IS NULL
    OR capture_payload->>'accepted' IS DISTINCT FROM 'true'
    OR capture_payload->>'scope' IS DISTINCT FROM 'capture_review'
    OR capture_payload->>'disclosure_version' IS DISTINCT FROM 'disclosure-v1'
    OR capture_payload->>'owner_actor_id' IS DISTINCT FROM capture_actor THEN
  RAISE EXCEPTION 'ACTIVE_CAPTURE_OWNER_CONSENT_REQUIRED';
 END IF;
 SELECT owner_actor_id INTO source_owner
   FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND vehicle_id=p_vehicle AND source_session_id=p_session
    AND owner_actor_id=capture_actor AND vin_hmac_sha256=p_vin_hmac_sha256
    AND source_status='ACTIVE' FOR UPDATE;
 IF source_owner IS NULL THEN
  RAISE EXCEPTION 'ACTIVE_CAPTURE_VEHICLE_IDENTITY_REQUIRED';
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

-- The incident event and sealed evidence packet retain the raw VIN. The CLR
-- vehicle registry continues to store only the keyed VIN digest plus the
-- validation/checksum provenance below; raw VIN must not be projected there.
ALTER TABLE faos.vehicles DROP CONSTRAINT vehicles_vin_validation_status_check;
ALTER TABLE faos.vehicles ADD CONSTRAINT vehicles_vin_validation_status_check
 CHECK(vin_validation_status IN (
  'UNVERIFIED','CAPTURE_GATE_VALIDATED',
  'ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED',
  'FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
));
ALTER TABLE faos.vehicles
 ADD COLUMN vin_checksum_status text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_status IN ('UNVERIFIED','PASS','NOT_APPLICABLE')),
 ADD COLUMN vin_validation_scope text NOT NULL DEFAULT 'unverified'
   CHECK(vin_validation_scope IN (
    'unverified','format-and-check-digit-only','format-only-checksum-not-applicable'
   )),
 ADD COLUMN vin_provenance text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_provenance IN ('UNVERIFIED','OPERATOR_CAPTURE_ENTRY')),
 ADD COLUMN vin_checksum_applicability text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_applicability IN ('UNVERIFIED','AUTO','PRE_1981')),
 ADD COLUMN vin_applicability_source text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_applicability_source IN (
    'UNVERIFIED','AUTO_NA_WMI','AUTO_NON_NA_WMI','OPERATOR_PRE_1981'
   ));

CREATE FUNCTION faos.sync_vehicle_vin_from_capture_source()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp AS $$
DECLARE
 source_payload jsonb;
 resolved_vin text;
 resolved_status text;
 resolved_checksum text;
 resolved_scope text;
 resolved_provenance text;
 resolved_applicability text;
 resolved_applicability_source text;
BEGIN
 IF TG_OP='INSERT' AND NEW.source_status='ACTIVE' THEN
  SELECT payload_json::jsonb INTO source_payload
    FROM faos.events
   WHERE tenant_id=NEW.tenant_id AND session_id=NEW.source_session_id
     AND event_id=NEW.source_event_id AND kind='VEHICLE_RECORDED';
  IF source_payload IS NULL THEN
   RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
  END IF;
  resolved_vin:=source_payload->>'vin';
  resolved_status:=source_payload->>'vin_validation_status';
  resolved_checksum:=source_payload->>'vin_checksum_status';
  resolved_scope:=source_payload->>'vin_validation_scope';
  resolved_provenance:=source_payload->>'vin_provenance';
  resolved_applicability:=source_payload->>'vin_checksum_applicability';
  resolved_applicability_source:=source_payload->>'vin_applicability_source';
  IF resolved_vin IS NULL OR resolved_vin !~ '^[A-HJ-NPR-Z0-9]{5,17}
     OR NOT (
       (length(resolved_vin)=17
        AND left(resolved_vin,1) ~ '^[1-5]$'
        AND resolved_status='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
        AND resolved_checksum='PASS'
        AND resolved_scope='format-and-check-digit-only'
        AND resolved_applicability='AUTO'
        AND resolved_applicability_source='AUTO_NA_WMI')
       OR
       (resolved_status='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
        AND resolved_checksum='NOT_APPLICABLE'
        AND resolved_scope='format-only-checksum-not-applicable'
        AND (
          (length(resolved_vin)=17
           AND left(resolved_vin,1) !~ '^[1-5]$'
           AND resolved_applicability='AUTO'
           AND resolved_applicability_source='AUTO_NON_NA_WMI')
          OR
          (resolved_applicability='PRE_1981'
           AND resolved_applicability_source='OPERATOR_PRE_1981')
        ))
     ) THEN
   RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
  END IF;
  UPDATE faos.vehicles
     SET vin=NULL,vin_validation_status=resolved_status,
         vin_checksum_status=resolved_checksum,vin_validation_scope=resolved_scope,
         vin_provenance=resolved_provenance,
         vin_checksum_applicability=resolved_applicability,
         vin_applicability_source=resolved_applicability_source
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance',e.payload_json::jsonb->>'vin_checksum_applicability',
         e.payload_json::jsonb->>'vin_applicability_source'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance,
         resolved_applicability,resolved_applicability_source
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  IF FOUND THEN
   UPDATE faos.vehicles
      SET vin=NULL,
          vin_validation_status=COALESCE(resolved_status,'CAPTURE_GATE_VALIDATED'),
          vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
          vin_validation_scope=COALESCE(resolved_scope,'unverified'),
          vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED'),
          vin_checksum_applicability=COALESCE(resolved_applicability,'UNVERIFIED'),
          vin_applicability_source=COALESCE(resolved_applicability_source,'UNVERIFIED')
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  ELSE
   UPDATE faos.vehicles
      SET vin=NULL,vin_validation_status='UNVERIFIED',
          vin_checksum_status='UNVERIFIED',vin_validation_scope='unverified',
          vin_provenance='UNVERIFIED',vin_checksum_applicability='UNVERIFIED',
          vin_applicability_source='UNVERIFIED'
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  END IF;
 END IF;
 RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION faos.sync_vehicle_vin_from_capture_source() FROM PUBLIC;
GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.sync_vehicle_vin_from_capture_source() OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;

CREATE TRIGGER vehicle_identity_source_vin_sync
AFTER INSERT OR UPDATE OF source_status ON faos.vehicle_identity_sources
FOR EACH ROW EXECUTE FUNCTION faos.sync_vehicle_vin_from_capture_source();

-- The existing link/revoke procedures also update the VehicleRecord projection.
-- Replace their legacy CAPTURE_GATE_VALIDATED writes so they cannot overwrite
-- the validated VIN, checksum applicability, and provenance projection above.
CREATE OR REPLACE FUNCTION faos.link_collision_vehicle_from_capture(
 p_tenant uuid,p_collision uuid,p_claim uuid,p_requested_vehicle uuid,
 p_request uuid,p_relationship text,p_actor text,p_occurred timestamptz
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE capture_session text;
        consent_sequence bigint;
        consent_payload jsonb;
        vehicle_event faos.events%ROWTYPE;
        vehicle_payload jsonb;
        vin_digest text;
        resolved_vehicle uuid;
        existing_link faos.collision_vehicle_links%ROWTYPE;
        existing_source faos.vehicle_identity_sources%ROWTYPE;
        event_payload jsonb;
        event_result text;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_collision IS NULL OR p_claim IS NULL OR p_requested_vehicle IS NULL
 OR p_request IS NULL OR p_actor IS NULL OR length(trim(p_actor)) NOT BETWEEN 1 AND 128
 OR p_occurred IS NULL OR p_relationship IS NULL
 OR p_relationship NOT IN ('INVOLVED','INSURED','THIRD_PARTY','UNKNOWN') THEN
  RAISE EXCEPTION 'INVALID_COLLISION_VEHICLE_LINK';
 END IF;

 PERFORM 1 FROM faos.collision_lifecycle_records
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND created_by=p_actor
  FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_AUTHORITY_DENIED'; END IF;

 SELECT c.capture_session_id INTO capture_session
  FROM faos.collision_claim_links l
  JOIN faos.claim_cases c ON c.tenant_id=l.tenant_id AND c.claim_id=l.claim_id
  WHERE l.tenant_id=p_tenant AND l.collision_id=p_collision
    AND l.claim_id=p_claim AND c.created_by=p_actor
  FOR UPDATE OF l,c;
 IF capture_session IS NULL THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_CLAIM_LINK_REQUIRED';
 END IF;

 SELECT sequence,payload_json::jsonb INTO consent_sequence,consent_payload
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=capture_session
    AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF consent_sequence IS NULL OR consent_payload->>'accepted' IS DISTINCT FROM 'true'
    OR consent_payload->>'scope' IS DISTINCT FROM 'capture_review' THEN
  RAISE EXCEPTION 'ACTIVE_CAPTURE_CONSENT_REQUIRED';
 END IF;

 SELECT * INTO vehicle_event
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=capture_session
    AND kind='VEHICLE_RECORDED' AND sequence>consent_sequence
    AND actor=p_actor
  ORDER BY sequence DESC LIMIT 1;
 IF vehicle_event.event_id IS NULL THEN
  RAISE EXCEPTION 'CONSENTED_VEHICLE_REFERENCE_REQUIRED';
 END IF;
 vehicle_payload:=vehicle_event.payload_json::jsonb;
 IF vehicle_payload->>'recorded_by_role' IS NULL
    OR vehicle_payload->>'recorded_by_role' NOT IN ('operator','supervisor') THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_SOURCE_INVALID';
 END IF;
 vin_digest:=vehicle_payload->>'vin_hmac_sha256';
 IF vin_digest IS NULL OR vin_digest !~ '^[0-9a-f]{64}
    OR vehicle_payload->>'vin_provenance' IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
    OR NOT (
      (vehicle_payload->>'vin_validation_status'='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
       AND vehicle_payload->>'vin_checksum_status'='PASS'
       AND vehicle_payload->>'vin_validation_scope'='format-and-check-digit-only'
       AND vehicle_payload->>'vin_checksum_applicability'='AUTO'
       AND vehicle_payload->>'vin_applicability_source'='AUTO_NA_WMI'
       AND length(vehicle_payload->>'vin')=17
       AND left(vehicle_payload->>'vin',1) ~ '^[1-5]$')
      OR
      (vehicle_payload->>'vin_validation_status'='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
       AND vehicle_payload->>'vin_checksum_status'='NOT_APPLICABLE'
       AND vehicle_payload->>'vin_validation_scope'='format-only-checksum-not-applicable'
       AND (
         (vehicle_payload->>'vin_checksum_applicability'='AUTO'
          AND vehicle_payload->>'vin_applicability_source'='AUTO_NON_NA_WMI'
          AND length(vehicle_payload->>'vin')=17
          AND left(vehicle_payload->>'vin',1) !~ '^[1-5]$')
         OR
         (vehicle_payload->>'vin_checksum_applicability'='PRE_1981'
          AND vehicle_payload->>'vin_applicability_source'='OPERATOR_PRE_1981')
       ))
    ) THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
 END IF;

 SELECT * INTO existing_source FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=capture_session
  FOR UPDATE;
 IF FOUND THEN
  IF existing_source.source_status='ACTIVE'
     AND existing_source.vin_hmac_sha256=vin_digest
     AND existing_source.source_event_id=vehicle_event.event_id THEN
   resolved_vehicle:=existing_source.vehicle_id;
  ELSE
   RAISE EXCEPTION 'VEHICLE_IDENTITY_SOURCE_CONFLICT';
  END IF;
 ELSE
  SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
   WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
   FOR UPDATE;
  IF resolved_vehicle IS NULL THEN
   INSERT INTO faos.vehicles(
    tenant_id,vehicle_id,vin_hmac_sha256,vin_source,vin_validation_status,
    source_session_id,created_by
   ) VALUES(
    p_tenant,p_requested_vehicle,vin_digest,'CONSENTED_CAPTURE_SESSION',
    'CAPTURE_GATE_VALIDATED',capture_session,p_actor
   ) ON CONFLICT(tenant_id,vin_hmac_sha256)
     WHERE vin_hmac_sha256 IS NOT NULL DO NOTHING;
   SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
    WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
    FOR UPDATE;
   IF resolved_vehicle IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REGISTRY_READBACK_FAILED';
   END IF;
  END IF;
  INSERT INTO faos.vehicle_identity_sources(
   tenant_id,vehicle_id,source_session_id,source_event_id,owner_actor_id,vin_hmac_sha256
  ) VALUES(
   p_tenant,resolved_vehicle,capture_session,vehicle_event.event_id,
   consent_payload->>'owner_actor_id',vin_digest
  );
  UPDATE faos.vehicles SET
   vin=vehicle_payload->>'vin',
   vin_hmac_sha256=vin_digest,
   vin_source='CONSENTED_CAPTURE_SESSION',
   vin_validation_status=vehicle_payload->>'vin_validation_status',
   vin_checksum_status=vehicle_payload->>'vin_checksum_status',
   vin_validation_scope=vehicle_payload->>'vin_validation_scope',
   vin_provenance=vehicle_payload->>'vin_provenance',
   vin_checksum_applicability=vehicle_payload->>'vin_checksum_applicability',
   vin_applicability_source=vehicle_payload->>'vin_applicability_source',
   source_session_id=capture_session
   WHERE tenant_id=p_tenant AND vehicle_id=resolved_vehicle;
 END IF;

 SELECT * INTO existing_link FROM faos.collision_vehicle_links
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND vehicle_id=resolved_vehicle
  FOR UPDATE;
 IF FOUND THEN
  IF existing_link.relationship IS DISTINCT FROM p_relationship THEN
   RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
  END IF;
  RETURN 'DUPLICATE';
 END IF;

 INSERT INTO faos.collision_vehicle_links(
  tenant_id,collision_id,vehicle_id,relationship,linked_by,
  request_id,source_session_id,source_event_id
 ) VALUES(
  p_tenant,p_collision,resolved_vehicle,p_relationship,p_actor,
  p_request,capture_session,vehicle_event.event_id
 );

 event_payload:=jsonb_build_object(
  'vehicle_id',resolved_vehicle,'claim_id',p_claim,
  'capture_session_id',capture_session,'source_event_id',vehicle_event.event_id,
  'relationship',p_relationship,'vin_source','CONSENTED_CAPTURE_SESSION',
  'vin_validation_status',vehicle_payload->>'vin_validation_status','schema_version','1.0'
 );
 SELECT faos.append_collision_event(
  p_tenant,p_collision,p_request,p_request::text,'collision_vehicle_linked',
  p_actor,p_occurred,event_payload,NULL,NULL
 ) INTO event_result;
 IF event_result IS DISTINCT FROM 'ACCEPTED' THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_EVENT_FAILED';
 END IF;
 RETURN 'ACCEPTED';
EXCEPTION WHEN unique_violation THEN
 RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
END $$;

CREATE OR REPLACE FUNCTION faos.revoke_collision_vehicle_source(
 p_tenant uuid,p_session text,p_owner text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE affected record;
        active_source faos.vehicle_identity_sources%ROWTYPE;
        source_payload jsonb;
        changed integer := 0;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF NOT EXISTS(
  SELECT 1 FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND capture_session_id=p_session AND owner_actor_id=p_owner
 ) THEN
  RETURN 'NOT_FOUND';
 END IF;

 UPDATE faos.vehicle_identity_sources
  SET source_status='REVOKED',revoked_at=clock_timestamp(),vin_hmac_sha256=NULL
  WHERE tenant_id=p_tenant AND source_session_id=p_session
    AND owner_actor_id=p_owner AND source_status='ACTIVE';
 GET DIAGNOSTICS changed=ROW_COUNT;

 FOR affected IN
  SELECT DISTINCT vehicle_id FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=p_session
 LOOP
  SELECT * INTO active_source FROM faos.vehicle_identity_sources
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id
     AND source_status='ACTIVE' AND vin_hmac_sha256 IS NOT NULL
   ORDER BY recorded_at DESC LIMIT 1;
  IF FOUND THEN
   SELECT payload_json::jsonb INTO source_payload FROM faos.events
    WHERE tenant_id=p_tenant AND session_id=active_source.source_session_id
      AND event_id=active_source.source_event_id AND kind='VEHICLE_RECORDED';
   IF source_payload IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
   END IF;
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=active_source.vin_hmac_sha256,
    vin_source='CONSENTED_CAPTURE_SESSION',
    vin_validation_status=COALESCE(source_payload->>'vin_validation_status','CAPTURE_GATE_VALIDATED'),
    vin_checksum_status=COALESCE(source_payload->>'vin_checksum_status','UNVERIFIED'),
    vin_validation_scope=COALESCE(source_payload->>'vin_validation_scope','unverified'),
    vin_provenance=COALESCE(source_payload->>'vin_provenance','UNVERIFIED'),
    vin_checksum_applicability=COALESCE(source_payload->>'vin_checksum_applicability','UNVERIFIED'),
    vin_applicability_source=COALESCE(source_payload->>'vin_applicability_source','UNVERIFIED'),
    source_session_id=active_source.source_session_id
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  ELSE
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=NULL,vin_source='UNVERIFIED',
    vin_validation_status='UNVERIFIED',vin_checksum_status='UNVERIFIED',
    vin_validation_scope='unverified',vin_provenance='UNVERIFIED',
    vin_checksum_applicability='UNVERIFIED',vin_applicability_source='UNVERIFIED',
    source_session_id=NULL
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  END IF;
 END LOOP;
 RETURN CASE WHEN changed>0 THEN 'REVOKED' ELSE 'NOT_FOUND' END;
END $$;

     OR resolved_provenance IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
     OR NOT (
       (length(resolved_vin)=17
        AND left(resolved_vin,1) ~ '^[1-5]$'
        AND resolved_status='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
        AND resolved_checksum='PASS'
        AND resolved_scope='format-and-check-digit-only'
        AND resolved_applicability='AUTO'
        AND resolved_applicability_source='AUTO_NA_WMI')
       OR
       (resolved_status='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
        AND resolved_checksum='NOT_APPLICABLE'
        AND resolved_scope='format-only-checksum-not-applicable'
        AND (
          (length(resolved_vin)=17
           AND left(resolved_vin,1) !~ '^[1-5]$'
           AND resolved_applicability='AUTO'
           AND resolved_applicability_source='AUTO_NON_NA_WMI')
          OR
          (resolved_applicability='PRE_1981'
           AND resolved_applicability_source='OPERATOR_PRE_1981')
        ))
     ) THEN
   RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
  END IF;
  UPDATE faos.vehicles
     SET vin=NULL,vin_validation_status=resolved_status,
         vin_checksum_status=resolved_checksum,vin_validation_scope=resolved_scope,
         vin_provenance=resolved_provenance,
         vin_checksum_applicability=resolved_applicability,
         vin_applicability_source=resolved_applicability_source
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance',e.payload_json::jsonb->>'vin_checksum_applicability',
         e.payload_json::jsonb->>'vin_applicability_source'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance,
         resolved_applicability,resolved_applicability_source
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  IF FOUND THEN
   UPDATE faos.vehicles
      SET vin=NULL,
          vin_validation_status=COALESCE(resolved_status,'CAPTURE_GATE_VALIDATED'),
          vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
          vin_validation_scope=COALESCE(resolved_scope,'unverified'),
          vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED'),
          vin_checksum_applicability=COALESCE(resolved_applicability,'UNVERIFIED'),
          vin_applicability_source=COALESCE(resolved_applicability_source,'UNVERIFIED')
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  ELSE
   UPDATE faos.vehicles
      SET vin=NULL,vin_validation_status='UNVERIFIED',
          vin_checksum_status='UNVERIFIED',vin_validation_scope='unverified',
          vin_provenance='UNVERIFIED',vin_checksum_applicability='UNVERIFIED',
          vin_applicability_source='UNVERIFIED'
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  END IF;
 END IF;
 RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION faos.sync_vehicle_vin_from_capture_source() FROM PUBLIC;
GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.sync_vehicle_vin_from_capture_source() OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;

CREATE TRIGGER vehicle_identity_source_vin_sync
AFTER INSERT OR UPDATE OF source_status ON faos.vehicle_identity_sources
FOR EACH ROW EXECUTE FUNCTION faos.sync_vehicle_vin_from_capture_source();

-- The existing link/revoke procedures also update the VehicleRecord projection.
-- Replace their legacy CAPTURE_GATE_VALIDATED writes so they cannot overwrite
-- the validated VIN, checksum applicability, and provenance projection above.
CREATE OR REPLACE FUNCTION faos.link_collision_vehicle_from_capture(
 p_tenant uuid,p_collision uuid,p_claim uuid,p_requested_vehicle uuid,
 p_request uuid,p_relationship text,p_actor text,p_occurred timestamptz
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE capture_session text;
        consent_sequence bigint;
        consent_payload jsonb;
        vehicle_event faos.events%ROWTYPE;
        vehicle_payload jsonb;
        vin_digest text;
        resolved_vehicle uuid;
        existing_link faos.collision_vehicle_links%ROWTYPE;
        existing_source faos.vehicle_identity_sources%ROWTYPE;
        event_payload jsonb;
        event_result text;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_collision IS NULL OR p_claim IS NULL OR p_requested_vehicle IS NULL
 OR p_request IS NULL OR p_actor IS NULL OR length(trim(p_actor)) NOT BETWEEN 1 AND 128
 OR p_occurred IS NULL OR p_relationship IS NULL
 OR p_relationship NOT IN ('INVOLVED','INSURED','THIRD_PARTY','UNKNOWN') THEN
  RAISE EXCEPTION 'INVALID_COLLISION_VEHICLE_LINK';
 END IF;

 PERFORM 1 FROM faos.collision_lifecycle_records
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND created_by=p_actor
  FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_AUTHORITY_DENIED'; END IF;

 SELECT c.capture_session_id INTO capture_session
  FROM faos.collision_claim_links l
  JOIN faos.claim_cases c ON c.tenant_id=l.tenant_id AND c.claim_id=l.claim_id
  WHERE l.tenant_id=p_tenant AND l.collision_id=p_collision
    AND l.claim_id=p_claim AND c.created_by=p_actor
  FOR UPDATE OF l,c;
 IF capture_session IS NULL THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_CLAIM_LINK_REQUIRED';
 END IF;

 SELECT sequence,payload_json::jsonb INTO consent_sequence,consent_payload
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=capture_session
    AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF consent_sequence IS NULL OR consent_payload->>'accepted' IS DISTINCT FROM 'true'
    OR consent_payload->>'scope' IS DISTINCT FROM 'capture_review' THEN
  RAISE EXCEPTION 'ACTIVE_CAPTURE_CONSENT_REQUIRED';
 END IF;

 SELECT * INTO vehicle_event
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=capture_session
    AND kind='VEHICLE_RECORDED' AND sequence>consent_sequence
    AND actor=p_actor
  ORDER BY sequence DESC LIMIT 1;
 IF vehicle_event.event_id IS NULL THEN
  RAISE EXCEPTION 'CONSENTED_VEHICLE_REFERENCE_REQUIRED';
 END IF;
 vehicle_payload:=vehicle_event.payload_json::jsonb;
 IF vehicle_payload->>'recorded_by_role' NOT IN ('operator','supervisor') THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_SOURCE_INVALID';
 END IF;
 vin_digest:=vehicle_payload->>'vin_hmac_sha256';
 IF vin_digest IS NULL OR vin_digest !~ '^[0-9a-f]{64}$'
    OR vehicle_payload->>'vin' !~ '^[A-HJ-NPR-Z0-9]{5,17}$'
    OR vehicle_payload->>'vin_provenance' IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
    OR NOT (
      (vehicle_payload->>'vin_validation_status'='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
       AND vehicle_payload->>'vin_checksum_status'='PASS'
       AND vehicle_payload->>'vin_validation_scope'='format-and-check-digit-only'
       AND vehicle_payload->>'vin_checksum_applicability'='AUTO'
       AND vehicle_payload->>'vin_applicability_source'='AUTO_NA_WMI'
       AND length(vehicle_payload->>'vin')=17
       AND left(vehicle_payload->>'vin',1) ~ '^[1-5]$')
      OR
      (vehicle_payload->>'vin_validation_status'='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
       AND vehicle_payload->>'vin_checksum_status'='NOT_APPLICABLE'
       AND vehicle_payload->>'vin_validation_scope'='format-only-checksum-not-applicable'
       AND (
         (vehicle_payload->>'vin_checksum_applicability'='AUTO'
          AND vehicle_payload->>'vin_applicability_source'='AUTO_NON_NA_WMI'
          AND length(vehicle_payload->>'vin')=17
          AND left(vehicle_payload->>'vin',1) !~ '^[1-5]$')
         OR
         (vehicle_payload->>'vin_checksum_applicability'='PRE_1981'
          AND vehicle_payload->>'vin_applicability_source'='OPERATOR_PRE_1981')
       ))
    ) THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
 END IF;

 SELECT * INTO existing_source FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=capture_session
  FOR UPDATE;
 IF FOUND THEN
  IF existing_source.source_status='ACTIVE'
     AND existing_source.vin_hmac_sha256=vin_digest
     AND existing_source.source_event_id=vehicle_event.event_id THEN
   resolved_vehicle:=existing_source.vehicle_id;
  ELSE
   RAISE EXCEPTION 'VEHICLE_IDENTITY_SOURCE_CONFLICT';
  END IF;
 ELSE
  SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
   WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
   FOR UPDATE;
  IF resolved_vehicle IS NULL THEN
   INSERT INTO faos.vehicles(
    tenant_id,vehicle_id,vin_hmac_sha256,vin_source,vin_validation_status,
    source_session_id,created_by
   ) VALUES(
    p_tenant,p_requested_vehicle,vin_digest,'CONSENTED_CAPTURE_SESSION',
    'CAPTURE_GATE_VALIDATED',capture_session,p_actor
   ) ON CONFLICT(tenant_id,vin_hmac_sha256)
     WHERE vin_hmac_sha256 IS NOT NULL DO NOTHING;
   SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
    WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
    FOR UPDATE;
   IF resolved_vehicle IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REGISTRY_READBACK_FAILED';
   END IF;
  END IF;
  INSERT INTO faos.vehicle_identity_sources(
   tenant_id,vehicle_id,source_session_id,source_event_id,owner_actor_id,vin_hmac_sha256
  ) VALUES(
   p_tenant,resolved_vehicle,capture_session,vehicle_event.event_id,
   consent_payload->>'owner_actor_id',vin_digest
  );
  UPDATE faos.vehicles SET
   vin=vehicle_payload->>'vin',
   vin_hmac_sha256=vin_digest,
   vin_source='CONSENTED_CAPTURE_SESSION',
   vin_validation_status=vehicle_payload->>'vin_validation_status',
   vin_checksum_status=vehicle_payload->>'vin_checksum_status',
   vin_validation_scope=vehicle_payload->>'vin_validation_scope',
   vin_provenance=vehicle_payload->>'vin_provenance',
   vin_checksum_applicability=vehicle_payload->>'vin_checksum_applicability',
   vin_applicability_source=vehicle_payload->>'vin_applicability_source',
   source_session_id=capture_session
   WHERE tenant_id=p_tenant AND vehicle_id=resolved_vehicle;
 END IF;

 SELECT * INTO existing_link FROM faos.collision_vehicle_links
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND vehicle_id=resolved_vehicle
  FOR UPDATE;
 IF FOUND THEN
  IF existing_link.relationship IS DISTINCT FROM p_relationship THEN
   RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
  END IF;
  RETURN 'DUPLICATE';
 END IF;

 INSERT INTO faos.collision_vehicle_links(
  tenant_id,collision_id,vehicle_id,relationship,linked_by,
  request_id,source_session_id,source_event_id
 ) VALUES(
  p_tenant,p_collision,resolved_vehicle,p_relationship,p_actor,
  p_request,capture_session,vehicle_event.event_id
 );

 event_payload:=jsonb_build_object(
  'vehicle_id',resolved_vehicle,'claim_id',p_claim,
  'capture_session_id',capture_session,'source_event_id',vehicle_event.event_id,
  'relationship',p_relationship,'vin_source','CONSENTED_CAPTURE_SESSION',
  'vin_validation_status',vehicle_payload->>'vin_validation_status','schema_version','1.0'
 );
 SELECT faos.append_collision_event(
  p_tenant,p_collision,p_request,p_request::text,'collision_vehicle_linked',
  p_actor,p_occurred,event_payload,NULL,NULL
 ) INTO event_result;
 IF event_result IS DISTINCT FROM 'ACCEPTED' THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_EVENT_FAILED';
 END IF;
 RETURN 'ACCEPTED';
EXCEPTION WHEN unique_violation THEN
 RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
END $$;

CREATE OR REPLACE FUNCTION faos.revoke_collision_vehicle_source(
 p_tenant uuid,p_session text,p_owner text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE affected record;
        active_source faos.vehicle_identity_sources%ROWTYPE;
        source_payload jsonb;
        changed integer := 0;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF NOT EXISTS(
  SELECT 1 FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND capture_session_id=p_session AND owner_actor_id=p_owner
 ) THEN
  RETURN 'NOT_FOUND';
 END IF;

 UPDATE faos.vehicle_identity_sources
  SET source_status='REVOKED',revoked_at=clock_timestamp(),vin_hmac_sha256=NULL
  WHERE tenant_id=p_tenant AND source_session_id=p_session
    AND owner_actor_id=p_owner AND source_status='ACTIVE';
 GET DIAGNOSTICS changed=ROW_COUNT;

 FOR affected IN
  SELECT DISTINCT vehicle_id FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=p_session
 LOOP
  SELECT * INTO active_source FROM faos.vehicle_identity_sources
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id
     AND source_status='ACTIVE' AND vin_hmac_sha256 IS NOT NULL
   ORDER BY recorded_at DESC LIMIT 1;
  IF FOUND THEN
   SELECT payload_json::jsonb INTO source_payload FROM faos.events
    WHERE tenant_id=p_tenant AND session_id=active_source.source_session_id
      AND event_id=active_source.source_event_id AND kind='VEHICLE_RECORDED';
   IF source_payload IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
   END IF;
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=active_source.vin_hmac_sha256,
    vin_source='CONSENTED_CAPTURE_SESSION',
    vin_validation_status=COALESCE(source_payload->>'vin_validation_status','CAPTURE_GATE_VALIDATED'),
    vin_checksum_status=COALESCE(source_payload->>'vin_checksum_status','UNVERIFIED'),
    vin_validation_scope=COALESCE(source_payload->>'vin_validation_scope','unverified'),
    vin_provenance=COALESCE(source_payload->>'vin_provenance','UNVERIFIED'),
    vin_checksum_applicability=COALESCE(source_payload->>'vin_checksum_applicability','UNVERIFIED'),
    vin_applicability_source=COALESCE(source_payload->>'vin_applicability_source','UNVERIFIED'),
    source_session_id=active_source.source_session_id
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  ELSE
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=NULL,vin_source='UNVERIFIED',
    vin_validation_status='UNVERIFIED',vin_checksum_status='UNVERIFIED',
    vin_validation_scope='unverified',vin_provenance='UNVERIFIED',
    vin_checksum_applicability='UNVERIFIED',vin_applicability_source='UNVERIFIED',
    source_session_id=NULL
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  END IF;
 END LOOP;
 RETURN CASE WHEN changed>0 THEN 'REVOKED' ELSE 'NOT_FOUND' END;
END $$;

    OR vehicle_payload->>'vin' IS NULL
    OR vehicle_payload->>'vin' !~ '^[A-HJ-NPR-Z0-9]{5,17}
    OR vehicle_payload->>'vin_provenance' IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
    OR NOT (
      (vehicle_payload->>'vin_validation_status'='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
       AND vehicle_payload->>'vin_checksum_status'='PASS'
       AND vehicle_payload->>'vin_validation_scope'='format-and-check-digit-only'
       AND vehicle_payload->>'vin_checksum_applicability'='AUTO'
       AND vehicle_payload->>'vin_applicability_source'='AUTO_NA_WMI'
       AND length(vehicle_payload->>'vin')=17
       AND left(vehicle_payload->>'vin',1) ~ '^[1-5]$')
      OR
      (vehicle_payload->>'vin_validation_status'='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
       AND vehicle_payload->>'vin_checksum_status'='NOT_APPLICABLE'
       AND vehicle_payload->>'vin_validation_scope'='format-only-checksum-not-applicable'
       AND (
         (vehicle_payload->>'vin_checksum_applicability'='AUTO'
          AND vehicle_payload->>'vin_applicability_source'='AUTO_NON_NA_WMI'
          AND length(vehicle_payload->>'vin')=17
          AND left(vehicle_payload->>'vin',1) !~ '^[1-5]$')
         OR
         (vehicle_payload->>'vin_checksum_applicability'='PRE_1981'
          AND vehicle_payload->>'vin_applicability_source'='OPERATOR_PRE_1981')
       ))
    ) THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
 END IF;

 SELECT * INTO existing_source FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=capture_session
  FOR UPDATE;
 IF FOUND THEN
  IF existing_source.source_status='ACTIVE'
     AND existing_source.vin_hmac_sha256=vin_digest
     AND existing_source.source_event_id=vehicle_event.event_id THEN
   resolved_vehicle:=existing_source.vehicle_id;
  ELSE
   RAISE EXCEPTION 'VEHICLE_IDENTITY_SOURCE_CONFLICT';
  END IF;
 ELSE
  SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
   WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
   FOR UPDATE;
  IF resolved_vehicle IS NULL THEN
   INSERT INTO faos.vehicles(
    tenant_id,vehicle_id,vin_hmac_sha256,vin_source,vin_validation_status,
    source_session_id,created_by
   ) VALUES(
    p_tenant,p_requested_vehicle,vin_digest,'CONSENTED_CAPTURE_SESSION',
    'CAPTURE_GATE_VALIDATED',capture_session,p_actor
   ) ON CONFLICT(tenant_id,vin_hmac_sha256)
     WHERE vin_hmac_sha256 IS NOT NULL DO NOTHING;
   SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
    WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
    FOR UPDATE;
   IF resolved_vehicle IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REGISTRY_READBACK_FAILED';
   END IF;
  END IF;
  INSERT INTO faos.vehicle_identity_sources(
   tenant_id,vehicle_id,source_session_id,source_event_id,owner_actor_id,vin_hmac_sha256
  ) VALUES(
   p_tenant,resolved_vehicle,capture_session,vehicle_event.event_id,
   consent_payload->>'owner_actor_id',vin_digest
  );
  UPDATE faos.vehicles SET
   vin=vehicle_payload->>'vin',
   vin_hmac_sha256=vin_digest,
   vin_source='CONSENTED_CAPTURE_SESSION',
   vin_validation_status=vehicle_payload->>'vin_validation_status',
   vin_checksum_status=vehicle_payload->>'vin_checksum_status',
   vin_validation_scope=vehicle_payload->>'vin_validation_scope',
   vin_provenance=vehicle_payload->>'vin_provenance',
   vin_checksum_applicability=vehicle_payload->>'vin_checksum_applicability',
   vin_applicability_source=vehicle_payload->>'vin_applicability_source',
   source_session_id=capture_session
   WHERE tenant_id=p_tenant AND vehicle_id=resolved_vehicle;
 END IF;

 SELECT * INTO existing_link FROM faos.collision_vehicle_links
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND vehicle_id=resolved_vehicle
  FOR UPDATE;
 IF FOUND THEN
  IF existing_link.relationship IS DISTINCT FROM p_relationship THEN
   RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
  END IF;
  RETURN 'DUPLICATE';
 END IF;

 INSERT INTO faos.collision_vehicle_links(
  tenant_id,collision_id,vehicle_id,relationship,linked_by,
  request_id,source_session_id,source_event_id
 ) VALUES(
  p_tenant,p_collision,resolved_vehicle,p_relationship,p_actor,
  p_request,capture_session,vehicle_event.event_id
 );

 event_payload:=jsonb_build_object(
  'vehicle_id',resolved_vehicle,'claim_id',p_claim,
  'capture_session_id',capture_session,'source_event_id',vehicle_event.event_id,
  'relationship',p_relationship,'vin_source','CONSENTED_CAPTURE_SESSION',
  'vin_validation_status',vehicle_payload->>'vin_validation_status','schema_version','1.0'
 );
 SELECT faos.append_collision_event(
  p_tenant,p_collision,p_request,p_request::text,'collision_vehicle_linked',
  p_actor,p_occurred,event_payload,NULL,NULL
 ) INTO event_result;
 IF event_result IS DISTINCT FROM 'ACCEPTED' THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_EVENT_FAILED';
 END IF;
 RETURN 'ACCEPTED';
EXCEPTION WHEN unique_violation THEN
 RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
END $$;

CREATE OR REPLACE FUNCTION faos.revoke_collision_vehicle_source(
 p_tenant uuid,p_session text,p_owner text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE affected record;
        active_source faos.vehicle_identity_sources%ROWTYPE;
        source_payload jsonb;
        changed integer := 0;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF NOT EXISTS(
  SELECT 1 FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND capture_session_id=p_session AND owner_actor_id=p_owner
 ) THEN
  RETURN 'NOT_FOUND';
 END IF;

 UPDATE faos.vehicle_identity_sources
  SET source_status='REVOKED',revoked_at=clock_timestamp(),vin_hmac_sha256=NULL
  WHERE tenant_id=p_tenant AND source_session_id=p_session
    AND owner_actor_id=p_owner AND source_status='ACTIVE';
 GET DIAGNOSTICS changed=ROW_COUNT;

 FOR affected IN
  SELECT DISTINCT vehicle_id FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=p_session
 LOOP
  SELECT * INTO active_source FROM faos.vehicle_identity_sources
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id
     AND source_status='ACTIVE' AND vin_hmac_sha256 IS NOT NULL
   ORDER BY recorded_at DESC LIMIT 1;
  IF FOUND THEN
   SELECT payload_json::jsonb INTO source_payload FROM faos.events
    WHERE tenant_id=p_tenant AND session_id=active_source.source_session_id
      AND event_id=active_source.source_event_id AND kind='VEHICLE_RECORDED';
   IF source_payload IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
   END IF;
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=active_source.vin_hmac_sha256,
    vin_source='CONSENTED_CAPTURE_SESSION',
    vin_validation_status=COALESCE(source_payload->>'vin_validation_status','CAPTURE_GATE_VALIDATED'),
    vin_checksum_status=COALESCE(source_payload->>'vin_checksum_status','UNVERIFIED'),
    vin_validation_scope=COALESCE(source_payload->>'vin_validation_scope','unverified'),
    vin_provenance=COALESCE(source_payload->>'vin_provenance','UNVERIFIED'),
    vin_checksum_applicability=COALESCE(source_payload->>'vin_checksum_applicability','UNVERIFIED'),
    vin_applicability_source=COALESCE(source_payload->>'vin_applicability_source','UNVERIFIED'),
    source_session_id=active_source.source_session_id
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  ELSE
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=NULL,vin_source='UNVERIFIED',
    vin_validation_status='UNVERIFIED',vin_checksum_status='UNVERIFIED',
    vin_validation_scope='unverified',vin_provenance='UNVERIFIED',
    vin_checksum_applicability='UNVERIFIED',vin_applicability_source='UNVERIFIED',
    source_session_id=NULL
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  END IF;
 END LOOP;
 RETURN CASE WHEN changed>0 THEN 'REVOKED' ELSE 'NOT_FOUND' END;
END $$;

     OR resolved_provenance IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
     OR NOT (
       (length(resolved_vin)=17
        AND left(resolved_vin,1) ~ '^[1-5]$'
        AND resolved_status='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
        AND resolved_checksum='PASS'
        AND resolved_scope='format-and-check-digit-only'
        AND resolved_applicability='AUTO'
        AND resolved_applicability_source='AUTO_NA_WMI')
       OR
       (resolved_status='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
        AND resolved_checksum='NOT_APPLICABLE'
        AND resolved_scope='format-only-checksum-not-applicable'
        AND (
          (length(resolved_vin)=17
           AND left(resolved_vin,1) !~ '^[1-5]$'
           AND resolved_applicability='AUTO'
           AND resolved_applicability_source='AUTO_NON_NA_WMI')
          OR
          (resolved_applicability='PRE_1981'
           AND resolved_applicability_source='OPERATOR_PRE_1981')
        ))
     ) THEN
   RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
  END IF;
  UPDATE faos.vehicles
     SET vin=NULL,vin_validation_status=resolved_status,
         vin_checksum_status=resolved_checksum,vin_validation_scope=resolved_scope,
         vin_provenance=resolved_provenance,
         vin_checksum_applicability=resolved_applicability,
         vin_applicability_source=resolved_applicability_source
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance',e.payload_json::jsonb->>'vin_checksum_applicability',
         e.payload_json::jsonb->>'vin_applicability_source'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance,
         resolved_applicability,resolved_applicability_source
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  IF FOUND THEN
   UPDATE faos.vehicles
      SET vin=NULL,
          vin_validation_status=COALESCE(resolved_status,'CAPTURE_GATE_VALIDATED'),
          vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
          vin_validation_scope=COALESCE(resolved_scope,'unverified'),
          vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED'),
          vin_checksum_applicability=COALESCE(resolved_applicability,'UNVERIFIED'),
          vin_applicability_source=COALESCE(resolved_applicability_source,'UNVERIFIED')
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  ELSE
   UPDATE faos.vehicles
      SET vin=NULL,vin_validation_status='UNVERIFIED',
          vin_checksum_status='UNVERIFIED',vin_validation_scope='unverified',
          vin_provenance='UNVERIFIED',vin_checksum_applicability='UNVERIFIED',
          vin_applicability_source='UNVERIFIED'
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  END IF;
 END IF;
 RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION faos.sync_vehicle_vin_from_capture_source() FROM PUBLIC;
GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.sync_vehicle_vin_from_capture_source() OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;

CREATE TRIGGER vehicle_identity_source_vin_sync
AFTER INSERT OR UPDATE OF source_status ON faos.vehicle_identity_sources
FOR EACH ROW EXECUTE FUNCTION faos.sync_vehicle_vin_from_capture_source();

-- The existing link/revoke procedures also update the VehicleRecord projection.
-- Replace their legacy CAPTURE_GATE_VALIDATED writes so they cannot overwrite
-- the validated VIN, checksum applicability, and provenance projection above.
CREATE OR REPLACE FUNCTION faos.link_collision_vehicle_from_capture(
 p_tenant uuid,p_collision uuid,p_claim uuid,p_requested_vehicle uuid,
 p_request uuid,p_relationship text,p_actor text,p_occurred timestamptz
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE capture_session text;
        consent_sequence bigint;
        consent_payload jsonb;
        vehicle_event faos.events%ROWTYPE;
        vehicle_payload jsonb;
        vin_digest text;
        resolved_vehicle uuid;
        existing_link faos.collision_vehicle_links%ROWTYPE;
        existing_source faos.vehicle_identity_sources%ROWTYPE;
        event_payload jsonb;
        event_result text;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_collision IS NULL OR p_claim IS NULL OR p_requested_vehicle IS NULL
 OR p_request IS NULL OR p_actor IS NULL OR length(trim(p_actor)) NOT BETWEEN 1 AND 128
 OR p_occurred IS NULL OR p_relationship IS NULL
 OR p_relationship NOT IN ('INVOLVED','INSURED','THIRD_PARTY','UNKNOWN') THEN
  RAISE EXCEPTION 'INVALID_COLLISION_VEHICLE_LINK';
 END IF;

 PERFORM 1 FROM faos.collision_lifecycle_records
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND created_by=p_actor
  FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_AUTHORITY_DENIED'; END IF;

 SELECT c.capture_session_id INTO capture_session
  FROM faos.collision_claim_links l
  JOIN faos.claim_cases c ON c.tenant_id=l.tenant_id AND c.claim_id=l.claim_id
  WHERE l.tenant_id=p_tenant AND l.collision_id=p_collision
    AND l.claim_id=p_claim AND c.created_by=p_actor
  FOR UPDATE OF l,c;
 IF capture_session IS NULL THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_CLAIM_LINK_REQUIRED';
 END IF;

 SELECT sequence,payload_json::jsonb INTO consent_sequence,consent_payload
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=capture_session
    AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF consent_sequence IS NULL OR consent_payload->>'accepted' IS DISTINCT FROM 'true'
    OR consent_payload->>'scope' IS DISTINCT FROM 'capture_review' THEN
  RAISE EXCEPTION 'ACTIVE_CAPTURE_CONSENT_REQUIRED';
 END IF;

 SELECT * INTO vehicle_event
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=capture_session
    AND kind='VEHICLE_RECORDED' AND sequence>consent_sequence
    AND actor=p_actor
  ORDER BY sequence DESC LIMIT 1;
 IF vehicle_event.event_id IS NULL THEN
  RAISE EXCEPTION 'CONSENTED_VEHICLE_REFERENCE_REQUIRED';
 END IF;
 vehicle_payload:=vehicle_event.payload_json::jsonb;
 IF vehicle_payload->>'recorded_by_role' NOT IN ('operator','supervisor') THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_SOURCE_INVALID';
 END IF;
 vin_digest:=vehicle_payload->>'vin_hmac_sha256';
 IF vin_digest IS NULL OR vin_digest !~ '^[0-9a-f]{64}$'
    OR vehicle_payload->>'vin' !~ '^[A-HJ-NPR-Z0-9]{5,17}$'
    OR vehicle_payload->>'vin_provenance' IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
    OR NOT (
      (vehicle_payload->>'vin_validation_status'='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
       AND vehicle_payload->>'vin_checksum_status'='PASS'
       AND vehicle_payload->>'vin_validation_scope'='format-and-check-digit-only'
       AND vehicle_payload->>'vin_checksum_applicability'='AUTO'
       AND vehicle_payload->>'vin_applicability_source'='AUTO_NA_WMI'
       AND length(vehicle_payload->>'vin')=17
       AND left(vehicle_payload->>'vin',1) ~ '^[1-5]$')
      OR
      (vehicle_payload->>'vin_validation_status'='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
       AND vehicle_payload->>'vin_checksum_status'='NOT_APPLICABLE'
       AND vehicle_payload->>'vin_validation_scope'='format-only-checksum-not-applicable'
       AND (
         (vehicle_payload->>'vin_checksum_applicability'='AUTO'
          AND vehicle_payload->>'vin_applicability_source'='AUTO_NON_NA_WMI'
          AND length(vehicle_payload->>'vin')=17
          AND left(vehicle_payload->>'vin',1) !~ '^[1-5]$')
         OR
         (vehicle_payload->>'vin_checksum_applicability'='PRE_1981'
          AND vehicle_payload->>'vin_applicability_source'='OPERATOR_PRE_1981')
       ))
    ) THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
 END IF;

 SELECT * INTO existing_source FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=capture_session
  FOR UPDATE;
 IF FOUND THEN
  IF existing_source.source_status='ACTIVE'
     AND existing_source.vin_hmac_sha256=vin_digest
     AND existing_source.source_event_id=vehicle_event.event_id THEN
   resolved_vehicle:=existing_source.vehicle_id;
  ELSE
   RAISE EXCEPTION 'VEHICLE_IDENTITY_SOURCE_CONFLICT';
  END IF;
 ELSE
  SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
   WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
   FOR UPDATE;
  IF resolved_vehicle IS NULL THEN
   INSERT INTO faos.vehicles(
    tenant_id,vehicle_id,vin_hmac_sha256,vin_source,vin_validation_status,
    source_session_id,created_by
   ) VALUES(
    p_tenant,p_requested_vehicle,vin_digest,'CONSENTED_CAPTURE_SESSION',
    'CAPTURE_GATE_VALIDATED',capture_session,p_actor
   ) ON CONFLICT(tenant_id,vin_hmac_sha256)
     WHERE vin_hmac_sha256 IS NOT NULL DO NOTHING;
   SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
    WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
    FOR UPDATE;
   IF resolved_vehicle IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REGISTRY_READBACK_FAILED';
   END IF;
  END IF;
  INSERT INTO faos.vehicle_identity_sources(
   tenant_id,vehicle_id,source_session_id,source_event_id,owner_actor_id,vin_hmac_sha256
  ) VALUES(
   p_tenant,resolved_vehicle,capture_session,vehicle_event.event_id,
   consent_payload->>'owner_actor_id',vin_digest
  );
  UPDATE faos.vehicles SET
   vin=vehicle_payload->>'vin',
   vin_hmac_sha256=vin_digest,
   vin_source='CONSENTED_CAPTURE_SESSION',
   vin_validation_status=vehicle_payload->>'vin_validation_status',
   vin_checksum_status=vehicle_payload->>'vin_checksum_status',
   vin_validation_scope=vehicle_payload->>'vin_validation_scope',
   vin_provenance=vehicle_payload->>'vin_provenance',
   vin_checksum_applicability=vehicle_payload->>'vin_checksum_applicability',
   vin_applicability_source=vehicle_payload->>'vin_applicability_source',
   source_session_id=capture_session
   WHERE tenant_id=p_tenant AND vehicle_id=resolved_vehicle;
 END IF;

 SELECT * INTO existing_link FROM faos.collision_vehicle_links
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND vehicle_id=resolved_vehicle
  FOR UPDATE;
 IF FOUND THEN
  IF existing_link.relationship IS DISTINCT FROM p_relationship THEN
   RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
  END IF;
  RETURN 'DUPLICATE';
 END IF;

 INSERT INTO faos.collision_vehicle_links(
  tenant_id,collision_id,vehicle_id,relationship,linked_by,
  request_id,source_session_id,source_event_id
 ) VALUES(
  p_tenant,p_collision,resolved_vehicle,p_relationship,p_actor,
  p_request,capture_session,vehicle_event.event_id
 );

 event_payload:=jsonb_build_object(
  'vehicle_id',resolved_vehicle,'claim_id',p_claim,
  'capture_session_id',capture_session,'source_event_id',vehicle_event.event_id,
  'relationship',p_relationship,'vin_source','CONSENTED_CAPTURE_SESSION',
  'vin_validation_status',vehicle_payload->>'vin_validation_status','schema_version','1.0'
 );
 SELECT faos.append_collision_event(
  p_tenant,p_collision,p_request,p_request::text,'collision_vehicle_linked',
  p_actor,p_occurred,event_payload,NULL,NULL
 ) INTO event_result;
 IF event_result IS DISTINCT FROM 'ACCEPTED' THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_EVENT_FAILED';
 END IF;
 RETURN 'ACCEPTED';
EXCEPTION WHEN unique_violation THEN
 RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
END $$;

CREATE OR REPLACE FUNCTION faos.revoke_collision_vehicle_source(
 p_tenant uuid,p_session text,p_owner text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE affected record;
        active_source faos.vehicle_identity_sources%ROWTYPE;
        source_payload jsonb;
        changed integer := 0;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF NOT EXISTS(
  SELECT 1 FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND capture_session_id=p_session AND owner_actor_id=p_owner
 ) THEN
  RETURN 'NOT_FOUND';
 END IF;

 UPDATE faos.vehicle_identity_sources
  SET source_status='REVOKED',revoked_at=clock_timestamp(),vin_hmac_sha256=NULL
  WHERE tenant_id=p_tenant AND source_session_id=p_session
    AND owner_actor_id=p_owner AND source_status='ACTIVE';
 GET DIAGNOSTICS changed=ROW_COUNT;

 FOR affected IN
  SELECT DISTINCT vehicle_id FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=p_session
 LOOP
  SELECT * INTO active_source FROM faos.vehicle_identity_sources
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id
     AND source_status='ACTIVE' AND vin_hmac_sha256 IS NOT NULL
   ORDER BY recorded_at DESC LIMIT 1;
  IF FOUND THEN
   SELECT payload_json::jsonb INTO source_payload FROM faos.events
    WHERE tenant_id=p_tenant AND session_id=active_source.source_session_id
      AND event_id=active_source.source_event_id AND kind='VEHICLE_RECORDED';
   IF source_payload IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
   END IF;
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=active_source.vin_hmac_sha256,
    vin_source='CONSENTED_CAPTURE_SESSION',
    vin_validation_status=COALESCE(source_payload->>'vin_validation_status','CAPTURE_GATE_VALIDATED'),
    vin_checksum_status=COALESCE(source_payload->>'vin_checksum_status','UNVERIFIED'),
    vin_validation_scope=COALESCE(source_payload->>'vin_validation_scope','unverified'),
    vin_provenance=COALESCE(source_payload->>'vin_provenance','UNVERIFIED'),
    vin_checksum_applicability=COALESCE(source_payload->>'vin_checksum_applicability','UNVERIFIED'),
    vin_applicability_source=COALESCE(source_payload->>'vin_applicability_source','UNVERIFIED'),
    source_session_id=active_source.source_session_id
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  ELSE
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=NULL,vin_source='UNVERIFIED',
    vin_validation_status='UNVERIFIED',vin_checksum_status='UNVERIFIED',
    vin_validation_scope='unverified',vin_provenance='UNVERIFIED',
    vin_checksum_applicability='UNVERIFIED',vin_applicability_source='UNVERIFIED',
    source_session_id=NULL
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  END IF;
 END LOOP;
 RETURN CASE WHEN changed>0 THEN 'REVOKED' ELSE 'NOT_FOUND' END;
END $$;

    OR vehicle_payload->>'vin_provenance' IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
    OR NOT (
      (vehicle_payload->>'vin_validation_status'='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
       AND vehicle_payload->>'vin_checksum_status'='PASS'
       AND vehicle_payload->>'vin_validation_scope'='format-and-check-digit-only'
       AND vehicle_payload->>'vin_checksum_applicability'='AUTO'
       AND vehicle_payload->>'vin_applicability_source'='AUTO_NA_WMI'
       AND length(vehicle_payload->>'vin')=17
       AND left(vehicle_payload->>'vin',1) ~ '^[1-5]$')
      OR
      (vehicle_payload->>'vin_validation_status'='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
       AND vehicle_payload->>'vin_checksum_status'='NOT_APPLICABLE'
       AND vehicle_payload->>'vin_validation_scope'='format-only-checksum-not-applicable'
       AND (
         (vehicle_payload->>'vin_checksum_applicability'='AUTO'
          AND vehicle_payload->>'vin_applicability_source'='AUTO_NON_NA_WMI'
          AND length(vehicle_payload->>'vin')=17
          AND left(vehicle_payload->>'vin',1) !~ '^[1-5]$')
         OR
         (vehicle_payload->>'vin_checksum_applicability'='PRE_1981'
          AND vehicle_payload->>'vin_applicability_source'='OPERATOR_PRE_1981')
       ))
    ) THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
 END IF;

 SELECT * INTO existing_source FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=capture_session
  FOR UPDATE;
 IF FOUND THEN
  IF existing_source.source_status='ACTIVE'
     AND existing_source.vin_hmac_sha256=vin_digest
     AND existing_source.source_event_id=vehicle_event.event_id THEN
   resolved_vehicle:=existing_source.vehicle_id;
  ELSE
   RAISE EXCEPTION 'VEHICLE_IDENTITY_SOURCE_CONFLICT';
  END IF;
 ELSE
  SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
   WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
   FOR UPDATE;
  IF resolved_vehicle IS NULL THEN
   INSERT INTO faos.vehicles(
    tenant_id,vehicle_id,vin_hmac_sha256,vin_source,vin_validation_status,
    source_session_id,created_by
   ) VALUES(
    p_tenant,p_requested_vehicle,vin_digest,'CONSENTED_CAPTURE_SESSION',
    'CAPTURE_GATE_VALIDATED',capture_session,p_actor
   ) ON CONFLICT(tenant_id,vin_hmac_sha256)
     WHERE vin_hmac_sha256 IS NOT NULL DO NOTHING;
   SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
    WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
    FOR UPDATE;
   IF resolved_vehicle IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REGISTRY_READBACK_FAILED';
   END IF;
  END IF;
  INSERT INTO faos.vehicle_identity_sources(
   tenant_id,vehicle_id,source_session_id,source_event_id,owner_actor_id,vin_hmac_sha256
  ) VALUES(
   p_tenant,resolved_vehicle,capture_session,vehicle_event.event_id,
   consent_payload->>'owner_actor_id',vin_digest
  );
  UPDATE faos.vehicles SET
   vin=vehicle_payload->>'vin',
   vin_hmac_sha256=vin_digest,
   vin_source='CONSENTED_CAPTURE_SESSION',
   vin_validation_status=vehicle_payload->>'vin_validation_status',
   vin_checksum_status=vehicle_payload->>'vin_checksum_status',
   vin_validation_scope=vehicle_payload->>'vin_validation_scope',
   vin_provenance=vehicle_payload->>'vin_provenance',
   vin_checksum_applicability=vehicle_payload->>'vin_checksum_applicability',
   vin_applicability_source=vehicle_payload->>'vin_applicability_source',
   source_session_id=capture_session
   WHERE tenant_id=p_tenant AND vehicle_id=resolved_vehicle;
 END IF;

 SELECT * INTO existing_link FROM faos.collision_vehicle_links
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND vehicle_id=resolved_vehicle
  FOR UPDATE;
 IF FOUND THEN
  IF existing_link.relationship IS DISTINCT FROM p_relationship THEN
   RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
  END IF;
  RETURN 'DUPLICATE';
 END IF;

 INSERT INTO faos.collision_vehicle_links(
  tenant_id,collision_id,vehicle_id,relationship,linked_by,
  request_id,source_session_id,source_event_id
 ) VALUES(
  p_tenant,p_collision,resolved_vehicle,p_relationship,p_actor,
  p_request,capture_session,vehicle_event.event_id
 );

 event_payload:=jsonb_build_object(
  'vehicle_id',resolved_vehicle,'claim_id',p_claim,
  'capture_session_id',capture_session,'source_event_id',vehicle_event.event_id,
  'relationship',p_relationship,'vin_source','CONSENTED_CAPTURE_SESSION',
  'vin_validation_status',vehicle_payload->>'vin_validation_status','schema_version','1.0'
 );
 SELECT faos.append_collision_event(
  p_tenant,p_collision,p_request,p_request::text,'collision_vehicle_linked',
  p_actor,p_occurred,event_payload,NULL,NULL
 ) INTO event_result;
 IF event_result IS DISTINCT FROM 'ACCEPTED' THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_EVENT_FAILED';
 END IF;
 RETURN 'ACCEPTED';
EXCEPTION WHEN unique_violation THEN
 RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
END $$;

CREATE OR REPLACE FUNCTION faos.revoke_collision_vehicle_source(
 p_tenant uuid,p_session text,p_owner text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE affected record;
        active_source faos.vehicle_identity_sources%ROWTYPE;
        source_payload jsonb;
        changed integer := 0;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF NOT EXISTS(
  SELECT 1 FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND capture_session_id=p_session AND owner_actor_id=p_owner
 ) THEN
  RETURN 'NOT_FOUND';
 END IF;

 UPDATE faos.vehicle_identity_sources
  SET source_status='REVOKED',revoked_at=clock_timestamp(),vin_hmac_sha256=NULL
  WHERE tenant_id=p_tenant AND source_session_id=p_session
    AND owner_actor_id=p_owner AND source_status='ACTIVE';
 GET DIAGNOSTICS changed=ROW_COUNT;

 FOR affected IN
  SELECT DISTINCT vehicle_id FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=p_session
 LOOP
  SELECT * INTO active_source FROM faos.vehicle_identity_sources
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id
     AND source_status='ACTIVE' AND vin_hmac_sha256 IS NOT NULL
   ORDER BY recorded_at DESC LIMIT 1;
  IF FOUND THEN
   SELECT payload_json::jsonb INTO source_payload FROM faos.events
    WHERE tenant_id=p_tenant AND session_id=active_source.source_session_id
      AND event_id=active_source.source_event_id AND kind='VEHICLE_RECORDED';
   IF source_payload IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
   END IF;
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=active_source.vin_hmac_sha256,
    vin_source='CONSENTED_CAPTURE_SESSION',
    vin_validation_status=COALESCE(source_payload->>'vin_validation_status','CAPTURE_GATE_VALIDATED'),
    vin_checksum_status=COALESCE(source_payload->>'vin_checksum_status','UNVERIFIED'),
    vin_validation_scope=COALESCE(source_payload->>'vin_validation_scope','unverified'),
    vin_provenance=COALESCE(source_payload->>'vin_provenance','UNVERIFIED'),
    vin_checksum_applicability=COALESCE(source_payload->>'vin_checksum_applicability','UNVERIFIED'),
    vin_applicability_source=COALESCE(source_payload->>'vin_applicability_source','UNVERIFIED'),
    source_session_id=active_source.source_session_id
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  ELSE
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=NULL,vin_source='UNVERIFIED',
    vin_validation_status='UNVERIFIED',vin_checksum_status='UNVERIFIED',
    vin_validation_scope='unverified',vin_provenance='UNVERIFIED',
    vin_checksum_applicability='UNVERIFIED',vin_applicability_source='UNVERIFIED',
    source_session_id=NULL
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  END IF;
 END LOOP;
 RETURN CASE WHEN changed>0 THEN 'REVOKED' ELSE 'NOT_FOUND' END;
END $$;

     OR resolved_provenance IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
     OR NOT (
       (length(resolved_vin)=17
        AND left(resolved_vin,1) ~ '^[1-5]$'
        AND resolved_status='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
        AND resolved_checksum='PASS'
        AND resolved_scope='format-and-check-digit-only'
        AND resolved_applicability='AUTO'
        AND resolved_applicability_source='AUTO_NA_WMI')
       OR
       (resolved_status='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
        AND resolved_checksum='NOT_APPLICABLE'
        AND resolved_scope='format-only-checksum-not-applicable'
        AND (
          (length(resolved_vin)=17
           AND left(resolved_vin,1) !~ '^[1-5]$'
           AND resolved_applicability='AUTO'
           AND resolved_applicability_source='AUTO_NON_NA_WMI')
          OR
          (resolved_applicability='PRE_1981'
           AND resolved_applicability_source='OPERATOR_PRE_1981')
        ))
     ) THEN
   RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
  END IF;
  UPDATE faos.vehicles
     SET vin=NULL,vin_validation_status=resolved_status,
         vin_checksum_status=resolved_checksum,vin_validation_scope=resolved_scope,
         vin_provenance=resolved_provenance,
         vin_checksum_applicability=resolved_applicability,
         vin_applicability_source=resolved_applicability_source
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance',e.payload_json::jsonb->>'vin_checksum_applicability',
         e.payload_json::jsonb->>'vin_applicability_source'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance,
         resolved_applicability,resolved_applicability_source
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  IF FOUND THEN
   UPDATE faos.vehicles
      SET vin=NULL,
          vin_validation_status=COALESCE(resolved_status,'CAPTURE_GATE_VALIDATED'),
          vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
          vin_validation_scope=COALESCE(resolved_scope,'unverified'),
          vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED'),
          vin_checksum_applicability=COALESCE(resolved_applicability,'UNVERIFIED'),
          vin_applicability_source=COALESCE(resolved_applicability_source,'UNVERIFIED')
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  ELSE
   UPDATE faos.vehicles
      SET vin=NULL,vin_validation_status='UNVERIFIED',
          vin_checksum_status='UNVERIFIED',vin_validation_scope='unverified',
          vin_provenance='UNVERIFIED',vin_checksum_applicability='UNVERIFIED',
          vin_applicability_source='UNVERIFIED'
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  END IF;
 END IF;
 RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION faos.sync_vehicle_vin_from_capture_source() FROM PUBLIC;
GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.sync_vehicle_vin_from_capture_source() OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;

CREATE TRIGGER vehicle_identity_source_vin_sync
AFTER INSERT OR UPDATE OF source_status ON faos.vehicle_identity_sources
FOR EACH ROW EXECUTE FUNCTION faos.sync_vehicle_vin_from_capture_source();

-- The existing link/revoke procedures also update the VehicleRecord projection.
-- Replace their legacy CAPTURE_GATE_VALIDATED writes so they cannot overwrite
-- the validated VIN, checksum applicability, and provenance projection above.
CREATE OR REPLACE FUNCTION faos.link_collision_vehicle_from_capture(
 p_tenant uuid,p_collision uuid,p_claim uuid,p_requested_vehicle uuid,
 p_request uuid,p_relationship text,p_actor text,p_occurred timestamptz
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE capture_session text;
        consent_sequence bigint;
        consent_payload jsonb;
        vehicle_event faos.events%ROWTYPE;
        vehicle_payload jsonb;
        vin_digest text;
        resolved_vehicle uuid;
        existing_link faos.collision_vehicle_links%ROWTYPE;
        existing_source faos.vehicle_identity_sources%ROWTYPE;
        event_payload jsonb;
        event_result text;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_collision IS NULL OR p_claim IS NULL OR p_requested_vehicle IS NULL
 OR p_request IS NULL OR p_actor IS NULL OR length(trim(p_actor)) NOT BETWEEN 1 AND 128
 OR p_occurred IS NULL OR p_relationship IS NULL
 OR p_relationship NOT IN ('INVOLVED','INSURED','THIRD_PARTY','UNKNOWN') THEN
  RAISE EXCEPTION 'INVALID_COLLISION_VEHICLE_LINK';
 END IF;

 PERFORM 1 FROM faos.collision_lifecycle_records
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND created_by=p_actor
  FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_AUTHORITY_DENIED'; END IF;

 SELECT c.capture_session_id INTO capture_session
  FROM faos.collision_claim_links l
  JOIN faos.claim_cases c ON c.tenant_id=l.tenant_id AND c.claim_id=l.claim_id
  WHERE l.tenant_id=p_tenant AND l.collision_id=p_collision
    AND l.claim_id=p_claim AND c.created_by=p_actor
  FOR UPDATE OF l,c;
 IF capture_session IS NULL THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_CLAIM_LINK_REQUIRED';
 END IF;

 SELECT sequence,payload_json::jsonb INTO consent_sequence,consent_payload
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=capture_session
    AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF consent_sequence IS NULL OR consent_payload->>'accepted' IS DISTINCT FROM 'true'
    OR consent_payload->>'scope' IS DISTINCT FROM 'capture_review' THEN
  RAISE EXCEPTION 'ACTIVE_CAPTURE_CONSENT_REQUIRED';
 END IF;

 SELECT * INTO vehicle_event
  FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=capture_session
    AND kind='VEHICLE_RECORDED' AND sequence>consent_sequence
    AND actor=p_actor
  ORDER BY sequence DESC LIMIT 1;
 IF vehicle_event.event_id IS NULL THEN
  RAISE EXCEPTION 'CONSENTED_VEHICLE_REFERENCE_REQUIRED';
 END IF;
 vehicle_payload:=vehicle_event.payload_json::jsonb;
 IF vehicle_payload->>'recorded_by_role' NOT IN ('operator','supervisor') THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_SOURCE_INVALID';
 END IF;
 vin_digest:=vehicle_payload->>'vin_hmac_sha256';
 IF vin_digest IS NULL OR vin_digest !~ '^[0-9a-f]{64}$'
    OR vehicle_payload->>'vin' !~ '^[A-HJ-NPR-Z0-9]{5,17}$'
    OR vehicle_payload->>'vin_provenance' IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
    OR NOT (
      (vehicle_payload->>'vin_validation_status'='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
       AND vehicle_payload->>'vin_checksum_status'='PASS'
       AND vehicle_payload->>'vin_validation_scope'='format-and-check-digit-only'
       AND vehicle_payload->>'vin_checksum_applicability'='AUTO'
       AND vehicle_payload->>'vin_applicability_source'='AUTO_NA_WMI'
       AND length(vehicle_payload->>'vin')=17
       AND left(vehicle_payload->>'vin',1) ~ '^[1-5]$')
      OR
      (vehicle_payload->>'vin_validation_status'='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
       AND vehicle_payload->>'vin_checksum_status'='NOT_APPLICABLE'
       AND vehicle_payload->>'vin_validation_scope'='format-only-checksum-not-applicable'
       AND (
         (vehicle_payload->>'vin_checksum_applicability'='AUTO'
          AND vehicle_payload->>'vin_applicability_source'='AUTO_NON_NA_WMI'
          AND length(vehicle_payload->>'vin')=17
          AND left(vehicle_payload->>'vin',1) !~ '^[1-5]$')
         OR
         (vehicle_payload->>'vin_checksum_applicability'='PRE_1981'
          AND vehicle_payload->>'vin_applicability_source'='OPERATOR_PRE_1981')
       ))
    ) THEN
  RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
 END IF;

 SELECT * INTO existing_source FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=capture_session
  FOR UPDATE;
 IF FOUND THEN
  IF existing_source.source_status='ACTIVE'
     AND existing_source.vin_hmac_sha256=vin_digest
     AND existing_source.source_event_id=vehicle_event.event_id THEN
   resolved_vehicle:=existing_source.vehicle_id;
  ELSE
   RAISE EXCEPTION 'VEHICLE_IDENTITY_SOURCE_CONFLICT';
  END IF;
 ELSE
  SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
   WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
   FOR UPDATE;
  IF resolved_vehicle IS NULL THEN
   INSERT INTO faos.vehicles(
    tenant_id,vehicle_id,vin_hmac_sha256,vin_source,vin_validation_status,
    source_session_id,created_by
   ) VALUES(
    p_tenant,p_requested_vehicle,vin_digest,'CONSENTED_CAPTURE_SESSION',
    'CAPTURE_GATE_VALIDATED',capture_session,p_actor
   ) ON CONFLICT(tenant_id,vin_hmac_sha256)
     WHERE vin_hmac_sha256 IS NOT NULL DO NOTHING;
   SELECT vehicle_id INTO resolved_vehicle FROM faos.vehicles
    WHERE tenant_id=p_tenant AND vin_hmac_sha256=vin_digest
    FOR UPDATE;
   IF resolved_vehicle IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REGISTRY_READBACK_FAILED';
   END IF;
  END IF;
  INSERT INTO faos.vehicle_identity_sources(
   tenant_id,vehicle_id,source_session_id,source_event_id,owner_actor_id,vin_hmac_sha256
  ) VALUES(
   p_tenant,resolved_vehicle,capture_session,vehicle_event.event_id,
   consent_payload->>'owner_actor_id',vin_digest
  );
  UPDATE faos.vehicles SET
   vin=vehicle_payload->>'vin',
   vin_hmac_sha256=vin_digest,
   vin_source='CONSENTED_CAPTURE_SESSION',
   vin_validation_status=vehicle_payload->>'vin_validation_status',
   vin_checksum_status=vehicle_payload->>'vin_checksum_status',
   vin_validation_scope=vehicle_payload->>'vin_validation_scope',
   vin_provenance=vehicle_payload->>'vin_provenance',
   vin_checksum_applicability=vehicle_payload->>'vin_checksum_applicability',
   vin_applicability_source=vehicle_payload->>'vin_applicability_source',
   source_session_id=capture_session
   WHERE tenant_id=p_tenant AND vehicle_id=resolved_vehicle;
 END IF;

 SELECT * INTO existing_link FROM faos.collision_vehicle_links
  WHERE tenant_id=p_tenant AND collision_id=p_collision AND vehicle_id=resolved_vehicle
  FOR UPDATE;
 IF FOUND THEN
  IF existing_link.relationship IS DISTINCT FROM p_relationship THEN
   RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
  END IF;
  RETURN 'DUPLICATE';
 END IF;

 INSERT INTO faos.collision_vehicle_links(
  tenant_id,collision_id,vehicle_id,relationship,linked_by,
  request_id,source_session_id,source_event_id
 ) VALUES(
  p_tenant,p_collision,resolved_vehicle,p_relationship,p_actor,
  p_request,capture_session,vehicle_event.event_id
 );

 event_payload:=jsonb_build_object(
  'vehicle_id',resolved_vehicle,'claim_id',p_claim,
  'capture_session_id',capture_session,'source_event_id',vehicle_event.event_id,
  'relationship',p_relationship,'vin_source','CONSENTED_CAPTURE_SESSION',
  'vin_validation_status',vehicle_payload->>'vin_validation_status','schema_version','1.0'
 );
 SELECT faos.append_collision_event(
  p_tenant,p_collision,p_request,p_request::text,'collision_vehicle_linked',
  p_actor,p_occurred,event_payload,NULL,NULL
 ) INTO event_result;
 IF event_result IS DISTINCT FROM 'ACCEPTED' THEN
  RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_EVENT_FAILED';
 END IF;
 RETURN 'ACCEPTED';
EXCEPTION WHEN unique_violation THEN
 RAISE EXCEPTION 'COLLISION_VEHICLE_LINK_CONFLICT';
END $$;

CREATE OR REPLACE FUNCTION faos.revoke_collision_vehicle_source(
 p_tenant uuid,p_session text,p_owner text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE affected record;
        active_source faos.vehicle_identity_sources%ROWTYPE;
        source_payload jsonb;
        changed integer := 0;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF NOT EXISTS(
  SELECT 1 FROM faos.claim_cases
  WHERE tenant_id=p_tenant AND capture_session_id=p_session AND owner_actor_id=p_owner
 ) THEN
  RETURN 'NOT_FOUND';
 END IF;

 UPDATE faos.vehicle_identity_sources
  SET source_status='REVOKED',revoked_at=clock_timestamp(),vin_hmac_sha256=NULL
  WHERE tenant_id=p_tenant AND source_session_id=p_session
    AND owner_actor_id=p_owner AND source_status='ACTIVE';
 GET DIAGNOSTICS changed=ROW_COUNT;

 FOR affected IN
  SELECT DISTINCT vehicle_id FROM faos.vehicle_identity_sources
  WHERE tenant_id=p_tenant AND source_session_id=p_session
 LOOP
  SELECT * INTO active_source FROM faos.vehicle_identity_sources
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id
     AND source_status='ACTIVE' AND vin_hmac_sha256 IS NOT NULL
   ORDER BY recorded_at DESC LIMIT 1;
  IF FOUND THEN
   SELECT payload_json::jsonb INTO source_payload FROM faos.events
    WHERE tenant_id=p_tenant AND session_id=active_source.source_session_id
      AND event_id=active_source.source_event_id AND kind='VEHICLE_RECORDED';
   IF source_payload IS NULL THEN
    RAISE EXCEPTION 'VEHICLE_REFERENCE_INTEGRITY_INVALID';
   END IF;
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=active_source.vin_hmac_sha256,
    vin_source='CONSENTED_CAPTURE_SESSION',
    vin_validation_status=COALESCE(source_payload->>'vin_validation_status','CAPTURE_GATE_VALIDATED'),
    vin_checksum_status=COALESCE(source_payload->>'vin_checksum_status','UNVERIFIED'),
    vin_validation_scope=COALESCE(source_payload->>'vin_validation_scope','unverified'),
    vin_provenance=COALESCE(source_payload->>'vin_provenance','UNVERIFIED'),
    vin_checksum_applicability=COALESCE(source_payload->>'vin_checksum_applicability','UNVERIFIED'),
    vin_applicability_source=COALESCE(source_payload->>'vin_applicability_source','UNVERIFIED'),
    source_session_id=active_source.source_session_id
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  ELSE
   UPDATE faos.vehicles SET
    vin=NULL,vin_hmac_sha256=NULL,vin_source='UNVERIFIED',
    vin_validation_status='UNVERIFIED',vin_checksum_status='UNVERIFIED',
    vin_validation_scope='unverified',vin_provenance='UNVERIFIED',
    vin_checksum_applicability='UNVERIFIED',vin_applicability_source='UNVERIFIED',
    source_session_id=NULL
   WHERE tenant_id=p_tenant AND vehicle_id=affected.vehicle_id;
  END IF;
 END LOOP;
 RETURN CASE WHEN changed>0 THEN 'REVOKED' ELSE 'NOT_FOUND' END;
END $$;
