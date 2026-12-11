"""FastAPI application factory, routing, middleware, and error handlers."""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable

import structlog
from fastapi import FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SpanExporter

from fulfillment_options.adapters import InMemoryIdempotencyStore, JsonProductCapabilityClient
from fulfillment_options.api.observability import (
    CORRELATION_ID_HEADER,
    configure_logging,
    configure_tracing,
    resolve_correlation_id,
)
from fulfillment_options.api.schemas import (
    ErrorBody,
    ErrorCode,
    ErrorDetail,
    ErrorResponse,
    FulfillmentOptionsRequest,
    FulfillmentOptionsResponse,
)
from fulfillment_options.domain import (
    DependencyInvalidResponseError,
    DependencyTechnicalError,
    DependencyTimeoutError,
    FulfillmentService,
    IdempotencyRecord,
    IdempotencyStore,
    ProductCapabilityClient,
    ProductNotFoundError,
)

_IDEMPOTENCY_KEY_PATTERN = re.compile(r"^\S{1,128}$")
_logger = structlog.get_logger(__name__)


def _get_correlation_id(request: Request) -> str:
    correlation_id = getattr(request.state, "correlation_id", None)
    if isinstance(correlation_id, str):
        return correlation_id
    return resolve_correlation_id(request.headers.get(CORRELATION_ID_HEADER))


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
            loc = err["loc"]
            field_parts = loc[1:] if loc and loc[0] == "body" else loc
            details.append(
                ErrorDetail(
                    field=".".join(str(part) for part in field_parts) or None,
                    message=str(err["msg"]),
                )
            )
        return _error_response(
            status_code=422,
            code=ErrorCode.VALIDATION_ERROR,
            message="Invalid request payload.",
            correlation_id=_get_correlation_id(request),
            details=details,
        )

    @fastapi_app.exception_handler(ProductNotFoundError)
    async def handle_product_not_found(
        request: Request,
        exc: ProductNotFoundError,
    ) -> JSONResponse:
        details = [
            ErrorDetail(field="items", message=f"Product '{pid}' was not found.")
            for pid in exc.missing_product_ids
        ]
        return _error_response(
            status_code=422,
            code=ErrorCode.PRODUCT_NOT_FOUND,
            message="One or more requested products were not found.",
            correlation_id=_get_correlation_id(request),
            details=details,
        )

    @fastapi_app.exception_handler(DependencyTimeoutError)
    async def handle_dependency_timeout(
        request: Request,
        _exc: DependencyTimeoutError,
    ) -> JSONResponse:
        return _error_response(
            status_code=503,
            code=ErrorCode.DEPENDENCY_TIMEOUT,
            message="Product Capability API request timed out.",
            correlation_id=_get_correlation_id(request),
        )

    @fastapi_app.exception_handler(DependencyTechnicalError)
    async def handle_dependency_technical(
        request: Request,
        _exc: DependencyTechnicalError,
    ) -> JSONResponse:
        return _error_response(
            status_code=503,
            code=ErrorCode.DEPENDENCY_ERROR,
            message="Product Capability API returned a technical error.",
            correlation_id=_get_correlation_id(request),
        )

    @fastapi_app.exception_handler(DependencyInvalidResponseError)
    async def handle_dependency_invalid(
        request: Request,
        _exc: DependencyInvalidResponseError,
    ) -> JSONResponse:
        return _error_response(
            status_code=503,
            code=ErrorCode.DEPENDENCY_INVALID_RESPONSE,
            message="Product Capability API returned an invalid response.",
            correlation_id=_get_correlation_id(request),
        )


def create_app(
    *,
    capability_client: ProductCapabilityClient | None = None,
    idempotency_store: IdempotencyStore | None = None,
    span_exporter: SpanExporter | None = None,
) -> FastAPI:
    """Create and wire the FastAPI application instance."""
    configure_logging()
    client = capability_client or JsonProductCapabilityClient()
    store = idempotency_store or InMemoryIdempotencyStore()
    service = FulfillmentService(client)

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

        request_logger = _logger.bind(correlation_id=correlation_id)
        started = time.perf_counter()
        with structlog.contextvars.bound_contextvars(correlation_id=correlation_id):
            try:
                response = await call_next(request)
            except Exception:
                request_logger.exception(
                    "unhandled_request_error",
                    method=request.method,
                    path=request.url.path,
                )
                response = _error_response(
                    status_code=500,
                    code=ErrorCode.INTERNAL_ERROR,
                    message="An unexpected internal error occurred.",
                    correlation_id=correlation_id,
                )

            duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
            response.headers[CORRELATION_ID_HEADER] = correlation_id
            request_logger.info(
                "http_request_completed",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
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
        correlation_id = _get_correlation_id(request)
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
        response_body = FulfillmentOptionsResponse.from_domain(
            evaluation,
            correlation_id,
        ).model_dump(mode="json", exclude_none=True)

        if idempotency_key is not None and request_hash is not None:
            store.put(
                idempotency_key,
                IdempotencyRecord(
                    request_hash=request_hash,
                    status_code=200,
                    body=response_body,
                ),
            )

        return JSONResponse(status_code=200, content=response_body)

    configure_tracing(fastapi_app, span_exporter=span_exporter)
    return fastapi_app


app = create_app()
