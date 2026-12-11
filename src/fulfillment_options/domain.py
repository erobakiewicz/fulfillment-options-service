"""Pure domain models, exceptions, capability port, and fulfillment rules (zero HTTP imports)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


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
    product_id: str
    quantity: int


@dataclass(frozen=True, slots=True)
class FulfillmentRequest:
    market: str
    destination_country: str
    items: tuple[CartItem, ...]


@dataclass(frozen=True, slots=True)
class ProductCapability:
    product_id: str
    available: bool
    express_eligible: bool
    locker_eligible: bool
    shipping_class: ShippingClass


@dataclass(frozen=True, slots=True)
class UnavailabilityReason:
    code: UnavailabilityReasonCode
    message: str
    product_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class UnavailableMethod:
    method: FulfillmentMethod
    reasons: tuple[UnavailabilityReason, ...]


@dataclass(frozen=True, slots=True)
class FulfillmentEvaluation:
    processable: bool
    available_methods: tuple[FulfillmentMethod, ...]
    unavailable_methods: tuple[UnavailableMethod, ...]


class DomainError(Exception):
    """Base exception for domain-level failures."""


class ProductNotFoundError(DomainError):
    """Raised when one or more requested product IDs do not exist upstream."""

    def __init__(self, missing_product_ids: tuple[str, ...]) -> None:
        self.missing_product_ids = tuple(sorted(missing_product_ids))
        super().__init__(f"Unknown product IDs: {', '.join(self.missing_product_ids)}")


class DependencyError(DomainError):
    """Base exception for external Product Capability API failures."""


class DependencyTimeoutError(DependencyError):
    """Raised when the Product Capability API exceeds its timeout."""


class DependencyTechnicalError(DependencyError):
    """Raised when the Product Capability API returns a technical/5xx error."""


class DependencyInvalidResponseError(DependencyError):
    """Raised when the Product Capability API returns malformed or invalid data."""


class ProductCapabilityClient(Protocol):
    """Port for retrieving product fulfillment capabilities by product ID."""

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]: ...


_EXPRESS_ELIGIBLE_MARKETS: frozenset[str] = frozenset({"ALPHA", "BETA"})
_LOCKER_MAX_TOTAL_ITEMS: int = 4


def _express_reasons(
    request: FulfillmentRequest,
    capabilities: tuple[ProductCapability, ...],
) -> tuple[UnavailabilityReason, ...]:
    reasons: list[UnavailabilityReason] = []
    market = request.market.upper()
    if market not in _EXPRESS_ELIGIBLE_MARKETS:
        reasons.append(
            UnavailabilityReason(
                code=UnavailabilityReasonCode.MARKET_NOT_ELIGIBLE,
                message=f"Express delivery is not available for market '{market}'.",
            )
        )
    ineligible = tuple(c.product_id for c in capabilities if not c.express_eligible)
    if ineligible:
        reasons.append(
            UnavailabilityReason(
                code=UnavailabilityReasonCode.PRODUCT_NOT_EXPRESS_ELIGIBLE,
                message="One or more products are not eligible for express delivery.",
                product_ids=ineligible,
            )
        )
    return tuple(reasons)


def _locker_reasons(
    request: FulfillmentRequest,
    capabilities: tuple[ProductCapability, ...],
) -> tuple[UnavailabilityReason, ...]:
    reasons: list[UnavailabilityReason] = []
    ineligible = tuple(c.product_id for c in capabilities if not c.locker_eligible)
    if ineligible:
        reasons.append(
            UnavailabilityReason(
                code=UnavailabilityReasonCode.PRODUCT_NOT_LOCKER_ELIGIBLE,
                message="One or more products are not eligible for locker delivery.",
                product_ids=ineligible,
            )
        )
    bulky = tuple(c.product_id for c in capabilities if c.shipping_class is ShippingClass.BULKY)
    if bulky:
        reasons.append(
            UnavailabilityReason(
                code=UnavailabilityReasonCode.BULKY_PRODUCT_IN_CART,
                message="Locker delivery is not available for carts containing bulky products.",
                product_ids=bulky,
            )
        )
    if sum(item.quantity for item in request.items) > _LOCKER_MAX_TOTAL_ITEMS:
        reasons.append(
            UnavailabilityReason(
                code=UnavailabilityReasonCode.LOCKER_ITEM_LIMIT_EXCEEDED,
                message=(
                    f"Locker delivery is limited to at most {_LOCKER_MAX_TOTAL_ITEMS} "
                    "total items in the cart."
                ),
            )
        )
    return tuple(reasons)


class FulfillmentService:
    """Evaluates delivery method eligibility for a shopping cart."""

    def __init__(self, capability_client: ProductCapabilityClient) -> None:
        self._capability_client = capability_client

    async def evaluate(self, request: FulfillmentRequest) -> FulfillmentEvaluation:
        sorted_ids = tuple(sorted({item.product_id for item in request.items}))
        by_id = await self._capability_client.get_capabilities(sorted_ids)

        missing = tuple(pid for pid in sorted_ids if pid not in by_id)
        if missing:
            raise ProductNotFoundError(missing)

        capabilities = tuple(by_id[pid] for pid in sorted_ids)
        unavailable = tuple(c.product_id for c in capabilities if not c.available)
        if unavailable:
            reason = UnavailabilityReason(
                code=UnavailabilityReasonCode.PRODUCT_UNAVAILABLE,
                message="One or more products in the cart are currently unavailable.",
                product_ids=unavailable,
            )
            return FulfillmentEvaluation(
                processable=False,
                available_methods=(),
                unavailable_methods=tuple(
                    UnavailableMethod(method=method, reasons=(reason,))
                    for method in FulfillmentMethod
                ),
            )

        available: list[FulfillmentMethod] = [FulfillmentMethod.STANDARD]
        unavailable_methods: list[UnavailableMethod] = []
        for method, check in (
            (FulfillmentMethod.EXPRESS, _express_reasons),
            (FulfillmentMethod.LOCKER, _locker_reasons),
        ):
            reasons = check(request, capabilities)
            if reasons:
                unavailable_methods.append(UnavailableMethod(method=method, reasons=reasons))
            else:
                available.append(method)

        return FulfillmentEvaluation(
            processable=True,
            available_methods=tuple(available),
            unavailable_methods=tuple(unavailable_methods),
        )
