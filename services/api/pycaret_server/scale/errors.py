"""The one coded error of the scale layer.

``ScaleError(code, message, status=..., **params)`` carries a stable code and the
values its message interpolates; the routes turn it into an ``ApiError`` with
:func:`to_api_error`. The error-code scanner (``tests/_error_codes.py``) reads
the first two arguments, so codes stay literals at the raise site.
"""

from __future__ import annotations

from typing import Any


class ScaleError(Exception):
    """A user-facing failure of the scale layer (``code`` + ``params``)."""

    def __init__(self, code: str, message: str, *, status: int = 422, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.params = params


def to_api_error(exc: ScaleError) -> Any:
    """The ``ApiError`` (same status, code and params) for a :class:`ScaleError`."""
    from pycaret_server.errors import ApiError

    code = exc.code
    return ApiError(exc.status, code, exc.message, **exc.params)


def as_dict(exc: ScaleError) -> dict[str, Any]:
    """``{"code", "message", "params"}`` stored on a failed row (JSON-safe)."""
    from pycaret_server.errors import ApiError

    code = exc.code
    err = ApiError(exc.status, code, exc.message, **exc.params)
    return {"code": exc.code, "message": exc.message, "params": err.params}
