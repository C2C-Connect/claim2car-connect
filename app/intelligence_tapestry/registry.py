"""Governed registry of Claim2Car's external intelligence capabilities."""
REGISTRY_VERSION = "1.0.0"
RESOURCES = (
 {"id":"nhtsa-vpic","provider":"NHTSA","capability":"VIN decoding and manufacturer-reported specifications","status":"integrated-existing","path":"app/vehicle_intelligence/vpic.py","limits":"Not ownership, physical condition, or identity proof."},
 {"id":"nhtsa-recalls","provider":"NHTSA","capability":"Model-year/make/model recall campaigns","status":"persisted-in-canonical-event-journal","path":"app/vehicle_intelligence/recalls.py","limits":"Not VIN applicability, repair completion, defect diagnosis, or crash causation."},
 {"id":"paddleocr","provider":"PaddlePaddle","capability":"Private OCR text, confidence, and text-region extraction","status":"isolated-worker-implemented-not-deployed","path":"workers/document_ocr/","license":"Apache-2.0 code; separately review model weights."},
 {"id":"opencv","provider":"OpenCV","capability":"Image-space quality descriptors","status":"adapter-implemented-not-installed-in-core-runtime","path":"app/vision/opencv_quality.py","license":"Apache-2.0 for OpenCV 4.5+."},
 {"id":"cvat-community","provider":"CVAT","capability":"Self-hosted human image annotation","status":"annotation-adapter-implemented-not-deployed","path":"app/intelligence_tapestry/cvat.py","license":"MIT Community edition."},
 {"id":"scrapy","provider":"Scrapy","capability":"Allowlisted public-reference collection","status":"collector-implemented-not-scheduled","path":"research_collector/","license":"BSD-3-Clause; source-site terms still apply."},
)
def registry_document():
 return {"registry_version":REGISTRY_VERSION,"capture_protocol":"claims2car-12-v1","resources":[dict(x) for x in RESOURCES],"controls":["Original evidence bytes remain immutable.","Enrichment retains provider, retrieval time, source classification and response digest.","Unavailable and unauthorized results remain explicit; no synthetic fallback.","External intelligence is not a physical measurement, causal finding, coverage decision or fault verdict.","PII processing requires approved purpose, legal basis/consent, tenant authorization and retention policy."]}
