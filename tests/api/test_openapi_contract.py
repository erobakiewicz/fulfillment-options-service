"""Contract conformance tests validating live API responses against openapi.yaml (AC-2, NFR-5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import jsonschema
import pytest
import yaml

from fulfillment_options.adapters import FaultMode, JsonProductCapabilityClient
from fulfillment_options.api import create_app

OPENAPI_PATH: Path = Path(__file__).resolve().parents[2] / "openapi.yaml"


def _load_openapi_spec() -> dict[str, Any]:
    raw = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def _validate_response_against_openapi(
    spec: dict[str, Any],
    status_code: int,
    payload: Any,
) -> None:
    response_spec = spec["paths"]["/v1/fulfillment/options"]["post"]["responses"][str(status_code)]
    schema_ref = response_spec["content"]["application/json"]["schema"]["$ref"]
    schema_name = schema_ref.rsplit("/", maxsplit=1)[-1]
    root_schema = {
        "$ref": f"#/components/schemas/{schema_name}",
        "components": spec["components"],
    }
    jsonschema.validate(instance=payload, schema=root_schema)


@pytest.mark.contract
async def test_ac2_live_responses_conform_to_openapi_schemas() -> None:
    """AC-2, NFR-5: Live 200, 409, 422, and 503 responses strictly match openapi.yaml schemas."""
    spec = _load_openapi_spec()
    app = create_app(capability_client=JsonProductCapabilityClient())
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 200 OK (all available)
        ok_res = await client.post(
            "/v1/fulfillment/options",
            json={
                "market": "ALPHA",
                "destinationCountry": "DE",
                "items": [{"productId": "P-200", "quantity": 2}],
            },
            headers={"Idempotency-Key": "contract-key-1"},
        )
        assert ok_res.status_code == 200
        assert "X-Correlation-ID" in ok_res.headers
        _validate_response_against_openapi(spec, 200, ok_res.json())

        # 200 OK (unavailable product + partial methods)
        unavail_res = await client.post(
            "/v1/fulfillment/options",
            json={
                "market": "GAMMA",
                "destinationCountry": "DE",
                "items": [{"productId": "P-100", "quantity": 5}],
            },
        )
        assert unavail_res.status_code == 200
        _validate_response_against_openapi(spec, 200, unavail_res.json())

        # 409 Conflict (idempotency mismatch)
        conflict_res = await client.post(
            "/v1/fulfillment/options",
            json={
                "market": "BETA",
                "destinationCountry": "PL",
                "items": [{"productId": "P-100", "quantity": 1}],
            },
            headers={"Idempotency-Key": "contract-key-1"},
        )
        assert conflict_res.status_code == 409
        assert "X-Correlation-ID" in conflict_res.headers
        _validate_response_against_openapi(spec, 409, conflict_res.json())

        # 422 Validation error & 422 Product not found
        val_res = await client.post(
            "/v1/fulfillment/options",
            json={"market": "ALPHA", "destinationCountry": "DEU", "items": []},
        )
        assert val_res.status_code == 422
        assert "X-Correlation-ID" in val_res.headers
        _validate_response_against_openapi(spec, 422, val_res.json())

        missing_res = await client.post(
            "/v1/fulfillment/options",
            json={
                "market": "ALPHA",
                "destinationCountry": "DE",
                "items": [{"productId": "P-DOES-NOT-EXIST", "quantity": 1}],
            },
        )
        assert missing_res.status_code == 422
        _validate_response_against_openapi(spec, 422, missing_res.json())

    # 503 Service Unavailable
    timeout_app = create_app(
        capability_client=JsonProductCapabilityClient(fault_mode=FaultMode.TIMEOUT)
    )
    timeout_transport = httpx.ASGITransport(app=timeout_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=timeout_transport, base_url="http://testserver") as c503:
        err_res = await c503.post(
            "/v1/fulfillment/options",
            json={
                "market": "ALPHA",
                "destinationCountry": "DE",
                "items": [{"productId": "P-100", "quantity": 1}],
            },
        )
        assert err_res.status_code == 503
        assert "X-Correlation-ID" in err_res.headers
        _validate_response_against_openapi(spec, 503, err_res.json())
