"""API endpoint, header, idempotency, logging, and tracing tests (Phase 4 — TDD Red)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
import pytest
import structlog
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from fulfillment_options.adapters import (
    FaultMode,
    InMemoryIdempotencyStore,
    JsonProductCapabilityClient,
)
from fulfillment_options.api import create_app
from fulfillment_options.domain import (
    DependencyInvalidResponseError,
    DependencyTechnicalError,
    DependencyTimeoutError,
    ProductCapability,
    ShippingClass,
)


class CountingCapabilityClient:
    """Spy client wrapping capabilities or injecting errors for API tests."""

    def __init__(
        self,
        capabilities: Mapping[str, ProductCapability] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._capabilities = dict(capabilities or {})
        self.error = error
        self.call_count = 0

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]:
        self.call_count += 1
        if self.error is not None:
            raise self.error
        return {pid: self._capabilities[pid] for pid in product_ids if pid in self._capabilities}


class FakeClock:
    """Controllable monotonic clock for deterministic idempotency TTL tests."""

    def __init__(self, initial: float = 1000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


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


def _client_for(app: Any) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.api
async def test_health_endpoint_returns_ok() -> None:
    """GET /health returns 200 OK for container liveness probes."""
    app = create_app(capability_client=JsonProductCapabilityClient())
    async with _client_for(app) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.api
async def test_sc1_post_fulfillment_options_happy_path_with_default_catalog() -> None:
    """SC-1, FR-1, FR-8..FR-11: Evaluates cart and returns canonical 200 OK response."""
    app = create_app(capability_client=JsonProductCapabilityClient())
    payload = {
        "market": "alpha",
        "destinationCountry": "de",
        "items": [{"productId": "P-200", "quantity": 4}],
    }

    async with _client_for(app) as client:
        response = await client.post("/v1/fulfillment/options", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["processable"] is True
    assert body["availableMethods"] == ["STANDARD", "EXPRESS", "LOCKER"]
    assert body["unavailableMethods"] == []
    assert body["correlationId"] == response.headers["X-Correlation-ID"]
    uuid.UUID(body["correlationId"])


@pytest.mark.api
async def test_sc2_partial_availability_and_duplicate_aggregation_over_http() -> None:
    """SC-2, SC-6: Duplicate productIds aggregate and multiple unavailability reasons return."""
    app = create_app(capability_client=JsonProductCapabilityClient())
    payload = {
        "market": "GAMMA",
        "destinationCountry": "DE",
        "items": [
            {"productId": "P-400", "quantity": 3},
            {"productId": "P-400", "quantity": 2},
            {"productId": "P-500", "quantity": 1},
        ],
    }

    async with _client_for(app) as client:
        response = await client.post("/v1/fulfillment/options", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["processable"] is True
    assert body["availableMethods"] == ["STANDARD"]
    assert [m["method"] for m in body["unavailableMethods"]] == ["EXPRESS", "LOCKER"]

    express_codes = [r["code"] for r in body["unavailableMethods"][0]["reasons"]]
    assert express_codes == ["MARKET_NOT_ELIGIBLE", "PRODUCT_NOT_EXPRESS_ELIGIBLE"]
    assert "productIds" not in body["unavailableMethods"][0]["reasons"][0]
    assert body["unavailableMethods"][0]["reasons"][1]["productIds"] == ["P-500"]

    locker_codes = [r["code"] for r in body["unavailableMethods"][1]["reasons"]]
    assert locker_codes == ["BULKY_PRODUCT_IN_CART", "LOCKER_ITEM_LIMIT_EXCEEDED"]


@pytest.mark.api
async def test_sc4_unavailable_product_returns_200_unprocessable() -> None:
    """SC-4, FR-7: Unavailable product returns 200 OK with processable=false and empty available."""
    app = create_app(capability_client=JsonProductCapabilityClient())
    payload = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-300", "quantity": 1}],
    }

    async with _client_for(app) as client:
        response = await client.post("/v1/fulfillment/options", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["processable"] is False
    assert body["availableMethods"] == []
    assert [m["method"] for m in body["unavailableMethods"]] == ["STANDARD", "EXPRESS", "LOCKER"]
    assert body["unavailableMethods"][0]["reasons"][0]["code"] == "PRODUCT_UNAVAILABLE"
    assert body["unavailableMethods"][0]["reasons"][0]["productIds"] == ["P-300"]


@pytest.mark.api
async def test_sc8_unknown_product_returns_422_product_not_found() -> None:
    """SC-8, FR-5: Missing productId maps to 422 PRODUCT_NOT_FOUND with correlationId."""
    app = create_app(capability_client=JsonProductCapabilityClient())
    payload = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-999", "quantity": 1}],
    }

    async with _client_for(app) as client:
        response = await client.post(
            "/v1/fulfillment/options",
            json=payload,
            headers={"X-Correlation-ID": "req-missing-sku"},
        )

    assert response.status_code == 422
    assert response.headers["X-Correlation-ID"] == "req-missing-sku"
    body = response.json()
    assert body["correlationId"] == "req-missing-sku"
    assert body["error"]["code"] == "PRODUCT_NOT_FOUND"
    assert any("P-999" in d["message"] for d in body["error"]["details"])


@pytest.mark.api
@pytest.mark.parametrize(
    ("fault_mode", "expected_code"),
    [
        (FaultMode.TIMEOUT, "DEPENDENCY_TIMEOUT"),
        (FaultMode.TECHNICAL_ERROR, "DEPENDENCY_ERROR"),
        (FaultMode.INVALID_RESPONSE, "DEPENDENCY_INVALID_RESPONSE"),
    ],
)
async def test_sc11_to_sc13_dependency_failures_return_503(
    fault_mode: FaultMode,
    expected_code: str,
) -> None:
    """SC-11, SC-12, SC-13, FR-6: Dependency failures fail closed with 503 and typed error code."""
    app = create_app(capability_client=JsonProductCapabilityClient(fault_mode=fault_mode))
    payload = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-100", "quantity": 1}],
    }

    async with _client_for(app) as client:
        response = await client.post(
            "/v1/fulfillment/options",
            json=payload,
            headers={"X-Correlation-ID": f"corr-{fault_mode.value}"},
        )

    assert response.status_code == 503
    assert response.headers["X-Correlation-ID"] == f"corr-{fault_mode.value}"
    body = response.json()
    assert body["correlationId"] == f"corr-{fault_mode.value}"
    assert body["error"]["code"] == expected_code


@pytest.mark.api
@pytest.mark.parametrize(
    "bad_payload",
    [
        {"market": "ALPHA", "destinationCountry": "DE", "items": []},
        {
            "market": "ALPHA",
            "destinationCountry": "DE",
            "items": [{"productId": "P-100", "quantity": 0}],
        },
        {
            "market": "ALPHA",
            "destinationCountry": "DE",
            "items": [{"productId": "P-100", "quantity": -1}],
        },
        {
            "market": "ALPHA",
            "destinationCountry": "DE",
            "items": [{"productId": "P-100", "quantity": True}],
        },
        {
            "market": "ALPHA",
            "destinationCountry": "DEU",
            "items": [{"productId": "P-100", "quantity": 1}],
        },
        {
            "market": " ALPHA ",
            "destinationCountry": "DE",
            "items": [{"productId": "P-100", "quantity": 1}],
        },
        {
            "market": "ALPHA",
            "destinationCountry": "DE",
            "items": [{"productId": " P-100 ", "quantity": 1}],
        },
        {
            "market": "ALPHA",
            "destinationCountry": "DE",
            "items": [{"productId": "P-100", "quantity": 1}],
            "unexpectedField": "nope",
        },
    ],
)
async def test_sc14_invalid_input_returns_422_validation_error(
    bad_payload: dict[str, Any],
) -> None:
    """SC-14, FR-1, FR-2: Invalid request payloads map to 422 VALIDATION_ERROR envelope."""
    app = create_app(capability_client=JsonProductCapabilityClient())

    async with _client_for(app) as client:
        response = await client.post("/v1/fulfillment/options", json=bad_payload)

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert len(body["error"]["details"]) >= 1
    assert body["correlationId"] == response.headers["X-Correlation-ID"]


@pytest.mark.api
async def test_sc14_malformed_json_omits_byte_offset_field() -> None:
    """SC-14: Malformed JSON returns 422 VALIDATION_ERROR without a fake byte-offset field."""
    app = create_app(capability_client=JsonProductCapabilityClient())

    async with _client_for(app) as client:
        response = await client.post(
            "/v1/fulfillment/options",
            content=b'{"market":',
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "field" not in body["error"]["details"][0]


@pytest.mark.api
async def test_nfr6_unexpected_error_returns_500_without_leaking_details() -> None:
    """NFR-6: Unhandled server exception returns generic 500 INTERNAL_ERROR without traceback."""
    client_spy = CountingCapabilityClient(error=RuntimeError("secret internal db password"))
    app = create_app(capability_client=client_spy)
    payload = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-100", "quantity": 1}],
    }

    async with _client_for(app) as client:
        response = await client.post("/v1/fulfillment/options", json=payload)

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert "secret internal db password" not in response.text
    assert body["correlationId"] == response.headers["X-Correlation-ID"]


@pytest.mark.api
async def test_sc9_correlation_id_echoed_or_regenerated_when_invalid() -> None:
    """SC-9, FR-12, NFR-6: Valid X-Correlation-ID echoes; unsafe/invalid header is replaced."""
    app = create_app(capability_client=JsonProductCapabilityClient())
    payload = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-200", "quantity": 1}],
    }

    async with _client_for(app) as client:
        valid_res = await client.post(
            "/v1/fulfillment/options",
            json=payload,
            headers={"X-Correlation-ID": "corr_123.abc-9"},
        )
        unsafe_res = await client.post(
            "/v1/fulfillment/options",
            json=payload,
            headers={"X-Correlation-ID": "bad id with spaces"},
        )

    assert valid_res.headers["X-Correlation-ID"] == "corr_123.abc-9"
    assert valid_res.json()["correlationId"] == "corr_123.abc-9"

    regenerated = unsafe_res.headers["X-Correlation-ID"]
    assert regenerated != "bad id with spaces"
    uuid.UUID(regenerated)
    assert unsafe_res.json()["correlationId"] == regenerated


@pytest.mark.api
async def test_sc10_idempotency_replay_conflict_ttl_and_no_5xx_caching() -> None:
    """SC-10, FR-13: Idempotency-Key replays 200, detects 409 conflicts, expires, skips 5xx."""
    clock = FakeClock()
    spy = CountingCapabilityClient(
        capabilities={
            "P-100": _capability("P-100"),
            "P-200": _capability("P-200"),
        }
    )
    store = InMemoryIdempotencyStore(ttl_seconds=300.0, clock=clock)
    app = create_app(capability_client=spy, idempotency_store=store)

    payload_a = {
        "market": "alpha",
        "destinationCountry": "de",
        "items": [{"productId": "P-100", "quantity": 1}, {"productId": "P-100", "quantity": 1}],
    }
    payload_a_normalized = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-100", "quantity": 2}],
    }
    payload_b = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-200", "quantity": 1}],
    }

    async with _client_for(app) as client:
        # 1. First call executes upstream once and caches 200 OK.
        first = await client.post(
            "/v1/fulfillment/options",
            json=payload_a,
            headers={"Idempotency-Key": "idem-key-1"},
        )
        assert first.status_code == 200
        assert "Idempotent-Replayed" not in first.headers
        assert spy.call_count == 1

        # 2. Replay with normalized-equivalent payload serves cached 200 without calling upstream.
        replay = await client.post(
            "/v1/fulfillment/options",
            json=payload_a_normalized,
            headers={"Idempotency-Key": "idem-key-1", "X-Correlation-ID": "replay-corr-2"},
        )
        assert replay.status_code == 200
        assert replay.headers["Idempotent-Replayed"] == "true"
        assert replay.headers["X-Correlation-ID"] == "replay-corr-2"
        assert replay.json()["correlationId"] == "replay-corr-2"
        assert replay.json()["availableMethods"] == first.json()["availableMethods"]
        assert spy.call_count == 1

        # 3. Same key with different payload returns 409 IDEMPOTENCY_KEY_CONFLICT.
        conflict = await client.post(
            "/v1/fulfillment/options",
            json=payload_b,
            headers={"Idempotency-Key": "idem-key-1"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"

        # 4. After TTL expires, same key executes fresh upstream call.
        clock.advance(301.0)
        after_ttl = await client.post(
            "/v1/fulfillment/options",
            json=payload_a,
            headers={"Idempotency-Key": "idem-key-1"},
        )
        assert after_ttl.status_code == 200
        assert "Idempotent-Replayed" not in after_ttl.headers
        assert spy.call_count == 2

        # 5. 503 dependency errors are never cached -> retry succeeds when upstream recovers.
        spy.error = DependencyTimeoutError("timeout")
        failed = await client.post(
            "/v1/fulfillment/options",
            json=payload_a,
            headers={"Idempotency-Key": "idem-key-503"},
        )
        assert failed.status_code == 503

        spy.error = None
        retried = await client.post(
            "/v1/fulfillment/options",
            json=payload_a,
            headers={"Idempotency-Key": "idem-key-503"},
        )
        assert retried.status_code == 200
        assert "Idempotent-Replayed" not in retried.headers

        # 6. Invalid Idempotency-Key header (contains whitespace) returns 422 VALIDATION_ERROR.
        bad_key = await client.post(
            "/v1/fulfillment/options",
            json=payload_a,
            headers={"Idempotency-Key": "bad key"},
        )
        assert bad_key.status_code == 422
        assert bad_key.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.api
async def test_nfr4_structured_logging_binds_correlation_id_and_request_metadata() -> None:
    """NFR-4, AC-5: Every HTTP request emits a structured log with correlation_id and latency."""
    app = create_app(capability_client=JsonProductCapabilityClient())
    payload = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-200", "quantity": 1}],
    }

    with structlog.testing.capture_logs() as captured:
        async with _client_for(app) as client:
            response = await client.post(
                "/v1/fulfillment/options",
                json=payload,
                headers={"X-Correlation-ID": "log-trace-42"},
            )

    assert response.status_code == 200
    request_logs = [entry for entry in captured if entry.get("event") == "http_request_completed"]
    assert len(request_logs) == 1
    log_entry = request_logs[0]
    assert log_entry["correlation_id"] == "log-trace-42"
    assert log_entry["method"] == "POST"
    assert log_entry["path"] == "/v1/fulfillment/options"
    assert log_entry["status_code"] == 200
    assert isinstance(log_entry["duration_ms"], float)


@pytest.mark.api
async def test_nfr4_opentelemetry_records_request_span_with_correlation_id() -> None:
    """NFR-4, AC-5: OpenTelemetry records spans with correlation.id when exporter is enabled."""
    exporter = InMemorySpanExporter()
    app = create_app(
        capability_client=JsonProductCapabilityClient(),
        span_exporter=exporter,
    )
    payload = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-200", "quantity": 1}],
    }

    async with _client_for(app) as client:
        response = await client.post(
            "/v1/fulfillment/options",
            json=payload,
            headers={"X-Correlation-ID": "otel-corr-99"},
        )

    assert response.status_code == 200
    spans = exporter.get_finished_spans()
    assert len(spans) >= 1
    assert any(
        span.attributes is not None and span.attributes.get("correlation.id") == "otel-corr-99"
        for span in spans
    )


@pytest.mark.api
@pytest.mark.parametrize(
    "error",
    [
        DependencyTechnicalError("500 upstream"),
        DependencyInvalidResponseError("bad json"),
    ],
)
async def test_dependency_error_subtypes_not_cached_by_idempotency(error: Exception) -> None:
    """FR-13: All 5xx DependencyError subtypes bypass idempotency caching."""
    spy = CountingCapabilityClient(
        capabilities={"P-100": _capability("P-100")},
        error=error,
    )
    app = create_app(capability_client=spy, idempotency_store=InMemoryIdempotencyStore())
    payload = {
        "market": "ALPHA",
        "destinationCountry": "DE",
        "items": [{"productId": "P-100", "quantity": 1}],
    }

    async with _client_for(app) as client:
        first = await client.post(
            "/v1/fulfillment/options",
            json=payload,
            headers={"Idempotency-Key": "err-key"},
        )
        assert first.status_code == 503

        spy.error = None
        second = await client.post(
            "/v1/fulfillment/options",
            json=payload,
            headers={"Idempotency-Key": "err-key"},
        )
        assert second.status_code == 200
