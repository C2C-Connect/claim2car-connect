"""Tests for owner-directed destination display and choice validation."""
import unittest

from app.destination_selection import (
    AssessmentCategory, DestinationKind, DestinationOption, OwnerDestinationChoice,
    PartnerCategory, PartnerListing, build_destination_options, validate_owner_choice,
)


class DestinationSelectionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.partners = [
            PartnerListing("d2", "Zeta Motors", PartnerCategory.DEALERSHIP,
                           "San Antonio", "TX", "78201", True, True, "tenant-a", 8.0),
            PartnerListing("d1", "Alpha Auto", PartnerCategory.DEALERSHIP,
                           "San Antonio", "TX", "78202", True, True, "tenant-a", 4.0),
            PartnerListing("d3", "Unverified Dealer", PartnerCategory.DEALERSHIP,
                           "San Antonio", "TX", "78203", False, True, "tenant-a", 1.0),
            PartnerListing("s1", "Repair One", PartnerCategory.REPAIR_SHOP,
                           "San Antonio", "TX", "78204", True, True, "tenant-a", 2.0),
            PartnerListing("x1", "Cross Tenant Dealer", PartnerCategory.DEALERSHIP,
                           "San Antonio", "TX", "78205", True, True, "tenant-b", 0.1),
        ]

    def test_total_loss_likely_shows_only_verified_active_dealers_and_home(self):
        options = build_destination_options(
            tenant_id="tenant-a",
            assessment=AssessmentCategory.TOTAL_LOSS_LIKELY,
            partners=self.partners,
        )
        self.assertEqual([item.partner_id for item in options], ["d1", "d2", None])
        self.assertEqual(options[-1].kind, DestinationKind.TOW_TO_HOME)

    def test_repair_likely_shows_only_repair_shops_and_home(self):
        options = build_destination_options(
            tenant_id="tenant-a",
            assessment=AssessmentCategory.REPAIR_LIKELY,
            partners=self.partners,
        )
        self.assertEqual([item.partner_id for item in options], ["s1", None])

    def test_indeterminate_never_guesses_and_still_offers_home(self):
        options = build_destination_options(
            tenant_id="tenant-a",
            assessment=AssessmentCategory.INDETERMINATE,
            partners=self.partners,
        )
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0].kind, DestinationKind.TOW_TO_HOME)

    def test_owner_partner_choice_requires_current_terms_and_offered_partner(self):
        options = build_destination_options(
            tenant_id="tenant-a",
            assessment=AssessmentCategory.TOTAL_LOSS_LIKELY,
            partners=self.partners,
        )
        choice = OwnerDestinationChoice(
            DestinationKind.PARTNER, "d1", "destination-terms-v1", "a" * 64, True,
        )
        validate_owner_choice(
            choice, offered_options=options,
            current_terms_version="destination-terms-v1",
            current_terms_sha256="a" * 64,
        )
        with self.assertRaisesRegex(ValueError, "PARTNER_NOT_IN_CURRENT_OWNER_DIRECTORY"):
            validate_owner_choice(
                OwnerDestinationChoice(
                    DestinationKind.PARTNER, "s1", "destination-terms-v1", "a" * 64, True,
                ),
                offered_options=options,
                current_terms_version="destination-terms-v1",
                current_terms_sha256="a" * 64,
            )

    def test_home_choice_requires_encrypted_address_and_current_terms(self):
        options = (DestinationOption(DestinationKind.TOW_TO_HOME, None, "Tow to home", None),)
        choice = OwnerDestinationChoice(
            DestinationKind.TOW_TO_HOME, None, "destination-terms-v1", "b" * 64, True,
            b"ciphertext-value-123", b"n" * 12, "key-v1",
        )
        validate_owner_choice(
            choice, offered_options=options,
            current_terms_version="destination-terms-v1",
            current_terms_sha256="b" * 64,
        )
        with self.assertRaisesRegex(ValueError, "ENCRYPTED_HOME_DESTINATION_REQUIRED"):
            validate_owner_choice(
                OwnerDestinationChoice(
                    DestinationKind.TOW_TO_HOME, None, "destination-terms-v1", "b" * 64, True,
                ),
                offered_options=options,
                current_terms_version="destination-terms-v1",
                current_terms_sha256="b" * 64,
            )

    def test_declined_or_stale_terms_cannot_complete_choice(self):
        options = (DestinationOption(DestinationKind.TOW_TO_HOME, None, "Tow to home", None),)
        choice = OwnerDestinationChoice(
            DestinationKind.TOW_TO_HOME, None, "old", "c" * 64, False,
            b"ciphertext-value-123", b"n" * 12, "key-v1",
        )
        with self.assertRaisesRegex(ValueError, "DESTINATION_TERMS_ACCEPTANCE_REQUIRED"):
            validate_owner_choice(
                choice, offered_options=options,
                current_terms_version="destination-terms-v1",
                current_terms_sha256="c" * 64,
            )


if __name__ == "__main__":
    unittest.main()
