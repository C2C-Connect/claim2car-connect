import { createIndexedDbEvidenceStore, createOfflineEvidenceQueue } from "./offline_evidence_queue.mjs";
let SLOTS = [];
let PROTOCOL_SLOTS = {};
const incidentDocumentObjectUrls = new Set();
let token = null;
let identity = null;
let activeSession = null;
let activeProtocolVersion = "claims2car-12-v1";
let activeReadiness = null;
let ownerDisclosure = null;
let incidentDocumentDisclosure = null;
let spineSealed = false;
let pendingEvidenceCount = 0;
let pendingClaimCase = null;
let claimCaseRequestInFlight = false;
let evidenceQueue = null;
let evidenceQueueError = null;
try { evidenceQueue = createOfflineEvidenceQueue({store:createIndexedDbEvidenceStore()}); }
catch (error) { evidenceQueueError = error; }
const $ = (id) => document.getElementById(id);
const uuid = () => crypto.randomUUID();
const browserInstanceId = (() => {
  const key = "claim2car.browser-instance.v1";
  try {
    const existing = localStorage.getItem(key);
    if (typeof existing === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(existing)) return existing;
    const created = uuid();
    localStorage.setItem(key, created);
    return created;
  } catch {
    return uuid();
  }
})();
function consentQueueAckStorageKey(sessionId) {
  return `claim2car.consent-queue-ack.v1:${identity.tenant_id}:${sessionId}:${browserInstanceId}`;
}
async function reportConsentQueuePurge(sessionId, purgedItemCount) {
  const key = consentQueueAckStorageKey(sessionId);
  let report = null;
  try { report = JSON.parse(localStorage.getItem(key) || "null"); } catch {}
  const validPendingReport = report && typeof report === "object" && !Array.isArray(report)
    && Object.keys(report).sort().join(",") === "browser_instance_id,purged_item_count,remaining_item_count,request_id"
    && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(report.request_id || "")
    && report.browser_instance_id === browserInstanceId
    && Number.isInteger(report.purged_item_count) && report.purged_item_count >= 0 && report.purged_item_count <= 100000
    && report.remaining_item_count === 0;
  if (!validPendingReport) {
    report = {
      request_id: uuid(),
      browser_instance_id: browserInstanceId,
      purged_item_count: purgedItemCount,
      remaining_item_count: 0,
    };
    try { localStorage.setItem(key, JSON.stringify(report)); } catch {}
  }
  const result = await api(`/api/v1/capture-sessions/${encodeURIComponent(sessionId)}/consent-queue-purge-ack`, {
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify(report),
  });
  try { localStorage.removeItem(key); } catch {}
  return result;
}
const authHeaders = () => ({Authorization: `Bearer ${token}`});
async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {...authHeaders(), ...(options.headers || {})},
    cache: "no-store"
  });
  const type = response.headers.get("content-type") || "";
  const body = type.includes("json") ? await response.json() : await response.text();
  if (!response.ok) throw new Error(body?.detail || `REQUEST_FAILED_${response.status}`);
  return body;
}
function message(id, text, bad = false) {
  $(id).textContent = text;
  $(id).className = bad ? "message error" : "message";
}
function applyProtocolCaptureState() {
  const enabled = Boolean(activeSession) && Array.isArray(PROTOCOL_SLOTS[activeProtocolVersion]) && PROTOCOL_SLOTS[activeProtocolVersion].length > 0;
  for (const input of $("capture-slots").querySelectorAll('input[type="file"], .quality-check input')) input.disabled = !enabled;
  $("record-quality").disabled = !enabled;
  $("seal-case").disabled = !enabled;
  if (!enabled) {
    for (const status of $("capture-slots").querySelectorAll(".slot-status")) status.textContent = "Capture protocol unavailable";
    $("sync-pending-evidence").disabled = true;
    $("sync-pending-evidence").textContent = "Capture protocol unavailable";
  }
}
function clearIncidentDocuments() {
  for (const objectUrl of incidentDocumentObjectUrls) URL.revokeObjectURL(objectUrl);
  incidentDocumentObjectUrls.clear();
  const root = $("incident-documents");
  if (root) root.replaceChildren();
}
function setCase(id, protocolVersion = activeProtocolVersion) {
  clearIncidentDocuments();
  activeSession = id;
  spineSealed = false;
  pendingEvidenceCount = 0;
  activeProtocolVersion = protocolVersion;
  SLOTS = PROTOCOL_SLOTS[protocolVersion] || [];
  activeReadiness = null;
  renderWorkflowProgress(null);
  buildSlots();
    applyProtocolCaptureState();
  $("session-id").value = id;
  $("owner-session-id").value = id;
  void restoreEvidenceQueue(id);
}
async function connect() {
  token = $("access-token").value.trim();
  $("sign-in-error").textContent = "";
  if (!token) { $("sign-in-error").textContent = "An access token is required."; return; }
  try {
    identity = await api("/api/v1/identity");
    $("access-token").value = "";
    await loadCaptureProtocols();
    $("sign-in").hidden = true;
    $("workspace").hidden = false;
    $("connection-state").textContent = "Connected · " + identity.actor_role;
    $("actor-label").textContent = identity.actor_role[0].toUpperCase() + identity.actor_role.slice(1) + " workspace";
    $("actor-meta").textContent = `Actor ${identity.actor_id} · Tenant ${identity.tenant_id}`;
    const roles = {operator:"operator-view", owner:"owner-view", reviewer:"reviewer-view", supervisor:"reviewer-view"};
    const target = roles[identity.actor_role];
    for (const id of ["operator-view","owner-view","reviewer-view"]) $(id).hidden = id !== target;
    $("role-nav").textContent = identity.actor_role === "supervisor" ? "Supervisor · Reviewer queue" : identity.actor_role;
    if (target === "reviewer-view") await refreshQueue();
    if (target === "operator-view") { await refreshClaimCases(); await refreshOwnedSessions(); }
  } catch (error) {
    token = null; identity = null;
    $("sign-in-error").textContent = error.message === "UNAUTHORIZED" ? "Access token was rejected." : error.message;
  }
}
async function loadCaptureProtocols() {
  const registry = await api("/api/v1/capture-protocols");
  const select = $("capture-protocol-version");
  select.replaceChildren();
  for (const protocol of registry.protocols) {
    const option = document.createElement("option");
    option.value = protocol.version;
    option.disabled = !protocol.capture_enabled;
    option.textContent = protocol.version + (protocol.capture_enabled ? " · " + protocol.required_slots.length + " slots" : " · historical only");
    PROTOCOL_SLOTS[protocol.version] = protocol.required_slots.map(slot => [slot, protocol.slot_descriptions?.[slot] || slot.replaceAll("_", " ")]);
    select.append(option);
  }
  select.value = registry.default_protocol_version;
  SLOTS = PROTOCOL_SLOTS[registry.default_protocol_version] || [];
  $("capture-protocol-help").textContent = "Frozen 12-v1 is the only protocol enabled for new Gavel sessions. Historical 16-v1 and 16-v2 sessions remain readable under their original immutable contracts.";
}
function disconnect() {
  token = null; identity = null; activeSession = null; activeReadiness = null;
  ownerDisclosure = null; spineSealed = false; pendingEvidenceCount = 0;
  clearIncidentDocuments();
  $("consent-accepted").checked = false; $("consent-accepted").disabled = true;
  $("owner-disclosure").replaceChildren();
  $("owner-session-id").value = "";
  activeProtocolVersion = "claims2car-12-v1";
  applyProtocolCaptureState();
  $("access-token").value = "";
  $("workspace").hidden = true; $("sign-in").hidden = false;
  $("connection-state").textContent = "Not connected";
}
async function createClaimCase() {
  if (claimCaseRequestInFlight) return;
  claimCaseRequestInFlight = true;
  const button = $("create-claim-case");
  button.disabled = true;
  if (!pendingClaimCase) pendingClaimCase = {claimId:uuid(),requestId:uuid(),protocolVersion:$("capture-protocol-version").value};
  try {
    const result = await api("/api/v1/claim-cases", {
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({claim_id:pendingClaimCase.claimId,request_id:pendingClaimCase.requestId,capture_protocol_version:pendingClaimCase.protocolVersion})
    });
    $("claim-case-created").textContent = result.created
      ? "Persistent claim record created: " + result.claim_id
      : "Existing claim record confirmed: " + result.claim_id;
    if (result.capture_session_id) {
      setCase(result.capture_session_id,result.capture_protocol_version);
      message("operator-message","Persistent claim session created with " + result.capture_protocol_version + ". Owner consent is required before VIN or evidence entry.");
    }
    pendingClaimCase = null;
    await refreshClaimCases();
  } catch(error) {
    $("claim-case-created").textContent = error.message + " · Retry will reuse the same request ID.";
  } finally {
    claimCaseRequestInFlight = false;
    button.disabled = false;
  }
}
async function refreshClaimCases() {
  const root = $("claim-cases");
  root.replaceChildren();
  try {
    const items = await api("/api/v1/claim-cases?limit=50");
    if (!items.length) { root.textContent = "No persistent claim records have been created by this operator."; return; }
    for (const item of items) {
      const row = document.createElement("article"); row.className = "owned-session";
      const details = document.createElement("div");
      const heading = document.createElement("strong"); heading.textContent = item.claim_id;
      const date = document.createElement("p"); date.className = "fine";
      date.textContent = item.state + " · " + item.capture_protocol_version + " · Created " + new Date(item.created_at).toLocaleString();
      details.append(heading,date);
      const open = document.createElement("button"); open.className = "secondary"; open.textContent = "Open capture";
      open.addEventListener("click", async () => {
        open.disabled = true;
        try {
          const record = await api("/api/v1/claim-cases/" + encodeURIComponent(item.claim_id));
          if (!record.capture_session_id) throw new Error("CAPTURE_SESSION_NOT_LINKED");
          await api("/api/v1/capture-sessions/" + encodeURIComponent(record.capture_session_id));
          setCase(record.capture_session_id,record.capture_protocol_version);
          message("operator-message","Persistent claim capture session reopened.");
          $("claim-case-created").textContent = "Persistent claim record reopened: " + record.claim_id;
        } catch(error) { $("claim-case-created").textContent = error.message; }
        finally { open.disabled = false; }
      });
      row.append(details,open); root.append(row);
    }
  } catch(error) { root.textContent = error.message; }
}
async function createCase() {
  try {
    const id = uuid();
    const result = await api("/api/v1/capture-sessions", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({session_id:id,capture_protocol_version:$("capture-protocol-version").value})});
    setCase(id,result.capture_protocol_version);
    $("case-created").textContent = result.created ? "Case created · " + result.capture_protocol_version : "Existing case resumed · " + result.capture_protocol_version;
    message("operator-message","Case ready with " + result.capture_protocol_version + ". Owner consent must be recorded with the provisioned owner actor credential; this workspace does not provide end-user login.");
    await refreshOwnedSessions();
  } catch (error) { message("operator-message", error.message, true); }
}
async function refreshOwnedSessions() {
  const root=$("owned-sessions");
  root.replaceChildren();
  try {
    const items=await api("/api/v1/capture-sessions?limit=50");
    if (!items.length) { root.textContent="No capture drafts have been created by this operator."; return; }
    for (const item of items) {
      const row=document.createElement("article"); row.className="owned-session";
      const details=document.createElement("div");
      const heading=document.createElement("strong"); heading.textContent=item.session_id;
      const date=document.createElement("p"); date.className="fine";
      date.textContent=item.capture_protocol_version+" · Created "+new Date(item.created_at).toLocaleString();
      details.append(heading,date);
      const open=document.createElement("button"); open.className="secondary"; open.textContent="Open";
      open.addEventListener("click",async()=>{
        try {
          await api("/api/v1/capture-sessions/"+encodeURIComponent(item.session_id));
          setCase(item.session_id,item.capture_protocol_version);
          message("operator-message","Capture draft reopened from the server.");
        } catch(error) { message("operator-message",error.message,true); }
      });
      row.append(details,open); root.append(row);
    }
  } catch(error) { root.textContent=error.message; }
}
async function resumeCase() {
  const id = $("session-id").value.trim();
  if (!id) return message("operator-message","Enter a case UUID.",true);
  try {
    const record = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}`);
    setCase(id,record.capture_protocol_version); message("operator-message","Case access verified · " + record.capture_protocol_version);
    await refreshOwnedSessions();
  } catch (error) { message("operator-message",error.message,true); }
}

async function refreshIncidentDetails() {
  const id = $("session-id").value.trim();
  const root = $("incident-details");
  root.replaceChildren();
  if (!id) return message("operator-message","Open a persistent claim-case session first.",true);
  try {
    const item = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/incident-intake`);
    const values = [
      ["Incident time", new Date(item.incident_occurred_at).toLocaleString()],
      ["Category", item.incident_type],
      ["City", item.incident_city],
      ["State", item.incident_region],
      ["ZIP code", item.incident_postal_code]
    ];
    for (const [label,value] of values) {
      const row = document.createElement("p");
      const strong = document.createElement("strong");
      strong.textContent = label + ": ";
      const text = document.createElement("span");
      text.textContent = value;
      row.append(strong,text);
      root.append(row);
    }
    message("operator-message","Owner-consented incident details loaded.");
  } catch(error) {
    root.textContent = error.message;
    message("operator-message",error.message,true);
  }
}

