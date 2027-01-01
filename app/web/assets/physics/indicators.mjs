/**
 * physics-indicators-v1
 *
 * Pure offline structural indicators for Claim2Car Connect.
 * Advisory only. Not adjudication. Not total-loss determination. Not court proof.
 *
 * Computes: kinetic energy, average work-energy force, zone proxy stress,
 * yield ratio, elastic/plastic flag, and structuralConcern.
 *
 * Roadside impact speed is almost never known. This module never treats a
 * single operator-entered v as ground truth. It supports:
 *   - banded evaluation across plausible closing-speed bands, and
 *   - inverted minimum Delta-v (or Ek) required to reach ry = 1 given d.
 *
 * Numeric outputs are interval-ready [min, max]. Phase 0 may emit point
 * values (min === max). Floats intended for evidence hashing must pass
 * through quantizeForHash before canonical serialization.
 */

export const PHYSICS_INDICATORS_VERSION = "physics-indicators-v1";
export const HASH_DECIMAL_PLACES = 6;

/** Default closing-speed bands (kph). Labels are product language, not measurements. */
export const DEFAULT_SPEED_BANDS_KPH = Object.freeze([
  { id: "low", label: "Low (assumed)", v_kph: 15 },
  { id: "moderate", label: "Moderate (assumed)", v_kph: 40 },
  { id: "severe", label: "Severe (assumed)", v_kph: 70 },
]);

const MASS_MIN_KG = 500;
const MASS_MAX_KG = 5000;
const DEPTH_FLOOR_M = 0.005;

/**
 * @typedef {{ min: number, max: number }} Interval
 * @typedef {{
 *   mass_kg: number,
 *   d_m: number,
 *   zone: "front"|"rear"|"side"|"roof"|"underbody",
 *   materialClass: string,
 *   depthSource?: "manual"|"estimate"|"lidar"|"unknown",
 *   speedMode?: "banded"|"inverted"|"single_assumed",
 *   v_kph?: number,
 *   speedBands_kph?: Array<{ id: string, label: string, v_kph: number }>,
 *   materials?: object,
 *   zones?: object,
 * }} IndicatorInput
 */

export function quantizeForHash(value, places = HASH_DECIMAL_PLACES) {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error("QUANTIZE_REQUIRES_FINITE_NUMBER");
  }
  const f = 10 ** places;
  return Math.round(value * f) / f;
}

export function asInterval(value) {
  if (value && typeof value === "object" && "min" in value && "max" in value) {
    const min = Number(value.min);
    const max = Number(value.max);
    if (!Number.isFinite(min) || !Number.isFinite(max) || min > max) {
      throw new Error("INVALID_INTERVAL");
    }
    return { min, max };
  }
  const n = Number(value);
  if (!Number.isFinite(n)) throw new Error("INVALID_SCALAR");
  return { min: n, max: n };
}

function midpoint(interval) {
  return (interval.min + interval.max) / 2;
}

function clampMass(mass_kg) {
  const m = Number(mass_kg);
  if (!Number.isFinite(m) || m < MASS_MIN_KG || m > MASS_MAX_KG) {
    throw new Error(`MASS_OUT_OF_BOUNDS: expected ${MASS_MIN_KG}–${MASS_MAX_KG} kg`);
  }
  return m;
}

function resolveYield(materials, materialClass) {
  const table = materials?.yield_mpa || materials;
  if (!table || !(materialClass in table)) {
    throw new Error(`UNKNOWN_MATERIAL: ${materialClass}`);
  }
  return asInterval(table[materialClass]);
}

function resolveArea(zones, zone) {
  const table = zones?.areas_m2 || zones;
  if (!table || !(zone in table)) {
    throw new Error(`UNKNOWN_ZONE: ${zone}`);
  }
  return asInterval(table[zone]);
}

/**
 * Core algebraic chain for one assumed speed (kph).
 * Returns point-valued indicators; callers wrap into bands/intervals.
 */
