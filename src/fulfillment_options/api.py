"""FastAPI application factory, routing, middleware, error handlers, and observability."""

from __future__ import annotations

import os
import re
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)

from fulfillment_options.adapters import (
    IdempotencyRecord,
    InMemoryIdempotencyStore,
    JsonProductCapabilityClient,
    ResilientProductCapabilityClient,
)
from fulfillment_options.domain import (
    DependencyError,
    DependencyInvalidResponseError,
    DependencyTechnicalError,
    DependencyTimeoutError,
    FulfillmentService,
    ProductCapabilityClient,
    ProductNotFoundError,
)
from fulfillment_options.schemas import (
    ErrorBody,
    ErrorCode,
    ErrorDetail,
    ErrorResponse,
    FulfillmentOptionsRequest,
    FulfillmentOptionsResponse,
)

CORRELATION_ID_HEADER = "X-Correlation-ID"
_CORRELATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_IDEMPOTENCY_KEY_PATTERN = re.compile(r"^\S{1,128}$")
_DEPENDENCY_ERRORS: dict[type[DependencyError], tuple[ErrorCode, str]] = {
    DependencyTimeoutError: (
        ErrorCode.DEPENDENCY_TIMEOUT,
        "Product Capability API request timed out.",
    ),
    DependencyTechnicalError: (
        ErrorCode.DEPENDENCY_ERROR,
        "Product Capability API returned a technical error.",
    ),
    DependencyInvalidResponseError: (
        ErrorCode.DEPENDENCY_INVALID_RESPONSE,
        "Product Capability API returned an invalid response.",
    ),
}

_logger = structlog.get_logger(__name__)
_logging_configured = False


def resolve_correlation_id(raw_value: str | None) -> str:
    """Return validated X-Correlation-ID header or a fresh UUIDv4."""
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
    """Instrument FastAPI with OpenTelemetry when enabled via exporter arg or OTEL_EXPORTER."""
    processor: SpanProcessor
    if span_exporter is not None:
        processor = SimpleSpanProcessor(span_exporter)
    elif os.getenv("OTEL_EXPORTER", "none").lower() == "console":
        processor = BatchSpanProcessor(ConsoleSpanExporter())
    else:
        return

    provider = TracerProvider(resource=Resource.create({"service.name": "fulfillment-options"}))
    provider.add_span_processor(processor)
    FastAPIInstrumentor.instrument_app(fastapi_app, tracer_provider=provider)


def _error_response(
    *,
    status_code: int,
    code: ErrorCode,
    message: str,
    correlation_id: str,
    details: list[ErrorDetail] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(code=code, message=message, details=details or []),
        correlationId=correlation_id,
    ).model_dump(mode="json", exclude_none=True)
    return JSONResponse(
        status_code=status_code,
        content=body,
        headers={CORRELATION_ID_HEADER: correlation_id},
    )


def _register_exception_handlers(fastapi_app: FastAPI) -> None:
    @fastapi_app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        details: list[ErrorDetail] = []
        for err in exc.errors():
            if err.get("type") == "json_invalid":
                field: str | None = None
            else:
                loc = err["loc"]
                parts = loc[1:] if loc and loc[0] == "body" else loc
                field = ".".join(str(part) for part in parts) or None
            details.append(ErrorDetail(field=field, message=str(err["msg"])))
        return _error_response(
            status_code=422,
            code=ErrorCode.VALIDATION_ERROR,
            message="Invalid request payload.",
            correlation_id=str(request.state.correlation_id),
            details=details,
        )

    @fastapi_app.exception_handler(ProductNotFoundError)
    async def handle_product_not_found(
        request: Request,
        exc: ProductNotFoundError,
    ) -> JSONResponse:
        return _error_response(
            status_code=422,
            code=ErrorCode.PRODUCT_NOT_FOUND,
            message="One or more requested products were not found.",
            correlation_id=str(request.state.correlation_id),
            details=[
                ErrorDetail(field="items", message=f"Product '{pid}' was not found.")
                for pid in exc.missing_product_ids
            ],
        )

    @fastapi_app.exception_handler(DependencyError)
    async def handle_dependency_error(
        request: Request,
        exc: DependencyError,
    ) -> JSONResponse:
        code, message = _DEPENDENCY_ERRORS.get(
            type(exc),
            (ErrorCode.DEPENDENCY_ERROR, "Product Capability API returned a technical error."),
        )
        return _error_response(
            status_code=503,
            code=code,
            message=message,
            correlation_id=str(request.state.correlation_id),
        )


