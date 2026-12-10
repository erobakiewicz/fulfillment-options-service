# Fulfillment Options Service — Specification (`SPEC.md`)

## 1. Purpose

The Fulfillment Options Service determines which order fulfillment methods (`STANDARD`, `EXPRESS`, `LOCKER`) are available for a customer's shopping cart on a multi-market sales platform. For every unavailable method, the service explains why it cannot be used so upstream checkout experiences can guide the customer transparently.

## 2. Scope

### In Scope
- HTTP endpoint `POST /v1/fulfillment/options` returning, for a given order, both the list of available delivery methods (if any) and the list of unavailable delivery methods with reasons why each is not available (if any).
- Business rule evaluation across the supported delivery methods (`STANDARD`, `EXPRESS`, `LOCKER`), including product availability gating and structured unavailability reasons.
- Input validation, duplicate cart item aggregation, and consistent error responses.
- Request/response correlation via `X-Correlation-ID` header and `correlationId` body field.
- Integration with a simulated (JSON/fake) Product Capability API behind a clean interface, including handling of timeouts, technical errors, and invalid upstream payloads.
- Optional idempotency handling via `Idempotency-Key` header (in-memory TTL store).
- Structured JSON logging (`structlog`) and lightweight OpenTelemetry tracing.

### Out of Scope
- Real external HTTP calls or internet connectivity.
- Shipping cost calculation, carrier selection, delivery ETA estimation, or stock reservation.
- Persistent databases, distributed caches (Redis), message brokers, authentication/OAuth, or Kubernetes manifests.
- Country-specific shipping restriction rules beyond validating `destinationCountry` (no country rules are defined in the current brief; designed to extend cleanly).

---

## 3. Functional Requirements

### Input & Normalization
- **FR-1 (Endpoint & Payload)**: Expose `POST /v1/fulfillment/options` accepting JSON with `market` (non-empty string), `destinationCountry` (ISO 3166-1 alpha-2 country code), and `items` (non-empty list of `{productId, quantity}`). Unknown top-level or item fields MUST be rejected (`422`).
- **FR-2 (Input Validation)**:
  - `market`: required, 1..32 chars, no leading/trailing whitespace (`^\S(.*\S)?$`); normalized to uppercase.
  - `destinationCountry`: required, 2-letter alphabetic code (`^[A-Za-z]{2}$`, untrimmed values rejected); normalized to uppercase (`^[A-Z]{2}$`).
  - `items`: required, 1 to 100 entries; each `productId` must be 1..64 chars with no leading/trailing whitespace (`^\S(.*\S)?$`); each `quantity` must be an integer between `1` and `10000`.
- **FR-3 (Duplicate Product Aggregation)**: If `items` contains multiple entries with the same `productId`, the service MUST aggregate (sum) their quantities before evaluating business rules and query the Product Capability API at most once per unique `productId`.

### Product Capability Lookup & Error Handling
- **FR-4 (Product Capability Retrieval)**: For all unique `productId` values in the cart, fetch capability records containing `productId`, `available`, `expressEligible`, `lockerEligible`, and `shippingClass` (`STANDARD` or `BULKY`).
- **FR-5 (Unknown Product)**: If one or more requested `productId` values do not exist in the Product Capability API, return HTTP `422 Unprocessable Entity` with error code `PRODUCT_NOT_FOUND` listing the missing product IDs.
- **FR-6 (Dependency Failure — Fail-Closed Strategy)**: If the Product Capability API times out, returns a technical error, or returns a malformed/invalid payload, the service MUST fail closed and return HTTP `503 Service Unavailable` with a consistent error body containing `correlationId` and a specific error code (`DEPENDENCY_TIMEOUT`, `DEPENDENCY_ERROR`, or `DEPENDENCY_INVALID_RESPONSE`).

