"""Integration tests for JsonProductCapabilityClient and domain wiring (Phase 3 — TDD Red)."""

from __future__ import annotations

import ast
import asyncio
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from fulfillment_options.adapters import (
    DEFAULT_CATALOG_PATH,
    FaultMode,
    IdempotencyRecord,
    InMemoryIdempotencyStore,
    JsonProductCapabilityClient,
    ResilientProductCapabilityClient,
)
from fulfillment_options.domain import (
    CartItem,
    DependencyInvalidResponseError,
    DependencyTechnicalError,
    DependencyTimeoutError,
    FulfillmentMethod,
    FulfillmentRequest,
    FulfillmentService,
    ProductCapability,
    ProductCapabilityClient,
    ProductNotFoundError,
    ShippingClass,
    UnavailabilityReasonCode,
)


@pytest.mark.integration
async def test_fr4_loads_capabilities_from_default_json_catalog() -> None:
    """FR-4: Adapter loads and maps valid camelCase JSON records into ProductCapability models."""
    client: ProductCapabilityClient = JsonProductCapabilityClient()

    result = await client.get_capabilities(["P-100", "P-400"])

    assert set(result.keys()) == {"P-100", "P-400"}
    assert result["P-100"].product_id == "P-100"
    assert result["P-100"].available is True
    assert result["P-100"].express_eligible is True
    assert result["P-100"].locker_eligible is False
    assert result["P-100"].shipping_class is ShippingClass.STANDARD

    assert result["P-400"].product_id == "P-400"
    assert result["P-400"].shipping_class is ShippingClass.BULKY


@pytest.mark.integration
async def test_fr5_missing_product_is_omitted_from_adapter_result() -> None:
    """FR-5, SC-8: Unknown product IDs are omitted so domain raises ProductNotFoundError."""
    client = JsonProductCapabilityClient(DEFAULT_CATALOG_PATH)

    result = await client.get_capabilities(["P-100", "P-999"])

    assert list(result.keys()) == ["P-100"]


@pytest.mark.integration
async def test_sc11_fault_mode_timeout_raises_dependency_timeout_error() -> None:
    """SC-11, FR-6: Deterministic TIMEOUT fault translates to DependencyTimeoutError."""
    client = JsonProductCapabilityClient(fault_mode=FaultMode.TIMEOUT)

    with pytest.raises(DependencyTimeoutError):
        await client.get_capabilities(["P-100"])


@pytest.mark.integration
async def test_sc11_exceeded_timeout_budget_raises_dependency_timeout_error() -> None:
    """SC-11, FR-6: Latency exceeding timeout_seconds raises DependencyTimeoutError."""
    client = JsonProductCapabilityClient(
        timeout_seconds=0.01,
        simulated_delay_seconds=0.1,
    )

    with pytest.raises(DependencyTimeoutError):
        await client.get_capabilities(["P-100"])


@pytest.mark.integration
async def test_sc12_fault_mode_technical_error_raises_dependency_technical_error() -> None:
    """SC-12, FR-6: Deterministic TECHNICAL_ERROR fault translates to DependencyTechnicalError."""
    client = JsonProductCapabilityClient(fault_mode=FaultMode.TECHNICAL_ERROR)

    with pytest.raises(DependencyTechnicalError):
        await client.get_capabilities(["P-100"])


@pytest.mark.integration
async def test_sc12_unreadable_catalog_file_raises_dependency_technical_error(
    tmp_path: Path,
) -> None:
    """SC-12, FR-6: Missing/unreadable catalog file translates to DependencyTechnicalError."""
    client = JsonProductCapabilityClient(catalog_path=tmp_path / "does_not_exist.json")

    with pytest.raises(DependencyTechnicalError):
        await client.get_capabilities(["P-100"])


@pytest.mark.integration
async def test_sc13_fault_mode_invalid_response_raises_invalid_response_error() -> None:
    """SC-13, FR-6: Deterministic INVALID_RESPONSE fault raises DependencyInvalidResponseError."""
    client = JsonProductCapabilityClient(fault_mode=FaultMode.INVALID_RESPONSE)

    with pytest.raises(DependencyInvalidResponseError):
        await client.get_capabilities(["P-100"])


@pytest.mark.integration
async def test_sc13_malformed_json_raises_invalid_response_error(tmp_path: Path) -> None:
    """SC-13, FR-6: Syntax-broken JSON payload translates to DependencyInvalidResponseError."""
    broken_file = tmp_path / "broken.json"
    broken_file.write_text("{not valid json", encoding="utf-8")
    client = JsonProductCapabilityClient(catalog_path=broken_file)

    with pytest.raises(DependencyInvalidResponseError):
        await client.get_capabilities(["P-100"])