def create_app(
    *,
    capability_client: ProductCapabilityClient | None = None,
    idempotency_store: InMemoryIdempotencyStore | None = None,
    span_exporter: SpanExporter | None = None,
) -> FastAPI:
    """Create and wire the FastAPI application instance."""
    configure_logging()
    client = capability_client or ResilientProductCapabilityClient(JsonProductCapabilityClient())
    service = FulfillmentService(client)
    store = idempotency_store or InMemoryIdempotencyStore()

    fastapi_app = FastAPI(title="Fulfillment Options Service", version="0.1.0")
    _register_exception_handlers(fastapi_app)

    @fastapi_app.middleware("http")
    async def correlation_and_logging_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        correlation_id = resolve_correlation_id(request.headers.get(CORRELATION_ID_HEADER))
        request.state.correlation_id = correlation_id
        trace.get_current_span().set_attribute("correlation.id", correlation_id)

        started = time.perf_counter()
        with structlog.contextvars.bound_contextvars(correlation_id=correlation_id):
            try:
                response = await call_next(request)
            except Exception:
                _logger.exception(
                    "unhandled_request_error",
                    correlation_id=correlation_id,
                    method=request.method,
                    path=request.url.path,
                )
                response = _error_response(
                    status_code=500,
                    code=ErrorCode.INTERNAL_ERROR,
                    message="An unexpected internal error occurred.",
                    correlation_id=correlation_id,
                )

            response.headers[CORRELATION_ID_HEADER] = correlation_id
            _logger.info(
                "http_request_completed",
                correlation_id=correlation_id,
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
            )
            return response

    @fastapi_app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @fastapi_app.post(
        "/v1/fulfillment/options",
        operation_id="evaluateFulfillmentOptions",
        response_model=FulfillmentOptionsResponse,
        responses={
            409: {"model": ErrorResponse, "description": "Idempotency key payload conflict"},
            422: {"model": ErrorResponse, "description": "Validation error or unknown product"},
            500: {"model": ErrorResponse, "description": "Unexpected internal error"},
            503: {"model": ErrorResponse, "description": "Product Capability API unavailable"},
        },
    )
    async def evaluate_fulfillment_options(
        payload: FulfillmentOptionsRequest,
        request: Request,
        _x_correlation_id: str | None = Header(default=None, alias=CORRELATION_ID_HEADER),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        correlation_id = str(request.state.correlation_id)
        request_hash: str | None = None

        if idempotency_key is not None:
            if not _IDEMPOTENCY_KEY_PATTERN.fullmatch(idempotency_key):
                return _error_response(
                    status_code=422,
                    code=ErrorCode.VALIDATION_ERROR,
                    message="Invalid Idempotency-Key header.",
                    correlation_id=correlation_id,
                    details=[
                        ErrorDetail(
                            field="Idempotency-Key",
                            message="Header must be 1-128 non-whitespace characters.",
                        )
                    ],
                )
            request_hash = payload.canonical_hash()
            cached = store.get(idempotency_key)
            if cached is not None:
                if cached.request_hash != request_hash:
                    return _error_response(
                        status_code=409,
                        code=ErrorCode.IDEMPOTENCY_KEY_CONFLICT,
                        message="Idempotency-Key was already used with a different payload.",
                        correlation_id=correlation_id,
                    )
                return JSONResponse(
                    status_code=cached.status_code,
                    content={**cached.body, "correlationId": correlation_id},
                    headers={"Idempotent-Replayed": "true"},
                )

        evaluation = await service.evaluate(payload.to_domain())
        body = FulfillmentOptionsResponse.from_domain(evaluation, correlation_id).model_dump(
            mode="json",
            exclude_none=True,
        )

        if idempotency_key is not None and request_hash is not None:
            store.put(
                idempotency_key,
                IdempotencyRecord(request_hash=request_hash, status_code=200, body=body),
            )

        return JSONResponse(status_code=200, content=body)

    configure_tracing(fastapi_app, span_exporter=span_exporter)
    return fastapi_app
