/**
 * Advisory UI binder for physics-indicators-v1.
 * Runs offline once the shell and physics assets are cached.
 * Does not write commercial disposition or total-loss outcomes.
 * Can attach last result to session-scoped physics side-car (not original evidence).
 */
import {
  computeStructuralIndicators,
  PHYSICS_INDICATORS_VERSION,
} from "./indicators.mjs";
import { createPhysicsResultStore } from "./physics_result_sidecar.mjs";

const MATERIAL_OPTIONS = [
  ["mild_steel", "Mild steel"],
  ["aluminum_6000", "Aluminum 6000"],
  ["structural_composite", "Structural composite"],
  ["hsla", "HSLA"],
  ["ahss", "AHSS"],
  ["uhss", "UHSS"],
  ["boron_steel", "Boron steel"],
];

const ZONE_OPTIONS = [
  ["front", "Front"],
  ["rear", "Rear"],
  ["side", "Side"],
  ["roof", "Roof"],
  ["underbody", "Underbody"],
];

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "className") node.className = v;
    else if (k === "textContent") node.textContent = v;
    else if (k === "disabled") node.disabled = Boolean(v);
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
    else node.setAttribute(k, v);
  }
  for (const child of children) {
    if (child == null) continue;
    node.append(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return node;
}

function readScope() {
  const sessionId = (document.getElementById("session-id")?.value || "").trim();
  const meta = document.getElementById("actor-meta")?.textContent || "";
  const actorMatch = meta.match(/Actor\s+(\S+)/i);
  const tenantMatch = meta.match(/Tenant\s+(\S+)/i);
  const actorId = actorMatch?.[1] || "";
  const tenantId = tenantMatch?.[1] || "";
  return { sessionId, actorId, tenantId };
}

async function loadTables() {
  const [materials, zones] = await Promise.all([
    fetch("/assets/physics/materials-v1.json").then((r) => {
      if (!r.ok) throw new Error("MATERIALS_LOAD_FAILED");
      return r.json();
    }),
    fetch("/assets/physics/zones-v1.json").then((r) => {
      if (!r.ok) throw new Error("ZONES_LOAD_FAILED");
      return r.json();
    }),
  ]);
  return { materials, zones };
}

function formatNum(n) {
  if (typeof n !== "number" || !Number.isFinite(n)) return "—";
  if (Math.abs(n) >= 1000) return n.toExponential(3);
  return String(Math.round(n * 1e4) / 1e4);
}

function renderResult(container, payload) {
  container.replaceChildren();
  container.append(
    el("p", { className: "fine", textContent: payload.disclaimer || "" }),
    el("p", {
      className: "fine",
      textContent: `Module ${PHYSICS_INDICATORS_VERSION} · speedMode=${payload.speedMode}`,
    })
  );

  if (payload.inverted) {
    const inv = payload.inverted;
    container.append(
      el("article", { className: "highlight-card" }, [
        el("h4", { textContent: "Minimum assumed Δv for ry = 1" }),
        el("p", {
          textContent: `min v ≈ ${formatNum(inv.min_v_kph_for_ry_1)} kph · min Ek ≈ ${formatNum(inv.min_Ek_J_for_ry_1)} J`,
        }),
        el("p", {
          className: "fine",
          textContent: "Inverted threshold only — not a measured impact speed.",
        }),
      ])
    );
  }

  if (payload.structuralConcern) {
    container.append(
      el("p", {
        className: "message",
        textContent: "structuralConcern: true (one or more bands exceeded ry>1 or severe guard). Advisory only.",
      })
    );
  }

  for (const band of payload.bands || []) {
    const r = band.result;
    container.append(
      el("article", { className: "highlight-card" }, [
        el("h4", { textContent: `${band.label} · ${formatNum(r.v_kph)} kph assumed` }),
        el("p", {
          textContent: `Ek ${formatNum(r.Ek_J)} J · F ${formatNum(r.F_N)} N · σ ${formatNum(r.sigma_MPa)} MPa · ry ${formatNum(r.ry)} · ${r.elasticPlastic}`,
        }),
        el("p", {
          className: "fine",
          textContent: `structuralConcern=${r.structuralConcern} · guards=${(r.guardsFired || []).join(",") || "none"}`,
        }),
      ])
    );
  }
}

export async function mountPhysicsIndicatorsPanel(root) {
  if (!root) return;

  const massInput = el("input", { id: "phys-mass", type: "number", min: "500", max: "5000", step: "1", value: "1500" });
  const depthInput = el("input", { id: "phys-depth", type: "number", min: "0", step: "0.001", value: "0.15" });
  const zoneSelect = el("select", { id: "phys-zone" }, ZONE_OPTIONS.map(([v, t]) => el("option", { value: v, textContent: t })));
  const materialSelect = el("select", { id: "phys-material" }, MATERIAL_OPTIONS.map(([v, t]) => el("option", { value: v, textContent: t })));
  const depthSourceSelect = el("select", { id: "phys-depth-source" }, [
    el("option", { value: "manual", textContent: "manual" }),
    el("option", { value: "estimate", textContent: "estimate" }),
    el("option", { value: "lidar", textContent: "lidar (placeholder)" }),
    el("option", { value: "unknown", textContent: "unknown" }),
  ]);
  const modeSelect = el("select", { id: "phys-speed-mode" }, [
    el("option", { value: "banded", textContent: "Banded assumed speeds (default)" }),
    el("option", { value: "inverted", textContent: "Invert min Δv for ry=1 only" }),
    el("option", { value: "single_assumed", textContent: "Single assumed speed" }),
  ]);
  const singleSpeedInput = el("input", { id: "phys-v-kph", type: "number", min: "0", step: "1", value: "40" });
  const runButton = el("button", { className: "secondary", type: "button", textContent: "Compute advisory indicators" });
  const attachButton = el("button", {
    className: "secondary",
    type: "button",
    textContent: "Attach last result to session side-car",
    disabled: true,
  });
  const listButton = el("button", { className: "quiet", type: "button", textContent: "List session side-cars" });
  const out = el("div", { id: "phys-results", className: "owned-sessions", "aria-live": "polite" });
  const err = el("p", { className: "error", id: "phys-error" });
  const status = el("p", { className: "fine", id: "phys-sidecar-status" });

  root.replaceChildren(
    el("h4", { textContent: "Advisory structural indicators" }),
    el("p", {
      className: "fine",
      textContent:
        "Advisory structural indicators only — not an adjudication or total-loss determination. Speed is assumed or banded, never treated as measured impact velocity. Depth is operator-supplied until metric residual crush is qualified. Attach stores a hashable side-car on-device (not original photo evidence).",
    }),
    el("label", { for: "phys-mass", textContent: "Mass (kg)" }),
    massInput,
    el("label", { for: "phys-depth", textContent: "Crush depth d (m)" }),
    depthInput,
    el("label", { for: "phys-zone", textContent: "Zone" }),
    zoneSelect,
    el("label", { for: "phys-material", textContent: "Material class" }),
    materialSelect,
    el("label", { for: "phys-depth-source", textContent: "Depth source" }),
    depthSourceSelect,
    el("label", { for: "phys-speed-mode", textContent: "Speed handling" }),
    modeSelect,
    el("label", { for: "phys-v-kph", textContent: "Single assumed v (kph) — only if single mode" }),
    singleSpeedInput,
    el("div", { className: "actions" }, [runButton, attachButton, listButton]),
    err,
    status,
    out
  );

  let tables = null;
  let lastPayload = null;
  let sidecar = null;
  try {
    tables = await loadTables();
    sidecar = createPhysicsResultStore();
  } catch (e) {
    err.textContent = e.message || String(e);
    runButton.disabled = true;
    return;
  }

  runButton.addEventListener("click", () => {
    err.textContent = "";
    status.textContent = "";
    try {
      const payload = computeStructuralIndicators({
        mass_kg: Number(massInput.value),
        d_m: Number(depthInput.value),
        zone: zoneSelect.value,
        materialClass: materialSelect.value,
        depthSource: depthSourceSelect.value,
        speedMode: modeSelect.value,
        v_kph: Number(singleSpeedInput.value),
        materials: tables.materials,
        zones: tables.zones,
      });
      lastPayload = payload;
      attachButton.disabled = false;
      renderResult(out, payload);
    } catch (e) {
      lastPayload = null;
      attachButton.disabled = true;
      out.replaceChildren();
      err.textContent = e.message || String(e);
    }
  });

  attachButton.addEventListener("click", async () => {
    err.textContent = "";
    status.textContent = "";
    if (!lastPayload) {
      err.textContent = "Compute indicators before attaching.";
      return;
    }
    const scope = readScope();
    if (!scope.sessionId || !scope.tenantId || !scope.actorId) {
      err.textContent =
        "Open a connected operator session (session ID + Actor/Tenant on workspace) before attaching the side-car.";
      return;
    }
    try {
      const record = await sidecar.attach({
        tenantId: scope.tenantId,
        actorId: scope.actorId,
        sessionId: scope.sessionId,
        result: lastPayload,
      });
      status.textContent = `Side-car attached · record ${record.recordId} · sha256 ${record.sha256.slice(0, 12)}… (advisory only)`;
    } catch (e) {
      err.textContent = e.message || String(e);
    }
  });

  listButton.addEventListener("click", async () => {
    err.textContent = "";
    status.textContent = "";
    const scope = readScope();
    if (!scope.sessionId || !scope.tenantId || !scope.actorId) {
      err.textContent = "Open a connected operator session before listing side-cars.";
      return;
    }
    try {
      const rows = await sidecar.listForSession(scope.sessionId, {
        tenantId: scope.tenantId,
        actorId: scope.actorId,
      });
      status.textContent = rows.length
        ? `${rows.length} side-car record(s) for this session (newest last).`
        : "No physics side-car records for this session.";
      if (rows.length) {
        const list = el("div", { className: "owned-sessions" });
        for (const row of rows) {
          list.append(
            el("article", { className: "highlight-card" }, [
              el("p", {
                textContent: `${row.attachedAt} · ${row.indicatorsVersion} · ${row.sha256.slice(0, 16)}…`,
              }),
              el("p", {
                className: "fine",
                textContent: row.disclaimer,
              }),
            ])
          );
        }
        out.append(list);
      }
    } catch (e) {
      err.textContent = e.message || String(e);
    }
  });
}

function boot() {
  const host = document.getElementById("physics-indicators-panel");
  if (host) void mountPhysicsIndicatorsPanel(host);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