### Fulfillment Business Rules
The service evaluates the fixed set of delivery methods — **`STANDARD`**, **`EXPRESS`**, and **`LOCKER`** — and returns a `200 OK` response partitioning all three into `availableMethods` (empty if none are eligible) and `unavailableMethods` (empty if all are eligible, otherwise listing each ineligible method with all reasons why it is unavailable):

- **FR-7 (Product Availability Gate)**: If at least one product in the cart has `available = false`:
  - Return HTTP `200 OK` with `processable = false` and `availableMethods = []`.
  - List all three delivery methods (`STANDARD`, `EXPRESS`, `LOCKER`) in `unavailableMethods`, each with reason code `PRODUCT_UNAVAILABLE` and the affected unavailable `productIds`.
- **FR-8 (STANDARD Delivery Method)**: When all products have `available = true`, `STANDARD` MUST be included in `availableMethods`.
- **FR-9 (EXPRESS Delivery Method)**: When all products have `available = true`, `EXPRESS` is included in `availableMethods` if and only if:
  - `market` is `"ALPHA"` or `"BETA"`, AND
  - every product in the cart has `expressEligible = true`.
  - Otherwise, `EXPRESS` MUST appear in `unavailableMethods` with **all** violated reasons: `MARKET_NOT_ELIGIBLE` and/or `PRODUCT_NOT_EXPRESS_ELIGIBLE` (with ineligible `productIds`).
- **FR-10 (LOCKER Delivery Method)**: When all products have `available = true`, `LOCKER` is included in `availableMethods` if and only if:
  - every product in the cart has `lockerEligible = true`, AND
  - no product has `shippingClass = "BULKY"`, AND
  - the total number of items in the cart (sum of `quantity` across all lines) is `<= 4`.
  - Otherwise, `LOCKER` MUST appear in `unavailableMethods` with **all** violated reasons: `PRODUCT_NOT_LOCKER_ELIGIBLE`, `BULKY_PRODUCT_IN_CART`, and/or `LOCKER_ITEM_LIMIT_EXCEEDED`.
- **FR-11 (Deterministic Ordering)**: `availableMethods`, `unavailableMethods`, reason lists, and `productIds` arrays MUST be returned in deterministic canonical order (`STANDARD`, `EXPRESS`, `LOCKER`; `productIds` sorted ascending).

### Cross-Cutting Functional Requirements
- **FR-12 (Correlation ID)**: Accept optional `X-Correlation-ID` header (validated safe ASCII `^[A-Za-z0-9._-]{1,128}$`). If absent or invalid, generate a UUIDv4. Echo the effective correlation ID in the `X-Correlation-ID` response header and `correlationId` field of every JSON response (both `200` and error responses).
- **FR-13 (Idempotency Key)**: Accept optional `Idempotency-Key` header (1..128 non-whitespace chars, `^\S+$`). For `200 OK` responses, cache the response keyed by `idempotencyKey`, storing `normalizedRequestHash` and the `200 OK` response in an in-memory TTL store (default 300s):
  - Replay with the same key and identical normalized request returns the cached `200 OK` response with header `Idempotent-Replayed: true`.
  - Reuse of the same key with a different request payload returns `409 Conflict` (`IDEMPOTENCY_KEY_CONFLICT`).
  - `4xx` and `5xx` responses MUST NOT be cached.

---

## 4. Non-Functional Requirements

- **NFR-1 (Architecture & Separation of Concerns)**: Keep domain logic (`domain/`) completely independent of FastAPI/Starlette/HTTP transport. Hide external integrations behind Python `Protocol` interfaces.
- **NFR-2 (Type Safety & Code Quality)**: Python 3.11+ (pinned 3.12), `mypy --strict`, `ruff` linting with security checks and cyclomatic complexity `<= 10`.
- **NFR-3 (Testability & Coverage)**: Fully offline test suite (zero network calls) with >= 90% branch coverage across `src/`.
- **NFR-4 (Observability)**: Emit structured JSON logs (`structlog`) including `correlation_id`, HTTP method, path, status code, and latency. Provide lightweight OpenTelemetry instrumentation (configurable exporter, disabled/in-memory in tests).
- **NFR-5 (Contract Conformance)**: `openapi.yaml` MUST pass OpenAPI 3.1 validation and remain consistent with live application behavior.
- **NFR-6 (Security & Hygiene)**: Reject malformed headers safely (prevent log injection via `X-Correlation-ID`), never leak internal stack traces in HTTP error responses, and run container image as a non-root user.

