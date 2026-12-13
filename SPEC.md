# Fulfillment Options Service — Specification (`SPEC.md`)

## 1. Purpose & Scope

Determine which delivery methods (`STANDARD`, `EXPRESS`, `LOCKER`) are available for a multi-market shopping cart via `POST /v1/fulfillment/options`, returning structured reasons for every unavailable method.

- **In scope**: Eligibility rules, duplicate line aggregation, input validation, `X-Correlation-ID`, optional `Idempotency-Key` (in-memory TTL), offline JSON Product Capability adapter with fault handling, `structlog` JSON logs, lightweight OpenTelemetry tracing.
- **Out of scope**: Real network calls, shipping prices/ETAs/carriers, databases/Redis, auth, country-specific shipping rules (only ISO alpha-2 validation of `destinationCountry`).

## 2. Functional Requirements

| ID        | Area               | Requirement                                                                                                                                                                                                                                                 |
| --------- | ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **FR-1**  | Endpoint           | `POST /v1/fulfillment/options` accepts `{market, destinationCountry, items}`; reject unknown fields (`422`).                                                                                                                                                |
| **FR-2**  | Validation         | `market`: 1..32 trimmed chars (`^\S(.*\S)?$`), uppercased. `destinationCountry`: `^[A-Za-z]{2}$`, uppercased. `items`: 1..100 entries, `productId` 1..64 trimmed chars, `quantity` strict int `1..10000`.                                                   |
| **FR-3**  | Aggregation        | Sum quantities for duplicate `productId` entries and query Product Capability API once per unique ID.                                                                                                                                                       |
| **FR-4**  | Lookup             | Fetch `{productId, available, expressEligible, lockerEligible, shippingClass}` (`STANDARD` | `BULKY`) for all unique IDs.                                                                                                                                   |
| **FR-5**  | Unknown SKU        | Missing `productId` -> `422 Unprocessable Entity` (`PRODUCT_NOT_FOUND`) listing missing IDs.                                                                                                                                                                |
| **FR-6**  | Dependency Failure | Fail closed on timeout, technical error, or invalid payload -> `503 Service Unavailable` (`DEPENDENCY_TIMEOUT`, `DEPENDENCY_ERROR`, `DEPENDENCY_INVALID_RESPONSE`) with `correlationId` (see `ADR-1`).                                                      |
| **FR-7**  | Availability Gate  | If any product has `available = false` -> `200 OK`, `processable: false`, `availableMethods: []`, all 3 methods unavailable with `PRODUCT_UNAVAILABLE` and affected `productIds`.                                                                           |
| **FR-8**  | `STANDARD`         | Available whenever all products have `available = true`.                                                                                                                                                                                                    |
| **FR-9**  | `EXPRESS`          | Available if all products are available, `market` is `ALPHA` or `BETA`, and all products have `expressEligible = true`; else report all violated reasons (`MARKET_NOT_ELIGIBLE`, `PRODUCT_NOT_EXPRESS_ELIGIBLE`).                                           |
| **FR-10** | `LOCKER`           | Available if all products are available, all have `lockerEligible = true`, none is `BULKY`, and total cart quantity `<= 4`; else report all violated reasons (`PRODUCT_NOT_LOCKER_ELIGIBLE`, `BULKY_PRODUCT_IN_CART`, `LOCKER_ITEM_LIMIT_EXCEEDED`).        |
| **FR-11** | Ordering           | Deterministic order: methods as `STANDARD`, `EXPRESS`, `LOCKER`; `productIds` sorted ascending.                                                                                                                                                             |
| **FR-12** | Correlation ID     | Accept optional `X-Correlation-ID` (`^[A-Za-z0-9._-]{1,128}$`), else generate UUIDv4; echo in response header and JSON `correlationId` for all responses.                                                                                                   |
| **FR-13** | Idempotency        | Optional `Idempotency-Key` (`^\S{1,128}$`) caches `200 OK` by normalized payload hash (in-memory TTL 300s): exact replay returns `200` + `Idempotent-Replayed: true`; payload mismatch returns `409` (`IDEMPOTENCY_KEY_CONFLICT`); never cache `4xx`/`5xx`. |

## 3. Non-Functional Requirements

| ID | Constraint |
| --- | --- |
| **NFR-1** | Keep `domain.py` free of FastAPI/Starlette/Pydantic/HTTP imports; isolate external lookups behind a `Protocol`. |
| **NFR-2** | Python 3.11+ (pinned 3.12), `mypy --strict`, `ruff` (security `S` rules + McCabe complexity `<= 10`). |
| **NFR-3** | Fully offline test suite (zero network calls) with `>= 90%` branch coverage across `src/`. |
| **NFR-4** | JSON logs via `structlog` (`correlation_id`, method, path, status, latency) and optional OpenTelemetry spans (`OTEL_EXPORTER=none\|console`). |
| **NFR-5** | `openapi.yaml` passes OpenAPI 3.1 validation and matches live responses. |
| **NFR-6** | Prevent log injection via `X-Correlation-ID`, never leak stack traces in HTTP errors, run container as non-root user. |

