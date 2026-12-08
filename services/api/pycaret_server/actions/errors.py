"""The one error type of an action delivery."""

from __future__ import annotations


class ActionError(Exception):
    """A user-facing failure of a delivery: English text plus a stable ``code`` and params.

    The code is stored on the delivery row; the web app shows its translated
    string (``errors.json``). The text must never contain a URL, a token or a
    response body: httpx messages are not copied into it.
    """

    def __init__(self, message: str, *, code: str, retryable: bool = False, **params: object) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.params = params