export function computeAtSpeed({
  mass_kg,
  v_kph,
  d_m,
  zone,
  materialClass,
  materials,
  zones,
  depthSource = "unknown",
}) {
  const m = clampMass(mass_kg);
  const vKph = Number(v_kph);
  const d = Number(d_m);
  if (!Number.isFinite(vKph) || vKph < 0) throw new Error("INVALID_SPEED_KPH");
  if (!Number.isFinite(d) || d < 0) throw new Error("INVALID_DEPTH_M");

  const yieldMpa = resolveYield(materials, materialClass);
  const areaM2 = resolveArea(zones, zone);
  const sigmaYield = midpoint(yieldMpa);
  const area = midpoint(areaM2);

  const v = vKph * (1000 / 3600); // m/s
  const Ek_J = 0.5 * m * v * v;
  const dEff = Math.max(d, DEPTH_FLOOR_M);
  const F_N = Ek_J / dEff;
  const sigma_MPa = (F_N / area) * 1e-6;
  const ry = sigma_MPa / sigmaYield;

  const guardsFired = [];
  // Low-impact note only (no TL score in Phase 0)
  if (Ek_J < 20e3 && ry < 0.5 && vKph < 25) {
    guardsFired.push("low_impact_sanity");
  }
  let structuralConcern = ry > 1.0;
  if (Ek_J > 400e3 && d > 0.40) {
    guardsFired.push("severe_impact_sanity");
    structuralConcern = true;
  }

  const assumptions = [
    `mass_kg clamped to [${MASS_MIN_KG}, ${MASS_MAX_KG}]`,
    `depth floor max(d, ${DEPTH_FLOOR_M} m)`,
    `zone area from ${zones?.version || "zones-table"} midpoint`,
    `yield from ${materials?.version || "materials-table"} midpoint`,
    `depthSource=${depthSource}`,
    "speed is assumed or banded; not a measured impact velocity",
    "zone-average stress is a proxy, not continuum stress in a member",
    "advisory only; not adjudication or total-loss determination",
  ];

  return {
    version: PHYSICS_INDICATORS_VERSION,
    v_kph: vKph,
    v_mps: quantizeForHash(v),
    Ek_J: quantizeForHash(Ek_J),
    F_N: quantizeForHash(F_N),
    sigma_MPa: quantizeForHash(sigma_MPa),
    ry: quantizeForHash(ry),
    ry_interval: { min: quantizeForHash(ry), max: quantizeForHash(ry) },
    elasticPlastic: ry <= 1.0 ? "elastic" : "plastic",
    structuralConcern,
    guardsFired,
    assumptions,
    inputs: {
      mass_kg: m,
      d_m: d,
      d_eff_m: dEff,
      zone,
      materialClass,
      depthSource,
      sigma_yield_MPa: quantizeForHash(sigmaYield),
      area_m2: quantizeForHash(area),
    },
    tables: {
      materialsVersion: materials?.version || null,
      zonesVersion: zones?.version || null,
    },
  };
}

/**
 * Minimum closing speed (kph) at which ry reaches 1.0 for the given d and material.
 * Returns null if depth or area cannot produce a finite threshold.
 */
