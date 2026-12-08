"""Bounded NHTSA model-level recall lookup; not VIN applicability verification."""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

ENDPOINT="https://api.nhtsa.gov/recalls/recallsByVehicle"
MAX_RESPONSE_BYTES=1_048_576
FIELDS=("NHTSACampaignNumber","ReportReceivedDate","Component","Summary","Consequence","Remedy","Notes","ModelYear","Make","Model")

class RecallLookupError(ValueError):
 def __init__(self,code): super().__init__(code); self.code=code

class _NoRedirect(HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,newurl): return None

class NhtsaRecallClient:
 def __init__(self,timeout_seconds=4.0,fetcher=None):
  if isinstance(timeout_seconds,bool) or not isinstance(timeout_seconds,(int,float)) or not .1<=timeout_seconds<=5: raise ValueError("INVALID_RECALL_TIMEOUT")
  self.timeout_seconds=float(timeout_seconds); self.fetcher=fetcher or self._fetch
 @staticmethod
 def _fetch(url,timeout):
  opener=build_opener(_NoRedirect()); req=Request(url,headers={"Accept":"application/json","User-Agent":"Claim2Car-Connect/1.0 (+https://claim2car.com/contact)"})
  with opener.open(req,timeout=timeout) as response: return response.status,response.headers.get("Content-Type",""),response.read(MAX_RESPONSE_BYTES+1)
 def lookup(self,*,model_year,make,model,requested_at=None):
  if isinstance(model_year,bool) or not isinstance(model_year,int) or not 1886<=model_year<=datetime.now(timezone.utc).year+2: raise RecallLookupError("INVALID_MODEL_YEAR")
  clean={}
  for key,value in (("make",make),("model",model)):
   if not isinstance(value,str) or not value.strip() or len(value.strip())>80 or any(ord(c)<32 for c in value): raise RecallLookupError("INVALID_VEHICLE_ATTRIBUTE")
   clean[key]=value.strip()
  query={"make":clean["make"],"model":clean["model"],"modelYear":str(model_year)}
  try: status,ctype,body=self.fetcher(ENDPOINT+"?"+urlencode(query),self.timeout_seconds)
  except HTTPError: raise RecallLookupError("PROVIDER_HTTP_ERROR") from None
  except (URLError,TimeoutError,OSError): raise RecallLookupError("PROVIDER_UNAVAILABLE") from None
  if status!=200: raise RecallLookupError("PROVIDER_HTTP_ERROR")
  if not isinstance(ctype,str) or "application/json" not in ctype.lower(): raise RecallLookupError("INVALID_PROVIDER_CONTENT_TYPE")
  if not isinstance(body,(bytes,bytearray)) or not body or len(body)>MAX_RESPONSE_BYTES: raise RecallLookupError("PROVIDER_RESPONSE_SIZE_INVALID")
  try: payload=json.loads(bytes(body).decode("utf-8"))
  except (UnicodeDecodeError,json.JSONDecodeError): raise RecallLookupError("INVALID_PROVIDER_RESPONSE") from None
  if type(payload) is not dict: raise RecallLookupError("INVALID_PROVIDER_RESPONSE")
  rows=payload.get("results",payload.get("Results"))
  if not isinstance(rows,list) or len(rows)>10000: raise RecallLookupError("INVALID_PROVIDER_RESPONSE")
  campaigns=[]
  for row in rows:
   if type(row) is not dict or not row.get("NHTSACampaignNumber"): raise RecallLookupError("INVALID_PROVIDER_RESPONSE")
   campaigns.append({k:(row.get(k)[:12000] if isinstance(row.get(k),str) else None) for k in FIELDS})
  canonical=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":"))
  return {"status":"RESULTS_FOUND" if campaigns else "NO_RESULTS_RETURNED","provider":"NHTSA_RECALLS_BY_VEHICLE","requested_at":requested_at or datetime.now(timezone.utc).isoformat(),"response_sha256":sha256(canonical.encode()).hexdigest(),"query":{"model_year":model_year,**clean},"campaigns":campaigns,"limitation":"Model-level context only. A returned campaign is not VIN applicability, repair completion, diagnosis, or crash causation."}
