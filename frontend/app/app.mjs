import { validateVin } from "../src/modules/capture/vin.mjs";
import { createIndexedDbEvidenceStore, createOfflineEvidenceQueue } from "./offline_evidence_queue.mjs";
import { analyzeImageFile, summarizeQualityReport } from "../src/modules/capture/quality_gate.mjs";
import { buildDamageAssessmentRequest } from "./damage_report_builder.mjs";
const API = "/api";
const MAX_BYTES = 25 * 1024 * 1024;
const DEFAULT_CAPTURE_PROTOCOL = "claims2car-12-v1";
const state = { token:null, role:null, actorId:null, tenantId:null, claimId:null, sessionId:null, captureProtocolVersion:DEFAULT_CAPTURE_PROTOCOL, captureProtocolSlots:{}, consentRecorded:false, vehicleRecorded:false, vin:null, vinChecksumApplicability:"AUTO", operatorBodyClass:null, vehicleProfile:null, vehicleRequestId:null, profileRequestId:null, sealed:false, qualityRecorded:false, capturePaused:false, qualityResults:{}, activeExceptions:[], artifacts:new Map(), previews:new Map(), slotRefs:new Map(), queueLastError:null, pendingQueueCount:0, queueStatusUnavailable:false, queueScopeVerified:false };

let offlineEvidenceQueue = null;
let offlineEvidenceQueueError = null;
try { offlineEvidenceQueue = createOfflineEvidenceQueue({store:createIndexedDbEvidenceStore()}); }
catch (error) { offlineEvidenceQueueError = error; }
const byId = (id) => document.getElementById(id);
const show = (id, visible=true) => { byId(id).hidden = !visible; };
const message = (id, value, isError=false) => {
  const node=byId(id); node.textContent=value||""; node.classList.toggle("error",Boolean(isError));
};
const uuid = () => crypto.randomUUID();
const captureSlots = () => state.captureProtocolSlots[state.captureProtocolVersion] || [];
const labelForSlot = (slot) => captureSlots().find(([id])=>id===slot)?.[1] || slot;
async function loadCaptureProtocols(token){
  const registry=await api("/v1/capture-protocols",token);
  state.captureProtocolSlots={};
  const select=byId("capture-protocol-version");select.replaceChildren();
  for(const protocol of registry.protocols){
    state.captureProtocolSlots[protocol.version]=protocol.required_slots.map(slot=>[slot,protocol.slot_descriptions?.[slot]||slot.replaceAll("_"," ")]);
    const option=document.createElement("option");option.value=protocol.version;option.disabled=!protocol.capture_enabled;
    option.textContent=protocol.version+(protocol.capture_enabled?" · "+protocol.required_slots.length+" slots":" · historical only");select.append(option);
  }
  state.captureProtocolVersion=registry.default_protocol_version;select.value=registry.default_protocol_version;
}

async function api(path, token, options={}) {
  const headers=new Headers(options.headers||{});
  headers.set("Authorization","Bearer "+token);
  headers.set("Cache-Control","no-store");
  if(options.body!==undefined) headers.set("Content-Type","application/json");
  const response=await fetch(API+path,{...options,headers,cache:"no-store"});
  if(!response.ok){
    let detail="REQUEST_FAILED_"+response.status;
    try{const body=await response.json();detail=typeof body.detail==="string"?body.detail:detail;}catch{}
    throw new Error(detail);
  }
  if(response.status===204)return null;
  return response.json();
}
function setConnected(role){
  state.role=role;show("connect-panel",false);show("workspace",true);
  show("operator-view",role==="operator");show("reviewer-view",role==="reviewer");show("owner-view",role==="owner");
  byId("workspace-role").textContent=role==="operator"?"Operator workspace":role==="reviewer"?"Reviewer workspace":"Vehicle owner · independent destination choice";
  byId("connection-indicator").textContent="Connected · "+role;
  byId("connection-indicator").classList.add("connected");
  if(role==="reviewer")refreshQueue();
  if(role==="operator")refreshCaseList();
}
function disconnect(){
  state.token=null;state.role=null;state.actorId=null;state.tenantId=null;state.claimId=null;state.sessionId=null;state.captureProtocolVersion=DEFAULT_CAPTURE_PROTOCOL;state.captureProtocolSlots={};state.queueScopeVerified=false;state.consentRecorded=false;state.qualityRecorded=false;state.capturePaused=false;state.qualityResults={};state.activeExceptions=[];
  state.vehicleRecorded=false;state.vin=null;state.vinChecksumApplicability="AUTO";state.operatorBodyClass=null;state.vehicleProfile=null;state.vehicleRequestId=null;state.profileRequestId=null;state.sealed=false;state.artifacts.clear();
  state.previews.forEach((url)=>URL.revokeObjectURL(url));state.previews.clear();
  byId("access-token").value="";byId("owner-token").value="";byId("vin-input").value="";byId("review-session-id").value="";byId("owner-claim-id").value="";byId("owner-destination-options").replaceChildren();show("owner-terms-panel",false);message("review-session-status","");
  show("workspace",false);show("connect-panel",true);
  byId("connection-indicator").textContent="Not connected";
  byId("connection-indicator").classList.remove("connected");
  ["consent-panel","vin-panel","capture-panel"].forEach((id)=>show(id,false));
  byId("case-id").textContent="";show("case-id",false);void refreshOfflineQueueStatus();
}
byId("connect-form").addEventListener("submit",async(event)=>{
  event.preventDefault();const token=byId("access-token").value.trim(),requestedRole=byId("role").value;
  if(!/^[A-Za-z0-9_-]{43,128}$/.test(token)){message("connect-message","The token format is invalid. Check the credential issued for this role.",true);return;}
  const button=event.currentTarget.querySelector('button[type="submit"]');button.disabled=true;
  try{
    const identity=await api("/v1/identity",token);
    if(identity.actor_role!==requestedRole)throw new Error("TOKEN_ROLE_MISMATCH: selected role does not match server-authenticated identity.");
    if(!identity.actor_id||!identity.tenant_id)throw new Error("SERVER_IDENTITY_CONTEXT_INCOMPLETE");
    if(identity.actor_role==="operator")await loadCaptureProtocols(token);
    state.token=token;state.actorId=identity.actor_id;state.tenantId=identity.tenant_id;
    message("connect-message","");setConnected(identity.actor_role);await refreshOfflineQueueStatus();
  }catch(error){state.token=null;state.actorId=null;state.tenantId=null;message("connect-message",error.message,true);}
  finally{button.disabled=false;}
});