@pytest.mark.integration
@pytest.mark.parametrize(
    "payload",
    [
        {"not": "a list"},
        [
            {
                "productId": "P-100",
                "available": True,
                "expressEligible": True,
                # missing lockerEligible
                "shippingClass": "STANDARD",
            }
        ],
        [
            {
                "productId": "P-100",
                "available": "true",  # strict bool required, no string coercion
                "expressEligible": True,
                "lockerEligible": True,
                "shippingClass": "STANDARD",
            }
        ],
        [
            {
                "productId": "P-100",
                "available": 1,  # strict bool required, no int coercion
                "expressEligible": True,
                "lockerEligible": True,
                "shippingClass": "STANDARD",
            }
        ],
        [
            {
                "productId": "P-100",
                "available": True,
                "expressEligible": True,
                "lockerEligible": True,
                "shippingClass": "OVERSIZED",  # unknown shippingClass
            }
        ],
        [
            {
                "productId": "",
                "available": True,
                "expressEligible": True,
                "lockerEligible": True,
                "shippingClass": "STANDARD",
            }
        ],
        ["not-an-object"],
    ],
)
async def test_sc13_invalid_schema_payload_raises_invalid_response_error(
    tmp_path: Path,
    payload: object,
) -> None:
    """SC-13, FR-6: Malformed or wrongly typed upstream records fail closed."""
    bad_file = tmp_path / "invalid_schema.json"
    bad_file.write_text(json.dumps(payload), encoding="utf-8")
    client = JsonProductCapabilityClient(catalog_path=bad_file)

    with pytest.raises(DependencyInvalidResponseError):
        await client.get_capabilities(["P-100"])


@pytest.mark.integration
async def test_service_wired_with_json_adapter_evaluates_cart_and_errors() -> None:
    """End-to-end domain + adapter wiring across happy path, unavailable, bulky, and missing SKU."""
    service = FulfillmentService(JsonProductCapabilityClient())

    ok_result = await service.evaluate(
        FulfillmentRequest(
            market="ALPHA",
            destination_country="DE",
            items=(CartItem("P-200", 2),),
        )
    )
    assert ok_result.processable is True
    assert ok_result.available_methods == (
        FulfillmentMethod.STANDARD,
        FulfillmentMethod.EXPRESS,
        FulfillmentMethod.LOCKER,
    )

    unavailable_result = await service.evaluate(
        FulfillmentRequest(
            market="ALPHA",
            destination_country="DE",
            items=(CartItem("P-300", 1),),
        )
    )
    assert unavailable_result.processable is False
    assert unavailable_result.available_methods == ()

    bulky_result = await service.evaluate(
        FulfillmentRequest(
            market="ALPHA",
            destination_country="DE",
            items=(CartItem("P-400", 1),),
        )
    )
    assert bulky_result.available_methods == (FulfillmentMethod.STANDARD, FulfillmentMethod.EXPRESS)
    assert bulky_result.unavailable_methods[0].reasons[0].code is (
        UnavailabilityReasonCode.BULKY_PRODUCT_IN_CART
    )

    with pytest.raises(ProductNotFoundError) as exc_info:
        await service.evaluate(
            FulfillmentRequest(
                market="ALPHA",
                destination_country="DE",
                items=(CartItem("P-UNKNOWN", 1),),
            )
        )
    assert exc_info.value.missing_product_ids == ("P-UNKNOWN",)


@pytest.mark.integration
async def test_sc13_non_utf8_catalog_raises_invalid_response_error(tmp_path: Path) -> None:
    """SC-13 / FR-6: Corrupt non-UTF-8 bytes map to DependencyInvalidResponseError (fail-closed)."""
    corrupt_catalog = tmp_path / "corrupt_bytes.json"
    corrupt_catalog.write_bytes(b"\xff\xfe\x00\x80")
    client = JsonProductCapabilityClient(catalog_path=corrupt_catalog)

    with pytest.raises(DependencyInvalidResponseError):
        await client.get_capabilities(["P-100"])


@pytest.mark.integration
def test_idempotency_store_evicts_least_recently_used_entry() -> None:
    """Bounded LRU cap drops the least-recently-used key when max_entries is exceeded."""
    store = InMemoryIdempotencyStore(max_entries=2)
    rec = IdempotencyRecord(request_hash="h", status_code=200, body={})
    store.put("k1", rec)
    store.put("k2", rec)
    assert store.get("k1") is not None  # mark k1 most-recently-used
    store.put("k3", rec)

    assert store.get("k2") is None
    assert store.get("k1") is not None
    assert store.get("k3") is not None


