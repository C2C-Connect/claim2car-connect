/**
 * Field-ops status strip for the Claim2Car operator shell.
 * Surfaces network, auth, pending original queue, and service-worker shell state.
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
  const legacy = document.getElementById("connection-state");
  if (legacy && !legacy.dataset.fieldOpsBound) {
    legacy.dataset.fieldOpsBound = "1";
  }
}

let authConnected = false;
let authRole = null;
let pendingCount = 0;

function renderAuth() {
  if (!authConnected) {
    setChip("field-chip-auth", "muted", "Auth · not connected");
    return;
  }
  const role = authRole || "operator";
  setChip("field-chip-auth", "ok", "Auth · " + role);
}

function renderQueue() {
  if (!authConnected) {
    setChip("field-chip-queue", "muted", "Queue · idle");
    return;
  }
  if (pendingCount > 0) {
    setChip(
      "field-chip-queue",
      "warn",
      pendingCount === 1
        ? "Queue · 1 original pending"
        : `Queue · ${pendingCount} originals pending`,
    );
    return;
  }
  setChip("field-chip-queue", "ok", "Queue · synced");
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
  renderAuth();
  renderQueue();
  void renderShell();
}

export function setFieldOpsPending(count) {
  pendingCount = Number.isFinite(count) && count > 0 ? Math.floor(count) : 0;
  renderQueue();
}

export function setFieldOpsAuth(connected, role) {
  authConnected = Boolean(connected);
  authRole = role || null;
  if (!authConnected) pendingCount = 0;
  renderAuth();
  renderQueue();
}

export function initFieldOpsStatus() {
  renderAll();
  window.addEventListener("online", () => {
    renderNetwork();
    void renderShell();
  });
  window.addEventListener("offline", () => {
    renderNetwork();
  });
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.ready.then(() => renderShell()).catch(() => {});
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      void renderShell();
    });
  }
  window.setInterval(() => {
    void renderShell();
  }, 30000);
}
