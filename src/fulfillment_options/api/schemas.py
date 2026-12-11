"""Pydantic v2 HTTP request/response DTOs matching openapi.yaml."""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from fulfillment_options.domain.models import (
    CartItem,
    FulfillmentEvaluation,
    FulfillmentMethod,
    FulfillmentRequest,
    UnavailabilityReasonCode,
)

_NON_BLANK_TRIMMED_PATTERN = r"^\S(.*\S)?$"


class ErrorCode(StrEnum):
    """Canonical machine-readable HTTP error codes matching openapi.yaml."""

    VALIDATION_ERROR = "VALIDATION_ERROR"
    PRODUCT_NOT_FOUND = "PRODUCT_NOT_FOUND"
    IDEMPOTENCY_KEY_CONFLICT = "IDEMPOTENCY_KEY_CONFLICT"
    DEPENDENCY_TIMEOUT = "DEPENDENCY_TIMEOUT"
    DEPENDENCY_ERROR = "DEPENDENCY_ERROR"
    DEPENDENCY_INVALID_RESPONSE = "DEPENDENCY_INVALID_RESPONSE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class CartItemRequest(BaseModel):
    """Single cart line item in POST /v1/fulfillment/options."""

    model_config = ConfigDict(extra="forbid")

    productId: Annotated[  # noqa: N815
        str,
        Field(min_length=1, max_length=64, pattern=_NON_BLANK_TRIMMED_PATTERN),
    ]
    quantity: Annotated[StrictInt, Field(ge=1, le=10000)]


class FulfillmentOptionsRequest(BaseModel):
    """HTTP request payload for POST /v1/fulfillment/options."""

    model_config = ConfigDict(extra="forbid")

    market: Annotated[
        str,
        Field(min_length=1, max_length=32, pattern=_NON_BLANK_TRIMMED_PATTERN),
    ]
    destinationCountry: Annotated[  # noqa: N815
        str,
        Field(min_length=2, max_length=2, pattern=r"^[A-Za-z]{2}$"),
    ]
    items: Annotated[list[CartItemRequest], Field(min_length=1, max_length=100)]

    @field_validator("market", "destinationCountry", mode="after")
    @classmethod
    def _normalize_uppercase(cls, value: str) -> str:
        return value.upper()

    def to_domain(self) -> FulfillmentRequest:
        """Convert validated HTTP payload into an immutable domain request."""
        return FulfillmentRequest(
            market=self.market,
            destination_country=self.destinationCountry,
            items=tuple(CartItem(item.productId, item.quantity) for item in self.items),
        )

    def canonical_hash(self) -> str:
        """Compute a deterministic SHA-256 digest of the normalized request payload."""
        aggregated_items: dict[str, int] = {}
        for item in self.items:
            aggregated_items[item.productId] = (
                aggregated_items.get(item.productId, 0) + item.quantity
            )
        normalized = {
            "market": self.market,
            "destinationCountry": self.destinationCountry,
            "items": [
                {"productId": pid, "quantity": aggregated_items[pid]}
                for pid in sorted(aggregated_items)
            ],
        }
        encoded = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


class UnavailabilityReasonResponse(BaseModel):
    """Serialized unavailability reason matching openapi.yaml."""

    model_config = ConfigDict(extra="forbid")

    code: UnavailabilityReasonCode
    message: str
    productIds: list[str] | None = None  # noqa: N815


class UnavailableMethodResponse(BaseModel):
    """Serialized ineligible fulfillment method with all violated reasons."""

    model_config = ConfigDict(extra="forbid")

    method: FulfillmentMethod
    reasons: list[UnavailabilityReasonResponse]


class FulfillmentOptionsResponse(BaseModel):
    """200 OK response payload for POST /v1/fulfillment/options."""

    model_config = ConfigDict(extra="forbid")

    correlationId: str  # noqa: N815
    processable: bool
    availableMethods: list[FulfillmentMethod]  # noqa: N815
    unavailableMethods: list[UnavailableMethodResponse]  # noqa: N815

    @classmethod
    def from_domain(
        cls,
        evaluation: FulfillmentEvaluation,
        correlation_id: str,
    ) -> FulfillmentOptionsResponse:
        """Map domain evaluation result into the HTTP response contract."""
        return cls(
            correlationId=correlation_id,
            processable=evaluation.processable,
            availableMethods=list(evaluation.available_methods),
            unavailableMethods=[
                UnavailableMethodResponse(
                    method=entry.method,
                    reasons=[
                        UnavailabilityReasonResponse(
                            code=reason.code,
                            message=reason.message,
                            productIds=list(reason.product_ids) if reason.product_ids else None,
                        )
                        for reason in entry.reasons
                    ],
                )
                for entry in evaluation.unavailable_methods
            ],
        )


class ErrorDetail(BaseModel):
    """Field- or item-level error detail."""

    model_config = ConfigDict(extra="forbid")

    field: str | None = None
    message: str


class ErrorBody(BaseModel):
    """Structured error body matching openapi.yaml."""

    model_config = ConfigDict(extra="forbid")

    code: ErrorCode
    message: str
    details: list[ErrorDetail]


class ErrorResponse(BaseModel):
    """Consistent error envelope returned for all non-2xx responses."""

    model_config = ConfigDict(extra="forbid")

    error: ErrorBody
    correlationId: str  # noqa: N815
