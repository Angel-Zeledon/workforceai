"""Errors and the time budget shared by every part of the data-prep engine."""

from __future__ import annotations

import time
from typing import Any


class _Keep(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _format(message: str, params: dict[str, Any]) -> str:
    try:
        return message.format_map(_Keep({k: v for k, v in params.items()}))
    except (ValueError, IndexError, KeyError, AttributeError):
        return message


class DataPrepError(ValueError):
    """A recipe, expression or run problem with a machine ``code`` the web app localises.

    ``DataPrepError(code, message, **params)``: ``message`` is the English text
    (it may use ``{param}`` placeholders only for params sent here), ``status``
    is the HTTP status the API answers with.
    """

    def __init__(self, code: str, message: str, *, status: int = 422, **params: Any) -> None:
        message = _format(message, params)
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.params = params


class Deadline:
    """Cooperative time budget: ``check()`` raises once ``seconds`` have passed."""

    def __init__(self, seconds: float | None) -> None:
        self.seconds = seconds
        self._end = None if not seconds else time.monotonic() + seconds

    def check(self) -> None:
        if self._end is not None and time.monotonic() > self._end:
            raise DataPrepError(
                "dataprep_timeout",
                "This recipe took too long to run. Filter or sample the data first, or split it in two.",
                status=408,
                seconds=int(self.seconds or 0),
            )
