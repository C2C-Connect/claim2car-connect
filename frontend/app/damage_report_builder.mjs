const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const FINDING_STATUSES = new Set(["CONFIRMED_BY_REVIEWER", "PROVISIONAL", "INCONCLUSIVE", "REJECTED"]);
const ESTIMATE_CATEGORIES = new Set(["PART", "BODY_LABOR", "PAINT_LABOR", "MATERIAL", "DIAGNOSTIC", "CALIBRATION", "SUBLET", "TAX", "OTHER"]);

function requiredText(value, field, maxLength) {
  const normalized = String(value ?? "").trim();
  if (!normalized || normalized.length > maxLength) throw new Error("INVALID_" + field.toUpperCase());
  return normalized;
}

function numericValue(value, field, min, max) {
  if (value === null || value === undefined || String(value).trim() === "") throw new Error("INVALID_" + field.toUpperCase());
  const number = Number(value);
  if (!Number.isFinite(number) || number < min || number > max) throw new Error("INVALID_" + field.toUpperCase());
  return number;
}

function optionalAngle(value, field) {
  if (value === null || value === undefined || String(value).trim() === "") return null;
  return numericValue(value, field, -360, 360);
}

function validDate(value) {
  const normalized = requiredText(value, "estimate_effective_date", 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(normalized)) throw new Error("INVALID_ESTIMATE_EFFECTIVE_DATE");
  const parsed = new Date(normalized + "T00:00:00.000Z");
  if (Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== normalized) {
    throw new Error("INVALID_ESTIMATE_EFFECTIVE_DATE");
  }
  return normalized;
}

export function buildDamageAssessmentRequest(input) {
  if (!input || typeof input !== "object") throw new Error("INVALID_REPORT_REQUEST");
  const requestId = requiredText(input.requestId, "request_id", 36);
  if (!UUID_PATTERN.test(requestId)) throw new Error("INVALID_REPORT_REQUEST_ID");
  const vehicleDescription = requiredText(input.vehicleDescription, "vehicle_description", 256);
  const source = input.finding || {};
  const findingId = requiredText(source.findingId, "finding_id", 64);
  const artifactId = requiredText(source.evidenceArtifactId, "evidence_artifact_id", 36);
  if (!UUID_PATTERN.test(artifactId)) throw new Error("INVALID_EVIDENCE_ARTIFACT_ID");
  const component = requiredText(source.component, "finding_component", 128);
  const vehicleLocation = requiredText(source.vehicleLocation, "finding_vehicle_location", 160);
  const damageType = requiredText(source.damageType, "finding_damage_type", 96);
  const observation = requiredText(source.observation, "finding_observation", 1200);
  const bbox = source.bbox || {};
  const xMin = numericValue(bbox.xMin, "bbox_x_min", 0, 1);
  const yMin = numericValue(bbox.yMin, "bbox_y_min", 0, 1);
  const xMax = numericValue(bbox.xMax, "bbox_x_max", 0, 1);
  const yMax = numericValue(bbox.yMax, "bbox_y_max", 0, 1);
  if (xMax <= xMin || yMax <= yMin) throw new Error("INVALID_REPORT_BOUNDING_BOX");
  const status = source.status || "PROVISIONAL";
  if (!FINDING_STATUSES.has(status)) throw new Error("INVALID_DAMAGE_FINDING_STATUS");
  const limitations = String(source.limitations ?? "").trim();
  if (limitations.length > 1200) throw new Error("INVALID_FINDING_LIMITATIONS");

  const request = {
    request_id: requestId,
    vehicle_description: vehicleDescription,
    findings: [{
      finding_id: findingId,
      component,
      vehicle_location: vehicleLocation,
      damage_type: damageType,
      observation,
      evidence_artifact_id: artifactId,
      bbox_normalized: [xMin, yMin, xMax, yMax],
      status,
      limitations,
    }],
    estimate_lines: [],
    camera_angles: {},
  };

  const angleSource = input.cameraAngle || {};
  const angles = {
    yaw_degrees: optionalAngle(angleSource.yawDegrees, "camera_yaw_degrees"),
    pitch_degrees: optionalAngle(angleSource.pitchDegrees, "camera_pitch_degrees"),
    roll_degrees: optionalAngle(angleSource.rollDegrees, "camera_roll_degrees"),
  };
  if (Object.values(angles).some(value => value !== null)) request.camera_angles[artifactId] = angles;

  const estimate = input.estimate;
  if (estimate) {
    const lineId = requiredText(estimate.lineId, "estimate_line_id", 64);
    const category = requiredText(estimate.category, "estimate_category", 32);
    if (!ESTIMATE_CATEGORIES.has(category)) throw new Error("INVALID_ESTIMATE_LINE_CATEGORY");
    const description = requiredText(estimate.description, "estimate_description", 240);
    const quantity = requiredText(estimate.quantity, "estimate_quantity", 32);
    const quantityNumber = Number(quantity);
    if (!Number.isFinite(quantityNumber) || quantityNumber <= 0 || quantityNumber > 100000) throw new Error("INVALID_ESTIMATE_QUANTITY");
    const unit = requiredText(estimate.unit, "estimate_unit", 24);
    const unitPriceText = requiredText(estimate.unitPriceDollars, "estimate_unit_price", 32);
    const priceParts = /^(\\d+)(?:\\.(\\d{1,2}))?$/.exec(unitPriceText);
    if (!priceParts) throw new Error("INVALID_ESTIMATE_UNIT_PRICE");
    const unitPriceCents = Number(priceParts[1]) * 100 + Number((priceParts[2] || "").padEnd(2, "0"));
    if (!Number.isSafeInteger(unitPriceCents) || unitPriceCents > 1000000000) throw new Error("INVALID_ESTIMATE_UNIT_PRICE");
    const sourceName = requiredText(estimate.sourceName, "estimate_source_name", 120);
    const sourceReference = requiredText(estimate.sourceReference, "estimate_source_reference", 160);
    const effectiveDate = validDate(estimate.effectiveDate);
    request.estimate_lines.push({
      line_id: lineId,
      category,
      description,
      quantity,
      unit,
      unit_price_cents: unitPriceCents,
      source_name: sourceName,
      source_reference: sourceReference,
      effective_date: effectiveDate,
      related_finding_id: findingId,
    });
  }

  return request;
}
