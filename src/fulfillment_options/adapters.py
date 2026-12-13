"""Offline Product Capability JSON adapter and in-memory TTL idempotency store."""

from __future__ import annotations

import asyncio
import secrets
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, TypeAdapter, ValidationError

from fulfillment_options.domain import (
    DependencyInvalidResponseError,
    DependencyTechnicalError,
    DependencyTimeoutError,
    ProductCapability,
    ProductCapabilityClient,
    ShippingClass,
)

DEFAULT_CATALOG_PATH: Path = Path(__file__).with_name("product_catalog.json")
DEFAULT_IDEMPOTENCY_TTL_SECONDS: float = 300.0
DEFAULT_MAX_IDEMPOTENCY_ENTRIES: int = 10_000


class FaultMode(StrEnum):
    """Deterministic failure modes simulating external Product Capability API faults."""

    NONE = "none"
    TIMEOUT = "timeout"
    TECHNICAL_ERROR = "technical_error"
    INVALID_RESPONSE = "invalid_response"


class _RawCapability(BaseModel):
    model_config = ConfigDict(extra="ignore")

    productId: str = Field(min_length=1, pattern=r"\S")  # noqa: N815
    available: StrictBool
    expressEligible: StrictBool  # noqa: N815
    lockerEligible: StrictBool  # noqa: N815
    shippingClass: ShippingClass  # noqa: N815


_CATALOG_ADAPTER: TypeAdapter[list[_RawCapability]] = TypeAdapter(list[_RawCapability])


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
        self._catalog_cache: dict[str, ProductCapability] | None = None

    def _raise_if_fault_injected(self) -> None:
        if self._fault_mode is FaultMode.TIMEOUT:
            raise DependencyTimeoutError("Simulated Product Capability API timeout.")
        if self._fault_mode is FaultMode.TECHNICAL_ERROR:
            raise DependencyTechnicalError("Simulated Product Capability API technical error.")
        if self._fault_mode is FaultMode.INVALID_RESPONSE:
            raise DependencyInvalidResponseError(
                "Simulated invalid Product Capability API payload."
            )

    async def _load_catalog(self) -> dict[str, ProductCapability]:
        if self._simulated_delay_seconds > 0:
            await asyncio.sleep(self._simulated_delay_seconds)
        if self._catalog_cache is not None:
            return self._catalog_cache

        try:
            raw_text = self._catalog_path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise DependencyInvalidResponseError(
                "Product Capability API returned non-UTF-8 bytes."
            ) from exc
        except OSError as exc:
            raise DependencyTechnicalError(
                f"Failed to read product capability catalog: {self._catalog_path.name}"
            ) from exc

        try:
            records = _CATALOG_ADAPTER.validate_json(raw_text)
        except ValidationError as exc:
            raise DependencyInvalidResponseError(
                "Product Capability API returned invalid JSON schema."
            ) from exc

        self._catalog_cache = {
            r.productId: ProductCapability(
                product_id=r.productId,
                available=r.available,
                express_eligible=r.expressEligible,
                locker_eligible=r.lockerEligible,
                shipping_class=r.shippingClass,
            )
            for r in records
        }
        return self._catalog_cache

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]:
        """Fetch and validate product capabilities for the requested product IDs."""
        self._raise_if_fault_injected()
        try:
            catalog = await asyncio.wait_for(
                self._load_catalog(),
                timeout=self._timeout_seconds,
            )
        except TimeoutError as exc:
            raise DependencyTimeoutError(
                "Product Capability API request exceeded timeout."
            ) from exc

        return {pid: catalog[pid] for pid in product_ids if pid in catalog}


_RETRYABLE_ERRORS = (DependencyTimeoutError, DependencyTechnicalError)


def _default_jitter() -> float:
    """Return a uniform jitter multiplier in [0.5, 1.5]."""
    return 0.5 + (secrets.randbelow(1001) / 1000.0)


class ResilientProductCapabilityClient:
    """Wrapper adding bounded backoff+jitter retries and a semaphore bulkhead."""

    def __init__(
        self,
        inner: ProductCapabilityClient,
        *,
        max_retries: int = 2,
        base_delay_seconds: float = 0.05,
        max_concurrent: int = 20,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] = _default_jitter,
    ) -> None:
        self._inner = inner
        self._max_retries = max_retries
        self._base_delay_seconds = base_delay_seconds
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._sleep = sleep
        self._jitter = jitter

    async def get_capabilities(
        self,
        product_ids: Sequence[str],
    ) -> Mapping[str, ProductCapability]:
        """Fetch capabilities with bulkhead concurrency cap and bounded transient retries."""
        attempt = 0
        while True:
            try:
                async with self._semaphore:
                    return await self._inner.get_capabilities(product_ids)
            except _RETRYABLE_ERRORS:
                if attempt >= self._max_retries:
                    raise
                # Release bulkhead slot before sleeping so retries do not starve other callers.
                delay = self._base_delay_seconds * (2**attempt) * self._jitter()
                attempt += 1
                await self._sleep(delay)


@dataclass(frozen=True, slots=True)
class IdempotencyRecord:
    """Cached HTTP 200 response associated with an Idempotency-Key."""

    request_hash: str
    status_code: int
    body: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _StoredEntry:
    record: IdempotencyRecord
    stored_at: float


# shortcut: single-process in-memory TTL cache without in-flight locking;
# replace with Redis (SET NX EX) or Postgres before scaling past 1 worker.
class InMemoryIdempotencyStore:
    """Single-process bounded LRU + TTL cache for Idempotency-Key replay and conflicts."""

    def __init__(
        self,
        *,
        ttl_seconds: float = DEFAULT_IDEMPOTENCY_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_IDEMPOTENCY_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[str, _StoredEntry] = OrderedDict()

    def get(self, key: str) -> IdempotencyRecord | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if (self._clock() - entry.stored_at) > self._ttl_seconds:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return entry.record

    def put(self, key: str, record: IdempotencyRecord) -> None:
        self._entries[key] = _StoredEntry(record=record, stored_at=self._clock())
        self._entries.move_to_end(key)
        if len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
