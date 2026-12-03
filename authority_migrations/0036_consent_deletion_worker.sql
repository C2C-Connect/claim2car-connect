-- Durable, tenant-scoped retry leases for consent-withdrawal artifact deletion.
-- The worker receives only narrowly scoped SECURITY DEFINER functions; it has no
-- direct table access and no BYPASSRLS privilege.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='faos_deletion_worker') THEN
    RAISE EXCEPTION 'DELETION_WORKER_ROLE_MISSING';
  END IF;
END
$$;

ALTER TABLE faos.original_artifact_deletion_outbox
  ADD COLUMN next_attempt_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
  ADD COLUMN lease_token uuid,
  ADD COLUMN lease_expires_at timestamptz,
  ADD COLUMN attention_required_at timestamptz,
  ADD COLUMN updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
  ADD CONSTRAINT original_artifact_deletion_lease_pair_check
    CHECK ((lease_token IS NULL) = (lease_expires_at IS NULL));

CREATE INDEX original_artifact_deletion_outbox_due_idx
  ON faos.original_artifact_deletion_outbox
     (tenant_id, next_attempt_at, requested_at, session_id, artifact_id)
  WHERE status='PENDING';

ALTER TABLE faos.events DROP CONSTRAINT events_kind_check;
ALTER TABLE faos.events ADD CONSTRAINT events_kind_check CHECK(kind IN (
 'SESSION_CREATED','CONSENT_RECORDED','VEHICLE_RECORDED',
 'ARTIFACT_REGISTERED','QUALITY_RECORDED','MANIFEST_SEALED',
 'REVIEW_RECORDED','SESSION_ABORTED',
 'INCIDENT_INTAKE_CONSENT_RECORDED','INCIDENT_INTAKE_RECORDED',
 'VEHICLE_DECODE_CONSENT_RECORDED','VEHICLE_PROFILE_DECODED',
 'CAPTURE_EXCEPTION_RECORDED','CAPTURE_EXCEPTION_RESOLVED',
 'CAPTURE_SESSION_PAUSED','CAPTURE_SESSION_RESUMED',
 'DAMAGE_ASSESSMENT_REPORT_GENERATED','ARTIFACT_INTEGRITY_FAILURE_RECORDED',
 'CONSENT_INACTIVE_QUEUE_PURGE_REPORTED',
 'CONSENT_ARTIFACT_DELETION_ATTEMPT_RECORDED',
 'CONSENT_ARTIFACT_DELETION_COMPLETED',
 'CONSENT_ARTIFACT_DELETION_RETRY_SCHEDULED',
 'CONSENT_ARTIFACT_DELETION_ATTENTION_REQUIRED'
));

GRANT USAGE ON SCHEMA faos TO faos_deletion_worker;
GRANT SELECT,REFERENCES ON faos.events TO faos_deletion_worker;
CREATE POLICY deletion_worker_event_read ON faos.events
  FOR SELECT TO faos_deletion_worker
  USING (tenant_id=faos.tenant_id());
GRANT SELECT,INSERT,REFERENCES ON faos.events TO faos_writer;
DO $worker_grant$ BEGIN EXECUTE format('GRANT CONNECT ON DATABASE %I TO faos_deletion_worker',current_database()); END $worker_grant$;
GRANT EXECUTE ON FUNCTION faos.tenant_id() TO faos_deletion_worker;

