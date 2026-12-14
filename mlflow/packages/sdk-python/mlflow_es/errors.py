"""Exception hierarchy.

Every error the SDK raises derives from :class:`MlflowEsError`, so callers can
catch one type. HTTP failures are classified by status code so code can react
to the *kind* of failure (re-authenticate, back off, fix the request) without
parsing messages.
"""

from __future__ import annotations

from typing import Any

import httpx


class MlflowEsError(Exception):
    """Base class for every error raised by ``mlflow_es``."""


class ConfigurationError(MlflowEsError):
    """The client was built without what it needs (URL, credentials)."""


class APIConnectionError(MlflowEsError):
    """The request never produced an HTTP response (DNS, TCP, TLS, reset)."""


class APITimeoutError(APIConnectionError):
    """The request timed out before a response arrived."""


class APIError(MlflowEsError):
    """A non-2xx HTTP response.

    Parameters
    ----------
    status_code
        HTTP status of the response.
    detail
        The ``detail`` field of the JSON error body when present, else the body
        text. FastAPI validation errors keep their list-of-errors shape.
    request_id
        Value of the ``X-Request-ID`` response header, when the server sends one;
        quote it when contacting support.
    response
        The raw :class:`httpx.Response`, for anything not surfaced above.
    """

    def __init__(
        self,
        status_code: int,
        detail: Any,
        *,
        request_id: str | None = None,
        response: httpx.Response | None = None,
    ) -> None:
        self.status_code = status_code
        self.detail = detail
        self.request_id = request_id
        self.response = response
        suffix = f" (request id {request_id})" if request_id else ""
        super().__init__(f"HTTP {status_code}: {detail}{suffix}")


class BadRequestError(APIError):
    """400 or 422: the request was malformed or failed validation."""


class AuthenticationError(APIError):
    """401: missing, invalid, expired or revoked credentials."""


class PermissionDeniedError(APIError):
    """403: authenticated, but not allowed (role, key scope, plan)."""


class NotFoundError(APIError):
    """404: the resource does not exist or is not visible to this caller."""


class ConflictError(APIError):
    """409: the request conflicts with current state (duplicate name, paused deployment)."""


class PayloadTooLargeError(APIError):
    """413: an upload exceeded the server's size or row limits."""


class RateLimitError(APIError):
    """429: too many requests. ``retry_after`` is the server's hint in seconds."""

    def __init__(self, *args: Any, retry_after: float | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.retry_after = retry_after


class ServerError(APIError):
    """5xx: the server failed; usually transient."""


class RunFailedError(MlflowEsError):
    """A training run finished as ``failed`` or ``cancelled``.

    The final run is attached as ``run`` so its ``error`` text and partial
    leaderboard stay inspectable.
    """

    def __init__(self, run: Any) -> None:
        self.run = run
        super().__init__(f"run {run.id} finished with status {run.status!r}: {run.error or ''}")


class PipelineRunFailedError(MlflowEsError):
    """A pipeline run finished as ``failed`` or ``cancelled``.

    ``run`` is the final run document (a dict with ``steps``); ``failed_steps``
    lists the keys of the steps that failed.
    """

    def __init__(self, run: dict[str, Any]) -> None:
        self.run = run
        self.failed_steps = [
            s.get("key") for s in (run.get("steps") or []) if s.get("status") == "failed"
        ]
        where = f" (failed step: {', '.join(map(str, self.failed_steps))})" if self.failed_steps else ""
        super().__init__(
            f"pipeline run {run.get('id')} finished with status {run.get('status')!r}"
            f"{where}: {run.get('error') or ''}"
        )


class TrainingJobFailedError(RunFailedError):
    """A training job finished as ``failed`` or ``cancelled``.

    The final job is attached as ``job`` (and ``run``, for code that already
    catches :class:`RunFailedError`); ``job.error_code`` says why.
    """

    def __init__(self, job: Any) -> None:
        self.job = job
        self.run = job
        code = getattr(job, "error_code", None)
        reason = f"{code}: " if code else ""
        MlflowEsError.__init__(
            self,
            f"training job {job.id} finished with status {job.status!r}: {reason}{job.error or ''}",
        )


class WaitTimeoutError(MlflowEsError):
    """A ``wait`` helper gave up before the resource reached a terminal state."""

    def __init__(self, message: str, last: Any = None) -> None:
        self.last = last
        super().__init__(message)


_STATUS_TO_ERROR: dict[int, type[APIError]] = {
    400: BadRequestError,
    401: AuthenticationError,
    403: PermissionDeniedError,
    404: NotFoundError,
    409: ConflictError,
    413: PayloadTooLargeError,
    422: BadRequestError,
    429: RateLimitError,
}


def error_class_for(status_code: int) -> type[APIError]:
    """Map an HTTP status to the most specific :class:`APIError` subclass."""
    if status_code in _STATUS_TO_ERROR:
        return _STATUS_TO_ERROR[status_code]
    if status_code >= 500:
        return ServerError
    return APIError
