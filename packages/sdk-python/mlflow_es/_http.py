"""HTTP transport: auth headers, timeouts, retries and error classification.

Kept separate from the resource classes so the retry policy lives in exactly
one place and every endpoint inherits it.

Retry policy
------------
* ``429`` is retried for every method: the server rejected the request before
  doing any work, so repeating it cannot duplicate a side effect.
* ``502`` / ``503`` / ``504`` and ``500`` are retried for idempotent methods
  (GET, HEAD, OPTIONS, PUT, DELETE) only. For POST/PATCH only ``503`` is
  retried, because a ``500``/``502``/``504`` may arrive after the server already
  created the run or deployment.
* Connection failures that happen before the request is sent (connect errors,
  connect timeouts) are retried for every method; read timeouts only for
  idempotent methods.
* A request that carries an ``Idempotency-Key`` header (the SDK adds one to
  run creation and batch prediction) is replayed safely by the server, so
  it is retried like an idempotent method, and also on ``409`` (the
  server's "same key still in progress" answer).
* ``Retry-After`` (seconds or an HTTP date) wins over the exponential backoff.
  A hint longer than ``max_retry_wait`` is not slept on: the
  :class:`~mlflow_es.errors.RateLimitError` is raised so the caller decides.
"""

from __future__ import annotations

import email.utils
import os
import random
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from mlflow_es.errors import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    RateLimitError,
    error_class_for,
)

