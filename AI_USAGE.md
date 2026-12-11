# AI Usage Log (`AI_USAGE.md`)

> Concise log of AI tooling, development workflow, verification discipline, rejected suggestions, and data security practices.

## Tooling
- **Cursor**: Plan mode for methodology design; Agent mode for phased SDD/TDD implementation with human gates; isolated clean-context subagents for adversarial reviews; **Ponytail** skills (`/ponytail`, `/ponytail-audit`) for whole-repo auditing and trimming over-engineering.

## Workflow & Verification by Stage
- **Phase 0 (Bootstrap)**: Scaffolded `uv`, `Makefile`, `AGENTS.md`, `.pre-commit-config.yaml`, and GitHub Actions CI. Verified local/CI parity with `make ci`.
- **Phase 1 (Specs & ADRs)**: Used AI to surface brief ambiguities before coding, then wrote `SPEC.md`, `openapi.yaml`, and `ADR.md` from human decisions. Validated contract with `openapi-spec-validator`.
- **Phase 2 (Domain TDD)**: Split Red (19 failing `NotImplementedError` unit tests traced to `FR-*`/`SC-*`) and Green (`tests/` frozen, verified via `git diff --stat tests/`) with a fresh-context review -> 100% branch coverage on domain logic.
- **Phase 3 (Adapter TDD)**: Built offline JSON Product Capability adapter + deterministic `FaultMode` via Red (16 expected failures) -> Green (`tests/` frozen) -> clean-context review -> 100% branch coverage.
- **Phase 4 (API & Extras TDD)**: Built FastAPI endpoint, OpenAPI JSON Schema contract tests, `X-Correlation-ID`, `Idempotency-Key`, `structlog`, and OTel via Red (24 failing tests) -> Green -> clean-context review. Review caught 3 real bugs (stale replay `correlationId`, missing `format_exc_info` in `structlog`, unaggregated item hash), all fixed and re-verified.
- **Phase 5 (Docker, Final Audit & Ponytail Trimming)**:
  - Added multi-stage non-root `Dockerfile`, CI container smoke test, and `README.md`. A clean-context audit caught a `Dockerfile` `uv` version mismatch (`0.6.14` vs `0.13.13` lockfile `revision = 5`), `/openapi.json` route metadata drift, and uncaught `UnicodeDecodeError` on corrupt catalog bytes—all fixed.
  - Ran **`/ponytail-audit`** and **`/ponytail`** to review the whole repository for over-engineering and production gaps: flattened `src/fulfillment_options/` from **13 files (1,104 lines)** down to **5 flat modules (870 lines)**, replaced hand-rolled JSON validation with Pydantic `TypeAdapter`, cached the parsed catalog, merged 3 duplicate `503` handlers into 1, fixed broken-JSON byte-offset error fields, switched `uvicorn` to `--factory`, added tests for LRU eviction / replay `correlationId` / malformed JSON, and trimmed `SPEC.md` and `openapi.yaml` for human readability.
  - Verified with `make ci` (65 passed, **99.54% branch coverage**), `uv build --wheel`, and live `uvicorn --factory` smoke tests.

## Rejected Suggestions
- **Degraded `200 OK` on dependency failure**: Rejected during Phase 1 in favor of fail-closed `503` (`ADR-1`) so checkout never promises unavailable or illegal delivery options.
- **Returning `422` for `available = false` or rejecting duplicate cart lines**: Rejected in favor of `200` (`processable: false` + `PRODUCT_UNAVAILABLE`) and automatic quantity aggregation.
- **Splitting `api.py` into separate `app` / `errors` / `views` files**: Evaluated with `/ponytail` and rejected—for a single endpoint, splitting shared error/correlation helpers across tiny files adds indirection without reducing complexity.

## Data Security
- Zero employer code, production data, customer data, tokens, or proprietary documents were shared with AI tools.
- `.gitignore` and `.dockerignore` keep `.env*`, keys, certificates, and scratch files out of Git and Docker contexts.
