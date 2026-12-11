"""External integration adapters decoupled from domain logic via Protocols."""

from fulfillment_options.adapters.idempotency import (
    DEFAULT_IDEMPOTENCY_TTL_SECONDS,
    InMemoryIdempotencyStore,
)
from fulfillment_options.adapters.product_capability import (
    DEFAULT_CATALOG_PATH,
    FaultMode,
    JsonProductCapabilityClient,
)

__all__ = [
    "DEFAULT_CATALOG_PATH",
    "DEFAULT_IDEMPOTENCY_TTL_SECONDS",
    "FaultMode",
    "InMemoryIdempotencyStore",
    "JsonProductCapabilityClient",
]
