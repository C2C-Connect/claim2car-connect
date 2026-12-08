"""Conservative, label-driven OCR field candidates; never identity verification."""
from __future__ import annotations

import re

LABELS = {
    "policy_number": ("policy number", "policy no", "policy #", "policy"),
    "insurer": ("insurance company", "insurer", "company"),
    "effective_date": ("effective date", "effective"),
    "expiration_date": ("expiration date", "expires", "expiration"),
    "member_id": ("member id", "member number", "subscriber id"),
    "name": ("named insured", "insured name", "driver name", "name"),
    "date_of_birth": ("date of birth", "dob", "birth date"),
    "license_number": ("driver license number", "license number", "dl no", "license no"),
    "address": ("address", "residence"),
    "vin": ("vehicle identification number", "vin"),
    "plate_number": ("license plate", "plate number", "registration number"),
    "vehicle_year": ("year",),
    "vehicle_make": ("make",),
    "vehicle_model": ("model",),
    "state": ("state",),
}


def extract_labeled_fields(text_blocks):
    """Return candidate values with source block and OCR confidence.

    Values are candidates only. No identity, policy coverage, registration,
    ownership, validity, or authenticity conclusion is inferred.
    """
    if type(text_blocks) is not list:
        raise ValueError("INVALID_OCR_TEXT_BLOCKS")
    candidates = {}
    for index, block in enumerate(text_blocks):
        if type(block) is not dict or not isinstance(block.get("text"), str):
            continue
        raw = block["text"]
        if len(raw) > 4000:
            continue
        confidence = block.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            confidence = 0.0
        line = " ".join(raw.split())
        normalized = re.sub(r"[^a-z0-9# ]", "", line.lower())
        for field, labels in LABELS.items():
            for label in labels:
                match = re.search(r"(?<![a-z0-9])" + re.escape(label) + r"(?![a-z0-9])\s*[:#-]?\s*(.+)$", normalized)
                if not match:
                    continue
                value = line[match.start(1):].strip(" :-#")
                if not value or len(value) > 160:
                    continue
                candidates.setdefault(field, []).append({
                    "value": value,
                    "confidence": round(float(confidence), 4),
                    "source_block_index": index,
                    "review_status": "UNREVIEWED",
                })
                break
    return {
        "fields": {key: rows for key, rows in candidates.items()},
        "extraction_method": "LABEL_MATCH_V1",
        "identity_verification_status": "NOT_PERFORMED",
        "document_authenticity_status": "NOT_ESTABLISHED",
        "coverage_verification_status": "NOT_PERFORMED",
        "human_review_required": True,
    }