---

## 5. Scenarios

### Happy Path
- **SC-1 (All Methods Available)**: `market="ALPHA"`, `destinationCountry="DE"`, 2 products with total quantity 4, both `available=true`, `expressEligible=true`, `lockerEligible=true`, `shippingClass="STANDARD"`. Result: `200 OK`, `processable=true`, `availableMethods=["STANDARD", "EXPRESS", "LOCKER"]`, `unavailableMethods=[]`.
- **SC-2 (Partial Availability — Multiple Reasons)**: `market="GAMMA"`, total quantity 5, one product has `lockerEligible=false` and `shippingClass="BULKY"`, another has `expressEligible=false`. Result: `200 OK`, `processable=true`, `availableMethods=["STANDARD"]`, `EXPRESS` unavailable with `MARKET_NOT_ELIGIBLE` + `PRODUCT_NOT_EXPRESS_ELIGIBLE`, `LOCKER` unavailable with `PRODUCT_NOT_LOCKER_ELIGIBLE` + `BULKY_PRODUCT_IN_CART` + `LOCKER_ITEM_LIMIT_EXCEEDED`.
- **SC-3 (BETA Market Express)**: `market="BETA"`, all products `expressEligible=true`, one product `lockerEligible=false`. Result: `200 OK`, `availableMethods=["STANDARD", "EXPRESS"]`, `LOCKER` unavailable with `PRODUCT_NOT_LOCKER_ELIGIBLE`.

### Edge Cases
- **SC-4 (Unavailable Product Gates Cart)**: Cart contains 2 products, one has `available=false`. Result: `200 OK`, `processable=false`, `availableMethods=[]`, all 3 methods listed under `unavailableMethods` with `PRODUCT_UNAVAILABLE` referencing the unavailable `productId`.
- **SC-5 (Locker Quantity Boundary = 4 vs 5)**: Cart with total quantity 4 (e.g., `2 + 2`) allows `LOCKER`; cart with total quantity 5 (e.g., `3 + 2`) denies `LOCKER` with `LOCKER_ITEM_LIMIT_EXCEEDED`.
- **SC-6 (Duplicate `productId` Aggregation)**: Cart contains `[{"productId": "P-100", "quantity": 3}, {"productId": "P-100", "quantity": 2}]`. Aggregated total quantity is 5 -> `LOCKER` denied with `LOCKER_ITEM_LIMIT_EXCEEDED`, and Product Capability API is queried once for `P-100`.
- **SC-7 (BULKY Item Under Quantity Limit)**: Single item (`quantity=1`), `lockerEligible=true`, `shippingClass="BULKY"`. Result: `LOCKER` denied with `BULKY_PRODUCT_IN_CART`.
- **SC-8 (Unknown Product ID)**: Cart references `P-999` absent from Product Capability API. Result: `422 Unprocessable Entity`, `error.code="PRODUCT_NOT_FOUND"`, details include `P-999`.
- **SC-9 (Correlation ID Propagation & Generation)**: Valid `X-Correlation-ID` header is echoed in response header and body; missing or invalid header generates a fresh UUIDv4.
- **SC-10 (Idempotency Replay & Conflict)**: Repeating the same request with the same `Idempotency-Key` returns cached `200` with `Idempotent-Replayed: true`; sending a different payload with the same key returns `409 Conflict` (`IDEMPOTENCY_KEY_CONFLICT`).

