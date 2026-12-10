"""Domain port definitions (Python Protocols) decoupling business logic from adapters."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from fulfillment_options.domain.models import ProductCapability


class ProductCapabilityClient(Protocol):
    """Port for retrieving product fulfillment capabilities by product ID."""

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]:
        """Return capability records keyed by product_id for found products."""
        ...
