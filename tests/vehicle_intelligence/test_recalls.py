from __future__ import annotations
import json
import pytest
from app.vehicle_intelligence.recalls import ENDPOINT, NhtsaRecallClient, RecallLookupError

def response_rows():
    return {"Count":1,"Message":"Results returned","results":[{
        "NHTSACampaignNumber":"21V215000","ReportReceivedDate":"03/15/2021",
        "Component":"FUEL SYSTEM","Summary":"Manufacturer recall summary",
        "Consequence":"Potential safety consequence","Remedy":"Dealer repair",
        "Notes":"","ModelYear":"2020","Make":"HONDA","Model":"CIVIC"
    }]}

def test_recall_lookup_uses_fixed_nhtsa_endpoint_and_returns_source_digest():
    calls=[]
    def fetch(url,timeout):
        calls.append((url,timeout))
        return 200,"application/json; charset=utf-8",json.dumps(response_rows()).encode()
    result=NhtsaRecallClient(fetcher=fetch).lookup(model_year=2020,make="HONDA",model="CIVIC",requested_at="2026-12-08T12:00:00+00:00")
    assert calls and calls[0][0].startswith(ENDPOINT+"?")
    assert calls[0][1]==4.0
    assert result["status"]=="RESULTS_FOUND"
    assert result["campaigns"][0]["NHTSACampaignNumber"]=="21V215000"
    assert result["response_sha256"]==__import__("hashlib").sha256(json.dumps(response_rows()).encode()).hexdigest()
    assert "not VIN applicability" in result["limitation"]

def test_no_results_is_explicit_not_a_failure():
    result=NhtsaRecallClient(fetcher=lambda *_:(200,"application/json",b'{"Count":0,"Message":"No recalls found","results":[]}')).lookup(model_year=2020,make="HONDA",model="CIVIC")
    assert result["status"]=="NO_RESULTS_RETURNED"
    assert result["campaigns"]==[]

@pytest.mark.parametrize(("kwargs","code"),[
    ({"model_year":True,"make":"HONDA","model":"CIVIC"},"INVALID_MODEL_YEAR"),
    ({"model_year":2020,"make":"","model":"CIVIC"},"INVALID_VEHICLE_ATTRIBUTE"),
    ({"model_year":2020,"make":"HONDA","model":"CIVIC\nInjected"},"INVALID_VEHICLE_ATTRIBUTE"),
])
def test_invalid_inputs_are_rejected_before_transport(kwargs,code):
    calls=[]
    client=NhtsaRecallClient(fetcher=lambda *args:calls.append(args))
    with pytest.raises(RecallLookupError,match=code):
        client.lookup(**kwargs)
    assert calls==[]

@pytest.mark.parametrize(("status","content_type","body","code"),[
    (503,"application/json",b'{}',"PROVIDER_HTTP_ERROR"),
    (200,"text/html",b'{}',"INVALID_PROVIDER_CONTENT_TYPE"),
    (200,"application/json",b'x'*1048577,"PROVIDER_RESPONSE_SIZE_INVALID"),
    (200,"application/json",b'{',"INVALID_PROVIDER_RESPONSE"),
    (200,"application/json",b'{"Count":1,"results":[{}]}',"INVALID_PROVIDER_RESPONSE"),
])
def test_provider_responses_fail_closed(status,content_type,body,code):
    client=NhtsaRecallClient(fetcher=lambda *_:(status,content_type,body))
    with pytest.raises(RecallLookupError,match=code):
        client.lookup(model_year=2020,make="HONDA",model="CIVIC")

def test_transport_failure_is_explicit():
    def unavailable(*_):
        raise TimeoutError()
    with pytest.raises(RecallLookupError,match="PROVIDER_UNAVAILABLE"):
        NhtsaRecallClient(fetcher=unavailable).lookup(model_year=2020,make="HONDA",model="CIVIC")
