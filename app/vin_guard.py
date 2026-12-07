"""Server-side VIN format and ISO 3779 applicability guard.

A check digit is enforced for North-American 17-character VINs. Non-North-American
17-character VINs are format-validated without imposing the North-American
check-digit rule. Short historical VINs require an explicit operator PRE_1981
selection; they are never silently treated as modern VINs.
"""
from dataclasses import dataclass
from typing import Optional

VIN_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
_VALUES = {
    "A": 1, "B": 2, "C": 3, "D": 4, "E": 5, "F": 6, "G": 7, "H": 8,
    "J": 1, "K": 2, "L": 3, "M": 4, "N": 5, "P": 7, "R": 9,
    "S": 2, "T": 3, "U": 4, "V": 5, "W": 6, "X": 7, "Y": 8, "Z": 9,
}
MESSAGE = "VIN VALIDATION FAILED: Recapture VIN Plate"
SCOPE = "format-and-check-digit-only"
NA_WMI_PREFIXES = frozenset("12345")


@dataclass(frozen=True)
class VinReport:
    """Immutable validation result; it never proves vehicle identity."""
    ok: bool
    reason: Optional[str]
    message: Optional[str]
    scope: str
    raw_vin: Optional[str]
    vin: Optional[str]
    normalization_changed: bool
    expected_check_digit: Optional[str]
    received_check_digit: Optional[str]
    uncertainty_code: Optional[str]
    recapture_required: bool
    validation_status: Optional[str]
    checksum_status: Optional[str]
    applicability_source: Optional[str]


def _fail(reason, raw_vin, vin, expected_check_digit=None):
    return VinReport(
        ok=False, reason=reason, message=MESSAGE, scope=SCOPE,
        raw_vin=raw_vin, vin=vin,
        normalization_changed=raw_vin is not None and vin is not None and raw_vin != vin,
        expected_check_digit=expected_check_digit,
        received_check_digit=vin[8] if isinstance(vin, str) and len(vin) == 17 else None,
        uncertainty_code=reason, recapture_required=True,
        validation_status=None, checksum_status=None, applicability_source=None,
    )


def _not_applicable(raw_vin, vin, applicability_source):
    return VinReport(
        ok=True, reason="CHECKSUM_NOT_APPLICABLE", message=None,
        scope="format-only-checksum-not-applicable",
        raw_vin=raw_vin, vin=vin,
        normalization_changed=raw_vin != vin,
        expected_check_digit=None,
        received_check_digit=vin[8] if len(vin) == 17 else None,
        uncertainty_code="CHECKSUM_NOT_APPLICABLE", recapture_required=False,
        validation_status="FORMAT_VALIDATED_CHECKSUM_NOT_APPLICABLE",
        checksum_status="NOT_APPLICABLE",
        applicability_source=applicability_source,
    )


def validate_vin(input_value, *, checksum_applicability="AUTO"):
    """Validate a VIN without repairing it or applying an inapplicable checksum."""
    if checksum_applicability not in ("AUTO", "PRE_1981"):
        return _fail("INVALID_CHECKSUM_APPLICABILITY", input_value if isinstance(input_value, str) else None, None)
    if not isinstance(input_value, str):
        return _fail("INVALID_INPUT", None, None)
    raw = input_value if len(input_value) <= 256 else None
    if len(input_value) > 256:
        return _fail("INPUT_TOO_LONG", None, None)
    if any(ord(ch) > 127 for ch in input_value):
        return _fail("ILLEGAL_CHARACTERS", raw, None)
    vin = "".join(ch for ch in input_value if ch.isalnum()).upper()
    if not all(ch.isdigit() or ch in _VALUES for ch in vin):
        return _fail("ILLEGAL_CHARACTERS", raw, vin)
    if checksum_applicability == "PRE_1981":
        if not 5 <= len(vin) <= 17:
            return _fail("INVALID_LENGTH", raw, vin)
        return _not_applicable(raw, vin, "OPERATOR_PRE_1981")
    if len(vin) != 17:
        return _fail("INVALID_LENGTH", raw, vin)
    if vin[0] == "0":
        return _fail("INVALID_WMI_REGION", raw, vin)
    if vin[0] not in NA_WMI_PREFIXES:
        return _not_applicable(raw, vin, "AUTO_NON_NA_WMI")
    total = sum(
        (int(ch) if ch.isdigit() else _VALUES[ch]) * VIN_WEIGHTS[i]
        for i, ch in enumerate(vin)
    )
    remainder = total % 11
    expected = "X" if remainder == 10 else str(remainder)
    if vin[8] != expected:
        return _fail("CHECKSUM_MISMATCH", raw, vin, expected)
    return VinReport(
        ok=True, reason=None, message=None, scope=SCOPE,
        raw_vin=raw, vin=vin, normalization_changed=raw != vin,
        expected_check_digit=expected, received_check_digit=vin[8],
        uncertainty_code=None, recapture_required=False,
        validation_status="ISO_3779_FORMAT_AND_CHECK_DIGIT_VALIDATED",
        checksum_status="PASS", applicability_source="AUTO_NA_WMI",
    )