async function loadOwnerDisclosure() {
  const id = $("owner-session-id").value.trim();
  if (!id) return message("owner-message","Enter the session UUID before loading its disclosure.",true);
  const button = $("load-owner-disclosure");
  button.disabled = true;
  try {
    const context = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/consent-context`);
    const disclosure = await api("/api/v1/capture-disclosure");
    if (context.disclosure_version !== disclosure.disclosure_version
        || context.disclosure_sha256 !== disclosure.sha256
        || !Array.isArray(disclosure.sections) || !disclosure.sections.length) {
      throw new Error("CONSENT_DISCLOSURE_BINDING_MISMATCH");
    }
    ownerDisclosure = {
      session_id:id,
      capture_protocol_version:context.capture_protocol_version,
      disclosure_version:context.disclosure_version,
      disclosure_sha256:context.disclosure_sha256,
    };
    const panel = $("owner-disclosure");
    panel.replaceChildren();
    const heading = document.createElement("strong");
    heading.textContent = "Capture disclosure · " + disclosure.disclosure_version;
    panel.append(heading);
    disclosure.sections.forEach((section,index) => {
      const paragraph = document.createElement("p");
      paragraph.textContent = (index+1) + ". " + section;
      panel.append(paragraph);
    });
    const binding = document.createElement("p");
    binding.className = "fine";
    binding.textContent = "This consent is bound to " + context.capture_protocol_version
      + " and disclosure SHA-256 " + context.disclosure_sha256 + ".";
    panel.append(binding);
    $("consent-accepted").checked = false;
    $("consent-accepted").disabled = false;
    message("owner-message","Exact session disclosure loaded. Review it before choosing whether to consent.");
  } catch (error) {
    ownerDisclosure = null;
    $("consent-accepted").checked = false;
    $("consent-accepted").disabled = true;
    message("owner-message",error.message,true);
  } finally { button.disabled = false; }
}
async function recordConsent() {
  const id = $("owner-session-id").value.trim();
  if (!id || !$("consent-accepted").checked) return message("owner-message","Enter the case ID and explicitly accept the disclosure.",true);
  if (!ownerDisclosure || ownerDisclosure.session_id !== id) {
    return message("owner-message","Load the exact session-specific disclosure before recording consent.",true);
  }
  try {
    const result = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/consent`,{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({
        request_id:uuid(),accepted:true,scope:"capture_review",
        capture_protocol_version:ownerDisclosure.capture_protocol_version,
        disclosure_version:ownerDisclosure.disclosure_version,
        disclosure_sha256:ownerDisclosure.disclosure_sha256
      })
    });
    message("owner-message","Consent recorded · event "+result.consent_event_id+" · "+result.capture_protocol_version
      +" · "+result.disclosure_version+" · "+result.consented_at+".");
    if(activeSession===id)try{await refreshEvidenceReadiness(id);}catch{}
  } catch (error) { message("owner-message",error.message,true); }
}
async function withdrawCaptureConsent() {
  const id = $("owner-session-id").value.trim();
  if (!id) return message("owner-message","Enter the case ID before withdrawing consent.",true);
  let result;
  try {
    result = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/consent`,{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({request_id:uuid(),accepted:false,scope:"capture_review"})
    });
  } catch (error) {
    if (error.message === "ORIGINAL_ARTIFACT_DELETION_PENDING") {
      if (!evidenceQueue) {
        return message("owner-message","Consent withdrawal is recorded, but server deletion is still queued and this browser's local evidence queue is unavailable. Do not reuse this browser; retry when storage is available.",true);
      }
      try {
        const localDeleted = await evidenceQueue.deleteSession(id,{tenantId:identity.tenant_id});
        const acknowledgement = await reportConsentQueuePurge(id,localDeleted);
        return message("owner-message",`Consent withdrawal is recorded; server deletion remains queued. This browser atomically purged ${localDeleted} local original(s) and reported its acknowledgement (${acknowledgement.acknowledgement_status}). Other disconnected devices remain unconfirmed. Retry server deletion when online.`,true);
      } catch (purgeError) {
        return message("owner-message",`Consent withdrawal is recorded, but server deletion and/or this browser's local purge acknowledgement remain pending: ${purgeError.message}. Do not reuse this browser; retry when online.`,true);
      }
    }
    return message("owner-message",`Server withdrawal was not confirmed; local evidence was not purged. ${error.message}`,true);
  }
  try {
    if (!evidenceQueue) throw evidenceQueueError || new Error("LOCAL_EVIDENCE_QUEUE_UNAVAILABLE");
    const localDeleted = await evidenceQueue.deleteSession(id,{tenantId:identity.tenant_id});
    const acknowledgement = await reportConsentQueuePurge(id,localDeleted);
    if (activeSession === id) { activeReadiness = {...result,session_id:id,consent_active:false,vehicle_reference_present:false,capture_allowed:false}; renderWorkflowProgress(activeReadiness); await refreshCaptureQueueStatus(id); }
    message("owner-message",`Capture consent withdrawn. Server deletion receipts are complete; this browser purged ${localDeleted} queued original(s) and reported its acknowledgement (${acknowledgement.acknowledgement_status}). Other disconnected devices remain unconfirmed.`);
  } catch (error) {
    message("owner-message",`Capture consent withdrawal is recorded. Local queue purge or its server acknowledgement is incomplete: ${error.message}. Do not reuse this browser until its queue purge is confirmed; retry when online.`,true);
  }
}
async function recordIncidentConsent(accepted = true) {
  const id = $("owner-session-id").value.trim();
  if (!id || (accepted && !$("incident-consent-accepted").checked)) return message("incident-message","Enter the case ID and explicitly accept the supplemental notice.",true);
  try {
    const result = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/incident-consent`,{
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({request_id:uuid(),accepted})
    });
    message("incident-message",accepted ? "Supplemental incident consent recorded." : (result.incident_details_deleted ? "Consent withdrawn; structured incident details deleted." : "Supplemental consent withdrawn."));
    if (!accepted && activeSession === id) clearIncidentDocuments();
  } catch(error) { message("incident-message",error.message,true); }
}
async function loadIncidentDocumentDisclosure() {
  const id = $("owner-session-id").value.trim();
  const documentType = $("incident-document-consent-type").value;
  const button = $("load-incident-document-disclosure");
  const panel = $("incident-document-disclosure");
  if (!id) return message("incident-document-consent-message","Enter the owner session ID before loading its document disclosure.",true);
  button.disabled = true;
  incidentDocumentDisclosure = null;
  $("incident-document-consent-accepted").checked = false;
  $("incident-document-consent-accepted").disabled = true;
  panel.replaceChildren();
  try {
    const disclosure = await api("/api/v1/incident-document-disclosure");
    if (disclosure.disclosure_version !== "incident-document-v1"
        || !/^[0-9a-f]{64}$/.test(disclosure.sha256 || "")
        || !Array.isArray(disclosure.sections) || disclosure.sections.length < 6) {
      throw new Error("INCIDENT_DOCUMENT_DISCLOSURE_BINDING_INVALID");
    }
    incidentDocumentDisclosure = {
      session_id:id, document_type:documentType,
      disclosure_version:disclosure.disclosure_version,
      disclosure_sha256:disclosure.sha256,
    };
    const heading = document.createElement("strong");
    heading.textContent = disclosure.title + " · " + disclosure.disclosure_version;
    panel.append(heading);
    disclosure.sections.forEach((section,index) => {
      const paragraph = document.createElement("p");
      paragraph.textContent = (index + 1) + ". " + section;
      panel.append(paragraph);
    });
    const digest = document.createElement("p");
    digest.className = "fine";
    digest.textContent = "Disclosure SHA-256 · " + disclosure.sha256;
    panel.append(digest);
    $("incident-document-consent-accepted").disabled = false;
    message("incident-document-consent-message","Exact server-owned disclosure loaded for " + documentType.replaceAll("_"," ") + ". Review every section before deciding.");
  } catch(error) {
    panel.textContent = "The exact disclosure could not be loaded. Consent remains disabled.";
    message("incident-document-consent-message",error.message,true);
  } finally { button.disabled = false; }
}
async function recordIncidentDocumentConsent(accepted) {
  const id = $("owner-session-id").value.trim();
  const documentType = $("incident-document-consent-type").value;
  if (!id || (accepted && !$("incident-document-consent-accepted").checked)) {
    return message("incident-document-consent-message","Enter the case ID and explicitly accept the selected document notice.",true);
  }
  if (accepted && (!incidentDocumentDisclosure
      || incidentDocumentDisclosure.session_id !== id
      || incidentDocumentDisclosure.document_type !== documentType)) {
    return message("incident-document-consent-message","Load the exact disclosure for this case and document type before accepting.",true);
  }
  try {
    const result = await api("/api/v1/capture-sessions/" + encodeURIComponent(id) + "/incident-document-consent",{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({
        request_id:uuid(),document_type:documentType,accepted,
        disclosure_version:incidentDocumentDisclosure?.session_id === id
          && incidentDocumentDisclosure?.document_type === documentType
          ? incidentDocumentDisclosure.disclosure_version : undefined,
        disclosure_sha256:incidentDocumentDisclosure?.session_id === id
          && incidentDocumentDisclosure?.document_type === documentType
          ? incidentDocumentDisclosure.disclosure_sha256 : undefined,
      })
    });
    message("incident-document-consent-message",accepted
      ? "Separate " + documentType.replaceAll("_"," ") + " consent recorded."
      : "Consent withdrawn. The selected document type's encrypted live records were purged.");
    if (!accepted) $("incident-document-consent-accepted").checked = false;
    if (!accepted && activeSession === id) await refreshIncidentDocuments();
  } catch(error) {
    message("incident-document-consent-message",error.message,true);
  }
}
async function uploadIncidentDocument() {
  const id = $("session-id").value.trim();
  const file = $("incident-document-file").files[0];
  if (!id || !file) return message("operator-message","Open a claim and select a document image first.",true);
  if (!["image/jpeg","image/png","image/webp"].includes(file.type)) {
    return message("operator-message","Choose a JPEG, PNG or WebP image.",true);
  }
  const button = $("upload-incident-document");
  button.disabled = true;
  try {
    const form = new FormData();
    form.append("request_id",uuid());
    form.append("document_type",$("incident-document-type").value);
    form.append("side",$("incident-document-side").value);
    form.append("file",file,file.name || "incident-document");
    const result = await api("/api/v1/capture-sessions/" + encodeURIComponent(id) + "/incident-documents",{
      method:"POST",body:form
    });
    $("incident-document-file").value = "";
    message("operator-message","Encrypted document saved · OCR " + result.ocr_status
      + ". OCR suggestions remain unverified until a human reviews and confirms them.");
    await refreshIncidentDocuments();
  } catch(error) {
    message("operator-message","Document capture did not complete: " + error.message,true);
  } finally {
    button.disabled = false;
  }
}
async function refreshIncidentDocuments() {
  const id = $("session-id").value.trim();
  const root = $("incident-documents");
  clearIncidentDocuments();
  if (!id) return message("operator-message","Open a persistent claim-case session first.",true);
  try {
    const result = await api("/api/v1/capture-sessions/" + encodeURIComponent(id) + "/incident-documents");
    if (!result.documents.length) {
      root.textContent = "No separately consented incident documents are stored for this case.";
      return;
    }
    for (const metadata of result.documents) {
      const details = await api("/api/v1/capture-sessions/" + encodeURIComponent(id) + "/incident-documents/" + encodeURIComponent(metadata.document_id));
      const card = document.createElement("article");
      card.className = "owned-session";
      const heading = document.createElement("strong");
      heading.textContent = metadata.document_type.replaceAll("_"," ") + " · " + metadata.side
        + " · " + metadata.ocr_status + " · " + metadata.review_status;
      const digest = document.createElement("p");
      digest.className = "fine";
      digest.textContent = "Original SHA-256: " + metadata.source_sha256
        + " · " + metadata.source_byte_length + " bytes";
      let retryButton = null;
      if (details.review_status === "PENDING_HUMAN_REVIEW"
          && Object.keys(details.confirmed_fields || {}).length) {
        const renewedReview = document.createElement("p");
        renewedReview.className = "message";
        renewedReview.textContent = "Previously confirmed values were preserved, but OCR was retried. Review these values again against the new OCR output before using them.";
        card.append(renewedReview);
      }
      if (metadata.ocr_status === "OCR_UNAVAILABLE") {
        const retry = document.createElement("button");
        retryButton = retry;
        retry.className = "secondary";
        retry.textContent = "Retry OCR from encrypted original";
        retry.addEventListener("click",async()=>{
          retry.disabled = true;
          try {
            const result = await api("/api/v1/capture-sessions/" + encodeURIComponent(id)
              + "/incident-documents/" + encodeURIComponent(metadata.document_id) + "/retry-ocr",{
                method:"POST",headers:{"Content-Type":"application/json"},
                body:JSON.stringify({request_id:uuid()})
              });
            message("operator-message","OCR retry result: " + result.ocr_status + ". Any returned fields remain unconfirmed.");
            await refreshIncidentDocuments();
          } catch(error) {
            message("operator-message","OCR retry did not complete: " + error.message,true);
          } finally { retry.disabled = false; }
        });
      }
      const sourceView = document.createElement("button");
      sourceView.className = "quiet";
      sourceView.textContent = "View verified original image";
      let sourceImage = null;
      let sourceObjectUrl = null;
      sourceView.addEventListener("click",async()=>{
        if (sourceImage) {
          sourceImage.remove();
          URL.revokeObjectURL(sourceObjectUrl);
          incidentDocumentObjectUrls.delete(sourceObjectUrl);
          sourceImage = null;
          sourceObjectUrl = null;
          sourceView.textContent = "View verified original image";
          return;
        }
        sourceView.disabled = true;
        try {
          const response = await fetch("/api/v1/capture-sessions/" + encodeURIComponent(id)
            + "/incident-documents/" + encodeURIComponent(metadata.document_id) + "/source",{
              headers:authHeaders(),cache:"no-store"
            });
          if (!response.ok) throw new Error("ORIGINAL_DOCUMENT_RETRIEVAL_FAILED_" + response.status);
          const buffer = await response.arrayBuffer();
          const digestBytes = await crypto.subtle.digest("SHA-256",buffer);
          const digestHex = Array.from(new Uint8Array(digestBytes),byte=>byte.toString(16).padStart(2,"0")).join("");
          if (digestHex !== metadata.source_sha256
              || response.headers.get("X-Source-SHA256") !== metadata.source_sha256) {
            throw new Error("ORIGINAL_DOCUMENT_HASH_MISMATCH");
          }
          const blob = new Blob([buffer],{type:metadata.mime_type});
          const objectUrl = URL.createObjectURL(blob);
          incidentDocumentObjectUrls.add(objectUrl);
          const image = document.createElement("img");
          image.src = objectUrl;
          image.alt = "Verified original " + metadata.document_type.replaceAll("_"," ") + " " + metadata.side;
          image.decoding = "async";
          image.referrerPolicy = "no-referrer";
          image.style.maxWidth = "100%";
          image.style.height = "auto";
          card.insertBefore(image,sourceView.nextSibling);
          sourceImage = image;
          sourceObjectUrl = objectUrl;
          sourceView.textContent = "Hide original image";
        } catch(error) {
          message("operator-message","Original document could not be verified: " + error.message,true);
        } finally { sourceView.disabled = false; }
      });
      const suggestions = document.createElement("pre");
      suggestions.className = "fine";
      const suggested = Array.isArray(details.ocr?.suggested_fields) ? details.ocr.suggested_fields : [];
      suggestions.textContent = suggested.length
        ? suggested.map(item => item.field_name + ": " + item.value
            + " [" + (item.status || "UNCONFIRMED_OCR_SUGGESTION") + "]"
            + " (engine score " + item.engine_confidence + "; unconfirmed)").join("\n")
        : "No label-matched field suggestions. Review the OCR text below.";
      const rawText = document.createElement("pre");
      rawText.className = "fine";
      const blocks = Array.isArray(details.ocr?.text_blocks) ? details.ocr.text_blocks : [];
      rawText.textContent = blocks.map(item => item.text).join("\n");
      const fieldEditor = document.createElement("div");
      fieldEditor.className = "document-field-editor";
      const allowedFields = {
        insurance_card:["insurer","policy_number","named_insured","effective_date","expiration_date","vehicle_vin","vehicle_year","vehicle_make","vehicle_model"],
        vehicle_registration:["registered_owner","license_plate","registration_state","vehicle_vin","expiration_date"],
        drivers_license:["full_name","license_number","issuing_state","date_of_birth","expiration_date","address"]
      }[metadata.document_type] || [];
      const initial = details.confirmed_fields && Object.keys(details.confirmed_fields).length
        ? details.confirmed_fields
        : Object.fromEntries(suggested.map(item => [item.field_name,item.value]));
      const fieldInputs = new Map();
      const addFieldRow = (fieldName,value="") => {
        if (!allowedFields.includes(fieldName) || fieldInputs.has(fieldName)) return;
        const row = document.createElement("label");
        row.className = "document-field";
        const caption = document.createElement("span");
        caption.textContent = fieldName.replaceAll("_"," ");
        const input = document.createElement("input");
        input.type = "text";
        input.maxLength = 512;
        input.autocomplete = "off";
        input.spellcheck = false;
        input.value = value;
        input.setAttribute("aria-label",fieldName.replaceAll("_"," "));
        row.append(caption,input);
        fieldEditor.append(row);
        fieldInputs.set(fieldName,input);
      };
      for (const [fieldName,value] of Object.entries(initial)) addFieldRow(fieldName,value);
      const addFieldSelect = document.createElement("select");
      addFieldSelect.setAttribute("aria-label","Choose another document field");
      const addFieldChoices = () => {
        addFieldSelect.replaceChildren();
        const placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = "Add another field…";
        addFieldSelect.append(placeholder);
        for (const fieldName of allowedFields) {
          if (fieldInputs.has(fieldName)) continue;
          const option = document.createElement("option");
          option.value = fieldName;
          option.textContent = fieldName.replaceAll("_"," ");
          addFieldSelect.append(option);
        }
        addFieldButton.disabled = addFieldSelect.options.length <= 1;
      };
      const addFieldButton = document.createElement("button");
      addFieldButton.className = "quiet";
      addFieldButton.textContent = "Add field";
      addFieldButton.disabled = true;
      addFieldButton.addEventListener("click",()=>{
        addFieldRow(addFieldSelect.value);
        addFieldChoices();
      });
      addFieldSelect.addEventListener("change",()=>{addFieldButton.disabled=!addFieldSelect.value;});
      addFieldChoices();
      const save = document.createElement("button");
      save.className = "secondary";
      save.textContent = "Save human-confirmed fields";
      save.addEventListener("click",async()=>{
        save.disabled = true;
        try {
          const confirmed = {};
          for (const [fieldName,input] of fieldInputs) {
            const value = input.value.trim();
            if (value) confirmed[fieldName] = value;
          }
          await api("/api/v1/capture-sessions/" + encodeURIComponent(id) + "/incident-documents/" + encodeURIComponent(metadata.document_id) + "/review",{
            method:"POST",headers:{"Content-Type":"application/json"},
            body:JSON.stringify({request_id:uuid(),confirmed_fields:confirmed})
          });
          message("operator-message","Human-confirmed document fields saved encrypted. These values are not independently verified.");
          await refreshIncidentDocuments();
        } catch(error) {
          message("operator-message","Document review was not saved: " + error.message,true);
        } finally { save.disabled = false; }
      });
      card.append(heading,digest,...(retryButton ? [retryButton] : []),sourceView,suggestions,rawText,fieldEditor,addFieldSelect,addFieldButton,save);
      root.append(card);
    }
  } catch(error) {
    root.textContent = error.message;
    message("operator-message","Incident documents could not be loaded: " + error.message,true);
  }
}
async function submitIncidentIntake() {
  const id = $("owner-session-id").value.trim();
  const local = $("incident-occurred-at").value;
  const occurred = local ? new Date(local).toISOString() : "";
  const city = $("incident-city").value.trim();
  const region = $("incident-region").value.trim().toUpperCase();
  const postal = $("incident-postal-code").value.trim();
  if (!id || !occurred || !city || !region || !postal) return message("incident-message","Complete the date/time, category, city, state, and ZIP fields.",true);
  try {
    const result = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/incident-intake`,{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({request_id:uuid(),occurred_at:occurred,incident_type:$("incident-type").value,city,region,postal_code:postal})
    });
    message("incident-message",result.replayed ? "Existing incident details confirmed." : "Structured incident details saved.");
  } catch(error) { message("incident-message",error.message,true); }
}
async function previewVehicleDecode() {
  const vin = $("vin").value.trim().toUpperCase();
  if (vin.length !== 17) return message("operator-message","Enter a 17-character VIN before requesting the public NHTSA decode.",true);
  const status = $("vehicle-intelligence-status");
  status.textContent = "Querying NHTSA vPIC for public manufacturer-reported specifications…";
  try {
    const result = await api("/api/v1/vehicle-decode-preview",{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({request_id:uuid(),vin})
    });
    const attrs = result.attributes || {};
    const value = key => attrs[key]?.value ?? "Unavailable";
    status.textContent = result.enrichment_status === "DECODED_LIVE"
      ? `NHTSA vPIC · ${value("model_year")} ${value("make")} ${value("model")} · ${value("body_class")} · public manufacturer-reported data only; not ownership or condition verification.`
      : `NHTSA vPIC unavailable (${result.decode_error_code || "UNAVAILABLE"}). VIN validation remains separate; no vehicle attributes were inferred.`;
  } catch (error) {
    status.textContent = "Public VIN decode unavailable: " + error.message;
  }
}
async function recordVin() {
  const id = $("session-id").value.trim(), vin = $("vin").value.trim().toUpperCase();
  if (!id || vin.length !== 17) return message("operator-message","Enter a case ID and a 17-character VIN.",true);
  try {
    await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/vehicle-reference`,{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({request_id:uuid(),vin})
    });
    setCase(id);
    let profileStatus = "Vehicle reference saved.";
    try {
      const profile = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/vehicle-profile`,{
        method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({request_id:uuid(),vin})
      });
      if (profile.enrichment_status === "DECODED_LIVE") {
        const recalls = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/vehicle-recalls`,{
          method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({request_id:uuid()})
        });
        profileStatus += recalls.status === "RESULTS_FOUND"
          ? ` NHTSA model-level recall context saved: ${recalls.campaigns.length} campaign(s).`
          : recalls.status === "NO_RESULTS_RETURNED"
            ? " NHTSA returned no model-level recall records for the decoded make/model/year."
            : " NHTSA recall lookup is unavailable; no recall conclusion was drawn.";
      } else {
        profileStatus += " vPIC specifications were unavailable; no recall query was attempted.";
      }
    } catch (error) {
      profileStatus += " Vehicle enrichment was not completed: " + error.message;
    }
    $("vehicle-intelligence-status").textContent = profileStatus + " Recall context is not VIN applicability confirmation.";
    message("operator-message",profileStatus);
    await refreshEvidenceReadiness(id);
  } catch (error) { message("operator-message",error.message,true); }
}
async function analyzeRegisteredImages() {
  const id = $("session-id").value.trim();
  if (!id) return message("operator-message","Open a persistent claim-case session first.",true);
  const button = $("analyze-registered-images");
  button.disabled = true;
  try {
    const readiness = await refreshEvidenceReadiness(id);
    const images = (readiness.registered_artifacts || []).filter(item =>
      ["image/jpeg","image/png","image/webp"].includes(item.mime_type)
    );
    if (!images.length) {
      message("operator-message","No supported registered image originals are available for descriptive analysis.",true);
      return;
    }
    let completed = 0;
    for (const artifact of images) {
      await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/artifacts/${encodeURIComponent(artifact.artifact_id)}/quality-analysis`,{
        method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({request_id:artifact.artifact_id})
      });
      completed += 1;
    }
    message("operator-message",`Persisted descriptive OpenCV metrics for ${completed} registered original image(s). These metrics do not establish physical dimensions, damage, or a pass/fail verdict.`);
  } catch (error) {
    message("operator-message","Image analysis was not completed: " + error.message,true);
  } finally {
    button.disabled = false;
  }
}

