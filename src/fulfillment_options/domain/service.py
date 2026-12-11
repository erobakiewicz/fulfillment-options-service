"""Domain service evaluating fulfillment method eligibility."""

from collections.abc import Callable
from typing import TypeAlias

from fulfillment_options.domain.exceptions import ProductNotFoundError
from fulfillment_options.domain.models import (
    FulfillmentEvaluation,
    FulfillmentMethod,
    FulfillmentRequest,
    ProductCapability,
    ShippingClass,
    UnavailabilityReason,
    UnavailabilityReasonCode,
    UnavailableMethod,
)
from fulfillment_options.domain.ports import ProductCapabilityClient

_MethodValidator: TypeAlias = Callable[
    [FulfillmentRequest, tuple[ProductCapability, ...]],
    tuple[UnavailabilityReason, ...],
]

_EXPRESS_ELIGIBLE_MARKETS: frozenset[str] = frozenset({"ALPHA", "BETA"})
_LOCKER_MAX_TOTAL_ITEMS: int = 4


def _evaluate_standard_reasons(
    _request: FulfillmentRequest,
    _capabilities: tuple[ProductCapability, ...],
) -> tuple[UnavailabilityReason, ...]:
    """STANDARD is always available once all products in the cart are available (FR-8)."""
    return ()


def _evaluate_express_reasons(
    request: FulfillmentRequest,
    capabilities: tuple[ProductCapability, ...],
) -> tuple[UnavailabilityReason, ...]:
    """Return all violated rules preventing EXPRESS delivery.

    Expects ``capabilities`` to be pre-sorted by ``product_id`` ascending (FR-11).
    """
    reasons: list[UnavailabilityReason] = []
    normalized_market = request.market.upper()
    if normalized_market not in _EXPRESS_ELIGIBLE_MARKETS:
        reasons.append(
            UnavailabilityReason(
                code=UnavailabilityReasonCode.MARKET_NOT_ELIGIBLE,
                message=f"Express delivery is not available for market '{normalized_market}'.",
            )
        )

    ineligible_ids = tuple(c.product_id for c in capabilities if not c.express_eligible)
    if ineligible_ids:
        reasons.append(
            UnavailabilityReason(
                code=UnavailabilityReasonCode.PRODUCT_NOT_EXPRESS_ELIGIBLE,
                message="One or more products are not eligible for express delivery.",
                product_ids=ineligible_ids,
            )
        )
    return tuple(reasons)


def _evaluate_locker_reasons(
    request: FulfillmentRequest,
    capabilities: tuple[ProductCapability, ...],
) -> tuple[UnavailabilityReason, ...]:
    """Return all violated rules preventing LOCKER delivery.

    Expects ``capabilities`` to be pre-sorted by ``product_id`` ascending (FR-11).
    """
    reasons: list[UnavailabilityReason] = []
    ineligible_ids = tuple(c.product_id for c in capabilities if not c.locker_eligible)
    if ineligible_ids:
        reasons.append(
            UnavailabilityReason(
                code=UnavailabilityReasonCode.PRODUCT_NOT_LOCKER_ELIGIBLE,
                message="One or more products are not eligible for locker delivery.",
                product_ids=ineligible_ids,
            )
        )

    bulky_ids = tuple(c.product_id for c in capabilities if c.shipping_class is ShippingClass.BULKY)
    if bulky_ids:
        reasons.append(
            UnavailabilityReason(
                code=UnavailabilityReasonCode.BULKY_PRODUCT_IN_CART,
                message="Locker delivery is not available for carts containing bulky products.",
                product_ids=bulky_ids,
            )
        )

    total_quantity = sum(item.quantity for item in request.items)
    if total_quantity > _LOCKER_MAX_TOTAL_ITEMS:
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


_METHOD_VALIDATORS: dict[FulfillmentMethod, _MethodValidator] = {
    FulfillmentMethod.STANDARD: _evaluate_standard_reasons,
    FulfillmentMethod.EXPRESS: _evaluate_express_reasons,
    FulfillmentMethod.LOCKER: _evaluate_locker_reasons,
}


class FulfillmentService:
    """Evaluates delivery method eligibility for a shopping cart."""

    def __init__(self, capability_client: ProductCapabilityClient) -> None:
        self._capability_client = capability_client

    async def evaluate(self, request: FulfillmentRequest) -> FulfillmentEvaluation:
        """Evaluate available and unavailable delivery methods for the given cart."""
        sorted_product_ids = tuple(sorted({item.product_id for item in request.items}))
        capabilities_by_id = await self._capability_client.get_capabilities(sorted_product_ids)

        missing_ids = tuple(pid for pid in sorted_product_ids if pid not in capabilities_by_id)
        if missing_ids:
            raise ProductNotFoundError(missing_ids)

        ordered_capabilities = tuple(capabilities_by_id[pid] for pid in sorted_product_ids)
        unavailable_ids = tuple(c.product_id for c in ordered_capabilities if not c.available)
        if unavailable_ids:
            reason = UnavailabilityReason(
                code=UnavailabilityReasonCode.PRODUCT_UNAVAILABLE,
                message="One or more products in the cart are currently unavailable.",
                product_ids=unavailable_ids,
            )
            return FulfillmentEvaluation(
                processable=False,
                available_methods=(),
                unavailable_methods=tuple(
                    UnavailableMethod(method=method, reasons=(reason,))
                    for method in _METHOD_VALIDATORS
                ),
            )

        available_methods: list[FulfillmentMethod] = []
        unavailable_methods: list[UnavailableMethod] = []
        for method, validate in _METHOD_VALIDATORS.items():
            reasons = validate(request, ordered_capabilities)
            if reasons:
                unavailable_methods.append(UnavailableMethod(method=method, reasons=reasons))
            else:
                available_methods.append(method)

        return FulfillmentEvaluation(
            processable=True,
            available_methods=tuple(available_methods),
            unavailable_methods=tuple(unavailable_methods),
        )
