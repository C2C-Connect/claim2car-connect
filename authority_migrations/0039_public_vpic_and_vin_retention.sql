-- M1: public NHTSA vPIC manufacturer-specification lookup does not require
-- a separate owner consent. Capture authorization and the session-bound,
-- ISO-3779-validated VIN remain mandatory for incident persistence.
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
    OR p_status NOT IN ('DECODED','PARTIAL','ERROR')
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

-- Keep the validated VIN and exact validation scope on the canonical
-- tenant-scoped VehicleRecord. The append-only VEHICLE_RECORDED event is the
-- provenance source; the current projection is reconciled on source withdrawal.
ALTER TABLE faos.vehicles DROP CONSTRAINT vehicles_vin_check;
ALTER TABLE faos.vehicles ADD CONSTRAINT vehicles_vin_check
 CHECK(vin IS NULL OR vin ~ '^[A-HJ-NPR-Z0-9]{5,17}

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
  IF resolved_vin !~ '^[A-HJ-NPR-Z0-9]{5,17}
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
  UPDATE faos.vehicles
     SET vin=resolved_vin,
         vin_validation_status=COALESCE(resolved_status,'UNVERIFIED'),
         vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
         vin_validation_scope=COALESCE(resolved_scope,'unverified'),
         vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED')
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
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
);
ALTER TABLE faos.vehicles DROP CONSTRAINT vehicles_vin_validation_status_check;
ALTER TABLE faos.vehicles ADD CONSTRAINT vehicles_vin_validation_status_check
 CHECK(vin_validation_status IN ('UNVERIFIED','CAPTURE_GATE_VALIDATED','ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED','FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'));
