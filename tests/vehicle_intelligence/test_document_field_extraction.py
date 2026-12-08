from app.document_field_extraction import extract_labeled_fields


def test_extracts_labeled_values_as_unreviewed_candidates():
    result = extract_labeled_fields([
        {"text": "Policy Number: ABC12345", "confidence": 0.97},
        {"text": "VIN: 1HGCM82633A004352", "confidence": 0.91},
        {"text": "Date of Birth 01/02/1980", "confidence": 0.84},
    ])
    assert result["fields"]["policy_number"][0]["value"] == "ABC12345"
    assert result["fields"]["vin"][0]["value"] == "1HGCM82633A004352"
    assert result["fields"]["date_of_birth"][0]["review_status"] == "UNREVIEWED"
    assert result["identity_verification_status"] == "NOT_PERFORMED"
    assert result["document_authenticity_status"] == "NOT_ESTABLISHED"


def test_invalid_blocks_do_not_create_fields():
    assert extract_labeled_fields([None, {"text": 12}, {"text": "unlabeled data"}])["fields"] == {}
