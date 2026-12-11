"""External integration adapters decoupled from domain logic via Protocols."""

from fulfillment_options.adapters.product_capability import (
    DEFAULT_CATALOG_PATH,
    FaultMode,
    JsonProductCapabilityClient,
)

__all__ = [
    "DEFAULT_CATALOG_PATH",
    "FaultMode",
    "JsonProductCapabilityClient",
]