let selectedOwnerDestination=null;
let ownerTerms=null;
byId("load-owner-destinations").addEventListener("click",async()=>{
  const claimId=byId("owner-claim-id").value.trim();
  const status=byId("owner-directory-status");status.classList.remove("error");
  if(!/^[0-9a-fA-F-]{36}$/.test(claimId)){status.textContent="Enter the claim ID provided at intake.";status.classList.add("error");return;}
  const button=byId("load-owner-destinations");button.disabled=true;
  try{
    const [directory,terms]=await Promise.all([
      api("/v1/claim-cases/"+encodeURIComponent(claimId)+"/destinations",state.token),
      api("/v1/destination-terms",state.token)
    ]);
    ownerTerms=terms;selectedOwnerDestination=null;
    const assessment=directory.assessment;
    byId("owner-assessment").textContent=
      "PRELIMINARY ASSESSMENT · "+assessment.category.replaceAll("_"," ")+
      " · confidence "+Math.round(assessment.confidence*100)+"% · "+assessment.assessment_version+
      "\n"+assessment.rationale+"\nLimitations: "+assessment.limitations;
    show("owner-assessment");byId("owner-assessment").dataset.assessmentId=assessment.assessment_id;
    const options=byId("owner-destination-options");options.replaceChildren();
    const heading=document.createElement("h3");
    heading.textContent=assessment.category==="TOTAL_LOSS_LIKELY"?"Participating dealerships":
      assessment.category==="REPAIR_LIKELY"?"Participating repair shops":"Partner destinations require further review";
    options.append(heading);
    if(directory.partners.length===0){
      const empty=document.createElement("p");empty.className="muted";
      empty.textContent="No verified participating partners are currently available in this category. No unverified listings will be shown.";
      options.append(empty);
    }
    directory.partners.forEach(partner=>{
      const card=document.createElement("article");card.className="case-card";
      const title=document.createElement("strong");title.textContent=partner.name;
      const location=document.createElement("p");location.className="muted";location.textContent=partner.city+", "+partner.region+" "+partner.postal_code;
      const choose=document.createElement("button");choose.type="button";choose.className="button secondary";choose.textContent="Choose this destination";
      choose.addEventListener("click",()=>selectOwnerDestination({destination_kind:"PARTNER",partner_id:partner.partner_id,label:partner.name}));
      card.append(title,location,choose);options.append(card);
    });
    const home=document.createElement("article");home.className="case-card";
    const homeTitle=document.createElement("strong");homeTitle.textContent="Tow to home";
    const homeDescription=document.createElement("p");homeDescription.className="muted";homeDescription.textContent="Have your vehicle towed to the home address you provide.";
    const homeChoose=document.createElement("button");homeChoose.type="button";homeChoose.className="button secondary";homeChoose.textContent="Choose Tow to home";
    homeChoose.addEventListener("click",()=>selectOwnerDestination({destination_kind:"TOW_TO_HOME",partner_id:null,label:"Tow to home"}));
    home.append(homeTitle,homeDescription,homeChoose);options.append(home);
    byId("owner-terms-text").textContent=terms.text+" (Terms "+terms.version+" · SHA-256 "+terms.sha256+")";
    byId("owner-terms-accept").checked=false;byId("owner-home-address").value="";
    show("owner-terms-panel");
    status.textContent="Review the assessment and choose a destination. Your choice is made by you, not the tow operator.";
  }catch(error){status.textContent=error.message;status.classList.add("error");}
  finally{button.disabled=false;}
});
function selectOwnerDestination(destination){
  selectedOwnerDestination=destination;
  byId("owner-selection-status").textContent="Selected: "+destination.label+". Review and accept the terms below to confirm.";
  byId("owner-selection-status").classList.remove("error");
  byId("submit-owner-destination").disabled=!byId("owner-terms-accept").checked;
}
byId("owner-terms-accept").addEventListener("change",()=>{
  byId("submit-owner-destination").disabled=!(byId("owner-terms-accept").checked&&selectedOwnerDestination);
});
byId("submit-owner-destination").addEventListener("click",async()=>{
  if(!selectedOwnerDestination||!byId("owner-terms-accept").checked||!ownerTerms)return;
  const claimId=byId("owner-claim-id").value.trim();
  const address=byId("owner-home-address").value.trim();
  if(selectedOwnerDestination.destination_kind==="TOW_TO_HOME"&&address.length<5){
    message("owner-selection-status","Enter the destination address for Tow to home.",true);return;
  }
  const button=byId("submit-owner-destination");button.disabled=true;
  try{
    const result=await api("/v1/claim-cases/"+encodeURIComponent(claimId)+"/destination-selection",state.token,{
      method:"POST",body:JSON.stringify({
        selection_id:uuid(),request_id:uuid(),assessment_id:byId("owner-assessment").dataset.assessmentId,
        destination_kind:selectedOwnerDestination.destination_kind,partner_id:selectedOwnerDestination.partner_id,
        terms_version:ownerTerms.version,terms_sha256:ownerTerms.sha256,accepted_terms:true,
        home_address:selectedOwnerDestination.destination_kind==="TOW_TO_HOME"?address:null
      })
    });
    byId("owner-selection-status").textContent="Destination choice recorded at "+result.selected_at+". Selection ID: "+result.selection_id+". This records your platform choice only; tow authorization, partner acceptance, dispatch and payment are separate.";
    byId("owner-selection-status").classList.remove("error");
    byId("owner-destination-options").querySelectorAll("button").forEach(item=>item.disabled=true);
    byId("owner-terms-accept").disabled=true;byId("owner-home-address").disabled=true;
    button.textContent="Destination recorded";
  }catch(error){byId("owner-selection-status").textContent=error.message;byId("owner-selection-status").classList.add("error");button.disabled=false;}
});

byId("disconnect-button").addEventListener("click",disconnect);
byId("sync-queued-evidence").addEventListener("click",syncQueuedEvidence);
window.addEventListener("online",()=>{void refreshOfflineQueueStatus();if(state.sessionId&&state.token)void syncQueuedEvidence();});
window.addEventListener("offline",()=>{void refreshOfflineQueueStatus();});
byId("refresh-cases").addEventListener("click",refreshCaseList);
byId("record-exception").addEventListener("click",async()=>{
  const slot=byId("exception-slot").value,reason=byId("exception-reason").value,explanation=byId("exception-explanation").value.trim();
  if(!slot||!explanation){message("exception-status","Choose a missing capture slot and explain the condition.",true);return;}
  const button=byId("record-exception");button.disabled=true;
  try{
    await api("/v1/capture-sessions/"+state.sessionId+"/exceptions",state.token,{method:"POST",body:JSON.stringify({request_id:uuid(),slot,reason_code:reason,explanation})});
    byId("exception-explanation").value="";
    const readiness=await api("/v1/capture-sessions/"+state.sessionId+"/evidence-readiness",state.token);
    state.activeExceptions=readiness.active_capture_exceptions||[];
    renderExceptionPanel();
    message("exception-status","Safety exception recorded in the server audit history. The case remains unsealed until all required evidence slots are satisfied.");
  }catch(error){message("exception-status",error.message,true);}
  finally{button.disabled=state.capturePaused||state.qualityRecorded||state.sealed;}
});

