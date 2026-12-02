import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { buildDamageAssessmentRequest } from "../app/damage_report_builder.mjs";

const REQUEST_ID = "4f9b4d5e-0b1c-4a45-9b1d-3d0e7a1a8f21";
const ARTIFACT_ID = "e9dcb0bb-16e6-4d72-89e0-1f9c0e72f8b4";

function baseInput() {
  return {
    requestId: REQUEST_ID,
    vehicleDescription: "2021 Honda Civic",
    finding: {
      findingId: "F-001",
      component: "Front bumper",
      vehicleLocation: "Front center",
      damageType: "Surface abrasion",
      observation: "Visible scuffing in the selected image region.",
      evidenceArtifactId: ARTIFACT_ID,
      bbox: { xMin: "0.15", yMin: "0.2", xMax: "0.7", yMax: "0.8" },
      status: "PROVISIONAL",
      limitations: "Image-space annotation only; not a calibrated measurement or structural conclusion.",
    },
    cameraAngle: { yawDegrees: "", pitchDegrees: "", rollDegrees: "" },
    estimate: null,
  };
}

test("builds a provisional evidence-linked report request without inventing estimates or camera angles", () => {
  const request = buildDamageAssessmentRequest(baseInput());
  assert.equal(request.request_id, REQUEST_ID);
  assert.equal(request.vehicle_description, "2021 Honda Civic");
  assert.equal(request.findings.length, 1);
  assert.equal(request.findings[0].evidence_artifact_id, ARTIFACT_ID);
  assert.deepEqual(request.findings[0].bbox_normalized, [0.15, 0.2, 0.7, 0.8]);
  assert.equal(request.findings[0].status, "PROVISIONAL");
  assert.deepEqual(request.estimate_lines, []);
  assert.deepEqual(request.camera_angles, {});
});

test("converts a sourced dollar estimate to integer cents and records manual camera-angle provenance", () => {
  const input = baseInput();
  input.cameraAngle = { yawDegrees: "12.5", pitchDegrees: "-3", rollDegrees: "0" };
  input.estimate = {
    lineId: "L-001",
    category: "BODY_LABOR",
    description: "Refinish front bumper",
    quantity: "1.5",
    unit: "hours",
    unitPriceDollars: "125.50",
    sourceName: "Repair shop estimate",
    sourceReference: "QUOTE-2026-001",
    effectiveDate: "2026-11-30",
  };
  const request = buildDamageAssessmentRequest(input);
  assert.deepEqual(request.camera_angles[ARTIFACT_ID], {
    yaw_degrees: 12.5,
    pitch_degrees: -3,
    roll_degrees: 0,
  });
  assert.deepEqual(request.estimate_lines[0], {
    line_id: "L-001",
    category: "BODY_LABOR",
    description: "Refinish front bumper",
    quantity: "1.5",
    unit: "hours",
    unit_price_cents: 12550,
    source_name: "Repair shop estimate",
    source_reference: "QUOTE-2026-001",
    effective_date: "2026-11-30",
    related_finding_id: "F-001",
  });
});

test("rejects out-of-range and inverted image-space boxes", () => {
  const input = baseInput();
  input.finding.bbox.xMax = "0.1";
  assert.throws(() => buildDamageAssessmentRequest(input), /INVALID_REPORT_BOUNDING_BOX/);
  const outside = baseInput();
  outside.finding.bbox.yMin = "-0.1";
  assert.throws(() => buildDamageAssessmentRequest(outside), /INVALID_BBOX_Y_MIN/);
});

test("rejects unsupported artifact IDs, finding states, and camera angles", () => {
  const invalidArtifact = baseInput();
  invalidArtifact.finding.evidenceArtifactId = "not-a-uuid";
  assert.throws(() => buildDamageAssessmentRequest(invalidArtifact), /INVALID_EVIDENCE_ARTIFACT_ID/);
  const invalidStatus = baseInput();
  invalidStatus.finding.status = "AUTOMATICALLY_CONFIRMED";
  assert.throws(() => buildDamageAssessmentRequest(invalidStatus), /INVALID_DAMAGE_FINDING_STATUS/);
  const invalidAngle = baseInput();
  invalidAngle.cameraAngle.yawDegrees = "361";
  assert.throws(() => buildDamageAssessmentRequest(invalidAngle), /INVALID_CAMERA_YAW_DEGREES/);
});

test("requires complete provenance when an estimate line is supplied", () => {
  const input = baseInput();
  input.estimate = { lineId: "L-001", category: "PART", description: "Bumper cover" };
  assert.throws(() => buildDamageAssessmentRequest(input), /INVALID_ESTIMATE_QUANTITY/);
});

test("rejects unit prices with fractional cents rather than rounding money", () => {
  const input = baseInput();
  input.estimate = {
    lineId: "L-003",
    category: "PART",
    description: "Bumper cover",
    quantity: "1",
    unit: "each",
    unitPriceDollars: "1.005",
    sourceName: "Parts supplier",
    sourceReference: "CAT-003",
    effectiveDate: "2026-11-30",
  };
  assert.throws(() => buildDamageAssessmentRequest(input), /INVALID_ESTIMATE_UNIT_PRICE/);
});

test("rejects invalid estimate effective dates", () => {
  const input = baseInput();
  input.estimate = {
    lineId: "L-002",
    category: "PART",
    description: "Bumper cover",
    quantity: "1",
    unit: "each",
    unitPriceDollars: "250",
    sourceName: "Parts supplier",
    sourceReference: "CAT-002",
    effectiveDate: "2026-02-31",
  };
  assert.throws(() => buildDamageAssessmentRequest(input), /INVALID_ESTIMATE_EFFECTIVE_DATE/);
});

test("reviewer workbench wires the report builder and session reload controls", async () => {
  const app = await readFile(new URL("../app/app.mjs", import.meta.url), "utf8");
  const html = await readFile(new URL("../app/index.html", import.meta.url), "utf8");
  assert.match(app, /renderDamageReportBuilder/);
  assert.match(app, /damage-assessment-report/);
  assert.match(app, /buildDamageAssessmentRequest/);
  assert.match(html, /review-session-lookup-form/);
});

test("parses whole-dollar and one- or two-digit fractional prices exactly", () => {
  for (const [price, expectedCents] of [["125", 12500], ["0.5", 50], ["0.05", 5], ["125.50", 12550]]) {
    const input = baseInput();
    input.estimate = {
      lineId: "L-PRICE",
      category: "PART",
      description: "Test part",
      quantity: "1",
      unit: "each",
      unitPriceDollars: price,
      sourceName: "Test supplier",
      sourceReference: "TEST-PRICE",
      effectiveDate: "2026-11-30",
    };
    assert.equal(buildDamageAssessmentRequest(input).estimate_lines[0].unit_price_cents, expectedCents);
  }
});
