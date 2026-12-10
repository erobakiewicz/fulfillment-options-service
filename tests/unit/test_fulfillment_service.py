"""Unit tests for pure domain fulfillment evaluation rules (Phase 2 — TDD Red)."""

from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from fulfillment_options.domain import (
    CartItem,
    DependencyInvalidResponseError,
    DependencyTechnicalError,
    DependencyTimeoutError,
    FulfillmentMethod,
    FulfillmentRequest,
    FulfillmentService,
    ProductCapability,
    ProductNotFoundError,
    ShippingClass,
    UnavailabilityReasonCode,
)


class StubCapabilityClient:
    """In-memory spy/stub implementing ProductCapabilityClient for pure unit tests."""

    def __init__(
        self,
        capabilities: Mapping[str, ProductCapability] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._capabilities = dict(capabilities or {})
        self._error = error
        self.calls: list[list[str]] = []

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]:
        self.calls.append(list(product_ids))
        if self._error is not None:
            raise self._error
        return {pid: self._capabilities[pid] for pid in product_ids if pid in self._capabilities}


def _capability(
    product_id: str,
    *,
    available: bool = True,
    express_eligible: bool = True,
    locker_eligible: bool = True,
    shipping_class: ShippingClass = ShippingClass.STANDARD,
) -> ProductCapability:
    return ProductCapability(
        product_id=product_id,
        available=available,
        express_eligible=express_eligible,
        locker_eligible=locker_eligible,
        shipping_class=shipping_class,
    )


@pytest.mark.unit
async def test_sc1_all_methods_available_in_alpha_at_locker_boundary() -> None:
    """SC-1, FR-8, FR-9, FR-10, FR-11: All methods eligible when all rules pass."""
    client = StubCapabilityClient(
        {
            "P-100": _capability("P-100"),
            "P-200": _capability("P-200"),
        }
    )
    service = FulfillmentService(client)
    request = FulfillmentRequest(
        market="ALPHA",
        destination_country="DE",
        items=(CartItem("P-100", 2), CartItem("P-200", 2)),
    )

    result = await service.evaluate(request)

    assert result.processable is True
    assert result.available_methods == (
        FulfillmentMethod.STANDARD,
        FulfillmentMethod.EXPRESS,
        FulfillmentMethod.LOCKER,
    )
    assert result.unavailable_methods == ()


@pytest.mark.unit
async def test_sc2_partial_availability_reports_all_violated_reasons_in_canonical_order() -> None:
    """SC-2, FR-8, FR-9, FR-10, FR-11: Collect every violated reason per unavailable method."""
    client = StubCapabilityClient(
        {
            "P-200": _capability(
                "P-200",
                express_eligible=False,
                locker_eligible=True,
                shipping_class=ShippingClass.STANDARD,
            ),
            "P-100": _capability(
                "P-100",
                express_eligible=True,
                locker_eligible=False,
                shipping_class=ShippingClass.BULKY,
            ),
        }
    )
    service = FulfillmentService(client)
    request = FulfillmentRequest(
        market="GAMMA",
        destination_country="DE",
        items=(CartItem("P-200", 3), CartItem("P-100", 2)),
    )

    result = await service.evaluate(request)

    assert result.processable is True
    assert result.available_methods == (FulfillmentMethod.STANDARD,)
    assert [m.method for m in result.unavailable_methods] == [
        FulfillmentMethod.EXPRESS,
        FulfillmentMethod.LOCKER,
    ]

    express_reasons = result.unavailable_methods[0].reasons
    assert [r.code for r in express_reasons] == [
        UnavailabilityReasonCode.MARKET_NOT_ELIGIBLE,
        UnavailabilityReasonCode.PRODUCT_NOT_EXPRESS_ELIGIBLE,
    ]
    assert express_reasons[0].product_ids == ()
    assert express_reasons[1].product_ids == ("P-200",)

    locker_reasons = result.unavailable_methods[1].reasons
    assert [r.code for r in locker_reasons] == [
        UnavailabilityReasonCode.PRODUCT_NOT_LOCKER_ELIGIBLE,
        UnavailabilityReasonCode.BULKY_PRODUCT_IN_CART,
        UnavailabilityReasonCode.LOCKER_ITEM_LIMIT_EXCEEDED,
    ]
    assert locker_reasons[0].product_ids == ("P-100",)
    assert locker_reasons[1].product_ids == ("P-100",)
    assert locker_reasons[2].product_ids == ()


