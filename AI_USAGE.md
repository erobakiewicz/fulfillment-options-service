# AI Usage Log (`AI_USAGE.md`)

> Living log updated at every phase gate to document tooling, prompts, verification, rejected suggestions, and data security practices.

## Tooling
- **IDE / Agent**: Cursor (Plan mode for methodology design; Agent mode for phased execution with human review gates).

## Development Stages Using AI
- **Phase 0 (Bootstrap & Guardrails)**: Generated repository scaffolding (`pyproject.toml`, `Makefile`, `AGENTS.md`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`).
- **Phase 1 (Requirements Analysis & Spec-Driven Design)**: Used AI as an adversarial requirements analyst to enumerate ambiguities in the brief, then drafted `SPEC.md`, `openapi.yaml`, and `ADR.md` strictly from human-approved decisions prior to writing any application code.
- **Phase 2 (Pure Domain Logic via Strict TDD + Fresh-Context Review)**: Split Red and Green into separate commits/gates—AI wrote failing domain unit tests traced to `FR-*`/`SC-*` first (19 failures with `NotImplementedError`), then implemented `src/fulfillment_options/domain/service.py` with `tests/` frozen, followed by an independent fresh-context AI review subagent against `SPEC.md` and `AGENTS.md`.
- **Phase 3 (Product Capability Adapter & Fault Simulation via TDD + Fresh-Context Review)**: Generated bundled JSON product catalog and 17 integration tests covering normal lookup, missing SKUs, deterministic `FaultMode` errors, latency timeouts, and invalid upstream schemas at GateRed (16 expected `NotImplementedError` failures), then implemented `src/fulfillment_options/adapters/product_capability.py` with `tests/` frozen, followed by an independent fresh-context AI review.
- **Phase 4 (HTTP API, Contract Validation, Idempotency & Observability via TDD + Fresh-Context Review)**: Wrote 24 failing API & OpenAPI schema-conformance tests first (GateRed), then implemented thin FastAPI routes, Pydantic v2 DTOs, consistent error handlers, `InMemoryIdempotencyStore`, `structlog` JSON logging, and lightweight OpenTelemetry tracing (`tests/` untouched), followed by a clean-context AI review.
- *(Subsequent phases will be logged as each phase gate completes.)*

## Key Prompts (Summary)
- **Workflow Planning**: Asked AI to design a phased Spec-Driven Development + strict TDD workflow with local/CI parity and explicit validation against AI test-gaming, before planning or writing application code.
- **Phase 0 Bootstrap**: Instructed AI to initialize a standalone repository with `uv`, strict `mypy`, `ruff` (with complexity cap), `pytest` branch coverage, `AGENTS.md`, and GitHub Actions CI, then stop at the Phase 0 gate.
- **Phase 1 Spec & ADRs**: Directed AI to surface open ambiguities (dependency failure strategy, `available=false` HTTP status, `LOCKER` quantity semantics & duplicate items, unknown `productId`), captured human architectural decisions, and generated traceable `SPEC.md` (`FR-*`/`SC-*`/`AC-*`), OpenAPI 3.1 `openapi.yaml`, and `ADR.md`.
- **Phase 2 Domain TDD (Red -> Green -> Review)**: First generated domain contracts + `NotImplementedError` stub and 20 unit tests (`tests/unit/test_fulfillment_service.py`) and paused at GateRed; after human sign-off, implemented only `src/fulfillment_options/domain/service.py` without modifying `tests/`, then ran a clean-context review subagent to audit spec compliance, boundary isolation, and test gaps.
- **Phase 3 Adapter TDD (Red -> Green -> Review)**: Created `product_catalog.json`, `JsonProductCapabilityClient` stub, and 17 integration tests (`tests/integration/test_product_capability_adapter.py`) at GateRed; after human sign-off, implemented `src/fulfillment_options/adapters/product_capability.py` with strict boolean/schema parsing, `asyncio.wait_for` timeout handling, and zero network libraries, then ran a clean-context review subagent.
- **Phase 4 HTTP API & Extras TDD (Red -> Green -> Review)**: Created `IdempotencyStore` port, FastAPI stub, and 24 API/OpenAPI-contract/observability tests at GateRed; after sign-off, implemented `api/app.py`, `api/schemas.py`, `api/observability.py`, and `adapters/idempotency.py` with `tests/` frozen, then ran a clean-context review subagent and fixed its real catches (replay `correlationId` parity, `structlog.processors.format_exc_info`, FR-3 item normalization in `canonical_hash`).

## Verification
- **Phase 0**: Executed `uv sync` to lock dependencies (`uv.lock`) and ran `make ci` locally (`ruff format --check`, `ruff check`, `mypy --strict`, contract check hook, `pytest --cov`). Confirmed zero errors and 100% local/CI command parity.
- **Phase 1**: Validated `openapi.yaml` via `make contract` (`openapi-spec-validator`) and verified `make ci` remains green before any `src/` implementation begins; manually reviewed `SPEC.md` and `ADR.md` against every section of the assignment brief.
- **Phase 2**: Verified 19 expected `NotImplementedError` failures at GateRed before writing business logic; after Green, verified `git diff --stat tests/` was empty, ran `make ci` (21 tests passed, 100.00% statement and branch coverage across `domain/`), and reviewed findings from a clean-context AI code reviewer.
- **Phase 3**: Verified 16 expected `NotImplementedError` failures at GateRed; after Green, verified `git diff --stat tests/` was empty, ran `make ci` (38 tests passed, 100.00% statement and branch coverage across `domain/` and `adapters/`), and audited fail-closed edge cases with a fresh-context AI reviewer.
- **Phase 4**: Verified 24 expected Red failures at GateRed; after Green, verified `make ci` (62 tests passed, 98.8% statement and branch coverage, live `200`/`409`/`422`/`503` responses validated against `openapi.yaml` JSON schemas via `jsonschema`); clean-context AI review caught 3 real defects (stale `correlationId` in replay body, missing `format_exc_info` in `structlog`, unaggregated item hash), all fixed and re-verified under `make ci`.

## Rejected Suggestions
- **Phase 1 — Degraded/Partial `200 OK` on Product Capability Failure**: Considered during ambiguity analysis as an alternative for Section 4, but deliberately rejected in favor of fail-closed `503 Service Unavailable` (documented in ADR-1) to avoid promising unavailable items or illegal shipping methods (e.g., `LOCKER` for `BULKY` goods).
- **Phase 1 — Returning `422` for `available = false` or Rejecting Duplicate Cart Lines**: Rejected in favor of `200 OK` with `processable: false` + `PRODUCT_UNAVAILABLE` reasons (treating stock unavailability as a domain outcome) and automatic quantity aggregation for duplicate `productId` lines.

## Data Security
- No employer code, production data, customer data, tokens, or proprietary documentation were shared with AI tools.
- Added `.gitignore` in Phase 0 to keep `.env*`, keys, and certificates out of Git; `.cursorignore` can also be added manually by the developer to block local secret files from IDE AI context.