byId("create-case").addEventListener("click",async()=>{
  byId("create-case").disabled=true;
  try{
    const claimId=uuid();
    const created=await api("/v1/claim-cases",state.token,{method:"POST",body:JSON.stringify({
      claim_id:claimId,request_id:uuid(),capture_protocol_version:byId("capture-protocol-version").value||DEFAULT_CAPTURE_PROTOCOL
    })});
    if(!created||created.claim_id!==claimId||typeof created.capture_session_id!=="string"||!created.capture_session_id){
      throw new Error("PERSISTENT_CLAIM_CASE_RESPONSE_INVALID");
    }
    state.claimId=created.claim_id;state.sessionId=created.capture_session_id;state.captureProtocolVersion=created.capture_protocol_version||byId("capture-protocol-version").value||DEFAULT_CAPTURE_PROTOCOL;state.queueScopeVerified=false;await refreshOfflineQueueStatus();state.sealed=false;state.qualityRecorded=false;state.capturePaused=false;state.qualityResults={};state.activeExceptions=[];state.artifacts.clear();state.previews.forEach((url)=>URL.revokeObjectURL(url));state.previews.clear();show("vin-panel",false);show("capture-panel",false);state.vin=null;state.vinChecksumApplicability="AUTO";state.operatorBodyClass=null;state.vehicleProfile=null;state.vehicleRequestId=null;state.profileRequestId=null;state.vehicleRecorded=false;state.consentRecorded=false;byId("owner-token").value="";byId("consent-check").checked=false;byId("vin-input").value="";
    byId("case-id").textContent="CLAIM ID  "+state.claimId+"\nCAPTURE SESSION  "+state.sessionId;show("case-id");
    refreshCaseList();
    show("vin-panel");show("consent-panel");message("consent-status","Public NHTSA vehicle specifications can be decoded immediately. Owner consent is required before incident VIN/profile persistence and evidence capture.");
  }catch(error){message("case-status",error.message,true);}
  finally{byId("create-case").disabled=false;}
});
byId("record-consent").addEventListener("click",async()=>{
  const ownerToken=byId("owner-token").value.trim();
  if(!state.sessionId||!byId("consent-check").checked||!ownerToken){message("consent-status","Owner authorization token and explicit consent confirmation are required.",true);return;}
  try{
    await api("/v1/capture-sessions/"+state.sessionId+"/consent",ownerToken,{method:"POST",body:JSON.stringify({request_id:uuid(),accepted:true,scope:"capture_review"})});
    byId("owner-token").value="";state.consentRecorded=true;
    message("consent-status","Owner capture consent recorded by the server. Owner token cleared from the form.");
    if(state.vin)await persistIncidentVehicle();
  }catch(error){message("consent-status",error.message,true);}
});
async function persistIncidentVehicle(){
  if(!state.consentRecorded||!state.vin||!state.sessionId)return;
  if(!state.vehicleRecorded){
    await api("/v1/capture-sessions/"+state.sessionId+"/vehicle-reference",state.token,{
      method:"POST",body:JSON.stringify({request_id:state.vehicleRequestId,vin:state.vin,checksum_applicability:state.vinChecksumApplicability,operator_body_class:state.operatorBodyClass})
    });
    state.vehicleRecorded=true;
  }
  if(state.vehicleProfile?.persisted_to_incident!==true){
    const profile=await api("/v1/capture-sessions/"+state.sessionId+"/vehicle-profile",state.token,{
      method:"POST",body:JSON.stringify({request_id:state.profileRequestId,vin:state.vin,checksum_applicability:state.vinChecksumApplicability,operator_body_class:state.operatorBodyClass})
    });
    state.vehicleProfile=profile;
  }
  const profile=state.vehicleProfile;
  const attrs=profile.attributes||{};
  const bodyClass=attrs.body_class?.value||state.operatorBodyClass||"Body class unavailable";
  const make=attrs.make?.value||"Make unavailable";
  const model=attrs.model?.value||"Model unavailable";
  const year=attrs.model_year?.value||"Year unavailable";
  const enrichment=profile.enrichment_status||"UNAVAILABLE";const classSource=attrs.body_class?.source|| (state.operatorBodyClass?"OPERATOR_SELECTED":"UNAVAILABLE");const decodeSummary=enrichment==="UNAVAILABLE"?"NHTSA vPIC unavailable; no manufacturer specifications inferred.":enrichment==="OPERATOR_SELECTED"?"NHTSA vPIC unavailable; operator-selected body class retained.":"NHTSA vPIC manufacturer-reported specifications retrieved.";
  message("vin-status","VIN "+profile.vin_validation_status+" ("+profile.vin_checksum_status+"). "+decodeSummary+" Vehicle: "+year+" "+make+" "+model+" · "+bodyClass+" ["+classSource+"]. Manufacturer specifications are not physical measurements or proof of identity.");
  renderCaptureSlots();show("capture-panel");
}
byId("record-vin").addEventListener("click",async()=>{
  const normalized=byId("vin-input").value.trim().toUpperCase();const checksumApplicability=byId("vin-checksum-applicability").value;const operatorBodyClass=byId("operator-body-class").value||null;const checked=validateVin(normalized,checksumApplicability);
  if(!checked.ok||checked.normalizationChanged){message("vin-status",checked.message||(checked.reason==="INVALID_LENGTH"?"A VIN shorter than 17 characters requires the explicit pre-1981 selection.":"Enter a VIN with valid characters and applicable checksum."),true);return;}
  if(!state.token||!state.sessionId){message("vin-status","Create an authenticated claim case before decoding the VIN.",true);return;}
  if(state.vin&&state.vin!==checked.vin){message("vin-status","This case is already bound to another VIN. Create a new case to change vehicles.",true);return;}
  if(state.vehicleRecorded&&(state.vinChecksumApplicability!==checksumApplicability||state.operatorBodyClass!==operatorBodyClass)){message("vin-status","The VIN checksum basis and operator-selected body class are already bound to this incident. Create a new case to change them.",true);return;}
  try{
    const preview=await api("/v1/vehicle-decode-preview",state.token,{
      method:"POST",body:JSON.stringify({request_id:uuid(),vin:checked.vin,checksum_applicability:checksumApplicability,operator_body_class:operatorBodyClass})
    });
    if(!["DECODED","PARTIAL","ERROR"].includes(preview.status))throw new Error(preview.decode_error_code||"VEHICLE_DECODE_UNRESOLVED");
    if(state.vin!==checked.vin||state.vinChecksumApplicability!==checksumApplicability||state.operatorBodyClass!==operatorBodyClass){state.vehicleRequestId=uuid();state.profileRequestId=uuid();}
    state.vin=checked.vin;state.vinChecksumApplicability=checksumApplicability;state.operatorBodyClass=operatorBodyClass;state.vehicleProfile=preview;
    const attrs=preview.attributes||{};
    const bodyClass=attrs.body_class?.value||state.operatorBodyClass||"Body class unavailable";
    const make=attrs.make?.value||"Make unavailable";
    const model=attrs.model?.value||"Model unavailable";
    const year=attrs.model_year?.value||"Year unavailable";
    if(state.consentRecorded){
      await persistIncidentVehicle();
    }else if(preview.status==="ERROR"){
      const fallback=operatorBodyClass?" Operator-selected body class "+operatorBodyClass+" is retained as an operator observation.":"";
      message("vin-status","VIN recorded with validation status "+checked.validationStatus+" ("+checked.checksumStatus+"). Public NHTSA vPIC is unavailable ("+(preview.decode_error_code||"PROVIDER_UNAVAILABLE")+"); no manufacturer specifications were inferred."+fallback+" Owner consent is still required before incident persistence and evidence capture.");
    }else{
      const classSource=attrs.body_class?.source||(operatorBodyClass?"OPERATOR_SELECTED":"UNAVAILABLE");
      const operatorNote=operatorBodyClass?" Operator-selected class "+operatorBodyClass+" is retained separately from manufacturer-reported specifications.":"";
      message("vin-status","VIN validation: "+checked.validationStatus+" ("+checked.checksumStatus+"). Public NHTSA vPIC decode: "+year+" "+make+" "+model+" · "+bodyClass+" ["+classSource+"]. Manufacturer-reported attributes and operator observations remain separately attributed; neither is a physical measurement or proof of identity."+operatorNote+" Owner consent is still required before incident persistence and evidence capture.");
    }
  }catch(error){message("vin-status",error.message,true);}
});

