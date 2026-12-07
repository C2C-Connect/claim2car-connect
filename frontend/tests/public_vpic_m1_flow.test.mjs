import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const app = readFileSync(new URL("../app/app.mjs", import.meta.url), "utf8");
const html = readFileSync(new URL("../app/index.html", import.meta.url), "utf8");

assert.match(app, /DEFAULT_CAPTURE_PROTOCOL\s*=\s*"claims2car-12-v1"/);
assert.match(app, /\/v1\/vehicle-decode-preview/);
assert.doesNotMatch(app, /vehicle-decode-consent|vehicle-decode-disclosure/);

const createCase = app.slice(app.indexOf('byId("create-case").addEventListener'), app.indexOf('byId("record-consent").addEventListener'));
assert.match(createCase, /show\("vin-panel"\);show\("consent-panel"\)/);

const vinHandler = app.slice(app.indexOf('byId("record-vin").addEventListener'), app.indexOf("function bytesToBase64"));
assert.match(vinHandler, /\/v1\/vehicle-decode-preview/);
assert.match(vinHandler, /validateVin\(normalized,checksumApplicability\)/);
assert.match(vinHandler, /operator_body_class:operatorBodyClass/);
assert.match(vinHandler, /if\(state\.consentRecorded\)\s*\{\s*await persistIncidentVehicle\(\)/);
assert.match(vinHandler, /Public NHTSA vPIC decode/);
assert.doesNotMatch(vinHandler, /!state\.consentRecorded/);

const persist = app.slice(app.indexOf("async function persistIncidentVehicle"), app.indexOf('byId("record-vin").addEventListener'));
assert.match(persist, /if\(!state\.consentRecorded/);
assert.match(persist, /vehicle-reference/);
assert.match(persist, /vehicle-profile/);

const vinPanel = html.indexOf('id="vin-panel"');
const consentPanel = html.indexOf('id="consent-panel"');
assert.ok(vinPanel >= 0 && consentPanel > vinPanel, "VIN decode must precede owner consent in M1 intake");
assert.match(html, /public NHTSA vPIC manufacturer specifications/i);
assert.match(html, /vin-checksum-applicability/);
assert.match(html, /operator-body-class/);
assert.match(html, /aria-valuemax="12"/);

process.stdout.write(JSON.stringify({passed: true, assertions: 15}) + "\n");
