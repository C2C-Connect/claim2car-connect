-- Owner-directed destination directory, reviewer-authorized preliminary assessment,
-- and immutable owner selection. This migration intentionally does not create
-- demo partner rows or enable dispatch/payment.
CREATE TABLE faos.destination_partners (
 tenant_id uuid NOT NULL,
 partner_id uuid NOT NULL,
 category text NOT NULL CHECK(category IN ('DEALERSHIP','REPAIR_SHOP')),
 legal_name text NOT NULL CHECK(length(trim(legal_name)) BETWEEN 2 AND 160),
 display_name text NOT NULL CHECK(length(trim(display_name)) BETWEEN 2 AND 120),
 city text NOT NULL CHECK(length(trim(city)) BETWEEN 2 AND 80),
 region text NOT NULL CHECK(region ~ '^[A-Z]{2}$'),
 postal_code text NOT NULL CHECK(postal_code ~ '^[0-9]{5}(-[0-9]{4})?$'),
 verified boolean NOT NULL DEFAULT false,
 active boolean NOT NULL DEFAULT false,
 verification_reference text,
 verified_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,partner_id),
 CHECK(NOT verified OR (verification_reference IS NOT NULL AND verified_at IS NOT NULL))
);
ALTER TABLE faos.destination_partners ENABLE ROW LEVEL SECURITY;
ALTER TABLE faos.destination_partners FORCE ROW LEVEL SECURITY;
CREATE POLICY app_destination_partners ON faos.destination_partners TO faos_app
 USING(tenant_id=faos.tenant_id());
CREATE POLICY writer_destination_partners ON faos.destination_partners TO faos_writer
 USING(tenant_id=faos.tenant_id()) WITH CHECK(tenant_id=faos.tenant_id());
REVOKE ALL ON faos.destination_partners FROM PUBLIC,faos_app,faos_writer;
GRANT SELECT ON faos.destination_partners TO faos_app;
GRANT SELECT,INSERT,UPDATE ON faos.destination_partners TO faos_writer;

CREATE TABLE faos.destination_assessments (
 tenant_id uuid NOT NULL,
 assessment_id uuid NOT NULL,
 claim_id uuid NOT NULL,
 session_id text NOT NULL,
 category text NOT NULL CHECK(category IN ('TOTAL_LOSS_LIKELY','REPAIR_LIKELY','INDETERMINATE')),
 confidence numeric(5,4) NOT NULL CHECK(confidence BETWEEN 0 AND 1),
 rationale text NOT NULL CHECK(length(trim(rationale)) BETWEEN 8 AND 2000),
 limitations text NOT NULL CHECK(length(trim(limitations)) BETWEEN 8 AND 2000),
 assessment_version text NOT NULL CHECK(length(trim(assessment_version)) BETWEEN 1 AND 64),
 evidence_manifest_digest text NOT NULL CHECK(evidence_manifest_digest ~ '^[0-9a-f]{64}$'),
 reviewed_by text NOT NULL CHECK(length(trim(reviewed_by)) BETWEEN 1 AND 128),
 reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,assessment_id),
 UNIQUE(tenant_id,claim_id,assessment_id),
 FOREIGN KEY(tenant_id,claim_id) REFERENCES faos.claim_cases(tenant_id,claim_id),
 FOREIGN KEY(tenant_id,session_id) REFERENCES faos.sessions(tenant_id,session_id)
);
ALTER TABLE faos.destination_assessments ENABLE ROW LEVEL SECURITY;
ALTER TABLE faos.destination_assessments FORCE ROW LEVEL SECURITY;
CREATE POLICY app_destination_assessments ON faos.destination_assessments TO faos_app
 USING(tenant_id=faos.tenant_id());
CREATE POLICY writer_destination_assessments ON faos.destination_assessments TO faos_writer
 USING(tenant_id=faos.tenant_id()) WITH CHECK(tenant_id=faos.tenant_id());