function bytesToBase64(bytes){
  let binary="";const chunk=0x8000;
  for(let offset=0;offset<bytes.length;offset+=chunk)binary+=String.fromCharCode(...bytes.subarray(offset,Math.min(offset+chunk,bytes.length)));
  return btoa(binary);
}
async function sha256Hex(buffer){
  const digest=await crypto.subtle.digest("SHA-256",buffer);
  return Array.from(new Uint8Array(digest),(value)=>value.toString(16).padStart(2,"0")).join("");
}
async function refreshOfflineQueueStatus(){
  const statusNode=byId("offline-queue-status"),button=byId("sync-queued-evidence");
  if(!statusNode||!button)return;
  if(offlineEvidenceQueueError||!offlineEvidenceQueue){
    state.pendingQueueCount=Number.POSITIVE_INFINITY;state.queueStatusUnavailable=true;state.queueScopeVerified=false;updateSealButton();
    statusNode.textContent="Local queue unavailable: "+(offlineEvidenceQueueError?.message||"INDEXEDDB_UNAVAILABLE");
    statusNode.classList.add("error");button.disabled=true;return;
  }
  if(!state.sessionId||!state.tenantId||!state.actorId){
    state.pendingQueueCount=0;state.queueStatusUnavailable=false;state.queueScopeVerified=false;updateSealButton();
    statusNode.textContent="Connect with a verified operator identity and open a capture session to use local recovery.";
    button.disabled=true;return;
  }
  try{
    const snapshot=await offlineEvidenceQueue.status(state.sessionId,{tenantId:state.tenantId,actorId:state.actorId});
    const pending=snapshot.pending,uploaded=snapshot.uploaded;
    state.pendingQueueCount=pending;state.queueStatusUnavailable=false;state.queueScopeVerified=true;
    statusNode.textContent=pending
      ? pending+" original"+(pending===1?"":"s")+" pending locally · "+uploaded+" upload-confirmed · "+(navigator.onLine?"ready to retry":"device offline")+(state.queueLastError?" · last error: "+state.queueLastError:"")
      : snapshot.total+" queued record"+(snapshot.total===1?"":"s")+" · all uploads confirmed; original bytes discarded from local queue";
    statusNode.classList.toggle("error",Boolean(state.queueLastError));
    button.disabled=pending===0||!state.token||!navigator.onLine||state.sealed;updateSealButton();
  }catch(error){
    statusNode.textContent="Queue status failed: "+error.message;statusNode.classList.add("error");button.disabled=true;state.pendingQueueCount=Number.POSITIVE_INFINITY;state.queueStatusUnavailable=true;state.queueScopeVerified=false;updateSealButton();
  }
}
async function syncQueuedEvidence(){
  if(!offlineEvidenceQueue||!state.sessionId||!state.tenantId||!state.actorId||!state.token)return;
  const button=byId("sync-queued-evidence");button.disabled=true;
  message("offline-queue-status","Uploading pending originals in order…");
  try{
    const result=await offlineEvidenceQueue.syncSession({
      sessionId:state.sessionId,tenantId:state.tenantId,actorId:state.actorId,keyMaterial:state.token,
      upload:async(record)=>{
        await api("/v1/capture-sessions/"+state.sessionId+"/artifacts",state.token,{method:"POST",body:JSON.stringify({
          request_id:record.requestId,artifact_id:record.artifactId,slot:record.slot,
          payload_base64:bytesToBase64(record.bytes),sha256:record.sha256
        })});
        const label=labelForSlot(record.slot);
        state.artifacts.set(record.slot,{artifactId:record.artifactId,sha256:record.sha256,byteLength:record.byteLength,label});
        const refs=state.slotRefs.get(record.slot);
        if(refs){await queuePreview(new Blob([record.bytes],{type:record.mimeType||"application/octet-stream"}),record.slot,refs.preview);refs.meta.textContent="Uploaded · "+record.byteLength.toLocaleString()+" bytes · SHA-256 verified";refs.meta.classList.add("done");refs.meta.classList.remove("error");}
      }
    });
    if(result.error){
      state.queueLastError=result.error;
      const label="Upload stopped at queued item "+result.blockedAtQueueId+": "+result.error+". Originals remain stored locally for retry.";
      message("offline-queue-status",label,true);renderExceptionPanel();updateSealButton();
    }else{
      state.queueLastError=null;
      message("offline-queue-status",result.uploaded+" pending original(s) uploaded and accepted by server.",false);
      const readiness=await api("/v1/capture-sessions/"+state.sessionId+"/evidence-readiness",state.token);
      for(const artifact of readiness.registered_artifacts||[]){
        const label=labelForSlot(artifact.slot);
        state.artifacts.set(artifact.slot,{artifactId:artifact.artifact_id,sha256:artifact.sha256,byteLength:artifact.byte_length,label});
      }
      state.activeExceptions=readiness.active_capture_exceptions||[];
      renderExceptionPanel();updateSealButton();
    }
  }catch(error){
    state.queueLastError=error.message;
    message("offline-queue-status",error.message+" · queued originals were retained for retry.",true);
  }finally{
    await refreshOfflineQueueStatus();
    button.disabled=button.disabled||state.qualityRecorded||state.sealed||state.capturePaused;
  }
}
async function queuePreview(file,slot,preview){
  if(!(preview instanceof HTMLCanvasElement))return false;
  let bitmap;
  try{
    bitmap=await createImageBitmap(file);
    const scale=Math.min(1,480/Math.max(bitmap.width,bitmap.height));
    preview.width=Math.max(1,Math.round(bitmap.width*scale));preview.height=Math.max(1,Math.round(bitmap.height*scale));
    const context=preview.getContext("2d",{alpha:false});if(!context)return false;
    context.drawImage(bitmap,0,0,preview.width,preview.height);preview.hidden=false;return true;
  }catch{return false;}
  finally{bitmap?.close?.();}
}
function renderCaptureSlots(readiness=null){
  const grid=byId("slot-grid"),quality=byId("quality-grid");grid.replaceChildren();quality.replaceChildren();
  state.artifacts.clear();state.slotRefs=new Map();
  const knownArtifacts=readiness?.registered_artifacts||[];
  state.qualityResults=readiness?.quality_results||{};state.activeExceptions=readiness?.active_capture_exceptions||[];
  captureSlots().forEach(([slot,label])=>{
    const existing=knownArtifacts.find(item=>item.slot===slot);
    const localQueueRecords=offlineEvidenceQueue&&state.sessionId&&state.tenantId&&state.actorId?offlineEvidenceQueue.status(state.sessionId,{tenantId:state.tenantId,actorId:state.actorId}).then(s=>s.records.filter(r=>r.slot===slot&&!r.uploaded)):Promise.resolve([]);
    if(existing)state.artifacts.set(slot,{artifactId:existing.artifact_id,sha256:existing.sha256,byteLength:existing.byte_length,label});
    const card=document.createElement("div");card.className="slot-card";
    const heading=document.createElement("h4");heading.textContent=label;
    const input=document.createElement("input");input.type="file";input.accept="image/*";input.capture="environment";input.setAttribute("aria-label","Capture "+label);
    input.disabled=state.qualityRecorded||state.sealed||state.capturePaused;
    const meta=document.createElement("div");meta.className="slot-meta";
    meta.textContent=existing?"Previously uploaded · "+existing.byte_length.toLocaleString()+" bytes · SHA-256 "+existing.sha256.slice(0,12)+"…":"Original image not uploaded";
    void localQueueRecords.then(records=>{if(!existing&&records.length){meta.textContent="Saved locally · "+records[records.length-1].byteLength.toLocaleString()+" bytes · awaiting retry";meta.classList.add("pending");input.disabled=state.qualityRecorded||state.sealed||state.capturePaused;}});
    if(existing)meta.classList.add("done");
    const preview=document.createElement("canvas");preview.className="slot-preview";preview.setAttribute("aria-label","Safe local preview for "+label);preview.hidden=true;
    state.slotRefs.set(slot,{meta,preview,input});
    input.addEventListener("change",async()=>{
      const file=input.files&&input.files[0];if(!file)return;
      if(!file.type.startsWith("image/")||file.size<=0||file.size>MAX_BYTES){meta.textContent="Choose a non-empty image no larger than 25 MiB.";meta.classList.add("error");input.value="";return;}
      input.disabled=true;meta.textContent="Saving original to this browser before upload…";meta.classList.remove("done","error");
      try{
        if(!offlineEvidenceQueue)throw new Error(offlineEvidenceQueueError?.message||"INDEXEDDB_UNAVAILABLE");
        if(!state.tenantId||!state.actorId)throw new Error("SERVER_IDENTITY_NOT_VERIFIED");
        let advisoryReport=null;try{advisoryReport=await analyzeImageFile(file);}catch{advisoryReport=null;}
        const advisoryText=summarizeQualityReport(advisoryReport);
        await offlineEvidenceQueue.queueFile({sessionId:state.sessionId,tenantId:state.tenantId,actorId:state.actorId,slot,file,keyMaterial:state.token});
        await queuePreview(file,slot,preview);
        meta.textContent="Saved locally · pending upload · "+file.size.toLocaleString()+" bytes · "+advisoryText;meta.classList.remove("done");if(advisoryReport&&!advisoryReport.passed)meta.classList.add("quality-warning");
        await refreshOfflineQueueStatus();
        if(navigator.onLine)await syncQueuedEvidence();
        renderExceptionPanel();updateSealButton();
      }catch(error){state.queueLastError=error.message;state.queueStatusUnavailable=true;state.pendingQueueCount=Number.POSITIVE_INFINITY;meta.textContent=error.message;meta.classList.add("error");updateSealButton();}
      finally{input.disabled=state.qualityRecorded||state.sealed||state.capturePaused;}
    });
    card.append(heading,input,meta,preview);grid.append(card);
    const row=document.createElement("div");row.className="quality-item";
    const name=document.createElement("span");name.textContent=label;
    const select=document.createElement("select");select.dataset.slot=slot;
    for(const [value,text] of [["","Not checked"],["usable","Usable"],["retake","Needs retake"]]){const option=document.createElement("option");option.value=value;option.textContent=text;select.append(option);}
    if(Object.prototype.hasOwnProperty.call(state.qualityResults,slot))select.value=state.qualityResults[slot]?"usable":"retake";
    select.disabled=state.qualityRecorded||state.sealed;
    select.addEventListener("change",updateSealButton);row.append(name,select);quality.append(row);
  });
  byId("resume-capture").hidden=!state.capturePaused;
  byId("resume-capture").disabled=!state.capturePaused;
  renderExceptionPanel();
  updateSealButton();
  void refreshOfflineQueueStatus();
}
function renderExceptionPanel(){
  const select=byId("exception-slot"),list=byId("exception-list");
  if(!select||!list)return;
  const activeSlots=new Set(state.activeExceptions.map(item=>item.slot));
  const available=captureSlots().filter(([slot])=>!state.artifacts.has(slot)&&!activeSlots.has(slot));
  select.replaceChildren();
  const placeholder=document.createElement("option");placeholder.value="";placeholder.textContent="Select missing required view";select.append(placeholder);
  available.forEach(([slot,label])=>{const option=document.createElement("option");option.value=slot;option.textContent=label;select.append(option);});
  select.disabled=state.capturePaused||state.qualityRecorded||state.sealed||available.length===0;
  byId("exception-reason").disabled=select.disabled;
  byId("exception-explanation").disabled=select.disabled;
  byId("record-exception").disabled=select.disabled;
  list.replaceChildren();
  if(!state.activeExceptions.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No active capture exceptions.";list.append(empty);return;}
  state.activeExceptions.forEach(item=>{
    const row=document.createElement("article");row.className="case-list-item";
    const info=document.createElement("div");info.className="case-list-info";
    const title=document.createElement("strong");title.textContent=item.slot+" · "+item.reason_code;
    const detail=document.createElement("span");detail.textContent=item.explanation+" · recorded by "+item.recorded_by;
    info.append(title,detail);row.append(info);
    const actions=document.createElement("div");actions.className="exception-actions";
    if(state.artifacts.has(item.slot)){
      const retry=document.createElement("button");retry.type="button";retry.className="button secondary";retry.textContent="Resolve: captured after retry";
      retry.disabled=state.capturePaused||state.qualityRecorded||state.sealed;
      retry.addEventListener("click",()=>resolveException(item.slot,"CAPTURED_AFTER_RETRY","Required view captured after retry."));
      actions.append(retry);
    }
    const close=document.createElement("button");close.type="button";close.className="button quiet";close.textContent="Close exception (view still required)";
    close.disabled=state.capturePaused||state.qualityRecorded||state.sealed;
    close.addEventListener("click",()=>resolveException(item.slot,"NO_LONGER_APPLICABLE","Condition no longer applies; required capture remains outstanding."));
    actions.append(close);row.append(actions);list.append(row);
  });
}
async function resolveException(slot,resolutionCode,explanation){
  try{
    await api("/v1/capture-sessions/"+state.sessionId+"/exceptions/resolve",state.token,{method:"POST",body:JSON.stringify({request_id:uuid(),slot,resolution_code:resolutionCode,explanation})});
    const readiness=await api("/v1/capture-sessions/"+state.sessionId+"/evidence-readiness",state.token);
    state.activeExceptions=readiness.active_capture_exceptions||[];
    renderExceptionPanel();
    message("exception-status",resolutionCode==="CAPTURED_AFTER_RETRY"?"Exception resolved with a registered retry capture.":"Exception closed; the required view remains outstanding and cannot be omitted from sealing.");
  }catch(error){message("exception-status",error.message,true);}
}
function updateCaptureProgress(){
  const accepted=captureSlots().filter(([slot])=>state.artifacts.has(slot)).length;
  const total=captureSlots().length;
  const label=byId("capture-progress-label"),queueLabel=byId("capture-progress-queue-label"),detail=byId("capture-progress-detail"),bar=byId("capture-progress-bar"),fill=byId("capture-progress-fill");
  if(!label||!queueLabel||!detail||!bar||!fill)return;
  label.textContent=accepted+" of "+total+" originals accepted";
  bar.setAttribute("aria-valuemax",String(total));
  bar.setAttribute("aria-valuenow",String(accepted));
  fill.style.width=(accepted/total*100)+"%";
  if(state.queueStatusUnavailable||!state.queueScopeVerified){
    queueLabel.textContent="Queue status not verified";
    detail.textContent="Local queue status could not be verified. Sealing remains disabled until it is checked.";
  }else if(state.pendingQueueCount>0){
    queueLabel.textContent=state.pendingQueueCount+" pending upload"+(state.pendingQueueCount===1?"":"s");
    detail.textContent="Pending originals are encrypted on this device and must upload successfully before sealing.";
  }else{
    queueLabel.textContent="No pending uploads";
    detail.textContent="An original counts only after the server accepts it.";
  }
}
function updateSealButton(){
  updateCaptureProgress();
  const allUploaded=captureSlots().every(([slot])=>state.artifacts.has(slot));
  const allChecked=state.qualityRecorded||Array.from(byId("quality-grid").querySelectorAll("select")).every((node)=>node.value!=="");
  const queueClear=state.pendingQueueCount===0&&!state.queueStatusUnavailable&&state.queueScopeVerified;
  byId("seal-case").disabled=!allUploaded||!allChecked||!queueClear||state.sealed||state.capturePaused;
  byId("seal-case").textContent=state.qualityRecorded?"Retry evidence sealing":!queueClear?"Upload pending originals before sealing":"Record checks and seal evidence";
}
byId("seal-case").addEventListener("click",async()=>{
  const button=byId("seal-case");button.disabled=true;
  try{
    if(!state.qualityRecorded){
      const results={};byId("quality-grid").querySelectorAll("select").forEach((node)=>{results[node.dataset.slot]=node.value==="usable";});
      await api("/v1/capture-sessions/"+state.sessionId+"/quality",state.token,{method:"POST",body:JSON.stringify({request_id:uuid(),results})});
      state.qualityRecorded=true;state.qualityResults=results;
      byId("quality-grid").querySelectorAll("select").forEach((node)=>node.disabled=true);
      byId("slot-grid").querySelectorAll("input[type=file]").forEach((node)=>node.disabled=true);
    }
    const sealed=await api("/v1/capture-sessions/"+state.sessionId+"/seal",state.token,{method:"POST",body:JSON.stringify({request_id:uuid()})});
    state.sealed=true;message("seal-status","Evidence sealed. Manifest SHA-256: "+sealed.manifest_digest);button.textContent="Evidence sealed";
    byId("slot-grid").querySelectorAll("input[type=file]").forEach((node)=>node.disabled=true);
    byId("quality-grid").querySelectorAll("select").forEach((node)=>node.disabled=true);
    updateSealButton();refreshCaseList();
  }catch(error){message("seal-status",error.message,true);updateSealButton();}
});
byId("resume-capture").addEventListener("click",async()=>{
  const button=byId("resume-capture");button.disabled=true;
  try{
    await api("/v1/capture-sessions/"+state.sessionId+"/resume",state.token,{method:"POST",body:JSON.stringify({request_id:uuid(),reason:"Operator resumed capture in workbench"})});
    const readiness=await api("/v1/capture-sessions/"+state.sessionId+"/evidence-readiness",state.token);
    state.capturePaused=Boolean(readiness.capture_paused);state.qualityRecorded=Boolean(readiness.quality_recorded);state.qualityResults=readiness.quality_results||{};state.activeExceptions=readiness.active_capture_exceptions||[];state.sealed=Boolean(readiness.sealed);message("seal-status","Capture resumed. Safety remains the operator's responsibility.");
    renderCaptureSlots(readiness);
  }catch(error){message("seal-status",error.message,true);button.disabled=false;}
});
async function refreshCaseList(){
  const container=byId("case-list");if(!container)return;
  container.replaceChildren();
  const status=byId("case-list-status");status.textContent="Loading persistent cases…";status.classList.remove("error");
  try{
    const cases=await api("/v1/claim-cases?limit=50",state.token);
    status.textContent=cases.length?cases.length+" recent case(s)":"No persistent cases yet.";
    cases.forEach((item)=>{
      const row=document.createElement("article");row.className="case-list-item";
      const info=document.createElement("div");info.className="case-list-info";
      const title=document.createElement("strong");title.textContent="Claim "+item.claim_id;
      const detail=document.createElement("span");detail.textContent=(item.state||"UNKNOWN")+" · "+(item.created_at||"Created date unavailable");
      info.append(title,detail);
      const button=document.createElement("button");button.type="button";button.className="button secondary";button.textContent="Resume";
      button.addEventListener("click",()=>openClaimCase(item,button));
      row.append(info,button);container.append(row);
    });
  }catch(error){status.textContent="Unable to load cases: "+error.message;status.classList.add("error");}
}
async function openClaimCase(item,button){
  if(button)button.disabled=true;
  try{
    const session=await api("/v1/capture-sessions/"+item.capture_session_id,state.token);
    const readiness=await api("/v1/capture-sessions/"+item.capture_session_id+"/evidence-readiness",state.token);
    state.claimId=item.claim_id;state.sessionId=item.capture_session_id;state.captureProtocolVersion=session.capture_protocol_version||item.capture_protocol_version||readiness.capture_protocol_version||DEFAULT_CAPTURE_PROTOCOL;byId("capture-protocol-version").value=state.captureProtocolVersion;state.queueScopeVerified=false;state.pendingQueueCount=0;state.queueStatusUnavailable=false;byId("owner-token").value="";byId("consent-check").checked=false;byId("vin-input").value="";
    state.consentRecorded=Boolean(readiness.consent_active);
    state.vehicleRecorded=Boolean(readiness.vehicle_reference_present);
    state.sealed=Boolean(readiness.sealed);
    state.qualityRecorded=Boolean(readiness.quality_recorded);
    state.capturePaused=Boolean(readiness.capture_paused);
    state.qualityResults=readiness.quality_results||{};state.activeExceptions=readiness.active_capture_exceptions||[];
    state.artifacts.clear();state.previews.forEach((url)=>URL.revokeObjectURL(url));state.previews.clear();
    byId("case-id").textContent="CLAIM ID  "+state.claimId+"\nCAPTURE SESSION  "+state.sessionId;show("case-id");
    show("consent-panel",!state.consentRecorded);
    show("vin-panel",state.consentRecorded&&!state.vehicleRecorded);
    show("capture-panel",state.consentRecorded&&state.vehicleRecorded);
    if(state.consentRecorded&&state.vehicleRecorded){
      renderCaptureSlots(readiness);
      message("seal-status",state.capturePaused?"Capture is paused. Resume only when the scene is safe.":state.sealed?"Evidence is already sealed; this view is read-only.":state.qualityRecorded?"Quality checks were already recorded. Use Retry evidence sealing to finish the interrupted seal operation.":"Case resumed. Existing server-registered originals and prior quality checks are restored.");
    }
    message("consent-status","Existing case selected. Owner consent status is server-authoritative.");
    message("vin-status","Existing vehicle-reference status is server-authoritative.");
  }catch(error){message("case-list-status","Unable to resume case: "+error.message,true);}
  finally{if(button)button.disabled=false;}
}
byId("refresh-queue").addEventListener("click",refreshQueue);
byId("review-session-lookup-form").addEventListener("submit",async(event)=>{
  event.preventDefault();
  const sessionId=byId("review-session-id").value.trim();
  const button=event.currentTarget.querySelector('button[type="submit"]');
  if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(sessionId)){
    message("review-session-status","Enter a valid capture session UUID.",true);return;
  }
  button.disabled=true;message("review-session-status","Loading sealed session…");
  try{
    const details=await api("/v1/review-sessions/"+encodeURIComponent(sessionId),state.token);
    byId("review-queue").replaceChildren(renderReviewCase(details));
    message("review-session-status",details.review?"Reviewed session loaded.":"Session loaded; complete the independent review to unlock reporting.");
  }catch(error){message("review-session-status",error.message,true);}
  finally{button.disabled=false;}
});

