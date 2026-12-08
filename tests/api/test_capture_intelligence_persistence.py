from __future__ import annotations
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from database.capture_evidence import CaptureEvidenceService

TENANT=uuid4()
SESSION=uuid4()
ARTIFACT=uuid4()
ACTOR=SimpleNamespace(actor_id="operator-1",actor_role="operator",tenant_id=TENANT)
SESSION_RECORD=SimpleNamespace(scope="persistent-claim-case")
CONSENT=(ACTOR,{"accepted":True,"owner_actor_id":"owner-1","request_id":str(uuid4())})
IDENTITY={"vin_hmac_sha256":"a"*64}

class AuthorizedSessions:
    @contextmanager
    def _authorized(self,_authorization):
        yield object(),ACTOR

class ByteStore:
    def __init__(self,data=b"original-image"):
        self.data=data
        self.requested=[]
    def get(self,key,*,expected_sha256):
        self.requested.append((key,expected_sha256))
        return self.data

def history_for(*events):
    return list(events)

def test_recall_enrichment_persists_against_current_vpic_profile():
    vpic_payload={
        "vin_hmac_sha256":"a"*64,
        "enrichment_status":"DECODED_LIVE",
        "response_sha256":"b"*64,
        "attributes":{
            "make":{"value":"HONDA"},
            "model":{"value":"CIVIC"},
            "model_year":{"value":2020},
        },
    }
    history=history_for(
        ("VEHICLE_RECORDED","operator-1",{}, "vehicle-event"),
        ("VEHICLE_PROFILE_DECODED","operator-1",vpic_payload,"vehicle-profile-event"),
    )
    service=object.__new__(CaptureEvidenceService)
    service.sessions=AuthorizedSessions()
    service._history=lambda *_args,**_kwargs:(SESSION_RECORD,history)
    client=Mock()
    client.lookup.return_value={
        "provider":"NHTSA_RECALLS_BY_VEHICLE","requested_at":"2026-12-08T12:00:00+00:00",
        "status":"RESULTS_FOUND","response_sha256":"c"*64,
        "query":{"model_year":2020,"make":"HONDA","model":"CIVIC"},
        "campaigns":[{"NHTSACampaignNumber":"21V215000"}],
        "limitation":"Model-level only; not VIN applicability.",
    }
    request_id=str(uuid4())
    with patch.object(CaptureEvidenceService,"_consent_state",return_value=CONSENT), \
         patch.object(CaptureEvidenceService,"_require_claim_case_consent_binding"), \
         patch.object(CaptureEvidenceService,"_vehicle_identity",return_value=IDENTITY), \
         patch.object(CaptureEvidenceService,"_append") as append:
        result=service.enrich_vehicle_recalls("Bearer ignored",str(SESSION),request_id=request_id,client=client)
    client.lookup.assert_called_once_with(model_year=2020,make="HONDA",model="CIVIC")
    append.assert_called_once()
    assert append.call_args.kwargs["kind"]=="VEHICLE_RECALLS_ENRICHED"
    assert append.call_args.kwargs["payload"]["source_vpic_event_id"]=="vehicle-profile-event"
    assert append.call_args.kwargs["payload"]["vin_hmac_sha256"]=="a"*64
    assert result["persisted_to_incident"] is True
    assert result["campaigns"][0]["NHTSACampaignNumber"]=="21V215000"

def test_recall_enrichment_replays_without_calling_provider():
    request_id=str(uuid4())
    old={
        "request_id":request_id,"vin_hmac_sha256":"a"*64,
        "source_vpic_response_sha256":"b"*64,"status":"NO_RESULTS_RETURNED",
        "provider":"NHTSA_RECALLS_BY_VEHICLE","requested_at":"2026-12-08T12:00:00+00:00",
        "response_sha256":"c"*64,"campaigns":[],"limitation":"Model-level only.",
    }
    history=[
        ("VEHICLE_PROFILE_DECODED","operator-1",{"vin_hmac_sha256":"a"*64,"response_sha256":"b"*64},"vpic-event"),
        ("VEHICLE_RECALLS_ENRICHED","operator-1",old,"vehicle-recalls:"+request_id),
    ]
    service=object.__new__(CaptureEvidenceService)
    service.sessions=AuthorizedSessions()
    service._history=lambda *_args,**_kwargs:(SESSION_RECORD,history)
    client=Mock()
    with patch.object(CaptureEvidenceService,"_consent_state",return_value=CONSENT), \
         patch.object(CaptureEvidenceService,"_require_claim_case_consent_binding"), \
         patch.object(CaptureEvidenceService,"_vehicle_identity",return_value=IDENTITY):
        result=service.enrich_vehicle_recalls("Bearer ignored",str(SESSION),request_id=request_id,client=client)
    client.lookup.assert_not_called()
    assert result["replayed"] is True
    assert result["status"]=="NO_RESULTS_RETURNED"

def test_artifact_quality_analysis_reads_original_and_appends_linked_metrics():
    request_id=str(uuid4())
    artifact_payload={
        "artifact_id":str(ARTIFACT),"slot":"front","sha256":"d"*64,
        "byte_length":14,"mime_type":"image/jpeg","mime_type_signature_verified":True,
    }
    history=[("ARTIFACT_REGISTERED","operator-1",artifact_payload,"artifact-event")]
    service=object.__new__(CaptureEvidenceService)
    service.sessions=AuthorizedSessions()
    service.byte_store=ByteStore()
    service._history=lambda *_args,**_kwargs:(SESSION_RECORD,history)
    analysis={
        "method":"opencv_laplacian_histogram_v1","engine_version":"4.10.0",
        "image":{"width":320,"height":240},
        "metrics":{"laplacian_variance":12.0,"grayscale_mean_0_255":120.0,"clipped_dark_fraction":0.0,"clipped_bright_fraction":0.0},
        "interpretation":"Descriptors only.",
    }
    with patch.object(CaptureEvidenceService,"_consent_state",return_value=CONSENT), \
         patch.object(CaptureEvidenceService,"_require_claim_case_consent_binding"), \
         patch.object(CaptureEvidenceService,"_vehicle_identity",return_value=IDENTITY), \
         patch.object(CaptureEvidenceService,"_append") as append, \
         patch("app.vision.opencv_quality.analyze_image_quality",return_value=analysis):
        result=service.analyze_registered_artifact_quality("Bearer ignored",str(SESSION),request_id=request_id,artifact_id=str(ARTIFACT))
    assert service.byte_store.requested[0][1]=="d"*64
    append.assert_called_once()
    assert append.call_args.kwargs["kind"]=="ARTIFACT_QUALITY_ANALYZED"
    assert append.call_args.kwargs["payload"]["source_artifact_event_id"]=="artifact-event"
    assert result["persisted_to_incident"] is True
    assert result["original_bytes_modified"] is False