REVOKE ALL ON faos.destination_assessments FROM PUBLIC,faos_app,faos_writer;
GRANT SELECT ON faos.destination_assessments TO faos_app;
GRANT SELECT,INSERT ON faos.destination_assessments TO faos_writer;

CREATE TABLE faos.owner_destination_selections (
 tenant_id uuid NOT NULL,
 selection_id uuid NOT NULL,
 claim_id uuid NOT NULL,
 session_id text NOT NULL,
 assessment_id uuid NOT NULL,
 owner_actor_id text NOT NULL CHECK(length(trim(owner_actor_id)) BETWEEN 1 AND 128),
 destination_kind text NOT NULL CHECK(destination_kind IN ('PARTNER','TOW_TO_HOME')),
 partner_id uuid,
 terms_version text NOT NULL CHECK(length(trim(terms_version)) BETWEEN 1 AND 64),
 terms_sha256 text NOT NULL CHECK(terms_sha256 ~ '^[0-9a-f]{64}$'),
 accepted_terms boolean NOT NULL CHECK(accepted_terms),
 request_id uuid NOT NULL,
 selected_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 home_address_ciphertext bytea,
 home_address_nonce bytea,
 home_address_key_version text,
 PRIMARY KEY(tenant_id,selection_id),
 UNIQUE(tenant_id,claim_id),
 UNIQUE(tenant_id,request_id),
 FOREIGN KEY(tenant_id,claim_id,assessment_id)
   REFERENCES faos.destination_assessments(tenant_id,claim_id,assessment_id),
 FOREIGN KEY(tenant_id,session_id) REFERENCES faos.sessions(tenant_id,session_id),
 FOREIGN KEY(tenant_id,partner_id) REFERENCES faos.destination_partners(tenant_id,partner_id),
 CHECK(
   (destination_kind='PARTNER' AND partner_id IS NOT NULL
     AND home_address_ciphertext IS NULL AND home_address_nonce IS NULL
     AND home_address_key_version IS NULL)
   OR
   (destination_kind='TOW_TO_HOME' AND partner_id IS NULL
     AND home_address_ciphertext IS NOT NULL AND octet_length(home_address_ciphertext)>=16
     AND home_address_nonce IS NOT NULL AND octet_length(home_address_nonce)=12
     AND home_address_key_version IS NOT NULL)
 )
);
ALTER TABLE faos.owner_destination_selections ENABLE ROW LEVEL SECURITY;
ALTER TABLE faos.owner_destination_selections FORCE ROW LEVEL SECURITY;
CREATE POLICY app_owner_destination_selections ON faos.owner_destination_selections TO faos_app
 USING(tenant_id=faos.tenant_id());
CREATE POLICY writer_owner_destination_selections ON faos.owner_destination_selections TO faos_writer
 USING(tenant_id=faos.tenant_id()) WITH CHECK(tenant_id=faos.tenant_id());
REVOKE ALL ON faos.owner_destination_selections FROM PUBLIC,faos_app,faos_writer;
GRANT SELECT ON faos.owner_destination_selections TO faos_app;
GRANT SELECT,INSERT ON faos.owner_destination_selections TO faos_writer;

-- Immutable records: only a controlled owner-selection function may append.