function sniffImageType(buffer){
  const b=new Uint8Array(buffer);
  if(b.length>=8&&b[0]===137&&b[1]===80&&b[2]===78&&b[3]===71)return "image/png";
  if(b.length>=3&&b[0]===255&&b[1]===216&&b[2]===255)return "image/jpeg";
  if(b.length>=12&&String.fromCharCode(...b.slice(0,4))==="RIFF"&&String.fromCharCode(...b.slice(8,12))==="WEBP")return "image/webp";
  if(b.length>=6&&(String.fromCharCode(...b.slice(0,6))==="GIF87a"||String.fromCharCode(...b.slice(0,6))==="GIF89a"))return "image/gif";
  return "application/octet-stream";
}
async function loadReviewImage(sessionId,artifact,image,status){
  status.textContent="Retrieving original…";
  try{
    const response=await fetch(API+"/v1/review-sessions/"+sessionId+"/artifacts/"+artifact.artifact_id,{headers:{Authorization:"Bearer "+state.token,"Cache-Control":"no-store"},cache:"no-store"});
    if(!response.ok)throw new Error("EVIDENCE_RETRIEVAL_FAILED_"+response.status);
    const buffer=await response.arrayBuffer(),mime=sniffImageType(buffer);
    if(!mime.startsWith("image/"))throw new Error("Original is not a browser-previewable image format.");
    const url=URL.createObjectURL(new Blob([buffer],{type:mime}));state.previews.set("review-"+artifact.artifact_id,url);
    image.src=url;image.hidden=false;status.textContent="Original retrieved · "+artifact.byte_length.toLocaleString()+" bytes";
  }catch(error){status.textContent=error.message;}
}
function reportField(labelText, control) {
  const label=document.createElement("label");label.className="report-field";
  const caption=document.createElement("span");caption.textContent=labelText;
  label.append(caption,control);return label;
}
function localDateInputValue() {
  const date=new Date();
  return [date.getFullYear(),String(date.getMonth()+1).padStart(2,"0"),String(date.getDate()).padStart(2,"0")].join("-");
}
function reportInput(type,value="",placeholder="") {
  const input=document.createElement("input");input.type=type;input.value=value;
  if(placeholder)input.placeholder=placeholder;return input;
}
function reportTextArea(value="",placeholder="") {
  const area=document.createElement("textarea");area.value=value;area.placeholder=placeholder;return area;
}
async function reportFetch(path,options={}) {
  const headers=new Headers(options.headers||{});
  headers.set("Authorization","Bearer "+state.token);
  headers.set("Cache-Control","no-store");
  const response=await fetch(API+path,{...options,headers,cache:"no-store"});
  if(!response.ok){
    let detail="REPORT_REQUEST_FAILED_"+response.status;
    try{const body=await response.json();if(typeof body.detail==="string")detail=body.detail;}catch{}
    throw new Error(detail);
  }
  return response;
}
function reportDownloadLink(blob,key,filename,label) {
  const old=state.previews.get(key);if(old)URL.revokeObjectURL(old);
  const url=URL.createObjectURL(blob);state.previews.set(key,url);
  const link=document.createElement("a");link.className="button secondary";link.href=url;link.download=filename;link.textContent=label;
  return link;
}
function appendReportDownloads(container,sessionId,reportId,jsonArtifactId,revision,pdfBlob,jsonBlob,pdfSha,jsonSha) {
  container.replaceChildren();
  const metadata=document.createElement("p");metadata.className="muted";
  metadata.textContent="Report revision "+revision+" · PDF artifact "+reportId+" · JSON carrier artifact "+jsonArtifactId+" · PDF SHA-256 "+pdfSha+" · JSON SHA-256 "+jsonSha;
  const links=document.createElement("div");links.className="report-downloads";
  links.append(
    reportDownloadLink(pdfBlob,"damage-report-pdf-"+reportId,"claim2car-damage-report-"+sessionId+"-r"+revision+".pdf","Download PDF"),
    reportDownloadLink(jsonBlob,"damage-report-json-"+reportId,"claim2car-damage-report-"+sessionId+"-r"+revision+".json","Download JSON")
  );
  container.append(metadata,links);
}
function renderDamageReportBuilder(item) {
  const section=document.createElement("section");section.className="report-builder";
  const heading=document.createElement("h4");heading.textContent="Evidence-linked damage assessment";
  const disclosure=document.createElement("p");disclosure.className="report-disclosure";
  disclosure.textContent="Human-authored report only. A bounding box identifies a suspect image region; it is not a measured dimension, calibrated geometry, structural-severity determination, causation finding, or repairability conclusion.";
  section.append(heading,disclosure);
  const supportedTypes=new Set(["image/jpeg","image/png","image/webp"]);
  const images=(item.artifacts||[]).filter(artifact=>supportedTypes.has(artifact.mime_type)&&artifact.mime_type_signature_verified===true);
  if(!images.length){
    const unavailable=document.createElement("p");unavailable.className="inline-status error";
    unavailable.textContent="No signature-verified JPEG, PNG, or WebP evidence image is available for report findings.";
    section.append(unavailable);return section;
  }

  const form=document.createElement("form");form.className="report-form";
  const vehicle=reportInput("text","");vehicle.required=true;vehicle.maxLength=256;vehicle.placeholder="Year, make, model and relevant trim";
  const evidence=document.createElement("select");evidence.required=true;
  images.forEach(artifact=>{const option=document.createElement("option");option.value=artifact.artifact_id;option.textContent=artifact.slot.replaceAll("_"," ")+" · "+artifact.mime_type;evidence.append(option);});
  const component=reportInput("text","Front bumper");component.required=true;component.maxLength=128;
  const location=reportInput("text","Front center");location.required=true;location.maxLength=160;
  const damageType=reportInput("text","Surface abrasion");damageType.required=true;damageType.maxLength=96;
  const observation=reportTextArea("","Describe only what is visible in the selected original image.");observation.required=true;observation.maxLength=1200;
  const findingId="F-"+uuid().slice(0,8);
  const statusSelect=document.createElement("select");
  for(const [value,label] of [["PROVISIONAL","Provisional observation"],["CONFIRMED_BY_REVIEWER","Confirmed by reviewer"],["INCONCLUSIVE","Inconclusive"],["REJECTED","Rejected"]]){
    const option=document.createElement("option");option.value=value;option.textContent=label;statusSelect.append(option);
  }
  const limitations=reportTextArea("Image-space annotation only; not a calibrated measurement, structural-severity determination, causation finding, or repairability conclusion.","Record limitations specific to this finding.");limitations.required=true;limitations.maxLength=1200;

  const boxFieldset=document.createElement("fieldset");boxFieldset.className="report-details";
  const boxLegend=document.createElement("legend");boxLegend.textContent="Suspect region · normalized image coordinates (0–1)";
  const boxGrid=document.createElement("div");boxGrid.className="report-grid";
  const xMin=reportInput("number","0.20");xMin.min="0";xMin.max="1";xMin.step="0.01";
  const yMin=reportInput("number","0.20");yMin.min="0";yMin.max="1";yMin.step="0.01";
  const xMax=reportInput("number","0.70");xMax.min="0";xMax.max="1";xMax.step="0.01";
  const yMax=reportInput("number","0.70");yMax.min="0";yMax.max="1";yMax.step="0.01";
  boxGrid.append(reportField("Left (x min)",xMin),reportField("Top (y min)",yMin),reportField("Right (x max)",xMax),reportField("Bottom (y max)",yMax));
  boxFieldset.append(boxLegend,boxGrid);

  const cameraDetails=document.createElement("details");cameraDetails.className="report-details";
  const cameraSummary=document.createElement("summary");cameraSummary.textContent="Optional manual camera-angle entry";
  const cameraGrid=document.createElement("div");cameraGrid.className="report-grid";
  const yaw=reportInput("number","","Yaw degrees");yaw.min="-360";yaw.max="360";yaw.step="0.1";
  const pitch=reportInput("number","","Pitch degrees");pitch.min="-360";pitch.max="360";pitch.step="0.1";
  const roll=reportInput("number","","Roll degrees");roll.min="-360";roll.max="360";roll.step="0.1";
  cameraGrid.append(reportField("Yaw (manual)",yaw),reportField("Pitch (manual)",pitch),reportField("Roll (manual)",roll));
  const cameraNote=document.createElement("p");cameraNote.className="muted";cameraNote.textContent="Entered values are recorded as MANUAL_ENTRY, not as camera-captured or calibrated measurements.";
  cameraDetails.append(cameraSummary,cameraGrid,cameraNote);

  const estimateDetails=document.createElement("details");estimateDetails.className="report-details";
  const estimateSummary=document.createElement("summary");estimateSummary.textContent="Optional sourced repair estimate line";
  const estimateEnabled=document.createElement("input");estimateEnabled.type="checkbox";
  const estimateToggle=document.createElement("label");estimateToggle.className="report-checkbox";estimateToggle.append(estimateEnabled,document.createTextNode(" Include one estimate line"));
  const estimateGrid=document.createElement("div");estimateGrid.className="report-grid";
  const category=document.createElement("select");
  for(const [value,label] of [["PART","Part"],["BODY_LABOR","Body labor"],["PAINT_LABOR","Paint labor"],["MATERIAL","Material"],["DIAGNOSTIC","Diagnostic"],["CALIBRATION","Calibration"],["SUBLET","Sublet"],["TAX","Tax"],["OTHER","Other"]]){
    const option=document.createElement("option");option.value=value;option.textContent=label;category.append(option);
  }
  const estimateDescription=reportInput("text","","Description");estimateDescription.maxLength=240;
  const quantity=reportInput("number","1");quantity.min="0.0001";quantity.max="100000";quantity.step="0.01";
  const unit=reportInput("text","hours");unit.maxLength=24;
  const unitPrice=reportInput("number","","Unit price in USD");unitPrice.min="0";unitPrice.max="10000000";unitPrice.step="0.01";
  const sourceName=reportInput("text","","Source name");sourceName.maxLength=120;
  const sourceReference=reportInput("text","","Quote / catalog reference");sourceReference.maxLength=160;
  const effectiveDate=reportInput("date",localDateInputValue());
  estimateGrid.append(reportField("Category",category),reportField("Description",estimateDescription),reportField("Quantity",quantity),reportField("Unit",unit),reportField("Unit price (USD)",unitPrice),reportField("Source name",sourceName),reportField("Source reference",sourceReference),reportField("Effective date",effectiveDate));
  estimateDetails.append(estimateSummary,estimateToggle,estimateGrid);

  const submit=document.createElement("button");submit.type="submit";submit.className="button primary";submit.textContent="Generate PDF + JSON report";
  const statusMessage=document.createElement("div");statusMessage.className="inline-status";
  const resultPanel=document.createElement("div");resultPanel.className="report-result-panel";
  form.append(
    reportField("Vehicle description",vehicle),
    reportField("Original evidence image",evidence),
    reportField("Vehicle component",component),
    reportField("Vehicle location",location),
    reportField("Observed damage type",damageType),
    reportField("Reviewer observation",observation),
    boxFieldset,
    reportField("Finding status",statusSelect),
    reportField("Finding limitations",limitations),
    cameraDetails,estimateDetails,submit,statusMessage,resultPanel
  );

  let pendingRequest=null;
  form.addEventListener("input",()=>{pendingRequest=null;});
  form.addEventListener("submit",async(event)=>{
    event.preventDefault();if(submit.disabled)return;
    const controls=Array.from(form.querySelectorAll("input,select,textarea"));
    try{
      if(!pendingRequest){
        pendingRequest=buildDamageAssessmentRequest({
          requestId:uuid(),
          vehicleDescription:vehicle.value,
          finding:{
            findingId,component:component.value,vehicleLocation:location.value,damageType:damageType.value,
            observation:observation.value,evidenceArtifactId:evidence.value,
            bbox:{xMin:xMin.value,yMin:yMin.value,xMax:xMax.value,yMax:yMax.value},
            status:statusSelect.value,limitations:limitations.value,
          },
          cameraAngle:{yawDegrees:yaw.value,pitchDegrees:pitch.value,rollDegrees:roll.value},
          estimate:estimateEnabled.checked?{
            lineId:"L-"+uuid().slice(0,8),category:category.value,description:estimateDescription.value,
            quantity:quantity.value,unit:unit.value,unitPriceDollars:unitPrice.value,
            sourceName:sourceName.value,sourceReference:sourceReference.value,effectiveDate:effectiveDate.value,
          }:null,
        });
      }
      controls.forEach(control=>{control.disabled=true;});submit.disabled=true;
      statusMessage.classList.remove("error");statusMessage.textContent="Generating and registering the evidence-linked report…";
      const path="/v1/review-sessions/"+encodeURIComponent(item.session_id)+"/damage-assessment-report";
      const response=await reportFetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(pendingRequest)});
      const pdfBlob=await response.blob();
      const reportId=response.headers.get("X-Report-Artifact-ID");
      const jsonId=response.headers.get("X-Report-JSON-Artifact-ID");
      const revision=response.headers.get("X-Report-Revision")||"1";
      const pdfSha=response.headers.get("X-Report-SHA256")||"";
      const jsonSha=response.headers.get("X-Report-JSON-SHA256")||"";
      if(!reportId||!jsonId||!pdfBlob.size)throw new Error("REPORT_RESPONSE_METADATA_MISSING");
      const pdfLink=reportDownloadLink(pdfBlob,"damage-report-pdf-"+reportId,"claim2car-damage-report-"+item.session_id+"-r"+revision+".pdf","Download PDF");
      const metadata=document.createElement("p");metadata.className="muted";metadata.textContent="Revision "+revision+" · Report artifact "+reportId+" · PDF SHA-256 "+pdfSha;
      resultPanel.replaceChildren(metadata,pdfLink);
      try{
        const jsonPath="/v1/review-sessions/"+encodeURIComponent(item.session_id)+"/damage-assessment-reports/"+encodeURIComponent(reportId)+"/json";
        const jsonResponse=await reportFetch(jsonPath,{method:"GET"});
        const jsonBlob=await jsonResponse.blob();
        const jsonLink=reportDownloadLink(jsonBlob,"damage-report-json-"+jsonId,"claim2car-damage-report-"+item.session_id+"-r"+revision+".json","Download JSON carrier");
        const jsonMeta=document.createElement("p");jsonMeta.className="muted";jsonMeta.textContent="JSON carrier artifact "+jsonId+" · SHA-256 "+(jsonResponse.headers.get("X-Report-JSON-SHA256")||jsonSha);
        resultPanel.append(jsonMeta,jsonLink);
      }catch(jsonError){
        const warning=document.createElement("p");warning.className="error";warning.textContent="PDF is registered; JSON carrier retrieval failed: "+jsonError.message;resultPanel.append(warning);
      }
      statusMessage.textContent="Report revision "+revision+" is durably registered. Save both artifacts with the case record.";
      submit.textContent="Report registered";
    }catch(error){
      statusMessage.textContent=error.message;statusMessage.classList.add("error");
      controls.forEach(control=>{control.disabled=false;});submit.disabled=false;
    }
  });
  section.append(form);

  const retrieveForm=document.createElement("form");retrieveForm.className="report-retrieve-form";
  const retrieveHeading=document.createElement("h5");retrieveHeading.textContent="Retrieve an existing report";
  const reportIdInput=reportInput("text","");reportIdInput.required=true;reportIdInput.maxLength=36;reportIdInput.placeholder="Report artifact UUID";
  const retrieveButton=document.createElement("button");retrieveButton.type="submit";retrieveButton.className="button secondary";retrieveButton.textContent="Load report";
  const retrieveStatus=document.createElement("div");retrieveStatus.className="inline-status";
  const retrieveResult=document.createElement("div");retrieveResult.className="report-result-panel";
  retrieveForm.append(retrieveHeading,reportField("Report artifact ID",reportIdInput),retrieveButton,retrieveStatus,retrieveResult);
  retrieveForm.addEventListener("submit",async(event)=>{
    event.preventDefault();retrieveButton.disabled=true;retrieveStatus.classList.remove("error");
    try{
      const reportId=reportIdInput.value.trim();
      const path="/v1/review-sessions/"+encodeURIComponent(item.session_id)+"/damage-assessment-reports/"+encodeURIComponent(reportId);
      const pdfResponse=await reportFetch(path,{method:"GET"});
      const jsonResponse=await reportFetch(path+"/json",{method:"GET"});
      const pdfBlob=await pdfResponse.blob(),jsonBlob=await jsonResponse.blob();
      const revision=pdfResponse.headers.get("X-Report-Revision")||"unknown";
      appendReportDownloads(retrieveResult,item.session_id,reportId,
        jsonResponse.headers.get("X-Report-JSON-Artifact-ID")||"",revision,pdfBlob,jsonBlob,
        pdfResponse.headers.get("X-Report-SHA256")||"",jsonResponse.headers.get("X-Report-JSON-SHA256")||"");
      retrieveStatus.textContent="Existing report verified and retrieved.";
    }catch(error){retrieveStatus.textContent=error.message;retrieveStatus.classList.add("error");}
    finally{retrieveButton.disabled=false;}
  });
  section.append(retrieveForm);
  return section;
}

