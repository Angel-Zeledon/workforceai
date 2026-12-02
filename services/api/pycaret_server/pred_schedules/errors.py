"""The one error type of a scheduled-prediction run."""

from __future__ import annotations


class RunError(Exception):
    """A user-facing failure of a run: English text plus a stable ``code`` and params.

    The code is stored on the run row; the web app shows its translated string
    (``errors.json``) and keeps ``str(exc)`` as the technical detail.
    """

    def __init__(self, message: str, *, code: str, **params: object) -> None:
        super().__init__(message)
        self.code = code
        self.params = params
