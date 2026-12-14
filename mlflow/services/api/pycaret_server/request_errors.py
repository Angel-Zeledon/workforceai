"""App-wide error handlers: every failure leaves as ``{detail, code, params}``.

* FastAPI's validation errors keep their ``detail`` list (API clients read it)
  and gain the ``code`` of the first problem, so the web can say which field is
  wrong in the reader's language. The list is made JSON-safe: echoing a ``NaN``
  or a lone surrogate back used to turn the 422 into a 500.
* A value the database refuses (too long for its column, a number out of range)
  is the caller's to fix: 422. A uniqueness or foreign-key conflict that slipped
  past a route's own check (double click, object deleted meanwhile) is a 409.
* Anything else is a 500 with a reference the server log also carries, never
  exception text.
"""

from __future__ import annotations

import logging
import math
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from pycaret_server.artifact_integrity.integrity import ArtifactIntegrityError
from pycaret_server.errors import ApiError, api_error_handler
from pycaret_server.safe_json import SafeJSONResponse
from pycaret_server.sharing.redact import redact_path

log = logging.getLogger("pycaret_server.errors")

#: How much of a refused value is echoed back in ``detail[].input``.
_ECHO = 200


def _safe(value: Any, depth: int = 0) -> Any:
    """``value`` as JSON that always renders, shortened."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if -(2**63) <= value < 2**63 else "(very large number)"
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return value[:_ECHO].encode("utf-8", "replace").decode("utf-8")
    if depth < 4 and isinstance(value, dict):
        return {_safe(str(k)): _safe(v, depth + 1) for k, v in list(value.items())[:20]}
    if depth < 4 and isinstance(value, (list, tuple)):
        return [_safe(v, depth + 1) for v in list(value)[:20]]
    return _safe(str(value))


def _field(loc: Any) -> str:
    parts = [str(p) for p in loc or ()]
    if parts and parts[0] in ("body", "query", "path", "header"):
        parts = parts[1:]
    return ".".join(parts) or "body"


def validation_error(errors: list[Any]) -> ApiError:
    """The coded form of a list of pydantic errors (its first one)."""
    first = errors[0] if errors else {}
    kind = str(first.get("type") or "")
    ctx = first.get("ctx") if isinstance(first.get("ctx"), dict) else {}
    field = _safe(_field(first.get("loc")))
    if kind == "json_invalid" or field == "body":
        return ApiError(
            422, "request_body_not_valid_json", "the request body is not the JSON expected"
        )
    if kind == "missing":
        return ApiError(422, "field_required", f"{field!r} is required", field=field)
    if kind in ("string_too_long", "too_long"):
        max_length = ctx.get("max_length")
        return ApiError(
            422,
            "field_too_long",
            f"{field!r} is too long: use at most {max_length} characters",
            field=field,
            max_length=max_length,
        )
    if kind in ("string_too_short", "too_short"):
        min_length = ctx.get("min_length")
        if min_length == 1:
            return ApiError(422, "field_empty", f"{field!r} cannot be empty", field=field)
        return ApiError(
            422,
            "field_too_short",
            f"{field!r} is too short: use at least {min_length} characters",
            field=field,
            min_length=min_length,
        )
    if kind in ("greater_than", "greater_than_equal", "less_than", "less_than_equal"):
        return ApiError(422, "field_out_of_range", f"{field!r} is out of range", field=field)
    if kind in ("literal_error", "enum"):
        expected = ctx.get("expected")
        return ApiError(
            422,
            "field_not_an_option",
            f"{field!r} must be one of: {expected}",
            field=field,
            expected=expected,
        )
    if kind == "value_error" and "email address" in str(first.get("msg") or ""):
        return ApiError(422, "email_not_valid", "enter a valid email address")
    return ApiError(422, "field_invalid", f"the value of {field!r} is not valid", field=field)


async def _on_validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = list(exc.errors())
    coded = validation_error(errors)
    return SafeJSONResponse(
        {"detail": _safe(errors), "code": coded.code, "params": _safe(coded.params)},
        status_code=422,
    )


async def _on_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Framework refusals (unreadable body, no such route, wrong method)."""
    body: dict[str, Any] = {"detail": exc.detail}
    if exc.status_code == 400 and exc.detail == "There was an error parsing the body":
        coded = ApiError(
            400, "request_body_not_valid_json", "the request body is not the JSON expected"
        )
        body.update(code=coded.code, params=coded.params)
    return JSONResponse(body, status_code=exc.status_code, headers=exc.headers)


async def _on_data_error(request: Request, exc: DataError) -> JSONResponse:
    log.warning("%s %s: value refused by the database", request.method, redact_path(request.url.path))
    return await api_error_handler(
        request,
        ApiError(
            422,
            "value_cannot_be_stored",
            "a value is too long, out of range or has characters that cannot be stored",
        ),
    )


async def _on_integrity(request: Request, exc: IntegrityError) -> JSONResponse:
    log.warning("%s %s: integrity conflict", request.method, redact_path(request.url.path), exc_info=exc)
    return await api_error_handler(
        request,
        ApiError(
            409,
            "conflicts_with_existing_data",
            "this conflicts with something that already exists or was just deleted; "
            "reload and try again",
        ),
    )


async def _on_unexpected(request: Request, exc: Exception) -> JSONResponse:
    # Starlette re-raises after this response is sent, so the server log also
    # gets the full traceback next to this line.
    reference = uuid.uuid4().hex[:12]
    log.error("unhandled error %s on %s %s", reference, request.method, redact_path(request.url.path))
    return await api_error_handler(
        request,
        ApiError(
            500,
            "unexpected_server_error",
            f"something went wrong on the server (reference {reference})",
            reference=reference,
        ),
    )


async def _on_scale_error(request: Request, exc: Any) -> Any:
    """A coded failure of the data-at-scale layer leaves as its ``ApiError`` twin."""
    from pycaret_server.scale.errors import to_api_error

    return await api_error_handler(request, to_api_error(exc))


async def _on_artifact_integrity(request: Request, exc: Any) -> Any:
    from pycaret_server.artifact_integrity.integrity import to_api_error as _coded

    return await api_error_handler(request, _coded(exc))


def install_error_handlers(app: FastAPI) -> None:
    from pycaret_server.scale.errors import ScaleError

    app.add_exception_handler(ApiError, api_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(ArtifactIntegrityError, _on_artifact_integrity)  # type: ignore[arg-type]
    app.add_exception_handler(ScaleError, _on_scale_error)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _on_http)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _on_validation)  # type: ignore[arg-type]
    app.add_exception_handler(DataError, _on_data_error)  # type: ignore[arg-type]
    app.add_exception_handler(IntegrityError, _on_integrity)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _on_unexpected)