_IDEMPOTENT = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})
_RETRY_ALWAYS = frozenset({429, 503})
_RETRY_IDEMPOTENT = frozenset({500, 502, 503, 504})


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """Return the ``Retry-After`` hint in seconds, or ``None`` when absent/invalid."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    current = now or datetime.now(UTC)
    return max(0.0, (when - current).total_seconds())


def _error_detail(response: httpx.Response) -> Any:
    try:
        body = response.json()
    except ValueError:
        return response.text or response.reason_phrase
    if isinstance(body, dict) and "detail" in body:
        return body["detail"]
    return body


def raise_for_response(response: httpx.Response) -> None:
    """Raise the classified :class:`APIError` for a non-2xx response."""
    if response.is_success or response.is_redirect:
        return
    cls = error_class_for(response.status_code)
    kwargs: dict[str, Any] = {
        "request_id": response.headers.get("x-request-id"),
        "response": response,
    }
    if cls is RateLimitError:
        kwargs["retry_after"] = parse_retry_after(response.headers.get("retry-after"))
    raise cls(response.status_code, _error_detail(response), **kwargs)


def _close_files(files: Mapping[str, Any] | None) -> None:
    """Close handles a ``files`` factory opened (Windows cannot delete open files)."""
    for value in (files or {}).values():
        handle = value[1] if isinstance(value, tuple) and len(value) > 1 else value
        close = getattr(handle, "close", None)
        if callable(close):
            close()


def _close_body(body: Any) -> None:
    """Close a streamed body (a generator over an open file) after its attempt."""
    close = getattr(body, "close", None)
    if callable(close) and not isinstance(body, bytes | bytearray):
        close()


class HTTPTransport:
    """Thin wrapper over :class:`httpx.Client` that adds auth and retries.

    Parameters
    ----------
    base_url
        Server origin, e.g. ``https://app.mymlflow.com``.
    api_prefix
        Path prefix of the REST API (``/api/v1`` today). Configurable so a
        future version bump or a reverse-proxy sub-path needs no code change.
    headers
        Static headers (auth, user agent) sent with every request.
    timeout
        Seconds, or an :class:`httpx.Timeout`.
    max_retries
        Retries after the first attempt (``0`` disables retrying).
    backoff_factor
        Base of the exponential backoff: ``backoff_factor * 2**attempt`` seconds
        plus up to 25 % jitter, capped at ``max_backoff``.
    max_retry_wait
        Longest ``Retry-After`` the client will sleep on before giving up.
    http_client
        Bring-your-own :class:`httpx.Client` (proxies, custom CA, or a Starlette
        ``TestClient`` for in-process tests). Its ``base_url`` is ignored; paths
        are always joined to ``base_url`` here.
    """

    def __init__(
        self,
        base_url: str,
        *,
        api_prefix: str = "/api/v1",
        headers: Mapping[str, str] | None = None,
        timeout: float | httpx.Timeout = 30.0,
        max_retries: int = 3,
        backoff_factor: float = 0.5,
        max_backoff: float = 30.0,
        max_retry_wait: float = 60.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_prefix = "/" + api_prefix.strip("/") if api_prefix.strip("/") else ""
        self.headers = dict(headers or {})
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.backoff_factor = backoff_factor
        self.max_backoff = max_backoff
        self.max_retry_wait = max_retry_wait
        self._owns_client = http_client is None
        # Redirects are never followed with credentials attached: artifact
        # downloads 302 to presigned object-store URLs on another origin, and
        # httpx only strips ``Authorization`` (not ``X-PyCaret-Key``) on a
        # cross-origin hop. ``download`` follows those hops itself, bare.
        self._client = http_client or httpx.Client(timeout=timeout, follow_redirects=False)
        # Indirection so tests can assert on waits without sleeping.
        self.sleep: Callable[[float], None] = time.sleep
        #: Last ``X-RateLimit-*`` values seen (see ``Client.rate_limit``).
        self.rate_limit: dict[str, float | int] | None = None

    # ------------------------------------------------------------ plumbing

    def url(self, path: str) -> str:
        """Absolute URL for an API path (``/workspaces``) or a full URL."""
        if path.startswith(("http://", "https://")):
            return path
        return f"{self.base_url}{self.api_prefix}/{path.lstrip('/')}"

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _backoff(self, attempt: int) -> float:
        base = min(self.max_backoff, self.backoff_factor * (2**attempt))
        return base + random.uniform(0, base * 0.25)

    def _should_retry_status(self, method: str, status: int, *, keyed: bool = False) -> bool:
        if status in _RETRY_ALWAYS:
            return True
        if keyed and status == 409:
            return True
        return (method in _IDEMPOTENT or keyed) and status in _RETRY_IDEMPOTENT

    def _record_rate_limit(self, response: httpx.Response) -> None:
        h = response.headers
        if "x-ratelimit-limit" not in h:
            return
        try:
            self.rate_limit = {
                "limit": int(h["x-ratelimit-limit"]),
                "remaining": int(h.get("x-ratelimit-remaining", "0")),
                "reset": float(h.get("x-ratelimit-reset", "0")),
            }
        except ValueError:
            pass

    # ------------------------------------------------------------ requests

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        data: Mapping[str, Any] | None = None,
        files: Callable[[], Mapping[str, Any]] | None = None,
        content: bytes | Callable[[], Any] | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | httpx.Timeout | None = None,
        content: bytes | None = None,
    ) -> httpx.Response:
        """Send a request with retries and return the successful response.

        ``files`` is a zero-argument factory, not a mapping, so every retry
        gets freshly opened file handles instead of an exhausted stream.
        ``content`` is a raw request body: bytes, or a zero-argument factory
        returning bytes or an iterator of byte chunks (one per attempt, for
        the same reason).
        """
        method = method.upper()
        url = self.url(path)
        merged_headers = {**self.headers, **(headers or {})}
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        keyed = any(k.lower() == "idempotency-key" for k in merged_headers)
        replay_safe = method in _IDEMPOTENT or keyed
        attempt = 0
        while True:
            built = files() if files is not None else None
            body = content() if callable(content) else content
            try:
                response = self._client.request(
                    method,
                    url,
                    params=clean_params or None,
                    json=json,
                    data=data,
                    content=content,
                    files=built,
                    content=body,
                    headers=merged_headers,
                    timeout=timeout if timeout is not None else self.timeout,
                    follow_redirects=False,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                _close_files(built)
                _close_body(body)
                if attempt < self.max_retries:
                    self.sleep(self._backoff(attempt))
                    attempt += 1
                    continue
                cls = (
                    APITimeoutError
                    if isinstance(exc, httpx.TimeoutException)
                    else APIConnectionError
                )
                raise cls(f"could not connect to {self.base_url}: {exc}") from exc
            except httpx.TimeoutException as exc:
                _close_files(built)
                _close_body(body)
                if replay_safe and attempt < self.max_retries:
                    self.sleep(self._backoff(attempt))
                    attempt += 1
                    continue
                raise APITimeoutError(f"{method} {url} timed out: {exc}") from exc
            except httpx.TransportError as exc:
                _close_files(built)
                _close_body(body)
                if replay_safe and attempt < self.max_retries:
                    self.sleep(self._backoff(attempt))
                    attempt += 1
                    continue
                raise APIConnectionError(f"{method} {url} failed: {exc}") from exc

            _close_files(built)
            _close_body(body)
            self._record_rate_limit(response)
            if response.is_success or response.is_redirect:
                return response
            if attempt < self.max_retries and self._should_retry_status(
                method, response.status_code, keyed=keyed
            ):
                hint = parse_retry_after(response.headers.get("retry-after"))
                if hint is not None and hint > self.max_retry_wait:
                    raise_for_response(response)
                self.sleep(hint if hint is not None else self._backoff(attempt))
                attempt += 1
                continue
            raise_for_response(response)
            # raise_for_response always raises for non-2xx; this keeps type
            # checkers satisfied.
            raise APIError(response.status_code, response.text)  # pragma: no cover

    def download(self, path: str, *, params: Mapping[str, Any] | None = None) -> httpx.Response:
        """GET binary content, following redirects *without* credentials."""
        response = self.request("GET", path, params=params)
        hops = 0
        while response.is_redirect and hops < 5:
            location = response.headers.get("location")
            if not location:
                break
            target = str(response.url.join(location))
            response = self._client.request(
                "GET", target, timeout=self.timeout, follow_redirects=False
            )
            hops += 1
        raise_for_response(response)
        return response

    def download_to(
        self,
        path: str,
        target: str | os.PathLike[str],
        *,
        params: Mapping[str, Any] | None = None,
        chunk_size: int = 1024 * 1024,
        bare: bool = False,
    ) -> Path:
        """Stream a binary GET to ``target`` without holding it in memory.

        Redirect hops are followed *without* credentials, as in
        :meth:`download`. The body lands in ``<target>.part`` first and is
        renamed on success, so a failed download never leaves a truncated
        file at ``target``. Not retried: a partially streamed body cannot be
        resumed safely.
        """
        dest = Path(target)
        dest.parent.mkdir(parents=True, exist_ok=True)
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        request = self._client.build_request(
            "GET",
            self.url(path),
            params=clean or None,
            # ``bare``: a presigned URL on another origin must not get our credentials.
            headers=None if bare else self.headers,
            timeout=self.timeout,
        )
        try:
            response = self._client.send(request, stream=True, follow_redirects=False)
        except httpx.TimeoutException as exc:
            raise APITimeoutError(f"GET {request.url} timed out: {exc}") from exc
        except httpx.TransportError as exc:
            raise APIConnectionError(f"GET {request.url} failed: {exc}") from exc
        part = dest.with_name(dest.name + ".part")
        try:
            hops = 0
            while response.is_redirect and hops < 5:
                location = response.headers.get("location")
                if not location:
                    break
                bare = self._client.build_request(
                    "GET", str(response.url.join(location)), timeout=self.timeout
                )
                response.close()
                response = self._client.send(bare, stream=True, follow_redirects=False)
                hops += 1
            if not response.is_success:
                response.read()
                raise_for_response(response)
            with part.open("wb") as out:
                for chunk in response.iter_bytes(chunk_size):
                    out.write(chunk)
            part.replace(dest)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        finally:
            response.close()
        return dest

    def json(self, method: str, path: str, **kwargs: Any) -> Any:
        """``request`` + decode the JSON body (``None`` for 204 / empty)."""
        response = self.request(method, path, **kwargs)
        if response.status_code == 204 or not response.content:
            return None
        return response.json()