function renderDestinationAssessmentForm(item){
  const section=document.createElement("section");section.className="workflow-panel";
  const heading=document.createElement("h4");heading.textContent="Preliminary destination assessment";
  const note=document.createElement("p");note.className="muted";note.textContent="Reviewer classification controls which partner directory is shown. It is not a final total-loss, repairability, safety, or insurer determination.";
  const form=document.createElement("form");form.className="review-form";
  const category=document.createElement("select");
  for(const [value,label] of [["TOTAL_LOSS_LIKELY","Likely total loss · show dealerships"],["REPAIR_LIKELY","Likely repairable · show repair shops"],["INDETERMINATE","Indeterminate · no partner category"]]){
    const option=document.createElement("option");option.value=value;option.textContent=label;category.append(option);
  }
  const confidence=document.createElement("input");confidence.type="number";confidence.min="0";confidence.max="1";confidence.step="0.01";confidence.value="0.70";confidence.required=true;
  const rationale=document.createElement("textarea");rationale.required=true;rationale.minLength=8;rationale.maxLength=2000;rationale.placeholder="Evidence-grounded reason for the preliminary category.";
  const limitations=document.createElement("textarea");limitations.required=true;limitations.minLength=8;limitations.maxLength=2000;limitations.value="Preliminary evidence-based routing category only; not a final total-loss or repairability determination. Hidden damage and insurer valuation are not established.";
  const submit=document.createElement("button");submit.type="submit";submit.className="button secondary";submit.textContent="Record preliminary assessment";
  const status=document.createElement("div");status.className="inline-status";
  form.append(reportField("Preliminary category",category),reportField("Reviewer confidence (0–1)",confidence),reportField("Rationale",rationale),reportField("Limitations",limitations),submit,status);
  form.addEventListener("submit",async(event)=>{
    event.preventDefault();submit.disabled=true;
    try{
      const result=await api("/v1/review-sessions/"+encodeURIComponent(item.session_id)+"/destination-assessment",state.token,{
        method:"POST",body:JSON.stringify({assessment_id:uuid(),category:category.value,confidence:Number(confidence.value),rationale:rationale.value.trim(),limitations:limitations.value.trim(),assessment_version:"reviewer-routing-v1"})
      });
      status.textContent="Preliminary assessment recorded · "+result.category+" · "+result.assessment_id;
      form.querySelectorAll("input,select,textarea,button").forEach(node=>node.disabled=true);
    }catch(error){status.textContent=error.message;status.classList.add("error");submit.disabled=false;}
  });
  section.append(heading,note,form);return section;
}