ALTER TABLE faos.vehicles
 ADD COLUMN vin_checksum_status text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_status IN ('UNVERIFIED','PASS','NOT_APPLICABLE')),
 ADD COLUMN vin_validation_scope text NOT NULL DEFAULT 'unverified'
   CHECK(vin_validation_scope IN ('unverified','format-and-check-digit-only','format-only-checksum-not-applicable')),
 ADD COLUMN vin_provenance text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_provenance IN ('UNVERIFIED','OPERATOR_CAPTURE_ENTRY')),
 ADD COLUMN vin_checksum_applicability text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_applicability IN ('UNVERIFIED','AUTO','PRE_1981')),
 ADD COLUMN vin_applicability_source text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_applicability_source IN ('UNVERIFIED','AUTO_NA_WMI','AUTO_NON_NA_WMI','OPERATOR_PRE_1981'));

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
BEGIN
 IF TG_OP='INSERT' AND NEW.source_status='ACTIVE' THEN
  SELECT payload_json::jsonb INTO source_payload
    FROM faos.events
   WHERE tenant_id=NEW.tenant_id AND session_id=NEW.source_session_id
     AND event_id=NEW.source_event_id AND kind='VEHICLE_RECORDED';
  resolved_vin:=source_payload->>'vin';
  IF resolved_vin IS NOT NULL THEN
   resolved_status:=source_payload->>'vin_validation_status';
   resolved_checksum:=source_payload->>'vin_checksum_status';
   resolved_scope:=source_payload->>'vin_validation_scope';
   resolved_provenance:=source_payload->>'vin_provenance';
   IF resolved_vin !~ '^[A-HJ-NPR-Z0-9]{17}$'
      OR resolved_status IS DISTINCT FROM 'ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
      OR resolved_checksum IS DISTINCT FROM 'PASS'
      OR resolved_scope IS DISTINCT FROM 'format-and-check-digit-only'
      OR resolved_provenance IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY' THEN
    RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
   END IF;
   UPDATE faos.vehicles
      SET vin=resolved_vin,vin_validation_status=resolved_status,
          vin_checksum_status=resolved_checksum,vin_validation_scope=resolved_scope,
          vin_provenance=resolved_provenance
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  END IF;
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  UPDATE faos.vehicles
     SET vin=resolved_vin,
         vin_validation_status=COALESCE(resolved_status,'UNVERIFIED'),
         vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
         vin_validation_scope=COALESCE(resolved_scope,'unverified'),
         vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED')
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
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

     OR resolved_provenance IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY'
     OR NOT (
       (resolved_status='ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
        AND resolved_checksum='PASS'
        AND resolved_scope='format-and-check-digit-only'
        AND resolved_applicability='AUTO'
        AND resolved_applicability_source='AUTO_NA_WMI'
        AND left(resolved_vin,1) ~ '^[1-5]
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  UPDATE faos.vehicles
     SET vin=resolved_vin,
         vin_validation_status=COALESCE(resolved_status,'UNVERIFIED'),
         vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
         vin_validation_scope=COALESCE(resolved_scope,'unverified'),
         vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED')
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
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
);
ALTER TABLE faos.vehicles DROP CONSTRAINT vehicles_vin_validation_status_check;
ALTER TABLE faos.vehicles ADD CONSTRAINT vehicles_vin_validation_status_check
 CHECK(vin_validation_status IN ('UNVERIFIED','CAPTURE_GATE_VALIDATED','ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED','FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'));
ALTER TABLE faos.vehicles
 ADD COLUMN vin_checksum_status text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_status IN ('UNVERIFIED','PASS','NOT_APPLICABLE')),
 ADD COLUMN vin_validation_scope text NOT NULL DEFAULT 'unverified'
   CHECK(vin_validation_scope IN ('unverified','format-and-check-digit-only','format-only-checksum-not-applicable')),
 ADD COLUMN vin_provenance text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_provenance IN ('UNVERIFIED','OPERATOR_CAPTURE_ENTRY')),
 ADD COLUMN vin_checksum_applicability text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_applicability IN ('UNVERIFIED','AUTO','PRE_1981')),
 ADD COLUMN vin_applicability_source text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_applicability_source IN ('UNVERIFIED','AUTO_NA_WMI','AUTO_NON_NA_WMI','OPERATOR_PRE_1981'));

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
BEGIN
 IF TG_OP='INSERT' AND NEW.source_status='ACTIVE' THEN
  SELECT payload_json::jsonb INTO source_payload
    FROM faos.events
   WHERE tenant_id=NEW.tenant_id AND session_id=NEW.source_session_id
     AND event_id=NEW.source_event_id AND kind='VEHICLE_RECORDED';
  resolved_vin:=source_payload->>'vin';
  IF resolved_vin IS NOT NULL THEN
   resolved_status:=source_payload->>'vin_validation_status';
   resolved_checksum:=source_payload->>'vin_checksum_status';
   resolved_scope:=source_payload->>'vin_validation_scope';
   resolved_provenance:=source_payload->>'vin_provenance';
   IF resolved_vin !~ '^[A-HJ-NPR-Z0-9]{17}$'
      OR resolved_status IS DISTINCT FROM 'ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
      OR resolved_checksum IS DISTINCT FROM 'PASS'
      OR resolved_scope IS DISTINCT FROM 'format-and-check-digit-only'
      OR resolved_provenance IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY' THEN
    RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
   END IF;
   UPDATE faos.vehicles
      SET vin=resolved_vin,vin_validation_status=resolved_status,
          vin_checksum_status=resolved_checksum,vin_validation_scope=resolved_scope,
          vin_provenance=resolved_provenance
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  END IF;
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  UPDATE faos.vehicles
     SET vin=resolved_vin,
         vin_validation_status=COALESCE(resolved_status,'UNVERIFIED'),
         vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
         vin_validation_scope=COALESCE(resolved_scope,'unverified'),
         vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED')
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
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
)
       OR
       (resolved_status='FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'
        AND resolved_checksum='NOT_APPLICABLE'
        AND resolved_scope='format-only-checksum-not-applicable'
        AND (
          (resolved_applicability='AUTO' AND resolved_applicability_source='AUTO_NON_NA_WMI'
           AND (length(resolved_vin)<17 OR left(resolved_vin,1) !~ '^[1-5]
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  UPDATE faos.vehicles
     SET vin=resolved_vin,
         vin_validation_status=COALESCE(resolved_status,'UNVERIFIED'),
         vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
         vin_validation_scope=COALESCE(resolved_scope,'unverified'),
         vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED')
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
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
);
ALTER TABLE faos.vehicles DROP CONSTRAINT vehicles_vin_validation_status_check;
ALTER TABLE faos.vehicles ADD CONSTRAINT vehicles_vin_validation_status_check
 CHECK(vin_validation_status IN ('UNVERIFIED','CAPTURE_GATE_VALIDATED','ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED','FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'));
ALTER TABLE faos.vehicles
 ADD COLUMN vin_checksum_status text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_status IN ('UNVERIFIED','PASS','NOT_APPLICABLE')),
 ADD COLUMN vin_validation_scope text NOT NULL DEFAULT 'unverified'
   CHECK(vin_validation_scope IN ('unverified','format-and-check-digit-only','format-only-checksum-not-applicable')),
 ADD COLUMN vin_provenance text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_provenance IN ('UNVERIFIED','OPERATOR_CAPTURE_ENTRY')),
 ADD COLUMN vin_checksum_applicability text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_applicability IN ('UNVERIFIED','AUTO','PRE_1981')),
 ADD COLUMN vin_applicability_source text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_applicability_source IN ('UNVERIFIED','AUTO_NA_WMI','AUTO_NON_NA_WMI','OPERATOR_PRE_1981'));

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
BEGIN
 IF TG_OP='INSERT' AND NEW.source_status='ACTIVE' THEN
  SELECT payload_json::jsonb INTO source_payload
    FROM faos.events
   WHERE tenant_id=NEW.tenant_id AND session_id=NEW.source_session_id
     AND event_id=NEW.source_event_id AND kind='VEHICLE_RECORDED';
  resolved_vin:=source_payload->>'vin';
  IF resolved_vin IS NOT NULL THEN
   resolved_status:=source_payload->>'vin_validation_status';
   resolved_checksum:=source_payload->>'vin_checksum_status';
   resolved_scope:=source_payload->>'vin_validation_scope';
   resolved_provenance:=source_payload->>'vin_provenance';
   IF resolved_vin !~ '^[A-HJ-NPR-Z0-9]{17}$'
      OR resolved_status IS DISTINCT FROM 'ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
      OR resolved_checksum IS DISTINCT FROM 'PASS'
      OR resolved_scope IS DISTINCT FROM 'format-and-check-digit-only'
      OR resolved_provenance IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY' THEN
    RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
   END IF;
   UPDATE faos.vehicles
      SET vin=resolved_vin,vin_validation_status=resolved_status,
          vin_checksum_status=resolved_checksum,vin_validation_scope=resolved_scope,
          vin_provenance=resolved_provenance
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  END IF;
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  UPDATE faos.vehicles
     SET vin=resolved_vin,
         vin_validation_status=COALESCE(resolved_status,'UNVERIFIED'),
         vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
         vin_validation_scope=COALESCE(resolved_scope,'unverified'),
         vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED')
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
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
))
          OR
          (resolved_applicability='PRE_1981' AND resolved_applicability_source='OPERATOR_PRE_1981')
        ))
     ) THEN
   RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
  END IF;
  UPDATE faos.vehicles
     SET vin=resolved_vin,vin_validation_status=resolved_status,
         vin_checksum_status=resolved_checksum,vin_validation_scope=resolved_scope,
         vin_provenance=resolved_provenance,
         vin_checksum_applicability=resolved_applicability,
         vin_applicability_source=resolved_applicability_source
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  UPDATE faos.vehicles
     SET vin=resolved_vin,
         vin_validation_status=COALESCE(resolved_status,'UNVERIFIED'),
         vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
         vin_validation_scope=COALESCE(resolved_scope,'unverified'),
         vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED')
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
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
);
ALTER TABLE faos.vehicles DROP CONSTRAINT vehicles_vin_validation_status_check;
ALTER TABLE faos.vehicles ADD CONSTRAINT vehicles_vin_validation_status_check
 CHECK(vin_validation_status IN ('UNVERIFIED','CAPTURE_GATE_VALIDATED','ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED','FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE'));
