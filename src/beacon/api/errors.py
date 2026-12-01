"""Every error is an RFC 9457 problem document (`application/problem+json`) carrying the
request ID, so a user's bug report can be matched to the server's log line."""

from http import HTTPStatus
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from beacon.api.middleware import REQUEST_ID_HEADER

log = structlog.get_logger(__name__)

PROBLEM_JSON = "application/problem+json"


def _clean_errors(errors: Any) -> list[dict[str, Any]]:
    """Validation errors without the offending `input`: it could echo a key or other data
    the client sent, and problem documents get logged and pasted into tickets."""
    return [
        {"loc": list(error.get("loc", ())), "msg": error.get("msg"), "type": error.get("type")}
        for error in errors
    ]


def problem(
    request: Request,
    status: int,
    detail: str | None = None,
    headers: dict[str, str] | None = None,
    **extra: Any,
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    body = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
        "instance": request.url.path,  # the path only: the query string may hold a key
        "request_id": request_id,
        **extra,
    }
    response_headers = dict(headers or {})
    if request_id:
        response_headers[REQUEST_ID_HEADER] = request_id
    return JSONResponse(body, status_code=status, headers=response_headers, media_type=PROBLEM_JSON)


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101 - registered for this type
    return problem(request, exc.status_code, exc.detail, dict(exc.headers or {}))


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101 - registered for this type
    return problem(request, 422, "The request is invalid.", errors=_clean_errors(exc.errors()))


async def _unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    # This runs in Starlette's outermost middleware, after the request-context middleware
    # has already unbound its log context, so the request ID is passed explicitly.
    log.exception(
        "unhandled_error",
        path=request.url.path,
        request_id=getattr(request.state, "request_id", None),
    )
    return problem(request, 500, "An unexpected error occurred.")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unhandled_error)
