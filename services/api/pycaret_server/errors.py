"""Machine-readable API errors: a stable ``code`` plus interpolation ``params``.

Every user-facing failure raised by the API goes through :class:`ApiError`.
The response body keeps the historical ``detail`` string (so scripts and the
existing clients keep working) and adds two sibling fields the web app translates from::

    {"detail": "Run not found", "code": "run_not_found", "params": {}}

``code`` is a stable snake_case identifier (never reworded once shipped);
``params`` holds the values the message interpolates, so a client can render
the sentence in its own language. Codes are literals at the raise site on
purpose: ``tests/test_error_codes.py`` scans the source for them and fails
when one has no English and Spanish string in the web catalogue
(``apps/web/src/i18n/locales/{en,es}/errors.json``).
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from pycaret_server.safe_json import SafeJSONResponse

__all__ = ["ApiError", "api_error_handler", "coded_params", "from_exception"]


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = sorted(value, key=str) if isinstance(value, (set, frozenset)) else value
        return [_jsonable(v) for v in items]
    return str(value)


class ApiError(HTTPException):
    """An :class:`HTTPException` that also carries ``code`` and ``params``.

    ``message`` is the English text (also the ``detail``); ``params`` are the
    keyword arguments, JSON-coerced.
    """

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
        legacy_detail: Any = None,
        **params: Any,
    ) -> None:
        # ``legacy_detail`` keeps a pre-existing structured ``detail`` object
        # (``email_unverified``, ``plan_limit``) byte-compatible for old clients.
        super().__init__(
            status_code, detail=message if legacy_detail is None else legacy_detail, headers=headers
        )
        self.code = code
        self.params: dict[str, Any] = {k: _jsonable(v) for k, v in params.items()}


def coded_params(exc: BaseException) -> tuple[str | None, dict[str, Any]]:
    """``(code, params)`` of an exception raised with a machine-readable code.

    Engine and domain errors (``ConfigurationError``, ``StepValidationError``,
    ``TimeSeriesDataError``, ``EnsembleRequestError``) carry ``code`` and
    ``params`` next to their English text; anything else yields ``(None, {})``.
    """
    code = getattr(exc, "code", None)
    if not isinstance(code, str) or not code:
        return None, {}
    params = getattr(exc, "params", None)
    return code, _jsonable(dict(params)) if isinstance(params, dict) else {}


def from_exception(
    status_code: int, exc: BaseException, fallback_code: str = "invalid_request"
) -> ApiError:
    """An :class:`ApiError` for ``exc``: its own code when it has one.

    ``fallback_code`` covers an exception that carries none (its English text
    is then all the client gets, as before).
    """
    code, params = coded_params(exc)
    code = code or fallback_code
    return ApiError(status_code, code, str(exc), **params)


async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    """Render ``{detail, code, params}`` for an :class:`ApiError`."""
    body: dict[str, Any] = {"detail": exc.detail, "code": exc.code, "params": exc.params}
    if _request.url.path.startswith("/llm/v1/"):
        # OpenAI clients read ``error.message``; the app's own fields stay beside it.
        body["error"] = {"message": exc.detail, "type": "mlflow_error", "code": exc.code}
    return SafeJSONResponse(
        body,
        status_code=exc.status_code,
        headers=exc.headers,
    )
