# AI Agent Guidelines (`AGENTS.md`)

This file defines non-negotiable engineering and workflow constraints for any AI coding tool working in this repository.

## 1. Spec-Driven Development
- `SPEC.md`, `openapi.yaml`, and `ADR.md` are the source of truth once approved in Phase 1.
- Do not invent undocumented behavior; if a requirement is ambiguous, surface it to the human before coding.
- Reference requirement/scenario IDs (`FR-*`, `SC-*`, `AC-*`) in test docstrings or names for traceability.

## 2. Strict TDD Rules
- **Red phase**: Write or update files under `tests/` only. Do not implement production code under `src/` in the same step. Confirm tests fail for the expected behavioral reason.
- **Green phase**: Edit files under `src/` only. Never weaken assertions or edit `tests/` to make failing tests pass unless explicitly instructed by the human.
- **Refactor phase**: Keep behavior unchanged and re-run `make ci`.

## 3. Architecture & Python Standards
- Python 3.11+ (project pins 3.12), strict static typing (`mypy --strict`), and `ruff` linting with McCabe complexity <= 10.
- Keep layers cleanly separated:
  - `src/fulfillment_options/domain/`: Pure Python business logic, domain models, and `Protocol` interfaces. **Zero** imports from `fastapi`, `starlette`, or HTTP transport packages.
  - `src/fulfillment_options/adapters/`: External integration adapters (fake/JSON Product Capability client, in-memory idempotency store).
  - `src/fulfillment_options/api/`: Thin FastAPI routers, request/response schemas, middleware, and error mapping.
- Prefer simple, readable, cohesive modules over unnecessary abstraction layers.

## 4. Security & External Calls
- Never make real outbound network calls in application code or tests.
- Never include secrets, tokens, or proprietary employer/customer data anywhere in the repository or prompts.

## 5. Verification Before Handing Back Control
- Always run `make ci` (lint, typecheck, contract validation, pytest with branch coverage) and report actual output before completing a phase.