@pytest.mark.unit
async def test_sc3_beta_market_allows_express_while_locker_ineligible_product_blocks_locker() -> (
    None
):
    """SC-3, FR-9, FR-10: BETA supports EXPRESS; lockerEligible=False blocks LOCKER."""
    client = StubCapabilityClient(
        {
            "P-100": _capability("P-100", locker_eligible=False),
            "P-200": _capability("P-200", locker_eligible=True),
        }
    )
    service = FulfillmentService(client)
    request = FulfillmentRequest(
        market="BETA",
        destination_country="PL",
        items=(CartItem("P-100", 1), CartItem("P-200", 1)),
    )

    result = await service.evaluate(request)

    assert result.processable is True
    assert result.available_methods == (FulfillmentMethod.STANDARD, FulfillmentMethod.EXPRESS)
    assert len(result.unavailable_methods) == 1
    assert result.unavailable_methods[0].method is FulfillmentMethod.LOCKER
    assert [r.code for r in result.unavailable_methods[0].reasons] == [
        UnavailabilityReasonCode.PRODUCT_NOT_LOCKER_ELIGIBLE,
    ]
    assert result.unavailable_methods[0].reasons[0].product_ids == ("P-100",)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("market", "express_expected"),
    [
        ("ALPHA", True),
        ("BETA", True),
        ("alpha", True),
        ("GAMMA", False),
        ("DELTA", False),
    ],
)
async def test_fr9_express_market_eligibility(market: str, express_expected: bool) -> None:
    """FR-9: EXPRESS is eligible only for ALPHA and BETA markets (case-insensitive safe)."""
    client = StubCapabilityClient({"P-100": _capability("P-100")})
    service = FulfillmentService(client)
    request = FulfillmentRequest(
        market=market,
        destination_country="DE",
        items=(CartItem("P-100", 1),),
    )

    result = await service.evaluate(request)

    if express_expected:
        assert FulfillmentMethod.EXPRESS in result.available_methods
    else:
        assert FulfillmentMethod.EXPRESS not in result.available_methods
        express_entry = next(
            m for m in result.unavailable_methods if m.method is FulfillmentMethod.EXPRESS
        )
        assert [r.code for r in express_entry.reasons] == [
            UnavailabilityReasonCode.MARKET_NOT_ELIGIBLE
        ]


@pytest.mark.unit
async def test_sc4_unavailable_product_gates_entire_cart_with_sorted_product_ids() -> None:
    """SC-4, FR-7, FR-11: Any available=False product makes cart unprocessable."""
    client = StubCapabilityClient(
        {
            "P-300": _capability("P-300", available=False),
            "P-100": _capability("P-100", available=False),
            "P-200": _capability("P-200", available=True),
        }
    )
    service = FulfillmentService(client)
    request = FulfillmentRequest(
        market="ALPHA",
        destination_country="DE",
        items=(CartItem("P-300", 1), CartItem("P-200", 1), CartItem("P-100", 1)),
    )

    result = await service.evaluate(request)

    assert result.processable is False
    assert result.available_methods == ()
    assert [m.method for m in result.unavailable_methods] == [
        FulfillmentMethod.STANDARD,
        FulfillmentMethod.EXPRESS,
        FulfillmentMethod.LOCKER,
    ]
    for entry in result.unavailable_methods:
        assert len(entry.reasons) == 1
        assert entry.reasons[0].code is UnavailabilityReasonCode.PRODUCT_UNAVAILABLE
        assert entry.reasons[0].product_ids == ("P-100", "P-300")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("quantities", "locker_expected"),
    [
        ((4,), True),
        ((2, 2), True),
        ((5,), False),
        ((3, 2), False),
    ],
)
async def test_sc5_locker_item_quantity_boundary(
    quantities: tuple[int, ...],
    locker_expected: bool,
) -> None:
    """SC-5, FR-10: LOCKER allows total quantity <= 4 and denies >= 5."""
    capabilities = {f"P-{i}": _capability(f"P-{i}") for i in range(len(quantities))}
    client = StubCapabilityClient(capabilities)
    service = FulfillmentService(client)
    items = tuple(CartItem(f"P-{i}", qty) for i, qty in enumerate(quantities))
    request = FulfillmentRequest(market="ALPHA", destination_country="DE", items=items)

    result = await service.evaluate(request)

    if locker_expected:
        assert FulfillmentMethod.LOCKER in result.available_methods
    else:
        assert FulfillmentMethod.LOCKER not in result.available_methods
        locker_entry = next(
            m for m in result.unavailable_methods if m.method is FulfillmentMethod.LOCKER
        )
        assert [r.code for r in locker_entry.reasons] == [
            UnavailabilityReasonCode.LOCKER_ITEM_LIMIT_EXCEEDED
        ]