class _FlakyCapabilityClient:
    """Deterministic stub failing for the first N calls, optionally tracking concurrency."""

    def __init__(
        self,
        failures: Sequence[Exception] = (),
        *,
        delay_seconds: float = 0.0,
    ) -> None:
        self._failures = list(failures)
        self._delay_seconds = delay_seconds
        self.calls = 0
        self.in_flight = 0
        self.max_in_flight = 0

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]:
        self.calls += 1
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self._delay_seconds > 0:
                await asyncio.sleep(self._delay_seconds)
            if self._failures:
                raise self._failures.pop(0)
            return {
                pid: ProductCapability(
                    product_id=pid,
                    available=True,
                    express_eligible=True,
                    locker_eligible=True,
                    shipping_class=ShippingClass.STANDARD,
                )
                for pid in product_ids
            }
        finally:
            self.in_flight -= 1


@pytest.mark.integration
async def test_resilient_client_retries_transient_timeout_with_jittered_backoff() -> None:
    """FR-6 / SC-11: Transient timeout recovers on retry with jittered backoff."""
    inner = _FlakyCapabilityClient(failures=[DependencyTimeoutError("transient timeout")])
    delays: list[float] = []

    async def record_sleep(seconds: float) -> None:
        delays.append(seconds)

    client = ResilientProductCapabilityClient(
        inner,
        max_retries=2,
        base_delay_seconds=0.1,
        sleep=record_sleep,
    )

    result = await client.get_capabilities(["P-100"])

    assert "P-100" in result
    assert inner.calls == 2
    assert len(delays) == 1
    assert 0.05 <= delays[0] <= 0.15


@pytest.mark.integration
async def test_resilient_client_exhausts_retries_with_exponential_backoff() -> None:
    """FR-6 / SC-12: Persistent technical error stops after max_retries and re-raises."""
    inner = _FlakyCapabilityClient(
        failures=[
            DependencyTechnicalError("503 #1"),
            DependencyTechnicalError("503 #2"),
            DependencyTechnicalError("503 #3"),
        ]
    )
    delays: list[float] = []

    async def record_sleep(seconds: float) -> None:
        delays.append(seconds)

    client = ResilientProductCapabilityClient(
        inner,
        max_retries=2,
        base_delay_seconds=0.1,
        sleep=record_sleep,
        jitter=lambda: 1.0,
    )

    with pytest.raises(DependencyTechnicalError):
        await client.get_capabilities(["P-100"])

    assert inner.calls == 3
    assert delays == pytest.approx([0.1, 0.2])


@pytest.mark.integration
async def test_resilient_client_does_not_retry_invalid_response() -> None:
    """FR-6 / SC-13: Invalid upstream payload fails fast without retrying."""
    inner = _FlakyCapabilityClient(failures=[DependencyInvalidResponseError("bad schema")])
    delays: list[float] = []

    async def record_sleep(seconds: float) -> None:
        delays.append(seconds)

    client = ResilientProductCapabilityClient(inner, max_retries=2, sleep=record_sleep)

    with pytest.raises(DependencyInvalidResponseError):
        await client.get_capabilities(["P-100"])

    assert inner.calls == 1
    assert delays == []


@pytest.mark.integration
async def test_resilient_client_bulkhead_caps_concurrent_upstream_calls() -> None:
    """Bulkhead semaphore limits concurrent in-flight upstream calls."""
    inner = _FlakyCapabilityClient(delay_seconds=0.02)
    client = ResilientProductCapabilityClient(inner, max_concurrent=2)

    results = await asyncio.gather(*(client.get_capabilities(["P-100"]) for _ in range(6)))

    assert len(results) == 6
    assert inner.calls == 6
    assert inner.max_in_flight == 2


@pytest.mark.integration
def test_nfr1_adapter_layer_has_no_http_framework_imports() -> None:
    """NFR-1: Adapters remain decoupled from FastAPI/Starlette transport layer."""
    forbidden_roots = {"fastapi", "starlette", "uvicorn", "httpx", "requests", "urllib"}
    adapter_file = (
        Path(__file__).resolve().parents[2] / "src" / "fulfillment_options" / "adapters.py"
    )

    tree = ast.parse(adapter_file.read_text(encoding="utf-8"), filename=str(adapter_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden_roots, adapter_file.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in forbidden_roots, adapter_file.name