CREATE OR REPLACE FUNCTION faos.claim_original_artifact_deletions_for_owner(
  p_tenant uuid,
  p_session text,
  p_owner text,
  p_limit integer DEFAULT 100,
  p_lease_seconds integer DEFAULT 180
)
RETURNS TABLE(artifact_id uuid, attempt_count integer, lease_token uuid, lease_expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,public,pg_temp
AS $function$
DECLARE
  v_actor text;
  v_payload text;
BEGIN
  IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
    RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
  END IF;
  IF NOT pg_has_role(session_user,'faos_app','MEMBER') THEN
    RAISE EXCEPTION 'OWNER_DELETION_CALLER_REQUIRED';
  END IF;
  IF p_session IS NULL OR btrim(p_session)='' OR p_owner IS NULL OR btrim(p_owner)=''
     OR p_limit IS NULL OR p_limit<1 OR p_limit>100
     OR p_lease_seconds IS NULL OR p_lease_seconds<30 OR p_lease_seconds>3600 THEN
    RAISE EXCEPTION 'INVALID_DELETION_CLAIM';
  END IF;

  PERFORM 1 FROM faos.sessions
   WHERE tenant_id=p_tenant AND session_id=p_session
   FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'SESSION_NOT_FOUND'; END IF;

  SELECT e.actor,e.payload_json INTO v_actor,v_payload
    FROM faos.events e
   WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.kind='CONSENT_RECORDED'
   ORDER BY e.sequence DESC LIMIT 1;
  IF NOT FOUND OR v_actor IS DISTINCT FROM p_owner
     OR (v_payload::jsonb->>'accepted') IS DISTINCT FROM 'false' THEN
    RAISE EXCEPTION 'CONSENT_NOT_INACTIVE';
  END IF;

  RETURN QUERY
  WITH candidates AS (
    SELECT d.ctid
      FROM faos.original_artifact_deletion_outbox d
     WHERE d.tenant_id=p_tenant
       AND d.session_id=p_session
       AND d.requested_by=p_owner
       AND d.status='PENDING'
       -- Explicit owner retry may bypass background backoff, but never an active lease.
       AND (d.lease_expires_at IS NULL OR d.lease_expires_at<=clock_timestamp())
       AND EXISTS (
         SELECT 1 FROM faos.events w
          WHERE w.tenant_id=d.tenant_id AND w.session_id=d.session_id
            AND w.event_id=d.withdrawal_event_id AND w.kind='CONSENT_RECORDED'
            AND w.actor=p_owner AND (w.payload_json::jsonb->>'accepted')='false'
       )
     ORDER BY d.next_attempt_at,d.requested_at,d.artifact_id
     LIMIT p_limit
     FOR UPDATE SKIP LOCKED
  )
  UPDATE faos.original_artifact_deletion_outbox d
     SET lease_token=gen_random_uuid(),
         lease_expires_at=clock_timestamp()+make_interval(secs=>p_lease_seconds),
         attempt_count=d.attempt_count+1,
         last_attempt_at=clock_timestamp(),
         updated_at=clock_timestamp()
    FROM candidates c
   WHERE d.ctid=c.ctid
  RETURNING d.artifact_id,d.attempt_count,d.lease_token,d.lease_expires_at;
END
$function$;

CREATE OR REPLACE FUNCTION faos.claim_pending_original_artifact_deletions_for_worker(
  p_tenant uuid,
  p_limit integer DEFAULT 25,
  p_lease_seconds integer DEFAULT 300
)
RETURNS TABLE(session_id text, artifact_id uuid, requested_by text, withdrawal_event_id text,
              attempt_count integer, lease_token uuid, lease_expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,public,pg_temp
AS $function$
DECLARE
  v_session text;
  v_claimed integer := 0;
  v_rows integer := 0;
  v_remaining integer;
  v_error_context text;
  v_error_state text;
BEGIN
  IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
    RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
  END IF;
  IF NOT pg_has_role(session_user,'faos_deletion_worker','MEMBER') THEN
    RAISE EXCEPTION 'DELETION_WORKER_ROLE_REQUIRED';
  END IF;
  IF current_user <> 'faos_writer'
     OR NOT has_schema_privilege(current_user,'faos','USAGE')
     OR NOT has_table_privilege(current_user,'faos.events','SELECT')
     OR NOT has_table_privilege(current_user,'faos.events','REFERENCES')
     OR NOT has_table_privilege(current_user,'faos.original_artifact_deletion_outbox','SELECT')
     OR NOT has_table_privilege(current_user,'faos.original_artifact_deletion_outbox','UPDATE') THEN
    RAISE EXCEPTION 'DELETION_WORKER_DEFINER_CONTEXT_INVALID';
  END IF;
  IF p_limit IS NULL OR p_limit<1 OR p_limit>100
     OR p_lease_seconds IS NULL OR p_lease_seconds<30 OR p_lease_seconds>3600 THEN
    RAISE EXCEPTION 'INVALID_DELETION_CLAIM';
  END IF;

  -- Lock each session before its outbox rows, matching the owner and completion
  -- paths and avoiding an inverse lock order during consent withdrawal.
  FOR v_session IN
    SELECT d.session_id
      FROM faos.original_artifact_deletion_outbox d
      JOIN LATERAL (
        SELECT e.actor,e.payload_json
          FROM faos.events e
         WHERE e.tenant_id=d.tenant_id AND e.session_id=d.session_id
           AND e.kind='CONSENT_RECORDED'
         ORDER BY e.sequence DESC LIMIT 1
      ) latest_consent ON true
     WHERE d.tenant_id=p_tenant
       AND d.status='PENDING'
       AND d.next_attempt_at<=clock_timestamp()
       AND (d.lease_expires_at IS NULL OR d.lease_expires_at<=clock_timestamp())
       AND latest_consent.actor=d.requested_by
       AND (latest_consent.payload_json::jsonb->>'accepted')='false'
       AND EXISTS (
         SELECT 1 FROM faos.events w
          WHERE w.tenant_id=d.tenant_id AND w.session_id=d.session_id
            AND w.event_id=d.withdrawal_event_id AND w.kind='CONSENT_RECORDED'
            AND w.actor=d.requested_by AND (w.payload_json::jsonb->>'accepted')='false'
       )
     GROUP BY d.session_id
     ORDER BY min(d.next_attempt_at),d.session_id
     LIMIT p_limit
  LOOP
    EXIT WHEN v_claimed>=p_limit;
    PERFORM 1 FROM faos.sessions s
     WHERE s.tenant_id=p_tenant AND s.session_id=v_session
     FOR UPDATE SKIP LOCKED;
    IF NOT FOUND THEN
      CONTINUE;
    END IF;

    v_remaining := p_limit-v_claimed;
    BEGIN
      RETURN QUERY
      WITH candidates AS (
      SELECT d.ctid
        FROM faos.original_artifact_deletion_outbox d
        JOIN LATERAL (
          SELECT e.actor,e.payload_json
            FROM faos.events e
           WHERE e.tenant_id=d.tenant_id AND e.session_id=d.session_id
             AND e.kind='CONSENT_RECORDED'
           ORDER BY e.sequence DESC LIMIT 1
        ) latest_consent ON true
       WHERE d.tenant_id=p_tenant
         AND d.session_id=v_session
         AND d.status='PENDING'
         AND d.next_attempt_at<=clock_timestamp()
         AND (d.lease_expires_at IS NULL OR d.lease_expires_at<=clock_timestamp())
         AND latest_consent.actor=d.requested_by
         AND (latest_consent.payload_json::jsonb->>'accepted')='false'
         AND EXISTS (
           SELECT 1 FROM faos.events w
            WHERE w.tenant_id=d.tenant_id AND w.session_id=d.session_id
              AND w.event_id=d.withdrawal_event_id AND w.kind='CONSENT_RECORDED'
              AND w.actor=d.requested_by AND (w.payload_json::jsonb->>'accepted')='false'
         )
       ORDER BY d.next_attempt_at,d.requested_at,d.artifact_id
       LIMIT v_remaining
       FOR UPDATE SKIP LOCKED
    )
    UPDATE faos.original_artifact_deletion_outbox d
       SET lease_token=gen_random_uuid(),
           lease_expires_at=clock_timestamp()+make_interval(secs=>p_lease_seconds),
           attempt_count=d.attempt_count+1,
           last_attempt_at=clock_timestamp(),
           updated_at=clock_timestamp()
      FROM candidates c
     WHERE d.ctid=c.ctid
      RETURNING d.session_id,d.artifact_id,d.requested_by,d.withdrawal_event_id,
                d.attempt_count,d.lease_token,d.lease_expires_at;
    EXCEPTION WHEN insufficient_privilege THEN
      GET STACKED DIAGNOSTICS
        v_error_context = PG_EXCEPTION_CONTEXT,
        v_error_state = RETURNED_SQLSTATE;
      RAISE EXCEPTION
        'DELETION_WORKER_CLAIM_ACCESS_FAILURE: current_user=%,session_user=%,events_select=%,events_references=%,state=%,detail=%,context=%',
        current_user,session_user,
        has_table_privilege(current_user,'faos.events','SELECT'),
        has_table_privilege(current_user,'faos.events','REFERENCES'),
        v_error_state,SQLERRM,v_error_context;
    END;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    v_claimed := v_claimed+v_rows;
  END LOOP;
END
$function$;

CREATE OR REPLACE FUNCTION faos.complete_original_artifact_deletion_attempt(
  p_tenant uuid,
  p_session text,
  p_artifact uuid,
  p_lease_token uuid,
  p_outcome text,
  p_error_code text DEFAULT NULL
)
RETURNS TABLE(status text,next_attempt_at timestamptz,attention_required boolean)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,public,pg_temp
AS $function$
DECLARE
  v_job faos.original_artifact_deletion_outbox%ROWTYPE;
  v_actor text;
  v_payload text;
  v_delay integer;
  v_attention boolean := false;
BEGIN
  IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
    RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
  END IF;
  IF NOT (pg_has_role(session_user,'faos_app','MEMBER')
          OR pg_has_role(session_user,'faos_deletion_worker','MEMBER')) THEN
    RAISE EXCEPTION 'DELETION_COMPLETION_CALLER_REQUIRED';
  END IF;
  IF p_outcome IS NULL OR p_outcome NOT IN ('DELETED','ALREADY_ABSENT','FAILED')
     OR (p_outcome='FAILED' AND (p_error_code IS NULL OR p_error_code NOT IN ('ARTIFACT_STORAGE_UNAVAILABLE','DELETION_ATTEMPT_FAILED')))
     OR (p_outcome<>'FAILED' AND p_error_code IS NOT NULL) THEN
    RAISE EXCEPTION 'INVALID_DELETION_OUTCOME';
  END IF;

  PERFORM 1 FROM faos.sessions
   WHERE tenant_id=p_tenant AND session_id=p_session
   FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'SESSION_NOT_FOUND'; END IF;

  SELECT * INTO v_job
    FROM faos.original_artifact_deletion_outbox
   WHERE tenant_id=p_tenant AND session_id=p_session AND artifact_id=p_artifact
   FOR UPDATE;
  IF NOT FOUND OR v_job.status<>'PENDING'
     OR v_job.lease_token IS DISTINCT FROM p_lease_token THEN
    RAISE EXCEPTION 'DELETION_LEASE_LOST';
  END IF;

  SELECT e.actor,e.payload_json INTO v_actor,v_payload
    FROM faos.events e
   WHERE e.tenant_id=p_tenant AND e.session_id=p_session AND e.kind='CONSENT_RECORDED'
   ORDER BY e.sequence DESC LIMIT 1;
  IF NOT FOUND OR v_actor IS DISTINCT FROM v_job.requested_by
     OR (v_payload::jsonb->>'accepted') IS DISTINCT FROM 'false' THEN
    RAISE EXCEPTION 'CONSENT_NOT_INACTIVE';
  END IF;

  IF p_outcome IN ('DELETED','ALREADY_ABSENT') THEN
    UPDATE faos.original_artifact_deletion_outbox
       SET status=p_outcome,completed_at=clock_timestamp(),last_error_code=NULL,
           lease_token=NULL,lease_expires_at=NULL,updated_at=clock_timestamp()
     WHERE tenant_id=p_tenant AND session_id=p_session AND artifact_id=p_artifact;
  ELSE
    v_delay := LEAST(86400,30*power(2,LEAST(v_job.attempt_count-1,11))::integer);
    v_attention := v_job.attempt_count>=5 AND v_job.attention_required_at IS NULL;
    UPDATE faos.original_artifact_deletion_outbox
       SET status='PENDING',
           last_error_code=p_error_code,
           next_attempt_at=clock_timestamp()+make_interval(secs=>v_delay),
           attention_required_at=CASE WHEN v_attention THEN clock_timestamp() ELSE attention_required_at END,
           lease_token=NULL,lease_expires_at=NULL,updated_at=clock_timestamp()
     WHERE tenant_id=p_tenant AND session_id=p_session AND artifact_id=p_artifact;
  END IF;

  RETURN QUERY
  SELECT d.status,d.next_attempt_at,v_attention
    FROM faos.original_artifact_deletion_outbox d
   WHERE d.tenant_id=p_tenant AND d.session_id=p_session AND d.artifact_id=p_artifact;
END
$function$;

CREATE OR REPLACE FUNCTION faos.append_consent_deletion_event(
  p_tenant uuid,
  p_session text,
  p_event_id text,
  p_kind text,
  p_reason text,
  p_payload text
)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,faos,public,pg_temp
AS $function$
DECLARE
  v_sequence bigint;
  v_time text;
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

  PERFORM 1 FROM faos.sessions
   WHERE tenant_id=p_tenant AND session_id=p_session
   FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'SESSION_NOT_FOUND'; END IF;

  SELECT COALESCE(MAX(e.sequence),0)+1 INTO v_sequence
    FROM faos.events e
   WHERE e.tenant_id=p_tenant AND e.session_id=p_session;
  v_time := to_char(clock_timestamp() AT TIME ZONE 'UTC',
                    'YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
  RETURN faos.append_event(
    p_tenant,p_session,p_event_id,v_sequence,p_kind,
    'system:consent-deletion-worker',v_time,p_reason,p_payload,'0.1'
  );
END
$function$;

GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.claim_original_artifact_deletions_for_owner(uuid,text,text,integer,integer) OWNER TO faos_writer;
ALTER FUNCTION faos.claim_pending_original_artifact_deletions_for_worker(uuid,integer,integer) OWNER TO faos_writer;
ALTER FUNCTION faos.complete_original_artifact_deletion_attempt(uuid,text,uuid,uuid,text,text) OWNER TO faos_writer;
ALTER FUNCTION faos.append_consent_deletion_event(uuid,text,text,text,text,text) OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;

REVOKE ALL ON FUNCTION faos.claim_original_artifact_deletions_for_owner(uuid,text,text,integer,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.claim_pending_original_artifact_deletions_for_worker(uuid,integer,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.complete_original_artifact_deletion_attempt(uuid,text,uuid,uuid,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION faos.append_consent_deletion_event(uuid,text,text,text,text,text) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION faos.claim_original_artifact_deletions_for_owner(uuid,text,text,integer,integer) TO faos_app;
GRANT EXECUTE ON FUNCTION faos.claim_pending_original_artifact_deletions_for_worker(uuid,integer,integer) TO faos_deletion_worker;
GRANT EXECUTE ON FUNCTION faos.complete_original_artifact_deletion_attempt(uuid,text,uuid,uuid,text,text) TO faos_app,faos_deletion_worker;
GRANT EXECUTE ON FUNCTION faos.append_consent_deletion_event(uuid,text,text,text,text,text) TO faos_app,faos_deletion_worker;

REVOKE EXECUTE ON FUNCTION faos.record_original_artifact_deletion_attempt(uuid,text,uuid,text,text,text) FROM faos_app;
