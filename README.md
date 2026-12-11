# Fulfillment Options Service

HTTP microservice determining available order fulfillment methods (`STANDARD`, `EXPRESS`, `LOCKER`) for a multi-market shopping cart, returning structured unavailability reasons whenever a method is ineligible.

Built with **Spec-Driven Development (SDD)** and **strict Red-Green-Refactor TDD** — every requirement in [`SPEC.md`](SPEC.md) is traced to automated unit, integration, API, and OpenAPI contract tests.

---

## Quickstart (< 2 Minutes)

### Local (`uv`)

Requires Python 3.11+ (pinned to 3.12 via `.python-version`) and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
make ci          # lint + strict mypy + OpenAPI contract validation + pytest (>=90% branch cov)
make run         # starts Uvicorn on http://127.0.0.1:8000
```

### Docker (Multi-stage Slim Image, Non-Root User)

```bash
make docker-build
make docker-run  # exposes http://127.0.0.1:8000 with /health HEALTHCHECK
```

---

## Example Requests

The bundled offline Product Capability catalog (`src/fulfillment_options/adapters/product_catalog.json`) contains five deterministic SKUs:

| `productId` | `available` | `expressEligible` | `lockerEligible` | `shippingClass` |
| --- | :---: | :---: | :---: | --- |
| `P-100` | `true` | `true` | `false` | `STANDARD` |
| `P-200` | `true` | `true` | `true` | `STANDARD` |
| `P-300` | `false` | `true` | `true` | `STANDARD` |
| `P-400` | `true` | `true` | `true` | `BULKY` |
| `P-500` | `true` | `false` | `true` | `STANDARD` |

### 1. All Methods Available (`STANDARD`, `EXPRESS`, `LOCKER`)

```bash
curl -i -X POST http://127.0.0.1:8000/v1/fulfillment/options \
  -H "Content-Type: application/json" \
  -H "X-Correlation-ID: demo-001" \
  -H "Idempotency-Key: idem-001" \
  -d '{
    "market": "ALPHA",
    "destinationCountry": "DE",
    "items": [{"productId": "P-200", "quantity": 2}]
  }'
```

Re-sending the exact same request with `Idempotency-Key: idem-001` returns the cached `200 OK` with header `Idempotent-Replayed: true`. Re-sending `idem-001` with a different payload returns `409 Conflict` (`IDEMPOTENCY_KEY_CONFLICT`).

### 2. Partial Availability with Structured Reasons

```bash
curl -s -X POST http://127.0.0.1:8000/v1/fulfillment/options \
  -H "Content-Type: application/json" \
  -d '{
    "market": "GAMMA",
    "destinationCountry": "PL",
    "items": [
      {"productId": "P-400", "quantity": 3},
      {"productId": "P-500", "quantity": 2}
    ]
  }'
```

Returns `200 OK` with `availableMethods: ["STANDARD"]`, `EXPRESS` denied (`MARKET_NOT_ELIGIBLE`, `PRODUCT_NOT_EXPRESS_ELIGIBLE`), and `LOCKER` denied (`BULKY_PRODUCT_IN_CART`, `LOCKER_ITEM_LIMIT_EXCEEDED`).

### 3. Unavailable Product Gate (`available = false`)

```bash
curl -s -X POST http://127.0.0.1:8000/v1/fulfillment/options \
  -H "Content-Type: application/json" \
  -d '{
    "market": "ALPHA",
    "destinationCountry": "DE",
    "items": [{"productId": "P-300", "quantity": 1}]
  }'
