"""Coded errors of the image pipeline (mapped to ``ApiError`` by the routes)."""

from __future__ import annotations

from typing import Any


class ImageError(Exception):
    """A refusal with a stable ``code`` (en+es strings live in ``errors.json``).

    ``status`` is the HTTP status the route answers with.
    """

    def __init__(self, code: str, message: str, *, status: int = 422, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.params = params
