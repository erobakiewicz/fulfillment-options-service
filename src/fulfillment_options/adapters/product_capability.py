"""JSON-backed fake Product Capability API adapter with deterministic fault injection."""

from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path

from fulfillment_options.domain.models import ProductCapability

DEFAULT_CATALOG_PATH: Path = Path(__file__).with_name("product_catalog.json")


class FaultMode(StrEnum):
    """Deterministic failure modes simulating external Product Capability API faults."""

    NONE = "none"
    TIMEOUT = "timeout"
    TECHNICAL_ERROR = "technical_error"
    INVALID_RESPONSE = "invalid_response"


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

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]:
        """Fetch and validate product capabilities for the requested product IDs."""
        raise NotImplementedError