CREATE FUNCTION faos.record_destination_assessment(
 p_tenant uuid,p_assessment uuid,p_claim uuid,p_session text,p_category text,
 p_confidence numeric,p_rationale text,p_limitations text,p_version text,p_reviewer text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $assessment$
DECLARE digest text;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_category NOT IN ('TOTAL_LOSS_LIKELY','REPAIR_LIKELY','INDETERMINATE')
    OR p_confidence IS NULL OR p_confidence<0 OR p_confidence>1
    OR length(trim(p_rationale)) NOT BETWEEN 8 AND 2000
    OR length(trim(p_limitations)) NOT BETWEEN 8 AND 2000
    OR length(trim(p_version)) NOT BETWEEN 1 AND 64
    OR length(trim(p_reviewer)) NOT BETWEEN 1 AND 128 THEN
  RAISE EXCEPTION 'INVALID_DESTINATION_ASSESSMENT';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM faos.claim_cases c
   WHERE c.tenant_id=p_tenant AND c.claim_id=p_claim
     AND c.capture_session_id=p_session) THEN
  RAISE EXCEPTION 'DESTINATION_CLAIM_SESSION_MISMATCH';
 END IF;
 SELECT r.manifest_digest INTO digest FROM faos.manifest_roots r
 JOIN faos.completion_receipts cr ON cr.tenant_id=r.tenant_id
  AND cr.session_id=r.session_id AND cr.seal_event_id=r.seal_event_id
 WHERE r.tenant_id=p_tenant AND r.session_id=p_session
 ORDER BY cr.recorded_at DESC LIMIT 1;
 IF digest IS NULL THEN RAISE EXCEPTION 'SEALED_12_V1_INTAKE_REQUIRED'; END IF;
 IF NOT EXISTS(SELECT 1 FROM faos.events e WHERE e.tenant_id=p_tenant
   AND e.session_id=p_session AND e.kind='REVIEW_RECORDED' AND e.actor=p_reviewer) THEN
  RAISE EXCEPTION 'REVIEWER_RECORDED_REVIEW_REQUIRED';
 END IF;
 INSERT INTO faos.destination_assessments(
  tenant_id,assessment_id,claim_id,session_id,category,confidence,rationale,
  limitations,assessment_version,evidence_manifest_digest,reviewed_by
 ) VALUES(p_tenant,p_assessment,p_claim,p_session,p_category,p_confidence,
  trim(p_rationale),trim(p_limitations),trim(p_version),digest,p_reviewer);
 RETURN 'ACCEPTED';
EXCEPTION WHEN unique_violation THEN
 RAISE EXCEPTION 'DESTINATION_ASSESSMENT_ALREADY_RECORDED';
END $assessment$;
REVOKE ALL ON FUNCTION faos.record_destination_assessment(uuid,uuid,uuid,text,text,numeric,text,text,text,text) FROM PUBLIC;
GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.record_destination_assessment(uuid,uuid,uuid,text,text,numeric,text,text,text,text) OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;
GRANT EXECUTE ON FUNCTION faos.record_destination_assessment(uuid,uuid,uuid,text,text,numeric,text,text,text,text) TO faos_app;

