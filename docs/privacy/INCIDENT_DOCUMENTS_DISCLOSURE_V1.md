# Incident evidence and document capture disclosure v1

**Disclosure identifier:** `incident-documents-v1`  
**Capture protocol:** `claims2car-14-v1`  
**Purpose:** `incident_evidence_capture`  
**Status:** Draft for product/legal review; not active for participant capture.

## What this session collects

If you choose to participate, Claim2Car captures vehicle-condition evidence for an incident profile. The session may collect:

- Vehicle identification evidence, including a photograph of the physical VIN label/plate.
- An insurance card or proof-of-insurance document.
- A vehicle registration document.
- The front of the driver's license; the reverse is collected only if the approved capture workflow specifically requires it.
- Eight exterior vehicle views, cabin restraint/airbag indicators, and the instrument cluster/odometer.

The three document classes are separate permissions within this disclosure: `insurance_card`, `vehicle_registration`, and `driver_license`. The capture protocol cannot silently add another document class.

## OCR and incident-profile use

Claim2Car may use optical character recognition (OCR) to propose structured fields from the documents. OCR can be inaccurate. Extracted fields are not proof of identity, ownership, active insurance coverage, current registration, or legal driving status. You may be asked to correct or confirm an extraction, and uncertain or conflicting values are sent for human review.

Claim2Car preserves the original uploaded evidence separately from extracted fields. Access is restricted by tenant and role, and sensitive identifiers are masked in ordinary views. The incident profile uses only fields necessary for the stated incident purpose.

## External lookups are separate

With a separate, explicit opt-in, Claim2Car may submit a validated VIN to the National Highway Traffic Safety Administration (NHTSA) Vehicle Product Information Catalog (vPIC) to retrieve manufacturer-reported vehicle specification data. This does not verify title, registration, ownership, insurance coverage, driver identity, vehicle condition, or roadworthiness.

This document-capture consent does not itself authorize a query to a state motor-vehicle or driver-record database, an insurer, or another identity/coverage provider. Any such lookup requires a separate disclosed purpose, provider authorization, and permission where required by law.

## Voluntary participation and withdrawal

Participation is voluntary. You may decline or withdraw consent. Once withdrawal is recorded, Claim2Car blocks further capture processing, OCR, uploads, profile use, and external lookups under this consent. Originals and derived records enter the applicable deletion workflow; deletion may take time to complete across backups or downstream systems, and the application must report pending deletion accurately.

## Important limitations

Claim2Car does not determine fault, liability, claim eligibility, coverage, repair authorization, or total loss from document OCR. Images and extracted text are evidence inputs that require provenance and human review. The system does not perform facial recognition or biometric matching as part of this workflow.

**Disclosure version:** `incident-documents-v1`  
**Capture protocol version:** `claims2car-14-v1`  
**Capture purpose:** `incident_evidence_capture`
