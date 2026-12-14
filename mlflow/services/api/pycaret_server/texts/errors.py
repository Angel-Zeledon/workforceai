"""Coded errors of the text pipeline (mapped to ``ApiError`` by the routes)."""

from __future__ import annotations

from typing import Any


class TextError(Exception):
    """A refusal with a stable ``code`` (en+es strings live in ``errors.json``)."""

    def __init__(self, code: str, message: str, *, status: int = 422, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.params = params
