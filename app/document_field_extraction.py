"""Conservative label/value OCR candidate extraction; never identity verification."""
from __future__ import annotations

import re

LABELS = {
    "policy_number": ("policy number", "policy no.", "policy no", "policy #", "policy"),
    "insurer": ("insurance company", "insurance carrier", "insurer", "company"),
    "effective_date": ("effective date", "effective"),
    "expiration_date": ("expiration date", "exp date", "expires", "expiration", "exp"),
    "member_id": ("member identification number", "member id", "member number", "member no.", "subscriber id"),
    "group_number": ("group number", "group no."),
    "name": ("name of insured", "named insured", "insured name", "driver name", "full name", "name"),
    "date_of_birth": ("date of birth", "dob", "birth date"),
    "license_number": ("driver license number", "driver's license number", "driver license no.", "driver's license no.", "license number", "license no.", "license no", "dl number", "dl no.", "dl no", "dl#", "license #"),
    "address": ("mailing address", "residential address", "address", "residence"),
    "vin": ("vehicle identification number", "vehicle id number", "vin"),
    "plate_number": ("license plate number", "registration number", "registration no.", "plate number", "plate no.", "license plate"),
    "vehicle_year": ("model year", "year"),
    "vehicle_make": ("vehicle make", "make"),
    "vehicle_model": ("vehicle model", "model"),
    "state": ("issuing state", "state"),
}

_LABEL_ENTRIES = sorted(
    ((field, label) for field, labels in LABELS.items() for label in labels),
    key=lambda item: len(item[1]),
    reverse=True,
)


def _confidence(block):
    value = block.get("confidence", 0.0)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        return 0.0
    return round(float(value), 4)


def _match_label(line):
    for field, label in _LABEL_ENTRIES:
        pattern = r"^\s*" + re.escape(label) + r"\s*(?:[:#-]\s*)?(.*?)\s*$"
        match = re.match(pattern, line, flags=re.IGNORECASE)
        if match:
            return field, match.group(1).strip(" :-#")
    return None


def _is_label_only(line):
    match = _match_label(line)
    return match is not None and not match[1]


def extract_labeled_fields(text_blocks):
    """Return unreviewed candidates from inline labels or adjacent label/value blocks.

    This parser deliberately avoids guessing when a label is not followed by a
    distinct value. It does not validate identity, policy coverage, registration,
    ownership, document validity, or authenticity.
    """
    if type(text_blocks) is not list:
        raise ValueError("INVALID_OCR_TEXT_BLOCKS")
    valid = []
    for index, block in enumerate(text_blocks):
        if type(block) is not dict or not isinstance(block.get("text"), str):
            continue
        line = " ".join(block["text"].split())
        if not line or len(line) > 4000:
            continue
        valid.append((index, line, _confidence(block)))

    candidates = {}
    consumed_values = set()
    for position, (source_index, line, confidence) in enumerate(valid):
        if position in consumed_values:
            continue
        parsed = _match_label(line)
        if parsed is None:
            continue
        field, value = parsed
        value_index = source_index
        candidate_confidence = confidence
        if not value:
            if position + 1 >= len(valid):
                continue
            next_index, next_line, next_confidence = valid[position + 1]
            if _is_label_only(next_line):
                continue
            value = next_line.strip(" :-#")
            value_index = next_index
            candidate_confidence = min(confidence, next_confidence)
            consumed_values.add(position + 1)
        if not value or len(value) > 160 or not value.isprintable():
            continue
        candidates.setdefault(field, []).append({
            "value": value,
            "confidence": candidate_confidence,
            "source_block_index": source_index,
            "value_block_index": value_index,
            "review_status": "UNREVIEWED",
        })

    return {
        "fields": candidates,
        "extraction_method": "LABEL_MATCH_V2",
        "identity_verification_status": "NOT_PERFORMED",
        "document_authenticity_status": "NOT_ESTABLISHED",
        "coverage_verification_status": "NOT_PERFORMED",
        "human_review_required": True,
    }