function renderReviewCase(item){
  const card=document.createElement("article");card.className="review-card";
  const artifactCount=item.artifact_count??(item.artifacts||[]).length;
  const title=document.createElement("h3");title.textContent="Sealed case · "+artifactCount+" evidence items";
  const digest=document.createElement("p");digest.className="muted";digest.textContent="Manifest SHA-256 · "+item.manifest_digest;
  const id=document.createElement("div");id.className="case-id";id.textContent=item.session_id;
  const artifacts=document.createElement("div");artifacts.className="artifact-grid";
  (item.artifacts||[]).forEach((artifact)=>{
    const tile=document.createElement("div");tile.className="artifact-tile";
    const name=document.createElement("strong");name.textContent=artifact.slot.replaceAll("_"," ");
    const image=document.createElement("img");image.alt="Original evidence "+artifact.slot;image.hidden=true;
    const status=document.createElement("div");status.className="slot-meta";
    const button=document.createElement("button");button.type="button";button.className="button secondary";button.textContent="Retrieve original";
    button.addEventListener("click",()=>loadReviewImage(item.session_id,artifact,image,status));
    tile.append(name,image,button,status);artifacts.append(tile);
  });
  card.append(title,digest,id,artifacts);
  if(item.review&&item.review.reviewed_at){
    const reviewSummary=document.createElement("p");reviewSummary.className="inline-status";
    reviewSummary.textContent="Human review recorded · "+(item.review.disposition||"Disposition recorded")+" · "+item.review.reviewed_at;
    card.append(reviewSummary,renderDestinationAssessmentForm(item),renderDamageReportBuilder(item));return card;
  }
  const form=document.createElement("form");form.className="review-form";
  const dispositionLabel=document.createElement("label");dispositionLabel.textContent="Human disposition";
  const disposition=document.createElement("select");for(const [value,text] of [["NOTE_ONLY","Note only"],["HUMAN_QC_REQUIRED","Human QC required"]]){const option=document.createElement("option");option.value=value;option.textContent=text;disposition.append(option);}
  const reasonLabel=document.createElement("label");reasonLabel.textContent="Review rationale";
  const reason=document.createElement("textarea");reason.required=true;reason.maxLength=1000;reason.placeholder="Record the evidence-based reason for this disposition.";
  const submit=document.createElement("button");submit.type="submit";submit.className="button primary";submit.textContent="Record human review";
  const result=document.createElement("div");result.className="inline-status";
  form.addEventListener("submit",async(event)=>{
    event.preventDefault();submit.disabled=true;
    try{
      await api("/v1/capture-sessions/"+item.session_id+"/review",state.token,{method:"POST",body:JSON.stringify({request_id:uuid(),disposition:disposition.value,reason:reason.value.trim()})});
      form.querySelectorAll("input,select,textarea,button").forEach((node)=>{node.disabled=true;});
      result.textContent="Human review recorded; loading the report workbench…";
      try{
        const details=await api("/v1/review-sessions/"+encodeURIComponent(item.session_id),state.token);
        card.replaceWith(renderReviewCase(details));
      }catch(loadError){
        result.textContent="Human review recorded. Reopen this session by UUID to continue reporting: "+loadError.message;
        result.classList.add("error");
      }
    }catch(error){
      result.textContent=error.message;result.classList.add("error");submit.disabled=false;
    }
  });
  form.append(dispositionLabel,disposition,reasonLabel,reason,submit,result);
  card.append(form);return card;
}
async function refreshQueue(){
  const container=byId("review-queue");container.replaceChildren();
  const loading=document.createElement("div");loading.className="empty-state";loading.textContent="Loading authorized review queue…";container.append(loading);
  try{
    const items=await api("/v1/review-queue",state.token);container.replaceChildren();
    if(!items.length){const empty=document.createElement("div");empty.className="empty-state";empty.textContent="No sealed cases are waiting for review.";container.append(empty);return;}
    items.forEach((item)=>container.append(renderReviewCase(item)));
  }catch(error){container.replaceChildren();const failed=document.createElement("div");failed.className="empty-state";failed.textContent="Review queue unavailable: "+error.message;container.append(failed);}
}
if(!globalThis.crypto||!crypto.subtle||!crypto.randomUUID){
  message("connect-message","This browser does not provide the secure cryptography features required by Claim2Car.",true);
  byId("connect-form").querySelector("button").disabled=true;
}