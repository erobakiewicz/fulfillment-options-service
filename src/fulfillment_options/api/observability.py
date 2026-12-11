"""Structured logging (structlog), correlation IDs, and lightweight OpenTelemetry setup."""

from __future__ import annotations

import os
import re
import uuid

import structlog
from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor, SpanExporter

CORRELATION_ID_HEADER = "X-Correlation-ID"
_CORRELATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_logging_configured = False


def resolve_correlation_id(raw_value: str | None) -> str:
    """Return validated X-Correlation-ID header value or generate a fresh UUIDv4."""
    if raw_value is not None and _CORRELATION_ID_PATTERN.fullmatch(raw_value):
        return raw_value
    return str(uuid.uuid4())


def configure_logging() -> None:
    """Configure structlog once for JSON output with contextvars propagation."""
    global _logging_configured
    if _logging_configured:
        return
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )
    _logging_configured = True


def configure_tracing(
    fastapi_app: FastAPI,
    *,
    span_exporter: SpanExporter | None = None,
) -> None:
    """Instrument FastAPI with OpenTelemetry when an exporter is provided or enabled via env."""
    exporter: SpanExporter | None = span_exporter
    if exporter is None and os.getenv("OTEL_EXPORTER", "none").lower() == "console":
        exporter = ConsoleSpanExporter()
    if exporter is None:
        return

    provider = TracerProvider(resource=Resource.create({"service.name": "fulfillment-options"}))
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    FastAPIInstrumentor.instrument_app(fastapi_app, tracer_provider=provider)