CREATE FUNCTION faos.record_owner_destination_selection(
 p_tenant uuid,p_selection uuid,p_claim uuid,p_session text,p_assessment uuid,
 p_owner text,p_kind text,p_partner uuid,p_terms_version text,p_terms_sha text,
 p_request uuid,p_home_cipher bytea,p_home_nonce bytea,p_home_key_version text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,faos,pg_temp
AS $$
DECLARE existing faos.owner_destination_selections%ROWTYPE;
        expected_category text;
BEGIN
 IF faos.tenant_id() IS NULL OR p_tenant IS DISTINCT FROM faos.tenant_id() THEN
  RAISE EXCEPTION 'TENANT_CONTEXT_MISMATCH';
 END IF;
 IF p_owner IS NULL OR length(trim(p_owner)) NOT BETWEEN 1 AND 128
    OR p_terms_version IS NULL OR length(trim(p_terms_version)) NOT BETWEEN 1 AND 64
    OR p_terms_sha !~ '^[0-9a-f]{64}$' OR p_request IS NULL OR p_selection IS NULL THEN
  RAISE EXCEPTION 'INVALID_DESTINATION_SELECTION';
 END IF;
 -- The owner identity is bound to this claim by the existing owner-consent flow.
 IF NOT EXISTS(
   SELECT 1 FROM faos.claim_cases c
   WHERE c.tenant_id=p_tenant AND c.claim_id=p_claim
     AND c.capture_session_id=p_session AND c.owner_actor_id=p_owner
 ) THEN RAISE EXCEPTION 'OWNER_CLAIM_BINDING_REQUIRED'; END IF;
 -- A completed evidence manifest is mandatory before reviewer assessment can route.
 IF NOT EXISTS(
   SELECT 1 FROM faos.completion_receipts r
   WHERE r.tenant_id=p_tenant AND r.session_id=p_session
 ) THEN RAISE EXCEPTION 'SEALED_INTAKE_REQUIRED'; END IF;
 SELECT CASE category WHEN 'TOTAL_LOSS_LIKELY' THEN 'DEALERSHIP'
                     WHEN 'REPAIR_LIKELY' THEN 'REPAIR_SHOP' ELSE NULL END
 INTO expected_category
 FROM faos.destination_assessments
 WHERE tenant_id=p_tenant AND claim_id=p_claim AND session_id=p_session
   AND assessment_id=p_assessment;
 IF NOT FOUND THEN RAISE EXCEPTION 'CURRENT_REVIEWER_ASSESSMENT_REQUIRED'; END IF;
 IF p_kind='PARTNER' THEN
   IF p_partner IS NULL OR NOT EXISTS(
     SELECT 1 FROM faos.destination_partners d
     WHERE d.tenant_id=p_tenant AND d.partner_id=p_partner
       AND d.verified AND d.active AND d.category=expected_category
   ) THEN RAISE EXCEPTION 'PARTNER_NOT_ELIGIBLE_FOR_ASSESSMENT'; END IF;
 ELSIF p_kind='TOW_TO_HOME' THEN
   IF p_partner IS NOT NULL OR p_home_cipher IS NULL OR octet_length(p_home_cipher)<16
      OR p_home_nonce IS NULL OR octet_length(p_home_nonce)<>12
      OR p_home_key_version IS NULL THEN
     RAISE EXCEPTION 'ENCRYPTED_HOME_DESTINATION_REQUIRED';
   END IF;
 ELSE RAISE EXCEPTION 'INVALID_DESTINATION_KIND';
 END IF;
 INSERT INTO faos.owner_destination_selections(
  tenant_id,selection_id,claim_id,session_id,assessment_id,owner_actor_id,
  destination_kind,partner_id,terms_version,terms_sha256,accepted_terms,request_id,
  home_address_ciphertext,home_address_nonce,home_address_key_version
 ) VALUES (
  p_tenant,p_selection,p_claim,p_session,p_assessment,p_owner,p_kind,p_partner,
  p_terms_version,p_terms_sha,true,p_request,p_home_cipher,p_home_nonce,p_home_key_version
 ) ON CONFLICT(tenant_id,claim_id) DO NOTHING
 RETURNING * INTO existing;
 IF FOUND THEN RETURN 'ACCEPTED'; END IF;
 SELECT * INTO existing FROM faos.owner_destination_selections
  WHERE tenant_id=p_tenant AND claim_id=p_claim;
 IF FOUND AND existing.request_id=p_request
    AND existing.owner_actor_id=p_owner
    AND existing.assessment_id=p_assessment
    AND existing.destination_kind=p_kind
    AND existing.partner_id IS NOT DISTINCT FROM p_partner
    AND existing.terms_version=p_terms_version
    AND existing.terms_sha256=p_terms_sha THEN RETURN 'DUPLICATE'; END IF;
 RETURN 'CONFLICT';
EXCEPTION WHEN unique_violation THEN RETURN 'CONFLICT';
END $$;
REVOKE ALL ON FUNCTION faos.record_owner_destination_selection(uuid,uuid,uuid,text,uuid,text,text,uuid,text,text,uuid,bytea,bytea,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION faos.record_owner_destination_selection(uuid,uuid,uuid,text,uuid,text,text,uuid,text,text,uuid,bytea,bytea,text) TO faos_app;
GRANT CREATE ON SCHEMA faos TO faos_writer;
ALTER FUNCTION faos.record_owner_destination_selection(uuid,uuid,uuid,text,uuid,text,text,uuid,text,text,uuid,bytea,bytea,text) OWNER TO faos_writer;
REVOKE CREATE ON SCHEMA faos FROM faos_writer;