@pytest.mark.unit
async def test_sc6_duplicate_product_ids_are_aggregated_and_queried_once() -> None:
    """SC-6, FR-3: Duplicate productId lines sum quantities and query upstream once."""
    client = StubCapabilityClient({"P-100": _capability("P-100")})
    service = FulfillmentService(client)
    request = FulfillmentRequest(
        market="ALPHA",
        destination_country="DE",
        items=(CartItem("P-100", 3), CartItem("P-100", 2)),
    )

    result = await service.evaluate(request)

    assert client.calls == [["P-100"]]
    assert FulfillmentMethod.LOCKER not in result.available_methods
    locker_entry = next(
        m for m in result.unavailable_methods if m.method is FulfillmentMethod.LOCKER
    )
    assert [r.code for r in locker_entry.reasons] == [
        UnavailabilityReasonCode.LOCKER_ITEM_LIMIT_EXCEEDED
    ]


@pytest.mark.unit
async def test_sc7_bulky_product_denies_locker_even_under_quantity_limit() -> None:
    """SC-7, FR-10: shippingClass=BULKY denies LOCKER even for quantity=1."""
    client = StubCapabilityClient(
        {"P-BULKY": _capability("P-BULKY", shipping_class=ShippingClass.BULKY)}
    )
    service = FulfillmentService(client)
    request = FulfillmentRequest(
        market="ALPHA",
        destination_country="DE",
        items=(CartItem("P-BULKY", 1),),
    )

    result = await service.evaluate(request)

    assert result.available_methods == (FulfillmentMethod.STANDARD, FulfillmentMethod.EXPRESS)
    assert len(result.unavailable_methods) == 1
    assert result.unavailable_methods[0].method is FulfillmentMethod.LOCKER
    assert [r.code for r in result.unavailable_methods[0].reasons] == [
        UnavailabilityReasonCode.BULKY_PRODUCT_IN_CART
    ]
    assert result.unavailable_methods[0].reasons[0].product_ids == ("P-BULKY",)


@pytest.mark.unit
async def test_sc8_unknown_product_id_raises_product_not_found_with_sorted_ids() -> None:
    """SC-8, FR-5: Missing product IDs raise ProductNotFoundError sorted ascending."""
    client = StubCapabilityClient({"P-100": _capability("P-100")})
    service = FulfillmentService(client)
    request = FulfillmentRequest(
        market="ALPHA",
        destination_country="DE",
        items=(CartItem("P-999", 1), CartItem("P-100", 1), CartItem("P-404", 1)),
    )

    with pytest.raises(ProductNotFoundError) as exc_info:
        await service.evaluate(request)

    assert exc_info.value.missing_product_ids == ("P-404", "P-999")


@pytest.mark.unit
@pytest.mark.parametrize(
    "error",
    [
        DependencyTimeoutError("upstream timed out"),
        DependencyTechnicalError("upstream 500"),
        DependencyInvalidResponseError("invalid payload"),
    ],
)
async def test_fr6_dependency_errors_propagate_unmodified(error: Exception) -> None:
    """SC-11, SC-12, SC-13, FR-6: Dependency failures propagate for fail-closed 503 handling."""
    client = StubCapabilityClient(error=error)
    service = FulfillmentService(client)
    request = FulfillmentRequest(
        market="ALPHA",
        destination_country="DE",
        items=(CartItem("P-100", 1),),
    )

    with pytest.raises(type(error)):
        await service.evaluate(request)


@pytest.mark.unit
def test_nfr1_domain_layer_has_no_http_framework_imports() -> None:
    """NFR-1, AC-3: Enforce strict architectural boundary (no FastAPI/Starlette/HTTP imports)."""
    forbidden_roots = {"fastapi", "starlette", "uvicorn", "httpx"}
    domain_dir = Path(__file__).resolve().parents[2] / "src" / "fulfillment_options" / "domain"

    for py_file in sorted(domain_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden_roots, py_file.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden_roots, py_file.name
