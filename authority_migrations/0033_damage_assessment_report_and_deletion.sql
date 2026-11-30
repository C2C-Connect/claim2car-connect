-- Add durable damage-assessment report events and include report carriers in consent withdrawal.
ALTER TABLE faos.events DROP CONSTRAINT events_kind_check;
ALTER TABLE faos.events ADD CONSTRAINT events_kind_check CHECK(kind IN (
 'SESSION_CREATED','CONSENT_RECORDED','VEHICLE_RECORDED',
 'ARTIFACT_REGISTERED','QUALITY_RECORDED','MANIFEST_SEALED',
 'REVIEW_RECORDED','SESSION_ABORTED',
 'INCIDENT_INTAKE_CONSENT_RECORDED','INCIDENT_INTAKE_RECORDED',
 'VEHICLE_DECODE_CONSENT_RECORDED','VEHICLE_PROFILE_DECODED',
 'CAPTURE_EXCEPTION_RECORDED','CAPTURE_EXCEPTION_RESOLVED',
 'CAPTURE_SESSION_PAUSED','CAPTURE_SESSION_RESUMED',
 'DAMAGE_ASSESSMENT_REPORT_GENERATED','ARTIFACT_INTEGRITY_FAILURE_RECORDED'
));

CREATE OR REPLACE FUNCTION faos.enqueue_original_artifact_deletions(
 p_tenant uuid,p_session text,p_owner text,p_withdrawal_event_id text
) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE withdrawal faos.events%ROWTYPE;
        latest faos.events%ROWTYPE;
        artifact record;
        inserted integer;
        total_inserted integer := 0;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_session IS NULL OR p_owner IS NULL OR length(trim(p_owner)) NOT BETWEEN 1 AND 128
 OR p_withdrawal_event_id IS NULL OR length(trim(p_withdrawal_event_id)) NOT BETWEEN 1 AND 256 THEN
  RAISE EXCEPTION 'INVALID_ARTIFACT_DELETION_REQUEST';
 END IF;

 SELECT * INTO withdrawal FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session
    AND event_id=p_withdrawal_event_id AND kind='CONSENT_RECORDED';
 IF NOT FOUND OR withdrawal.actor IS DISTINCT FROM p_owner
 OR withdrawal.payload_json::jsonb->>'owner_actor_id' IS DISTINCT FROM p_owner
 OR withdrawal.payload_json::jsonb->>'accepted' IS DISTINCT FROM 'false' THEN
  RAISE EXCEPTION 'CONSENT_WITHDRAWAL_EVENT_REQUIRED';
 END IF;
 SELECT * INTO latest FROM faos.events
  WHERE tenant_id=p_tenant AND session_id=p_session AND kind='CONSENT_RECORDED'
  ORDER BY sequence DESC LIMIT 1;
 IF NOT FOUND OR latest.actor IS DISTINCT FROM p_owner
 OR latest.payload_json::jsonb->>'owner_actor_id' IS DISTINCT FROM p_owner
 OR latest.payload_json::jsonb->>'accepted' IS DISTINCT FROM 'false' THEN
  RAISE EXCEPTION 'ACTIVE_OWNER_WITHDRAWAL_REQUIRED';
 END IF;

 IF EXISTS (
  SELECT 1 FROM faos.events e
  CROSS JOIN LATERAL jsonb_array_elements_text(
    CASE WHEN e.kind='DAMAGE_ASSESSMENT_REPORT_GENERATED' THEN
      jsonb_build_array(e.payload_json::jsonb->>'report_artifact_id',
                        e.payload_json::jsonb->>'report_json_artifact_id')
    ELSE jsonb_build_array(e.payload_json::jsonb->>'artifact_id') END
  ) AS ids(artifact_id)
  WHERE e.tenant_id=p_tenant AND e.session_id=p_session
    AND e.kind IN ('ARTIFACT_REGISTERED','DAMAGE_ASSESSMENT_REPORT_GENERATED')
    AND COALESCE(ids.artifact_id,'') !~
      '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}
 LOOP
  INSERT INTO faos.original_artifact_deletion_outbox(
   tenant_id,session_id,artifact_id,withdrawal_event_id,requested_by
  ) VALUES(p_tenant,p_session,artifact.artifact_id::uuid,p_withdrawal_event_id,p_owner)
  ON CONFLICT(tenant_id,session_id,artifact_id) DO NOTHING;
  GET DIAGNOSTICS inserted=ROW_COUNT;
  total_inserted := total_inserted + inserted;
 END LOOP;
 RETURN total_inserted;
END $$;

 ) THEN
  RAISE EXCEPTION 'INVALID_REGISTERED_ARTIFACT_ID';
 END IF;

 FOR artifact IN
  SELECT DISTINCT registered.artifact_id
  FROM (
    SELECT e.payload_json::jsonb->>'artifact_id' AS artifact_id
    FROM faos.events e
    WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.kind='ARTIFACT_REGISTERED'
    UNION ALL
    SELECT e.payload_json::jsonb->>'report_artifact_id'
    FROM faos.events e
    WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.kind='DAMAGE_ASSESSMENT_REPORT_GENERATED'
    UNION ALL
    SELECT e.payload_json::jsonb->>'report_json_artifact_id'
    FROM faos.events e
    WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.kind='DAMAGE_ASSESSMENT_REPORT_GENERATED'
  ) AS registered
  WHERE registered.artifact_id IS NOT NULL
  ORDER BY registered.artifact_id
 LOOP
  INSERT INTO faos.original_artifact_deletion_outbox(
   tenant_id,session_id,artifact_id,withdrawal_event_id,requested_by
  ) VALUES(p_tenant,p_session,artifact.artifact_id::uuid,p_withdrawal_event_id,p_owner)
  ON CONFLICT(tenant_id,session_id,artifact_id) DO NOTHING;
  GET DIAGNOSTICS inserted=ROW_COUNT;
  total_inserted := total_inserted + inserted;
 END LOOP;
 RETURN total_inserted;
END $$;