### Integration Errors
- **SC-11 (Dependency Timeout)**: Product Capability API times out -> `503 Service Unavailable`, `error.code="DEPENDENCY_TIMEOUT"`, includes `correlationId`, not cached by idempotency store.
- **SC-12 (Dependency Technical Error)**: Product Capability API raises technical/5xx failure -> `503 Service Unavailable`, `error.code="DEPENDENCY_ERROR"`, includes `correlationId`.
- **SC-13 (Dependency Invalid Payload)**: Product Capability API returns malformed JSON or missing/wrong-typed fields (e.g., unknown `shippingClass` or non-boolean `available`) -> `503 Service Unavailable`, `error.code="DEPENDENCY_INVALID_RESPONSE"`, includes `correlationId`.

### Invalid Input Data
- **SC-14 (Empty Cart / Invalid Quantity / Bad Country / Extra Fields)**: Empty `items: []`, `quantity: 0`, `quantity: -1`, `destinationCountry: "DEU"`, empty `market`, or unexpected extra field -> `422 Unprocessable Entity`, `error.code="VALIDATION_ERROR"`, includes `correlationId`.

---

## 6. API Contract

The formal HTTP contract is defined in [`openapi.yaml`](openapi.yaml) (OpenAPI 3.1.0).

---

## 7. Acceptance Criteria

- **AC-1**: All functional requirements (`FR-1` through `FR-13`) and scenarios (`SC-1` through `SC-14`) are covered by automated unit, integration, API, and contract tests.
- **AC-2**: `openapi.yaml` passes `openapi-spec-validator` and matches live FastAPI endpoint responses.
- **AC-3**: Domain layer contains zero imports from FastAPI/Starlette and achieves near-100% branch coverage; overall `src/` branch coverage is >= 90%.
- **AC-4**: `make ci` (`ruff format --check`, `ruff check`, `mypy --strict`, `openapi-spec-validator`, `pytest --cov`) passes both locally and in GitHub Actions with zero real network calls.
- **AC-5**: Every HTTP request emits structured JSON logs with `correlation_id` and records an OpenTelemetry span when tracing is enabled.
- **AC-6**: Repository builds cleanly via multi-stage `Dockerfile` and includes complete `README.md`, `SPEC.md`, `ADR.md`, and `AI_USAGE.md`.

---

## 8. Assumptions

1. **Fail-Closed on Dependency Failure (Section 4)**: We intentionally choose fail-closed `503 Service Unavailable` over partial/degraded `200` responses because returning fulfillment options without verified product capabilities risks promising unavailable items or illegal shipping methods (e.g., `LOCKER` for `BULKY` goods). Full trade-off analysis is in `ADR.md` (ADR-1).
2. **"Total number of items" = Sum of Quantities**: For `LOCKER` (`<= 4`), we sum `item.quantity` across the cart rather than counting distinct SKUs, because locker physical capacity depends on item count, not distinct catalog entries.
3. **Duplicate `productId` Entries**: Aggregated by summing quantities rather than rejected, making the endpoint resilient to un-merged cart line items from upstream clients.
4. **Unavailable Product Response Code**: Returning `200 OK` with `processable: false` and `PRODUCT_UNAVAILABLE` reasons treats stock unavailability as a normal business evaluation result rather than a client syntax error (`422`) or server failure (`5xx`).
5. **Unknown `productId` Response Code**: Returning `422 Unprocessable Entity` (`PRODUCT_NOT_FOUND`) distinguishes an invalid client SKU reference from an upstream infrastructure outage (`503`).
6. **`destinationCountry` Role**: Validated as ISO 3166-1 alpha-2 and propagated to the domain request object so country-specific fulfillment rules can be added later without breaking the API contract.
7. **Market Eligibility**: Only `ALPHA` and `BETA` support `EXPRESS`; any other valid market string (e.g., `GAMMA`) is accepted as a valid market where `EXPRESS` is ineligible (`MARKET_NOT_ELIGIBLE`).
8. **Idempotency Storage**: Implemented with an in-memory TTL store to avoid introducing a database/Redis dependency per Section 13; single-process limitation and production Redis migration path are documented in `ADR.md` and `README.md`.
