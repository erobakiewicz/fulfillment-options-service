# AI Usage Log (`AI_USAGE.md`)

> Living log updated at every phase gate to document tooling, prompts, verification, rejected suggestions, and data security practices.

## Tooling
- **IDE / Agent**: Cursor (Plan mode for methodology design; Agent mode for phased execution with human review gates).

## Development Stages Using AI
- **Phase 0 (Bootstrap & Guardrails)**: Generated repository scaffolding (`pyproject.toml`, `Makefile`, `AGENTS.md`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`).
- *(Subsequent phases will be logged as each phase gate completes.)*

## Key Prompts (Summary)
- **Workflow Planning**: Asked AI to design a phased Spec-Driven Development + strict TDD workflow with local/CI parity and explicit validation against AI test-gaming, before planning or writing application code.
- **Phase 0 Bootstrap**: Instructed AI to initialize a standalone repository with `uv`, strict `mypy`, `ruff` (with complexity cap), `pytest` branch coverage, `AGENTS.md`, and GitHub Actions CI, then stop at the Phase 0 gate.

## Verification
- **Phase 0**: Executed `uv sync` to lock dependencies (`uv.lock`) and ran `make ci` locally (`ruff format --check`, `ruff check`, `mypy --strict`, contract check hook, `pytest --cov`). Confirmed zero errors and 100% local/CI command parity.

## Rejected Suggestions
- *(To be recorded at each phase gate whenever an AI suggestion is deliberately declined.)*

## Data Security
- No employer code, production data, customer data, tokens, or proprietary documentation were shared with AI tools.
- Added `.gitignore` in Phase 0 to keep `.env*`, keys, and certificates out of Git; `.cursorignore` can also be added manually by the developer to block local secret files from IDE AI context.