export function invertMinSpeedForYield({
  mass_kg,
  d_m,
  zone,
  materialClass,
  materials,
  zones,
}) {
  const m = clampMass(mass_kg);
  const d = Number(d_m);
  if (!Number.isFinite(d) || d < 0) throw new Error("INVALID_DEPTH_M");
  const yieldMpa = resolveYield(materials, materialClass);
  const areaM2 = resolveArea(zones, zone);
  const sigmaYield = midpoint(yieldMpa);
  const area = midpoint(areaM2);
  const dEff = Math.max(d, DEPTH_FLOOR_M);

  // ry = 1 => sigma = sigmaYield => F/area * 1e-6 = sigmaYield => F = sigmaYield * area * 1e6
  // F = Ek / dEff = (0.5 m v^2) / dEff => v^2 = 2 F dEff / m
  const F_N = sigmaYield * area * 1e6;
  const v2 = (2 * F_N * dEff) / m;
  if (!Number.isFinite(v2) || v2 < 0) return null;
  const v_mps = Math.sqrt(v2);
  const v_kph = v_mps * 3.6;
  return {
    version: PHYSICS_INDICATORS_VERSION,
    mode: "inverted_min_delta_v",
    min_v_kph_for_ry_1: quantizeForHash(v_kph),
    min_Ek_J_for_ry_1: quantizeForHash(0.5 * m * v_mps * v_mps),
    inputs: {
      mass_kg: m,
      d_m: d,
      d_eff_m: dEff,
      zone,
      materialClass,
      sigma_yield_MPa: quantizeForHash(sigmaYield),
      area_m2: quantizeForHash(area),
    },
    assumptions: [
      "Inverted threshold assumes the same zone-average proxy model as computeAtSpeed",
      "Not a measured impact speed; minimum assumed closing speed to reach ry=1",
      "advisory only",
    ],
    tables: {
      materialsVersion: materials?.version || null,
      zonesVersion: zones?.version || null,
    },
  };
}

/**
 * Primary entry: banded evaluation by default.
 * Returns one result per speed band plus optional inverted threshold.
 */
export function computeStructuralIndicators(input) {
  const {
    mass_kg,
    d_m,
    zone,
    materialClass,
    depthSource = "unknown",
    speedMode = "banded",
    v_kph,
    speedBands_kph = DEFAULT_SPEED_BANDS_KPH,
    materials,
    zones,
  } = input || {};

  if (!materials || !zones) {
    throw new Error("MATERIALS_AND_ZONES_REQUIRED");
  }

  const baseMeta = {
    version: PHYSICS_INDICATORS_VERSION,
    speedMode,
    depthSource,
    disclaimer:
      "Advisory structural indicators only. Not an adjudication, total-loss determination, or court-admissible structural proof. Speed values are assumed or banded, not measured impact velocity.",
  };

  if (speedMode === "inverted") {
    const inverted = invertMinSpeedForYield({
      mass_kg,
      d_m,
      zone,
      materialClass,
      materials,
      zones,
    });
    return { ...baseMeta, inverted, bands: [] };
  }

  const bands = [];
  if (speedMode === "single_assumed") {
    if (v_kph === undefined || v_kph === null) {
      throw new Error("SINGLE_ASSUMED_REQUIRES_V_KPH");
    }
    const one = computeAtSpeed({
      mass_kg,
      v_kph,
      d_m,
      zone,
      materialClass,
      materials,
      zones,
      depthSource,
    });
    bands.push({
      id: "single_assumed",
      label: "Single assumed speed (not measured)",
      result: one,
    });
  } else {
    // banded (default)
    for (const band of speedBands_kph) {
      const result = computeAtSpeed({
        mass_kg,
        v_kph: band.v_kph,
        d_m,
        zone,
        materialClass,
        materials,
        zones,
        depthSource,
      });
      bands.push({ id: band.id, label: band.label, result });
    }
  }

  // Always attach inverted threshold for the same geometry so operators see the ry=1 speed floor.
  const inverted = invertMinSpeedForYield({
    mass_kg,
    d_m,
    zone,
    materialClass,
    materials,
    zones,
  });

  // Aggregate structuralConcern if any band raises it
  const anyConcern = bands.some((b) => b.result.structuralConcern);

  return {
    ...baseMeta,
    structuralConcern: anyConcern,
    bands,
    inverted,
  };
}

/** Canonical JSON string for hashing: quantized numerics, stable key order not required if quantize is applied. */
export function canonicalPayloadForHash(resultObject) {
  return JSON.stringify(resultObject, (_key, value) => {
    if (typeof value === "number" && Number.isFinite(value)) {
      return quantizeForHash(value);
    }
    return value;
  });
}
