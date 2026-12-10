.PHONY: help install lint format typecheck contract test ci

help:
	@echo "Available targets:"
	@echo "  make install    - Sync environment from uv.lock"
	@echo "  make lint       - Run ruff format check and linter"
	@echo "  make format     - Auto-format and fix lint issues with ruff"
	@echo "  make typecheck  - Run strict mypy checks on src and tests"
	@echo "  make contract   - Validate openapi.yaml specification"
	@echo "  make test       - Run pytest with branch coverage gate"
	@echo "  make ci         - Run full CI verification suite locally"

install:
	uv sync

lint:
	uv run ruff format --check .
	uv run ruff check .

format:
	uv run ruff format .
	uv run ruff check --fix .

typecheck:
	uv run mypy src tests

contract:
	@if [ -f openapi.yaml ]; then \
		uv run openapi-spec-validator openapi.yaml; \
	else \
		echo "openapi.yaml not created yet (scheduled for Phase 1) - skipping contract validation."; \
	fi

test:
	uv run pytest --cov

ci: lint typecheck contract test
