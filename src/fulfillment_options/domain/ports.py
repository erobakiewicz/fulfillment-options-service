"""Domain port definitions (Python Protocols) decoupling business logic from adapters."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from fulfillment_options.domain.models import ProductCapability


@dataclass(frozen=True, slots=True)
class IdempotencyRecord:
    """Cached HTTP response entry associated with an Idempotency-Key."""

    request_hash: str
    status_code: int
    body: dict[str, Any]


class ProductCapabilityClient(Protocol):
    """Port for retrieving product fulfillment capabilities by product ID."""

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]:
        """Return capability records keyed by product_id for found products."""
        ...


class IdempotencyStore(Protocol):
    """Port for storing and retrieving idempotent 200 OK responses."""

    def get(self, key: str) -> IdempotencyRecord | None:
        """Return the cached record for key if present and unexpired, else None."""
        ...

    def put(self, key: str, record: IdempotencyRecord) -> None:
        """Store a response record under key."""
        ...
