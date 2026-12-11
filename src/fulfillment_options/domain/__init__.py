"""Pure domain layer for fulfillment option evaluation (zero HTTP/framework imports)."""

from fulfillment_options.domain.exceptions import (
    DependencyError,
    DependencyInvalidResponseError,
    DependencyTechnicalError,
    DependencyTimeoutError,
    DomainError,
    ProductNotFoundError,
)
from fulfillment_options.domain.models import (
    CartItem,
    FulfillmentEvaluation,
    FulfillmentMethod,
    FulfillmentRequest,
    ProductCapability,
    ShippingClass,
    UnavailabilityReason,
    UnavailabilityReasonCode,
    UnavailableMethod,
)
from fulfillment_options.domain.ports import (
    IdempotencyRecord,
    IdempotencyStore,
    ProductCapabilityClient,
)
from fulfillment_options.domain.service import FulfillmentService

__all__ = [
    "CartItem",
    "DependencyError",
    "DependencyInvalidResponseError",
    "DependencyTechnicalError",
    "DependencyTimeoutError",
    "DomainError",
    "FulfillmentEvaluation",
    "FulfillmentMethod",
    "FulfillmentRequest",
    "FulfillmentService",
    "IdempotencyRecord",
    "IdempotencyStore",
    "ProductCapability",
    "ProductCapabilityClient",
    "ProductNotFoundError",
    "ShippingClass",
    "UnavailabilityReason",
    "UnavailabilityReasonCode",
    "UnavailableMethod",
]
