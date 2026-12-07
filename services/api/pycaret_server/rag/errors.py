"""Coded failure of the parse / index step: an ``ApiError`` the routes let through."""

from __future__ import annotations

from typing import Any

from pycaret_server.errors import ApiError


class RagError(ApiError):
    def __init__(self, code: str, message: str, status: int = 422, **params: Any) -> None:
        super().__init__(status, code, message, **params)
        self.message = message
