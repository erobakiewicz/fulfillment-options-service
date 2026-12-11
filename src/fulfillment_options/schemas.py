"""Pydantic v2 HTTP request/response DTOs matching openapi.yaml."""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from fulfillment_options.domain import (
    CartItem,
    FulfillmentEvaluation,
    FulfillmentMethod,
    FulfillmentRequest,
    UnavailabilityReasonCode,
)

_NON_BLANK_TRIMMED = r"^\S(.*\S)?$"


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    PRODUCT_NOT_FOUND = "PRODUCT_NOT_FOUND"
    IDEMPOTENCY_KEY_CONFLICT = "IDEMPOTENCY_KEY_CONFLICT"
    DEPENDENCY_TIMEOUT = "DEPENDENCY_TIMEOUT"
    DEPENDENCY_ERROR = "DEPENDENCY_ERROR"
    DEPENDENCY_INVALID_RESPONSE = "DEPENDENCY_INVALID_RESPONSE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class CartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    productId: Annotated[  # noqa: N815
        str,
        Field(min_length=1, max_length=64, pattern=_NON_BLANK_TRIMMED),
    ]
    quantity: Annotated[StrictInt, Field(ge=1, le=10000)]


class FulfillmentOptionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    market: Annotated[str, Field(min_length=1, max_length=32, pattern=_NON_BLANK_TRIMMED)]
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
        return FulfillmentRequest(
            market=self.market,
            destination_country=self.destinationCountry,
            items=tuple(CartItem(item.productId, item.quantity) for item in self.items),
        )

    def canonical_hash(self) -> str:
        """Compute deterministic SHA-256 hash over normalized market, country, and merged items."""
        merged: dict[str, int] = {}
        for item in self.items:
            merged[item.productId] = merged.get(item.productId, 0) + item.quantity
        normalized = {
            "market": self.market,
            "destinationCountry": self.destinationCountry,
            "items": [{"productId": pid, "quantity": merged[pid]} for pid in sorted(merged)],
        }
        raw = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()


class UnavailabilityReasonResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: UnavailabilityReasonCode
    message: str
    productIds: list[str] | None = None  # noqa: N815


class UnavailableMethodResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: FulfillmentMethod
    reasons: list[UnavailabilityReasonResponse]


class FulfillmentOptionsResponse(BaseModel):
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
    model_config = ConfigDict(extra="forbid")

    field: str | None = None
    message: str


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ErrorCode
    message: str
    details: list[ErrorDetail]


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorBody
    correlationId: str  # noqa: N815
