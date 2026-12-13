# Architecture Decision Records (`ADR.md`)

## ADR-1: Fail-Closed Strategy (`503 Service Unavailable`) on Product Capability API Failure

- **Status**: Accepted
- **Context**: Section 4 intentionally leaves undefined how the service should behave when the external Product Capability API times out, returns a technical error, or returns an invalid payload. Checkout relies on this service to present valid shipping options to customers.
- **Decision**: Adopt a **fail-closed** strategy returning HTTP `503 Service Unavailable` with a consistent structured error payload containing `correlationId` and a typed error code (`DEPENDENCY_TIMEOUT`, `DEPENDENCY_ERROR`, or `DEPENDENCY_INVALID_RESPONSE`). Never cache `503` responses in the idempotency store.
- **Alternatives Considered**:
  - *Partial / degraded `200 OK` fallback (e.g., offering `STANDARD` by default)*: Dangerous for checkout integrity. Without capability data, we do not know whether a product is `available = false` (out of stock) or `shippingClass = BULKY`. Promising a shipping option we cannot fulfill leads to post-purchase cancellations and poor UX.
  - *Unbounded retries or caching live stock*: Unbounded retries amplify tail latency during outages, and serving stale `available = true` risks overselling. We mitigate brief blips with bounded exponential-backoff retries with jitter plus a concurrency bulkhead (`ResilientProductCapabilityClient`) on transient timeouts/5xx only (never invalid schemas), while still failing closed with `503` when retries exhaust; a circuit breaker and static-attribute-only caching (`shippingClass`, never live `available`) belong at the production HTTP adapter/gateway layer.
- **Consequences**:
  - Guarantees correctness: the service never returns misleading fulfillment promises.
  - Upstream callers receive clear, actionable retryable signals (`503`) correlated via `correlationId`.
  - Availability is coupled to the Product Capability API (mitigable in production via circuit breaking and read-through caching of non-volatile product attributes).

---

## ADR-2: Lightweight Layered Architecture with `Protocol` Ports

- **Status**: Accepted
- **Context**: The brief requests clear separation between the HTTP layer, business logic, and Product Capability API integration while explicitly avoiding overly complex architecture or excessive boilerplate classes.
- **Decision**: Organize `src/fulfillment_options/` into four flat, cohesive modules:
  - `domain.py`: Pure Python frozen dataclasses, enums, typed domain exceptions, business rule evaluator, and `ProductCapabilityClient` `Protocol`. Zero FastAPI/Starlette/Pydantic imports.
  - `adapters.py`: Fake/JSON Product Capability client (with deterministic fault injection for tests) and in-memory TTL idempotency store.
  - `schemas.py`: Pydantic v2 HTTP request/response/error DTOs matching `openapi.yaml`.
  - `api.py`: Thin FastAPI app factory, routes, exception handlers, correlation/logging middleware, and toggleable OpenTelemetry setup.
- **Alternatives Considered**:
  - *Single-file FastAPI module*: Faster initially, but tightly couples HTTP schemas to domain rules and hurts test isolation.
  - *Full DDD / CQRS / Dependency Injection container*: Over-engineered for a single-endpoint stateless evaluation service.
- **Consequences**:
  - Domain logic can be tested purely in milliseconds with zero HTTP or framework overhead.
  - Replacing the fake Product Capability adapter with a real `httpx` client or replacing the in-memory idempotency store with Redis requires implementing one small `Protocol` without touching domain logic.

---

## ADR-3: FastAPI + Pydantic v2 + `uv` Toolchain

- **Status**: Accepted
- **Context**: Need Python 3.11+, strong input validation, clean OpenAPI support, strict static typing, and fast reproducible local/CI environments.
- **Decision**: Use FastAPI + Pydantic v2 for the HTTP boundary and `uv` with `pyproject.toml` + `uv.lock` for deterministic packaging, alongside `ruff`, `mypy --strict`, and `pytest --cov`.
- **Alternatives Considered**:
  - *Flask + Marshmallow*: More glue code for typed validation and async support.
  - *Litestar*: Capable, but FastAPI is more widely familiar to reviewers and has first-class `opentelemetry-instrumentation-fastapi` support.
- **Consequences**:
  - Fast, typed request/response validation with clean separation between Pydantic API DTOs and pure domain dataclasses.
  - Deterministic installs locally, in GitHub Actions, and inside Docker via `uv sync --frozen`.

---

## ADR-4: Correlation ID Propagation & In-Memory TTL Idempotency Store

- **Status**: Accepted
- **Context**: Section 3.6 requires appropriate `correlationId` support; Section 11 lists idempotency keys as a bonus capability; Section 13 explicitly excludes real databases/Redis.
- **Decision**:
  - **Correlation ID**: Accept `X-Correlation-ID` (validated against safe ASCII pattern `^[A-Za-z0-9._-]{1,128}$` to prevent log injection; generate UUIDv4 if missing/invalid), echo it in both `X-Correlation-ID` response header and `correlationId` JSON body field, and bind it into `structlog` contextvars + OpenTelemetry spans.
  - **Idempotency Key**: Accept optional `Idempotency-Key` header backed by an in-memory TTL `IdempotencyStore` `Protocol` storing `(request_hash, status_code, body)` for `200 OK` responses. Return `Idempotent-Replayed: true` on exact replay and `409 Conflict` (`IDEMPOTENCY_KEY_CONFLICT`) when the same key is reused with a different payload.
- **Alternatives Considered**:
  - *Accepting arbitrary unvalidated `X-Correlation-ID` strings*: Risks log forging/CRLF injection and oversized header abuse.
  - *Caching error responses (`503`)*: Would turn transient upstream failures into sticky failures for retrying clients.
- **Consequences**:
  - End-to-end traceability across HTTP headers, response payloads, logs, and spans.
  - In-memory idempotency works per-process only; in a multi-replica production deployment, swap the `IdempotencyStore` implementation to Redis (`SET NX EX`) or a PostgreSQL unique-key table.

---

## ADR-5: Observability via `structlog` + Lightweight OpenTelemetry

- **Status**: Accepted
- **Context**: Structured logging and OpenTelemetry are optional senior signals, but must not require running external collectors (Jaeger/Tempo/OTel Collector) to test or evaluate the service.
- **Decision**:
  - Configure `structlog` to emit JSON logs to stdout with `correlation_id`, `method`, `path`, `status_code`, and `duration_ms`.
  - Instrument FastAPI with `opentelemetry-sdk` + `opentelemetry-instrumentation-fastapi`, controlled by `OTEL_EXPORTER` (`none` by default, `console` for local inspection, and `InMemorySpanExporter` in automated tests).
- **Alternatives Considered**:
  - *Standard library `logging` with plain text format*: Harder to query in production log aggregators and doesn't natively bind request context cleanly.
  - *Bundling Docker Compose with Jaeger/OTel Collector*: Adds unnecessary infrastructure weight contrary to Section 13.
- **Consequences**:
  - Zero external runtime dependencies while demonstrating production-ready observability patterns and verifiable span/log tests.