function base64(bytes) {
  let binary = "";
  const chunk = 0x8000;
  for (let i=0;i<bytes.length;i+=chunk) binary += String.fromCharCode(...bytes.subarray(i,i+chunk));
  return btoa(binary);
}
async function refreshCaptureQueueStatus(sessionId) {
  const statuses = [...$("capture-slots").querySelectorAll(".slot-status")];
  if (!evidenceQueue) {
    for (const status of statuses) {
      status.dataset.uploaded = "false";
      if (evidenceQueueError) status.textContent = "Local evidence queue unavailable";
    }
    $("sync-pending-evidence").disabled = true;
    return;
  }
  const state = await evidenceQueue.status(sessionId,{tenantId:identity.tenant_id,actorId:identity.actor_id});
  const latestBySlot = new Map();
  for (const record of state.records) latestBySlot.set(record.slot, record);
  pendingEvidenceCount = state.pending;
  for (const status of statuses) {
    const record = latestBySlot.get(status.dataset.slot);
    status.dataset.uploaded = record?.uploaded ? "true" : "false";
    status.classList.toggle("error", false);
    if (!record) status.textContent = "Not captured";
    else if (record.uploaded) status.textContent = `Uploaded · ${record.byteLength.toLocaleString()} bytes · SHA-256 verified`;
    else status.textContent = `Saved on this device · waiting to sync · ${record.byteLength.toLocaleString()} bytes`;
  }
  $("sync-pending-evidence").disabled = state.pending === 0;
  $("sync-pending-evidence").textContent = state.pending
    ? `Sync pending originals (${state.pending})`
    : "All originals synced";
  if (!SLOTS.length) {
    $("sync-pending-evidence").disabled = true;
    $("sync-pending-evidence").textContent = "Capture protocol unavailable";
  }
  updateSpineSealButton();
}
function updateSpineSealButton(readiness=activeReadiness) {
  const button = $("seal-first-evidence");
  if (!button) return;
  const artifacts = Array.isArray(readiness?.registered_artifacts) ? readiness.registered_artifacts : [];
  const eligible = Boolean(activeSession) && artifacts.length === 1 && pendingEvidenceCount === 0
    && navigator.onLine && Boolean(readiness?.consent_active) && Boolean(readiness?.vehicle_reference_present)
    && readiness?.capture_allowed !== false && !spineSealed && !readiness?.sealed;
  button.disabled = !eligible;
  button.textContent = spineSealed ? "One original sealed" : artifacts.length === 1
    ? "Seal one verified original" : "Capture exactly one original to enable single-item seal";
}
function renderWorkflowProgress(readiness=activeReadiness){
  const caseLabel=$("progress-case-label"),slots=SLOTS.length;
  if(!activeSession){caseLabel.textContent="No active case";return;}
  caseLabel.textContent=activeSession+" · "+activeProtocolVersion;
  if(!readiness||readiness.session_id!==activeSession){
    for(const id of ["progress-consent-status","progress-vehicle-status","progress-evidence-status","progress-quality-status","progress-seal-status"]){$(id).textContent="Status not loaded";}
    for(const id of ["progress-consent","progress-vehicle","progress-evidence","progress-quality","progress-seal"]){$(id).classList.remove("is-done","is-pending");}
    $("progress-evidence-bar").style.width="0%";
    return;
  }
  const set=(card,status,text,done)=>{
    $(status).textContent=text;
    $(card).classList.toggle("is-done",Boolean(done));
    $(card).classList.toggle("is-pending",!done);
  };
  set("progress-consent","progress-consent-status",readiness.consent_active?"Recorded":"Required",readiness.consent_active);
  set("progress-vehicle","progress-vehicle-status",readiness.vehicle_reference_present?"Recorded":"Required",readiness.vehicle_reference_present);
  const artifacts=Array.isArray(readiness.registered_artifacts)?readiness.registered_artifacts:[];
  const count=Math.min(artifacts.length,slots);
  const evidenceDone=slots>0&&count>=slots;
  set("progress-evidence","progress-evidence-status",count+" / "+slots+" originals registered",evidenceDone);
  $("progress-evidence-bar").style.width=(slots?Math.round(count*100/slots):0)+"%";
  set("progress-quality","progress-quality-status",readiness.quality_recorded?"Recorded":"Not yet checked",readiness.quality_recorded);
  set("progress-seal","progress-seal-status",readiness.sealed?"Full manifest sealed":spineSealed?"One original sealed · 12-v1 incomplete":"Not sealed",readiness.sealed);
}
async function refreshEvidenceReadiness(sessionId) {
  const readiness = await api(`/api/v1/capture-sessions/${encodeURIComponent(sessionId)}/evidence-readiness`);
  activeReadiness = readiness;
  if (!readiness.consent_active) clearIncidentDocuments();
  try {
    const spine = await api(`/api/v1/capture-sessions/${encodeURIComponent(sessionId)}/evidence-spine`);
    spineSealed = Boolean(spine.sealed);
  } catch { spineSealed = false; }
  renderWorkflowProgress(readiness);
  updateSpineSealButton(readiness);
  return readiness;
}
async function syncPendingUploads(sessionId) {
  if (!token || !sessionId) return null;
  if (!navigator.onLine) {
    await refreshCaptureQueueStatus(sessionId);
    message("operator-message","Offline: original evidence remains saved on this device and will sync when connectivity returns.");
    return {uploaded:0,blockedAtQueueId:null,error:"OFFLINE"};
  }
  if (!evidenceQueue) throw evidenceQueueError || new Error("LOCAL_EVIDENCE_QUEUE_UNAVAILABLE");
  const readiness = await refreshEvidenceReadiness(sessionId);
  if (readiness.capture_protocol_status !== "implemented") {
    message("operator-message","Capture protocol " + readiness.capture_protocol_version + " is not available for evidence capture.",true);
    return {uploaded:0,blockedAtQueueId:null,error:"CAPTURE_PROTOCOL_UNAVAILABLE"};
  }
  if (!readiness.consent_active) {
    const deleted = await evidenceQueue.deleteSession(sessionId,{tenantId:identity.tenant_id});
    await refreshCaptureQueueStatus(sessionId);
    try {
      const acknowledgement = await reportConsentQueuePurge(sessionId,deleted);
      message("operator-message",`Owner consent is no longer active. This browser atomically purged ${deleted} queued original(s) and reported its acknowledgement (${acknowledgement.acknowledgement_status}). Other disconnected devices remain unconfirmed; no evidence was uploaded.`,true);
      return {uploaded:0,blockedAtQueueId:null,error:"OWNER_CONSENT_INACTIVE",purged:deleted,acknowledged:true};
    } catch (error) {
      message("operator-message",`Owner consent is no longer active. This browser purged ${deleted} queued original(s), but the server acknowledgement remains pending: ${error.message}. No evidence was uploaded.`,true);
      return {uploaded:0,blockedAtQueueId:null,error:"CONSENT_QUEUE_ACK_PENDING",purged:deleted,acknowledged:false};
    }
  }
  if (!readiness.vehicle_reference_present) {
    message("operator-message","A valid vehicle reference is required before evidence can be synchronized.",true);
    return {uploaded:0,blockedAtQueueId:null,error:"VEHICLE_REFERENCE_REQUIRED"};
  }
  const result = await evidenceQueue.syncSession({
    sessionId,
    tenantId:identity.tenant_id,
    actorId:identity.actor_id,
    keyMaterial:token,
    upload: async (record) => {
      await api(`/api/v1/capture-sessions/${encodeURIComponent(sessionId)}/artifacts`, {
        method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({
          request_id:record.requestId,
          artifact_id:record.artifactId,
          slot:record.slot,
          payload_base64:base64(record.bytes),
          sha256:record.sha256,
          mime_type:record.mimeType||"application/octet-stream"
        })
      });
      return {ok:true};
    }
  });
  await refreshCaptureQueueStatus(sessionId);
  if (activeSession === sessionId) {
    try { await refreshEvidenceReadiness(sessionId); }
    catch { renderWorkflowProgress(null); }
  }
  if (result.blockedAtQueueId !== null) {
    message("operator-message", `Sync paused at queued original #${result.blockedAtQueueId}: ${result.error}. Earlier items remain recorded; later items were not sent.`, true);
  } else if (result.uploaded > 0) {
    message("operator-message", `Synced ${result.uploaded} original evidence item(s) in FIFO order. Server-side SHA-256 verification completed.`);
  }
  return result;
}
async function retryPendingEvidence() {
  if (!activeSession) return;
  try {
    await syncPendingUploads(activeSession);
  } catch (error) {
    message("operator-message",`Evidence sync could not start: ${error.message}`,true);
  }
}
async function restoreEvidenceQueue(sessionId) {
  try {
    await refreshCaptureQueueStatus(sessionId);
    if (navigator.onLine && token) await syncPendingUploads(sessionId);
  } catch (error) {
    message("operator-message", `Local evidence recovery unavailable: ${error.message}`, true);
  }
}
async function upload(slot, file, status) {
  const id = $("session-id").value.trim();
  if (!id || !file) return;
  status.dataset.uploaded = "false";
  status.classList.remove("error");
  try {
    if (!evidenceQueue) throw evidenceQueueError || new Error("LOCAL_EVIDENCE_QUEUE_UNAVAILABLE");
    let readiness = activeReadiness?.session_id === id ? activeReadiness : null;
    if (navigator.onLine) readiness = await refreshEvidenceReadiness(id);
    if (readiness?.capture_protocol_status !== "implemented") {
      throw new Error("CAPTURE_PROTOCOL_UNAVAILABLE: the session protocol has no executable slot contract.");
    }
    if (!readiness?.capture_allowed) {
      throw new Error("OWNER_CONSENT_AND_VALID_VEHICLE_REFERENCE_REQUIRED_BEFORE_LOCAL_CAPTURE");
    }
    const queued = await evidenceQueue.queueFile({sessionId:id,tenantId:identity.tenant_id,actorId:identity.actor_id,slot,file,keyMaterial:token});
    status.textContent = `Saved on this device · queued #${queued.queueId} · waiting to sync`;
    await refreshCaptureQueueStatus(id);
    await syncPendingUploads(id);
  } catch (error) {
    status.textContent = error.message;
    status.classList.add("error");
  }
}
function buildSlots() {
  const root = $("capture-slots");
  root.replaceChildren();
  for (const [slot,label] of SLOTS) {
    const row = document.createElement("div"); row.className = "slot";
    const title = document.createElement("label"); title.textContent = label;
    const input = document.createElement("input"); input.type = "file"; input.accept = "image/*"; input.setAttribute("capture","environment");
    const status = document.createElement("span"); status.className = "fine slot-status"; status.dataset.slot = slot; status.dataset.uploaded = "false"; status.textContent = "Not captured";
    const qualityLabel = document.createElement("label"); qualityLabel.className = "quality-check";
    const quality = document.createElement("input"); quality.type = "checkbox";
    const qualityText = document.createElement("span"); qualityText.textContent = "I checked this original: correct view, readable, and usable.";
    qualityLabel.append(quality,qualityText);
    input.addEventListener("change",()=>{ quality.checked=false; upload(slot,input.files?.[0],status); });
    row.append(title,input,status,qualityLabel); root.append(row);
  }
}
async function recordQuality() {
  const id = $("session-id").value.trim();
  if (!SLOTS.length) return message("operator-message","The selected capture protocol has no executable slot contract.",true);
  const uploaded = [...$("capture-slots").querySelectorAll(".slot")];
  if (uploaded.length !== SLOTS.length || uploaded.some(row => row.querySelector("span").dataset.uploaded !== "true")) {
    return message("operator-message","Upload an original image for every required capture slot before recording quality.",true);
  }
  if (uploaded.some(row => !row.querySelector(".quality-check input").checked)) {
    return message("operator-message","Review every original. If any image is unclear or incorrect, upload a replacement before recording quality.",true);
  }
  const results = Object.fromEntries(SLOTS.map(([slot], index) => [slot, uploaded[index].querySelector(".quality-check input").checked]));
  try {
    await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/quality`,{
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({request_id:uuid(),results})
    });
    message("operator-message","Advisory quality results recorded. These checks do not certify image quality or vehicle condition.");
    await refreshEvidenceReadiness(id);
  } catch (error) { message("operator-message",error.message,true); }
}
async function sealFirstEvidence() {
  const id = $("session-id").value.trim();
  if (!id) return message("operator-message","Open a persistent claim-case session first.",true);
  const button = $("seal-first-evidence");
  button.disabled = true;
  try {
    const readiness = await refreshEvidenceReadiness(id);
    const artifacts = Array.isArray(readiness.registered_artifacts) ? readiness.registered_artifacts : [];
    if (artifacts.length !== 1 || pendingEvidenceCount !== 0) {
      throw new Error("SINGLE_ARTIFACT_SEAL_REQUIRES_EXACTLY_ONE_SYNCED_ORIGINAL");
    }
    const artifact = artifacts[0];
    const result = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/evidence-spine-seal`,{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({request_id:uuid(),artifact_id:artifact.artifact_id})
    });
    spineSealed = true;
    message("operator-message","One original sealed · server SHA-256 "+result.sha256
      +" · evidence digest "+result.evidence_digest+". The 12-v1 incident remains incomplete.");
    await refreshEvidenceReadiness(id);
  } catch (error) { message("operator-message",error.message,true); }
  finally { updateSpineSealButton(); }
}
async function sealCase() {
  const id = $("session-id").value.trim();
  if (!SLOTS.length) return message("operator-message","The selected capture protocol has no executable slot contract.",true);
  try {
    const result = await api(`/api/v1/capture-sessions/${encodeURIComponent(id)}/seal`,{
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({request_id:uuid()})
    });
    message("operator-message",`Manifest sealed · ${result.manifest_digest}`);
    await refreshEvidenceReadiness(id);
  } catch (error) { message("operator-message",error.message,true); }
}
async function refreshQueue() {
  try {
    const items = await api("/api/v1/review-queue");
    const root = $("review-queue"); root.replaceChildren();
    if (!items.length) { root.textContent = "No sealed cases are awaiting review."; return; }
    for (const item of items) {
      const card = document.createElement("article"); card.className = "queue-item";
      const h = document.createElement("strong"); h.textContent = item.session_id;
      const p = document.createElement("p"); p.textContent = `${item.artifact_count} artifacts · ${item.shot_list_version} · ${item.manifest_digest}`;
      const open = document.createElement("button"); open.className = "secondary"; open.textContent = "Open verified evidence";
      const detail = document.createElement("div"); detail.className = "review-detail";
      open.addEventListener("click", async () => {
        open.disabled = true; detail.textContent = "Verifying sealed manifest and loading originals…";
        try {
          const record = await api(`/api/v1/review-sessions/${encodeURIComponent(item.session_id)}`);
          detail.replaceChildren();
          const digest = document.createElement("p"); digest.className = "fine"; digest.textContent = `Verified manifest ${record.manifest_digest}`;
          detail.append(digest);
          for (const artifact of record.artifacts) {
            const row = document.createElement("div"); row.className = "review-artifact";
            const heading = document.createElement("strong"); heading.textContent = artifact.slot;
            const meta = document.createElement("p"); meta.className = "fine"; meta.textContent = `${artifact.byte_length.toLocaleString()} bytes · SHA-256 ${artifact.sha256}`;
            row.append(heading,meta);
            try {
              const response = await fetch(`/api/v1/review-sessions/${encodeURIComponent(item.session_id)}/artifacts/${encodeURIComponent(artifact.artifact_id)}`,{headers:authHeaders(),cache:"no-store"});
              if (!response.ok) throw new Error(`ARTIFACT_RETRIEVAL_FAILED_${response.status}`);
              const bytes = await response.arrayBuffer();
              const data = new Uint8Array(bytes);
              let mime = "application/octet-stream";
              if (data[0]===0xff && data[1]===0xd8 && data[2]===0xff) mime="image/jpeg";
              else if (data[0]===0x89 && data[1]===0x50 && data[2]===0x4e && data[3]===0x47) mime="image/png";
              else if (data[0]===0x52 && data[1]===0x49 && data[2]===0x46 && data[3]===0x46 && data[8]===0x57) mime="image/webp";
              const url = URL.createObjectURL(new Blob([bytes],{type:mime}));
              const link = document.createElement("a"); link.href=url; link.download=`claim2car-${artifact.slot}`; link.textContent="Open / download original";
              row.append(link);
              if (mime.startsWith("image/")) { const img=document.createElement("img"); img.src=url; img.alt=`Original evidence: ${artifact.slot}`; img.loading="lazy"; row.append(img); }
            } catch (error) {
              const failure=document.createElement("p"); failure.className="error fine"; failure.textContent=error.message; row.append(failure);
            }
            detail.append(row);
          }
          const decision = document.createElement("div"); decision.className = "review-decision";
          const disposition = document.createElement("select");
          for (const [value,label] of [["NOTE_ONLY","Note only"],["HUMAN_QC_REQUIRED","Human QC required"]]) { const option=document.createElement("option"); option.value=value; option.textContent=label; disposition.append(option); }
          const reason = document.createElement("textarea"); reason.placeholder="Required review rationale"; reason.maxLength=1000;
          const submit = document.createElement("button"); submit.className="primary"; submit.textContent="Record review decision";
          const outcome = document.createElement("p"); outcome.className="fine";
          submit.addEventListener("click",async()=>{
            if (!reason.value.trim()) { outcome.textContent="A review rationale is required."; return; }
            submit.disabled=true;
            try {
              const result=await api(`/api/v1/capture-sessions/${encodeURIComponent(item.session_id)}/review`,{
                method:"POST",headers:{"Content-Type":"application/json"},
                body:JSON.stringify({request_id:uuid(),disposition:disposition.value,reason:reason.value.trim()})
              });
              outcome.textContent=`Review recorded: ${result.disposition} · ${result.manifest_digest}`;
              await refreshQueue();
            } catch(error) { outcome.textContent=error.message; submit.disabled=false; }
          });
          decision.append(disposition,reason,submit,outcome); detail.append(decision);
        } catch(error) { detail.textContent=error.message; open.disabled=false; }
      });
      card.append(h,p,open,detail); root.append(card);
    }
  } catch (error) { $("review-queue").textContent = error.message; }
}
async function renderReviewSession(sessionId, root) {
  const record = await api(`/api/v1/review-sessions/${encodeURIComponent(sessionId)}`);
  root.replaceChildren();
  const single = record.seal_type === "SINGLE_ARTIFACT";
  const heading = document.createElement("h4");
  heading.textContent = single ? "Single-artifact evidence · 12-v1 incomplete" : "Sealed evidence manifest";
  const digest = document.createElement("p");
  digest.className = "fine";
  digest.textContent = single ? "Evidence digest · " + record.evidence_digest : "Manifest digest · " + record.manifest_digest;
  const provenance = document.createElement("p");
  provenance.className = "fine";
  provenance.textContent = single
    ? "Consent event " + record.consent_event_id + " · " + record.disclosure_version
      + " · protocol " + record.capture_protocol_version + " · consented " + record.consent_recorded_at
      + " · sealed " + record.sealed_at
    : "Capture protocol · " + (record.capture_protocol_version || record.shot_list_version || "unknown");
  root.append(heading,digest,provenance);
  let allOriginalsVerified = true;

  for (const artifact of record.artifacts || []) {
    const row = document.createElement("article");
    row.className = "review-artifact";
    const title = document.createElement("strong");
    title.textContent = artifact.slot;
    const meta = document.createElement("p");
    meta.className = "fine";
    meta.textContent = artifact.byte_length.toLocaleString() + " bytes · expected SHA-256 " + artifact.sha256;
    const status = document.createElement("p");
    status.className = "fine";
    row.append(title,meta,status);
    try {
      const response = await fetch(`/api/v1/review-sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifact.artifact_id)}`, {
        headers:authHeaders(),cache:"no-store",
      });
      if (!response.ok) throw new Error("ARTIFACT_RETRIEVAL_FAILED_" + response.status);
      const bytes = await response.arrayBuffer();
      if (!crypto.subtle?.digest) throw new Error("BROWSER_SHA256_UNAVAILABLE");
      const digestBytes = await crypto.subtle.digest("SHA-256",bytes);
      const actualHash = Array.from(new Uint8Array(digestBytes),value=>value.toString(16).padStart(2,"0")).join("");
      if (actualHash !== artifact.sha256) throw new Error("RETRIEVED_ORIGINAL_SHA256_MISMATCH");
      status.textContent = "Original retrieved · independent browser SHA-256 match";
      const blob = new Blob([bytes],{type:artifact.mime_type || "application/octet-stream"});
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url; link.download = "claim2car-" + artifact.slot; link.textContent = "Open / download original";
      row.append(link);
      if ((artifact.mime_type || "").startsWith("image/")) {
        const image = document.createElement("img");
        image.src = url; image.alt = "Retrieved original evidence " + artifact.slot; image.loading = "lazy";
        row.append(image);
      }
    } catch (error) {
      allOriginalsVerified = false;
      status.textContent = error.message;
      status.classList.add("error");
    }
    root.append(row);
  }

  if (!allOriginalsVerified || !(record.artifacts || []).length) {
    const blocked = document.createElement("p");
    blocked.className = "message error";
    blocked.textContent = "Review decision is blocked until every original byte object is retrieved and independently hash-verified.";
    root.append(blocked);
    return;
  }

  if (record.review) {
    const summary = document.createElement("p");
    summary.className = "message";
    summary.textContent = "Decision recorded · " + record.review.disposition + " · reviewer "
      + record.review.actor_id + " · " + record.review.reviewed_at + " · event " + record.review.event_id;
    root.append(summary);
    if (record.review.reason) {
      const reason = document.createElement("p"); reason.className = "fine";
      reason.textContent = "Reviewer rationale · " + record.review.reason; root.append(reason);
    }
    return;
  }

  const decision = document.createElement("section");
  decision.className = "review-decision";
  const disposition = document.createElement("select");
  for (const [value,label] of [["NOTE_ONLY","Note only"],["HUMAN_QC_REQUIRED","Human QC required"]]) {
    const option = document.createElement("option"); option.value = value; option.textContent = label; disposition.append(option);
  }
  const reason = document.createElement("textarea"); reason.placeholder = "Required review rationale"; reason.maxLength = 1000;
  const submit = document.createElement("button"); submit.className = "primary"; submit.textContent = "Record attributable review decision";
  const outcome = document.createElement("p"); outcome.className = "fine";
  submit.addEventListener("click",async()=>{
    if (!reason.value.trim()) { outcome.textContent = "A review rationale is required."; return; }
    submit.disabled = true;
    try {
      const result = await api(`/api/v1/capture-sessions/${encodeURIComponent(sessionId)}/review`,{
        method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({request_id:uuid(),disposition:disposition.value,reason:reason.value.trim()}),
      });
      outcome.textContent = "Decision event recorded · " + (result.evidence_digest || result.manifest_digest || "server acknowledged");
      await renderReviewSession(sessionId,root);
    } catch(error) { outcome.textContent = error.message; submit.disabled = false; }
  });
  decision.append(disposition,reason,submit,outcome);
  root.append(decision);
}
async function openReviewSession(event) {
  event.preventDefault();
  const sessionId = $("review-session-id").value.trim();
  const root = $("review-session-result");
  root.replaceChildren();
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(sessionId)) {
    root.textContent = "Enter a valid capture session UUID."; return;
  }
  try { await renderReviewSession(sessionId,root); }
  catch(error) { root.textContent = error.message; }
}
$("connect").addEventListener("click",connect);
$("disconnect").addEventListener("click",disconnect);
$("new-case").addEventListener("click",createCase);
$("create-claim-case").addEventListener("click",createClaimCase);
$("resume-case").addEventListener("click",resumeCase);
$("refresh-sessions").addEventListener("click",refreshOwnedSessions);
$("record-consent").addEventListener("click",recordConsent);
$("withdraw-capture-consent").addEventListener("click",withdrawCaptureConsent);
$("load-incident-details").addEventListener("click",refreshIncidentDetails);
$("record-incident-consent").addEventListener("click",()=>recordIncidentConsent(true));
$("withdraw-incident-consent").addEventListener("click",()=>recordIncidentConsent(false));
$("record-incident-document-consent").addEventListener("click",()=>recordIncidentDocumentConsent(true));
$("withdraw-incident-document-consent").addEventListener("click",()=>recordIncidentDocumentConsent(false));
$("incident-document-consent-type").addEventListener("change",()=>{
  incidentDocumentDisclosure = null;
  $("incident-document-consent-accepted").checked = false;
  $("incident-document-consent-accepted").disabled = true;
  $("incident-document-disclosure").replaceChildren();
  const notice = document.createElement("p");
  notice.textContent = "Load the exact server-owned disclosure for the selected document type.";
  $("incident-document-disclosure").append(notice);
});
$("load-incident-document-disclosure").addEventListener("click",loadIncidentDocumentDisclosure);
$("upload-incident-document").addEventListener("click",uploadIncidentDocument);
$("refresh-incident-documents").addEventListener("click",refreshIncidentDocuments);
$("submit-incident-intake").addEventListener("click",submitIncidentIntake);
$("preview-vin-decode").addEventListener("click",previewVehicleDecode);
$("save-vin").addEventListener("click",recordVin);
$("analyze-registered-images").addEventListener("click",analyzeRegisteredImages);
$("record-quality").addEventListener("click",recordQuality);
$("seal-first-evidence").addEventListener("click",sealFirstEvidence);
$("seal-case").addEventListener("click",sealCase);
$("load-owner-disclosure").addEventListener("click",loadOwnerDisclosure);
$("owner-session-id").addEventListener("input",()=>{
  ownerDisclosure = null;
  incidentDocumentDisclosure = null;
  $("incident-document-consent-accepted").checked = false;
  $("incident-document-consent-accepted").disabled = true;
  $("incident-document-disclosure").replaceChildren();
  $("consent-accepted").checked = false;
  $("consent-accepted").disabled = true;
  $("owner-disclosure").replaceChildren();
  const notice=document.createElement("p");notice.textContent="Load the session-specific disclosure before accepting.";$("owner-disclosure").append(notice);
});
$("sync-pending-evidence").addEventListener("click",()=>{ void retryPendingEvidence(); });
window.addEventListener("online",()=>{ if(activeSession && token) void retryPendingEvidence(); });
document.addEventListener("visibilitychange",()=>{
  if (document.hidden) {
    clearIncidentDocuments();
  } else if (activeSession && token) {
    void refreshEvidenceReadiness(activeSession).then(readiness => {
      if (readiness.consent_active) return refreshIncidentDocuments();
      clearIncidentDocuments();
    }).catch(()=>clearIncidentDocuments());
  }
});
$("refresh-queue").addEventListener("click",refreshQueue);
$("review-session-lookup-form").addEventListener("submit",openReviewSession);
$("access-token").addEventListener("keydown",e=>{if(e.key==="Enter")connect();});
buildSlots();