ALTER TABLE faos.vehicles
 ADD COLUMN vin_checksum_status text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_status IN ('UNVERIFIED','PASS','NOT_APPLICABLE')),
 ADD COLUMN vin_validation_scope text NOT NULL DEFAULT 'unverified'
   CHECK(vin_validation_scope IN ('unverified','format-and-check-digit-only','format-only-checksum-not-applicable')),
 ADD COLUMN vin_provenance text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_provenance IN ('UNVERIFIED','OPERATOR_CAPTURE_ENTRY')),
 ADD COLUMN vin_checksum_applicability text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_checksum_applicability IN ('UNVERIFIED','AUTO','PRE_1981')),
 ADD COLUMN vin_applicability_source text NOT NULL DEFAULT 'UNVERIFIED'
   CHECK(vin_applicability_source IN ('UNVERIFIED','AUTO_NA_WMI','AUTO_NON_NA_WMI','OPERATOR_PRE_1981'));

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
BEGIN
 IF TG_OP='INSERT' AND NEW.source_status='ACTIVE' THEN
  SELECT payload_json::jsonb INTO source_payload
    FROM faos.events
   WHERE tenant_id=NEW.tenant_id AND session_id=NEW.source_session_id
     AND event_id=NEW.source_event_id AND kind='VEHICLE_RECORDED';
  resolved_vin:=source_payload->>'vin';
  IF resolved_vin IS NOT NULL THEN
   resolved_status:=source_payload->>'vin_validation_status';
   resolved_checksum:=source_payload->>'vin_checksum_status';
   resolved_scope:=source_payload->>'vin_validation_scope';
   resolved_provenance:=source_payload->>'vin_provenance';
   IF resolved_vin !~ '^[A-HJ-NPR-Z0-9]{17}$'
      OR resolved_status IS DISTINCT FROM 'ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED'
      OR resolved_checksum IS DISTINCT FROM 'PASS'
      OR resolved_scope IS DISTINCT FROM 'format-and-check-digit-only'
      OR resolved_provenance IS DISTINCT FROM 'OPERATOR_CAPTURE_ENTRY' THEN
    RAISE EXCEPTION 'CAPTURE_VIN_PROVENANCE_INVALID';
   END IF;
   UPDATE faos.vehicles
      SET vin=resolved_vin,vin_validation_status=resolved_status,
          vin_checksum_status=resolved_checksum,vin_validation_scope=resolved_scope,
          vin_provenance=resolved_provenance
    WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
  END IF;
 ELSIF TG_OP='UPDATE' AND OLD.source_status='ACTIVE' AND NEW.source_status='REVOKED' THEN
  SELECT e.payload_json::jsonb->>'vin',e.payload_json::jsonb->>'vin_validation_status',
         e.payload_json::jsonb->>'vin_checksum_status',e.payload_json::jsonb->>'vin_validation_scope',
         e.payload_json::jsonb->>'vin_provenance'
    INTO resolved_vin,resolved_status,resolved_checksum,resolved_scope,resolved_provenance
    FROM faos.vehicle_identity_sources s
    JOIN faos.events e ON e.tenant_id=s.tenant_id AND e.session_id=s.source_session_id
       AND e.event_id=s.source_event_id AND e.kind='VEHICLE_RECORDED'
   WHERE s.tenant_id=NEW.tenant_id AND s.vehicle_id=NEW.vehicle_id
     AND s.source_status='ACTIVE' AND s.vin_hmac_sha256 IS NOT NULL
   ORDER BY s.recorded_at DESC LIMIT 1;
  UPDATE faos.vehicles
     SET vin=resolved_vin,
         vin_validation_status=COALESCE(resolved_status,'UNVERIFIED'),
         vin_checksum_status=COALESCE(resolved_checksum,'UNVERIFIED'),
         vin_validation_scope=COALESCE(resolved_scope,'unverified'),
         vin_provenance=COALESCE(resolved_provenance,'UNVERIFIED')
   WHERE tenant_id=NEW.tenant_id AND vehicle_id=NEW.vehicle_id;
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
