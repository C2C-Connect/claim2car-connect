/**
 * Field-ops status strip for the Claim2Car operator shell.
 * Self-initializing: observes network, auth label, pending sync button, and service worker.
 * Does not claim field qualification.
 */

function setChip(id, tone, label) {
  const chip = document.getElementById(id);
  if (!chip) return;
  chip.dataset.tone = tone;
  const text = chip.querySelector(".field-ops-label");
  if (text) text.textContent = label;
}

function renderNetwork() {
  const online = typeof navigator !== "undefined" ? navigator.onLine !== false : true;
  setChip(
    "field-chip-network",
    online ? "ok" : "bad",
    online ? "Network · online" : "Network · offline",
  );
}

function renderAuthFromDom() {
  const node = document.getElementById("connection-state");
  const raw = (node?.textContent || "").trim();
  if (!raw || /^not connected$/i.test(raw)) {
    setChip("field-chip-auth", "muted", "Auth · not connected");
    return;
  }
  const m = raw.match(/Connected\s*·\s*(\S+)/i);
  const role = m ? m[1] : "connected";
  setChip("field-chip-auth", "ok", "Auth · " + role);
}

function renderQueueFromDom() {
  const btn = document.getElementById("sync-pending-evidence");
  const label = (btn?.textContent || "").trim();
  if (!label || /unavailable|idle/i.test(label)) {
    setChip("field-chip-queue", "muted", "Queue · idle");
    return;
  }
  if (/all originals synced/i.test(label)) {
    setChip("field-chip-queue", "ok", "Queue · synced");
    return;
  }
  const pending = label.match(/(\d+)\s+pending/i);
  if (pending) {
    const n = pending[1];
    setChip(
      "field-chip-queue",
      "warn",
      n === "1" ? "Queue · 1 original pending" : `Queue · ${n} originals pending`,
    );
    return;
  }
  if (/pending|waiting|sync/i.test(label)) {
    setChip("field-chip-queue", "warn", "Queue · " + label.slice(0, 48));
    return;
  }
  setChip("field-chip-queue", "muted", "Queue · " + label.slice(0, 40));
}

async function renderShell() {
  if (!("serviceWorker" in navigator)) {
    setChip("field-chip-shell", "muted", "Shell · no service worker");
    return;
  }
  try {
    const reg = await navigator.serviceWorker.getRegistration("/");
    if (!reg) {
      setChip("field-chip-shell", "warn", "Shell · SW not registered");
      return;
    }
    if (reg.active) {
      setChip("field-chip-shell", "ok", "Shell · offline cache ready");
      return;
    }
    if (reg.installing || reg.waiting) {
      setChip("field-chip-shell", "warn", "Shell · SW installing");
      return;
    }
    setChip("field-chip-shell", "muted", "Shell · SW inactive");
  } catch {
    setChip("field-chip-shell", "muted", "Shell · SW unavailable");
  }
}

function renderAll() {
  renderNetwork();
  renderAuthFromDom();
  renderQueueFromDom();
  void renderShell();
}

function observeDom() {
  const targets = [
    document.getElementById("connection-state"),
    document.getElementById("sync-pending-evidence"),
  ].filter(Boolean);
  if (!targets.length || typeof MutationObserver === "undefined") return;
  const observer = new MutationObserver(() => {
    renderAuthFromDom();
    renderQueueFromDom();
  });
  for (const node of targets) {
    observer.observe(node, {
      characterData: true,
      childList: true,
      subtree: true,
      attributes: true,
    });
  }
}

function initFieldOpsStatus() {
  renderAll();
  observeDom();
  window.addEventListener("online", () => {
    renderNetwork();
    void renderShell();
  });
  window.addEventListener("offline", renderNetwork);
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.ready.then(() => renderShell()).catch(() => {});
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      void renderShell();
    });
  }
  window.setInterval(() => {
    renderAuthFromDom();
    renderQueueFromDom();
    void renderShell();
  }, 15000);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initFieldOpsStatus);
} else {
  initFieldOpsStatus();
}