## 4. Scenarios

| ID | Case | Expected Outcome |
| --- | --- | --- |
| **SC-1** | `ALPHA`, `DE`, 2 eligible `STANDARD` items, total qty 4 | `200`, `processable=true`, `available=[STANDARD, EXPRESS, LOCKER]`, `unavailable=[]` |
| **SC-2** | `GAMMA`, qty 5, `BULKY` + non-locker + non-express items | `200`, `available=[STANDARD]`, `EXPRESS` (`MARKET_NOT_ELIGIBLE`, `PRODUCT_NOT_EXPRESS_ELIGIBLE`), `LOCKER` (`PRODUCT_NOT_LOCKER_ELIGIBLE`, `BULKY_PRODUCT_IN_CART`, `LOCKER_ITEM_LIMIT_EXCEEDED`) |
| **SC-3** | `BETA`, all express-eligible, 1 non-locker item | `200`, `available=[STANDARD, EXPRESS]`, `LOCKER` (`PRODUCT_NOT_LOCKER_ELIGIBLE`) |
| **SC-4** | Any item has `available=false` | `200`, `processable=false`, `available=[]`, all 3 methods have `PRODUCT_UNAVAILABLE` |
| **SC-5** | Locker qty boundary: total 4 vs 5 | Qty 4 allows `LOCKER`; qty 5 denies with `LOCKER_ITEM_LIMIT_EXCEEDED` |
| **SC-6** | Duplicate `productId` lines (`3 + 2`) | Aggregated to qty 5 (`LOCKER` denied); upstream queried once per unique ID |
| **SC-7** | Single `BULKY` item (`qty=1`, `lockerEligible=true`) | `LOCKER` denied with `BULKY_PRODUCT_IN_CART` |
| **SC-8** | Unknown `productId` (`P-999`) | `422` `PRODUCT_NOT_FOUND` listing `P-999` |
| **SC-9** | Valid vs missing/invalid `X-Correlation-ID` | Valid echoed in header & body; invalid/missing replaced with UUIDv4 |
| **SC-10** | `Idempotency-Key` replay & payload conflict | Replay returns cached `200` + `Idempotent-Replayed: true`; different payload returns `409` |
| **SC-11** | Product Capability timeout | `503` `DEPENDENCY_TIMEOUT`, includes `correlationId`, not cached |
| **SC-12** | Product Capability technical error | `503` `DEPENDENCY_ERROR`, includes `correlationId` |
| **SC-13** | Product Capability malformed/invalid payload | `503` `DEPENDENCY_INVALID_RESPONSE`, includes `correlationId` |
| **SC-14** | Empty `items`, `qty <= 0`, bad country, extra field, bad JSON | `422` `VALIDATION_ERROR`, includes `correlationId` |

## 5. API Contract & Acceptance Criteria

Formal HTTP contract: [`openapi.yaml`](openapi.yaml) (OpenAPI 3.1.0).

- **AC-1**: Automated unit, integration, API, and contract tests cover `FR-1..FR-13` and `SC-1..SC-14`.
- **AC-2**: `openapi.yaml` passes `openapi-spec-validator` and matches live FastAPI responses.
- **AC-3**: `domain.py` has zero HTTP/framework imports and ~100% branch coverage; overall `src/` coverage `>= 90%`.
- **AC-4**: `make ci` (`ruff`, `mypy --strict`, `openapi-spec-validator`, `pytest --cov`) passes offline locally and in CI.
- **AC-5**: Requests emit JSON logs with `correlation_id` and record OpenTelemetry spans when tracing is enabled.
- **AC-6**: Multi-stage `Dockerfile` builds cleanly; `README.md`, `SPEC.md`, `ADR.md`, and `AI_USAGE.md` are complete.

## 6. Key Assumptions

1. **Fail-closed on upstream failure (**`ADR-1`**)**: Return `503` rather than degraded `200` to avoid promising unavailable or illegal shipping methods.
2. **Locker item limit = sum of quantities**: Physical locker capacity depends on total item count, not distinct SKUs; duplicate `productId` lines are summed.
3. **Business outcome vs client error**: `available = false` returns `200` (`processable: false`); unknown `productId` returns `422` (`PRODUCT_NOT_FOUND`).
4. **Markets & countries**: Only `ALPHA` and `BETA` support `EXPRESS` (other valid markets are accepted without `EXPRESS`); `destinationCountry` is validated and passed to domain for future country rules.
5. **Single-process idempotency (**`ADR-4`**)**: In-memory TTL store avoids a DB/Redis dependency; production multi-replica scaling swaps in Redis/DB.
