"""Coded failures of the transform layer (each code has an English and a Spanish string)."""

from __future__ import annotations

from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError, from_exception


class TransformError(Exception):
    """A model could not run. ``code`` is stable (``errors.json``); ``params`` fill its sentence."""

    def __init__(self, code: str, message: str, *, retryable: bool = False, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.params = params

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "params": self.params}


def to_api(exc: Exception, http_status: int = status.HTTP_422_UNPROCESSABLE_ENTITY) -> ApiError:
    """The API form of a failure (code and params travel on the exception)."""
    return from_exception(http_status, exc)
