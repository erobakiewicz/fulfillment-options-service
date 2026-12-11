"""In-memory TTL idempotency store implementing IdempotencyStore (ADR-4)."""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from fulfillment_options.domain.ports import IdempotencyRecord

DEFAULT_IDEMPOTENCY_TTL_SECONDS: float = 300.0
DEFAULT_MAX_IDEMPOTENCY_ENTRIES: int = 10_000


@dataclass(frozen=True, slots=True)
class _StoredEntry:
    """Idempotency record paired with its monotonic storage timestamp."""

    record: IdempotencyRecord
    stored_at: float


class InMemoryIdempotencyStore:
    """Single-process TTL cache for Idempotency-Key replay and conflict detection."""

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
        """Return unexpired cached record for key, or None."""
        entry = self._entries.get(key)
        if entry is None:
            return None
        if (self._clock() - entry.stored_at) > self._ttl_seconds:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return entry.record

    def put(self, key: str, record: IdempotencyRecord) -> None:
        """Persist record for key with TTL and bounded LRU eviction."""
        self._entries[key] = _StoredEntry(record=record, stored_at=self._clock())
        self._entries.move_to_end(key)
        if len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
