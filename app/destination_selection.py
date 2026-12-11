"""Owner-directed destination policy primitives.

This module contains deterministic domain rules only. Persistence, tenant/actor
authorization, terms verification, address encryption, and lifecycle journaling
belong to the integrated API/database boundary; callers must not treat these
helpers as authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from typing import Iterable


class AssessmentCategory(str, Enum):
    TOTAL_LOSS_LIKELY = "TOTAL_LOSS_LIKELY"
    REPAIR_LIKELY = "REPAIR_LIKELY"
    INDETERMINATE = "INDETERMINATE"


class PartnerCategory(str, Enum):
    DEALERSHIP = "DEALERSHIP"
    REPAIR_SHOP = "REPAIR_SHOP"


class DestinationKind(str, Enum):
    PARTNER = "PARTNER"
    TOW_TO_HOME = "TOW_TO_HOME"


@dataclass(frozen=True)
class PartnerListing:
    partner_id: str
    name: str
    category: PartnerCategory
    city: str
    region: str
    postal_code: str
    verified: bool
    active: bool
    tenant_id: str
    distance_miles: float | None = None


@dataclass(frozen=True)
class DestinationOption:
    kind: DestinationKind
    partner_id: str | None
    label: str
    category: PartnerCategory | None
    city: str | None = None
    region: str | None = None
    distance_miles: float | None = None


@dataclass(frozen=True)
class OwnerDestinationChoice:
    kind: DestinationKind
    partner_id: str | None
    terms_version: str
    terms_sha256: str
    accepted_terms: bool
    home_address_ciphertext: bytes | None = None
    home_address_nonce: bytes | None = None
    home_address_key_version: str | None = None


def directory_category(assessment: AssessmentCategory) -> PartnerCategory | None:
    """Map a reviewer-authorized preliminary assessment to a directory class."""
    if assessment == AssessmentCategory.TOTAL_LOSS_LIKELY:
        return PartnerCategory.DEALERSHIP
    if assessment == AssessmentCategory.REPAIR_LIKELY:
        return PartnerCategory.REPAIR_SHOP
    return None


def build_destination_options(
    *,
    tenant_id: str,
    assessment: AssessmentCategory,
    partners: Iterable[PartnerListing],
) -> tuple[DestinationOption, ...]:
    """Return only verified, active, same-tenant partners and always Tow to home.

    Neutral order: distance ascending when supplied, then normalized partner name.
    Missing distance sorts after known distance. No commercial ranking is used.
    """
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise ValueError("TENANT_REQUIRED")
    category = directory_category(assessment)
    eligible = []
    if category is not None:
        for partner in partners:
            if not isinstance(partner, PartnerListing):
                raise ValueError("INVALID_PARTNER_LISTING")
            if (
                partner.tenant_id == tenant_id
                and partner.category == category
                and partner.verified is True
                and partner.active is True
            ):
                eligible.append(partner)
    eligible.sort(key=lambda item: (
        item.distance_miles is None,
        item.distance_miles if item.distance_miles is not None else float("inf"),
        item.name.casefold(),
        item.partner_id,
    ))
    options = [
        DestinationOption(
            kind=DestinationKind.PARTNER,
            partner_id=item.partner_id,
            label=item.name,
            category=item.category,
            city=item.city,
            region=item.region,
            distance_miles=item.distance_miles,
        )
        for item in eligible
    ]
    options.append(DestinationOption(
        kind=DestinationKind.TOW_TO_HOME,
        partner_id=None,
        label="Tow to home",
        category=None,
    ))
    return tuple(options)


def validate_owner_choice(
    choice: OwnerDestinationChoice,
    *,
    offered_options: Iterable[DestinationOption],
    current_terms_version: str,
    current_terms_sha256: str,
) -> None:
    """Validate a submitted choice against server-issued options and live terms.

    Caller must separately authenticate the owner, verify claim/session binding,
    enforce one-selection/idempotency in PostgreSQL, and persist an append-only
    event. Home address ciphertext must be produced by the server-side encryption
    adapter; plaintext must never be passed into this contract.
    """
    if not isinstance(choice, OwnerDestinationChoice):
        raise ValueError("INVALID_DESTINATION_CHOICE")
    if choice.accepted_terms is not True:
        raise ValueError("DESTINATION_TERMS_ACCEPTANCE_REQUIRED")
    if (
        choice.terms_version != current_terms_version
        or choice.terms_sha256 != current_terms_sha256
        or re.fullmatch(r"[0-9a-f]{64}", choice.terms_sha256 or "") is None
    ):
        raise ValueError("DESTINATION_TERMS_STALE")
    options = tuple(offered_options)
    if choice.kind == DestinationKind.TOW_TO_HOME:
        if choice.partner_id is not None:
            raise ValueError("HOME_DESTINATION_MUST_NOT_NAME_PARTNER")
        if not (
            isinstance(choice.home_address_ciphertext, bytes)
            and len(choice.home_address_ciphertext) >= 16
            and isinstance(choice.home_address_nonce, bytes)
            and len(choice.home_address_nonce) == 12
            and isinstance(choice.home_address_key_version, str)
            and choice.home_address_key_version.strip()
        ):
            raise ValueError("ENCRYPTED_HOME_DESTINATION_REQUIRED")
        if not any(item.kind == DestinationKind.TOW_TO_HOME for item in options):
            raise ValueError("HOME_DESTINATION_NOT_OFFERED")
        return
    if choice.kind != DestinationKind.PARTNER or not choice.partner_id:
        raise ValueError("INVALID_DESTINATION_KIND")
    if choice.home_address_ciphertext is not None or choice.home_address_nonce is not None:
        raise ValueError("PARTNER_CHOICE_MUST_NOT_INCLUDE_HOME_ADDRESS")
    if not any(
        item.kind == DestinationKind.PARTNER and item.partner_id == choice.partner_id
        for item in options
    ):
        raise ValueError("PARTNER_NOT_IN_CURRENT_OWNER_DIRECTORY")
