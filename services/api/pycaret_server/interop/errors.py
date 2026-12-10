"""Coded errors of the interop layer (Hugging Face, trackers, exports to buckets).

``InteropError(code, message, status=422, **params)``: the API forwards it with
``errors.from_exception(exc.status, exc)`` so the web app shows the code's own en / es text.
"""

from __future__ import annotations

from typing import Any


class InteropError(Exception):
    def __init__(self, code: str, message: str, *, status: int = 422, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.params = params