```

Returns `200 OK` with `processable: false`, `availableMethods: []`, and `PRODUCT_UNAVAILABLE` across all three methods.

### 4. Health Check

```bash
curl -s http://127.0.0.1:8000/health
# {"status":"ok"}
```

---

## Testing & Local/CI Parity

All CI jobs in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) invoke the same `Makefile` targets available locally:

| Command | What It Checks |
| --- | --- |
| `make lint` | `ruff format --check` + `ruff check` (`E`, `F`, `I`, `B`, `UP`, `SIM`, `S` bandit security, `C90` McCabe complexity <= 10, `N`, `RUF`) |
| `make typecheck` | `mypy --strict` across `src/` and `tests/` (with `pydantic.mypy`) |
| `make contract` | `openapi-spec-validator openapi.yaml` (OpenAPI 3.1.0 conformance) |
| `make test` | `pytest --cov` (unit, integration, API, and live OpenAPI JSON Schema contract tests; `>= 90%` branch coverage gate; zero real network calls) |
| `make ci` | Runs `lint`, `typecheck`, `contract`, and `test` end-to-end |

Optional local OpenTelemetry console span output:

```bash
OTEL_EXPORTER=console make run
```

---

## Architecture Overview

Lightweight three-layer hexagonal structure (`api` -> `domain` <- `adapters`) with zero framework imports inside `domain/` (enforced by an AST unit test):

```text
src/fulfillment_options/
├── domain/                    # Pure Python business logic (no FastAPI/HTTP imports)
│   ├── models.py              # Frozen dataclasses & StrEnums (FulfillmentMethod, UnavailabilityReasonCode, ...)
│   ├── exceptions.py          # Typed domain & dependency failure exceptions
│   ├── ports.py               # Protocol interfaces: ProductCapabilityClient, IdempotencyStore
│   └── service.py             # FulfillmentService: duplicate aggregation & rule evaluation
├── adapters/                  # External dependency implementations (swappable via Protocols)
│   ├── product_capability.py  # Offline JSON Product Capability client + deterministic FaultMode
│   ├── product_catalog.json   # Local fixture catalog (P-100..P-500)
│   └── idempotency.py         # Bounded LRU + TTL in-memory IdempotencyStore
└── api/                       # Thin HTTP transport boundary
    ├── schemas.py             # Pydantic v2 DTOs (extra="forbid", strict int, canonical hash)
    ├── observability.py       # Safe X-Correlation-ID, structlog JSON logs, toggleable OTel
    └── app.py                 # FastAPI app factory, middleware, error handlers, routes
```

---

## Key Engineering Decisions & Specifications

Full requirements, HTTP schema, and trade-off analyses are maintained as first-class repository artifacts:

- **[`SPEC.md`](SPEC.md)** — Numbered functional/non-functional requirements (`FR-1..FR-13`, `NFR-1..NFR-6`), scenarios (`SC-1..SC-14`), acceptance criteria, and explicit assumptions.
- **[`openapi.yaml`](openapi.yaml)** — Contract-first OpenAPI 3.1.0 specification validated against live HTTP responses in `tests/api/test_openapi_contract.py`.
- **[`ADR.md`](ADR.md)** — Architecture Decision Records covering:
  - **ADR-1**: Fail-closed `503 Service Unavailable` (`DEPENDENCY_TIMEOUT`, `DEPENDENCY_ERROR`, `DEPENDENCY_INVALID_RESPONSE`) on Product Capability API failures to prevent invalid checkout promises.
  - **ADR-2**: Lightweight layered architecture with Python `Protocol` ports.
  - **ADR-3**: FastAPI + Pydantic v2 + `uv` toolchain.
  - **ADR-4**: Log-injection-safe `X-Correlation-ID` propagation & in-memory TTL `Idempotency-Key` handling.
  - **ADR-5**: `structlog` JSON logging + zero-collector-required OpenTelemetry instrumentation.
- **[`AI_USAGE.md`](AI_USAGE.md)** — Transparent log of AI tooling, TDD verification gates, rejected AI suggestions, and data security practices.
- **[`AGENTS.md`](AGENTS.md)** — Project guardrails governing AI-assisted development in this repository.

---

## Deliberate Compromises & Production Next Steps

To stay lean, deterministic, and offline-runnable (no database/broker/collector required):

1. **Simulated Product Capability Client**: Backed by local JSON + injectable `FaultMode` (`NONE`, `TIMEOUT`, `TECHNICAL_ERROR`, `INVALID_RESPONSE`).
   - *Production next step*: Implement `ProductCapabilityClient` using a pooled `httpx.AsyncClient` with strict connect/read timeouts, bounded retries with jitter, a circuit breaker, and optional short-TTL caching for non-volatile attributes (`shippingClass`, never live stock `available`).
2. **In-Memory Idempotency Store**: Bounded LRU + TTL `OrderedDict` scoped to a single process (`max_entries=10_000`, `ttl=300s`).
   - *Production next step*: Swap the `IdempotencyStore` `Protocol` implementation to Redis (`SET NX EX`) or PostgreSQL for multi-replica consistency, including in-flight lock handling for concurrent identical requests.
3. **Observability Exporter**: Defaults to `OTEL_EXPORTER=none` (or `console` for local inspection) so no external collector is needed.
   - *Production next step*: Wire `OTLPSpanExporter` to an OpenTelemetry Collector and add Prometheus/OTel metrics (request latency histograms, dependency error rates, method availability counters).
4. **Security & Traffic Governance**: Safe header validation, `extra="forbid"`, non-root container user, and sanitized `500` responses are built in.
   - *Production next step*: Add service-to-service authentication (mTLS / JWT), rate limiting at the API gateway, and country-specific shipping rules (already accommodated by `destinationCountry` in the domain model).
