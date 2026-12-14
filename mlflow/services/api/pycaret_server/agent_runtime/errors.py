"""Coded errors of the agent core. ``code`` is stable; ``params`` fill the translated text."""

from __future__ import annotations

from typing import Any


class AgentError(Exception):
    """An error with a machine code (translated en/es by the web catalogue)."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.params = params
