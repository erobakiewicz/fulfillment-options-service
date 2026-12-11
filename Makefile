.PHONY: help install run lint format typecheck contract test ci docker-build docker-run

help:
	@echo "Available targets:"
	@echo "  make install      - Sync environment from uv.lock"
	@echo "  make run          - Start local development server on port 8000"
	@echo "  make lint         - Run ruff format check and linter"
	@echo "  make format       - Auto-format and fix lint issues with ruff"
	@echo "  make typecheck    - Run strict mypy checks on src and tests"
	@echo "  make contract     - Validate openapi.yaml specification"
	@echo "  make test         - Run pytest with branch coverage gate"
	@echo "  make ci           - Run full CI verification suite locally"
	@echo "  make docker-build - Build production Docker image"
	@echo "  make docker-run   - Run production Docker image on port 8000"

install:
	uv sync

run:
	uv run uvicorn --factory fulfillment_options.api:create_app --reload --host 127.0.0.1 --port 8000

lint:
	uv run ruff format --check .
	uv run ruff check .

format:
	uv run ruff format .
	uv run ruff check --fix .

typecheck:
	uv run mypy src tests

contract:
	uv run openapi-spec-validator openapi.yaml

test:
	uv run pytest --cov

ci: lint typecheck contract test

docker-build:
	docker build -t fulfillment-options-service:local .

docker-run:
	docker run --rm -p 8000:8000 fulfillment-options-service:local
