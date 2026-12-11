"""JSON-backed fake Product Capability API adapter with deterministic fault injection."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path

from fulfillment_options.domain.exceptions import (
    DependencyInvalidResponseError,
    DependencyTechnicalError,
    DependencyTimeoutError,
)
from fulfillment_options.domain.models import ProductCapability, ShippingClass

DEFAULT_CATALOG_PATH: Path = Path(__file__).with_name("product_catalog.json")
_VALID_SHIPPING_CLASSES: frozenset[str] = frozenset(ShippingClass)


class FaultMode(StrEnum):
    """Deterministic failure modes simulating external Product Capability API faults."""

    NONE = "none"
    TIMEOUT = "timeout"
    TECHNICAL_ERROR = "technical_error"
    INVALID_RESPONSE = "invalid_response"


def _parse_capability_record(raw: object) -> ProductCapability:
    """Validate and map one raw JSON capability record into a domain model."""
    if not isinstance(raw, dict):
        raise DependencyInvalidResponseError("Product capability entry must be a JSON object.")

    product_id = raw.get("productId")
    if not isinstance(product_id, str) or not product_id.strip():
        raise DependencyInvalidResponseError("Product capability record has invalid 'productId'.")

    available = raw.get("available")
    express_eligible = raw.get("expressEligible")
    locker_eligible = raw.get("lockerEligible")
    if not (
        isinstance(available, bool)
        and isinstance(express_eligible, bool)
        and isinstance(locker_eligible, bool)
    ):
        raise DependencyInvalidResponseError(
            "Product capability eligibility flags must be strict booleans."
        )

    shipping_class_raw = raw.get("shippingClass")
    if not isinstance(shipping_class_raw, str) or shipping_class_raw not in _VALID_SHIPPING_CLASSES:
        raise DependencyInvalidResponseError(
            f"Product capability record has invalid 'shippingClass': {shipping_class_raw!r}."
        )

    return ProductCapability(
        product_id=product_id,
        available=available,
        express_eligible=express_eligible,
        locker_eligible=locker_eligible,
        shipping_class=ShippingClass(shipping_class_raw),
    )


def _parse_catalog_payload(raw_text: str) -> dict[str, ProductCapability]:
    """Parse and validate a JSON catalog string into a product-ID lookup mapping."""
    try:
        payload: object = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise DependencyInvalidResponseError(
            "Product Capability API returned malformed JSON."
        ) from exc

    if not isinstance(payload, list):
        raise DependencyInvalidResponseError("Product Capability API payload must be a JSON array.")

    catalog: dict[str, ProductCapability] = {}
    for entry in payload:
        capability = _parse_capability_record(entry)
        catalog[capability.product_id] = capability
    return catalog


class JsonProductCapabilityClient:
    """Offline fake adapter loading product capabilities from a local JSON file."""

    def __init__(
        self,
        catalog_path: Path | None = None,
        *,
        timeout_seconds: float = 0.2,
        simulated_delay_seconds: float = 0.0,
        fault_mode: FaultMode = FaultMode.NONE,
    ) -> None:
        self._catalog_path = catalog_path or DEFAULT_CATALOG_PATH
        self._timeout_seconds = timeout_seconds
        self._simulated_delay_seconds = simulated_delay_seconds
        self._fault_mode = fault_mode

    def _raise_if_fault_injected(self) -> None:
        if self._fault_mode is FaultMode.TIMEOUT:
            raise DependencyTimeoutError("Simulated Product Capability API timeout.")
        if self._fault_mode is FaultMode.TECHNICAL_ERROR:
            raise DependencyTechnicalError("Simulated Product Capability API technical error.")
        if self._fault_mode is FaultMode.INVALID_RESPONSE:
            raise DependencyInvalidResponseError(
                "Simulated invalid Product Capability API payload."
            )

    async def _read_catalog_text(self) -> str:
        if self._simulated_delay_seconds > 0:
            await asyncio.sleep(self._simulated_delay_seconds)
        try:
            return self._catalog_path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise DependencyInvalidResponseError(
                "Product Capability API returned non-UTF-8 bytes."
            ) from exc
        except OSError as exc:
            raise DependencyTechnicalError(
                f"Failed to read product capability catalog: {self._catalog_path.name}"
            ) from exc

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]:
        """Fetch and validate product capabilities for the requested product IDs."""
        self._raise_if_fault_injected()
        try:
            raw_text = await asyncio.wait_for(
                self._read_catalog_text(),
                timeout=self._timeout_seconds,
            )
        except TimeoutError as exc:
            raise DependencyTimeoutError(
                "Product Capability API request exceeded timeout."
            ) from exc

        catalog = _parse_catalog_payload(raw_text)
        return {pid: catalog[pid] for pid in product_ids if pid in catalog}
