"""Immutable domain models and enumerations for fulfillment eligibility."""

from dataclasses import dataclass
from enum import StrEnum


class FulfillmentMethod(StrEnum):
    """Supported delivery methods in canonical response order."""

    STANDARD = "STANDARD"
    EXPRESS = "EXPRESS"
    LOCKER = "LOCKER"


class ShippingClass(StrEnum):
    """Product physical shipping classification."""

    STANDARD = "STANDARD"
    BULKY = "BULKY"


class UnavailabilityReasonCode(StrEnum):
    """Machine-readable codes explaining why a fulfillment method is unavailable."""

    PRODUCT_UNAVAILABLE = "PRODUCT_UNAVAILABLE"
    MARKET_NOT_ELIGIBLE = "MARKET_NOT_ELIGIBLE"
    PRODUCT_NOT_EXPRESS_ELIGIBLE = "PRODUCT_NOT_EXPRESS_ELIGIBLE"
    PRODUCT_NOT_LOCKER_ELIGIBLE = "PRODUCT_NOT_LOCKER_ELIGIBLE"
    BULKY_PRODUCT_IN_CART = "BULKY_PRODUCT_IN_CART"
    LOCKER_ITEM_LIMIT_EXCEEDED = "LOCKER_ITEM_LIMIT_EXCEEDED"


@dataclass(frozen=True, slots=True)
class CartItem:
    """Single line item in a shopping cart."""

    product_id: str
    quantity: int


@dataclass(frozen=True, slots=True)
class FulfillmentRequest:
    """Domain request representing a cart to evaluate for fulfillment methods."""

    market: str
    destination_country: str
    items: tuple[CartItem, ...]


@dataclass(frozen=True, slots=True)
class ProductCapability:
    """Product fulfillment capabilities supplied by the Product Capability API."""

    product_id: str
    available: bool
    express_eligible: bool
    locker_eligible: bool
    shipping_class: ShippingClass


@dataclass(frozen=True, slots=True)
class UnavailabilityReason:
    """Structured explanation for why a delivery method cannot be offered."""

    code: UnavailabilityReasonCode
    message: str
    product_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class UnavailableMethod:
    """Ineligible delivery method paired with all violated rules."""

    method: FulfillmentMethod
    reasons: tuple[UnavailabilityReason, ...]


@dataclass(frozen=True, slots=True)
class FulfillmentEvaluation:
    """Complete result partitioning delivery methods into available and unavailable."""

    processable: bool
    available_methods: tuple[FulfillmentMethod, ...]
    unavailable_methods: tuple[UnavailableMethod, ...]
