"""Coded errors of the connectors, and the hook that classifies library exceptions.

A connection test (and every import) reports a stable ``code`` plus text written by this
server, never the vendor's message (it can carry hosts, users and request ids). The codes
below extend ``datasources.connect_errors.MESSAGES``; the web app shows the same code in the
reader's language (``settings:connections.testError.<code>``).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources.object_errors import IntegrationError

COLLECTION_NOT_FOUND = "collection_not_found"
INVALID_FILTER = "invalid_filter"
IAM_AUTH_FAILED = "iam_auth_failed"
API_NOT_ENABLED = "api_not_enabled"
QUOTA_EXCEEDED = "quota_exceeded"
SHEET_NOT_SHARED = "sheet_not_shared"
ODBC_DRIVER_MISSING = "odbc_driver_missing"
TOKEN_EXPIRED = "token_expired"
FILE_FORMAT_UNREADABLE = "file_format_unreadable"
ROW_LIMIT_REACHED = "row_limit_reached"

#: New codes and their (English) text. Merged into ``connect_errors.MESSAGES`` below.
MESSAGES: dict[str, str] = {
    COLLECTION_NOT_FOUND: (
        "The table, collection, index or sheet was not found. Check its name and that this "
        "user can see it."
    ),
    INVALID_FILTER: (
        "The filter is not valid JSON, or it uses an operator that is not allowed "
        "(server-side scripts and writes are refused)."
    ),
    IAM_AUTH_FAILED: (
        "The cloud sign-in (IAM, Microsoft Entra or a service account) failed. Check the "
        "role or identity, the region and that the token has not expired."
    ),
    API_NOT_ENABLED: (
        "The service's API is not enabled for this project or account. Enable it in the "
        "cloud console and try again."
    ),
    QUOTA_EXCEEDED: (
        "The service refused the request because a quota or rate limit was reached. "
        "Wait a moment and try again."
    ),
    SHEET_NOT_SHARED: (
        "The spreadsheet is not shared with this service account. Share it (viewer is enough) "
        "with the e-mail address inside the key file."
    ),
    ODBC_DRIVER_MISSING: (
        "The ODBC driver named in the connection is not installed on this server. Install it, "
        "or choose one of the installed drivers."
    ),
    TOKEN_EXPIRED: "The access token has expired. Create a new token and update the secret.",
    FILE_FORMAT_UNREADABLE: (
        "The file could not be read in the chosen format. Check the format, the delimiter, "
        "the encoding and the header row."
    ),
    ROW_LIMIT_REACHED: (
        "The import was stopped at the row limit of this account. Add a filter or a smaller "
        "range, or import in pieces."
    ),
}

for _code, _text in MESSAGES.items():
    ce.MESSAGES.setdefault(_code, _text)
ce._MESSAGE_CODES.update({text: code for code, text in MESSAGES.items()})  # noqa: SLF001

#: The codes of every connector failure, for tests and the web catalogue.
ALL_CODES: tuple[str, ...] = tuple(MESSAGES)


def coded(code: str, message: str | None = None, *, detail: bool = False) -> IntegrationError:
    """A server-written failure with a stable ``code`` (shown in the reader's language)."""
    return IntegrationError(code, message, detail=detail)


# --------------------------------------------------------- classifier registry

Classifier = Callable[[BaseException], "str | None"]
_CLASSIFIERS: list[Classifier] = []


def register_classifier(fn: Classifier) -> Classifier:
    """Add a function ``exception -> code | None`` consulted by the connection test."""
    if fn not in _CLASSIFIERS:
        _CLASSIFIERS.append(fn)
    return fn


def _names(exc: BaseException) -> set[str]:
    return {c.__name__ for c in type(exc).__mro__}


def _module(exc: BaseException) -> str:
    return type(exc).__module__ or ""


def _status(exc: BaseException) -> int | None:
    for attr in ("status_code", "http_status", "status"):
        v = getattr(exc, attr, None)
        if isinstance(v, int) and 100 <= v < 600:
            return v
    resp = getattr(exc, "response", None)
    v = getattr(resp, "status_code", None)
    return v if isinstance(v, int) else None


_HTTP_CODES = {
    401: ce.AUTH_FAILED,
    403: ce.PERMISSION_DENIED,
    404: COLLECTION_NOT_FOUND,
    429: QUOTA_EXCEEDED,
}


def _by_library(exc: BaseException) -> str | None:
    names, module = _names(exc), _module(exc)
    # MongoDB
    if module.startswith("pymongo"):
        if "OperationFailure" in names:
            code = getattr(exc, "code", None)
            if code in (13, 18):  # Unauthorized / AuthenticationFailed
                return ce.AUTH_FAILED if code == 18 else ce.PERMISSION_DENIED
            if code == 26:  # NamespaceNotFound
                return COLLECTION_NOT_FOUND
            if code in (2, 9, 15):  # BadValue / FailedToParse
                return INVALID_FILTER
        if names & {"ServerSelectionTimeoutError", "AutoReconnect", "NetworkTimeout"}:
            return ce.HOST_UNREACHABLE
        if "ConfigurationError" in names:
            return ce.INVALID_CONFIG
    # Cassandra
    if module.startswith("cassandra"):
        if "AuthenticationFailed" in names:
            return ce.AUTH_FAILED
        if "NoHostAvailable" in names:
            return ce.HOST_UNREACHABLE
        if "Unauthorized" in names:
            return ce.PERMISSION_DENIED
        if "InvalidRequest" in names:
            return COLLECTION_NOT_FOUND
    # Redis
    if module.startswith("redis"):
        if "AuthenticationError" in names or "AuthenticationWrongNumberOfArgsError" in names:
            return ce.AUTH_FAILED
        if names & {"ConnectionError", "TimeoutError"}:
            return ce.HOST_UNREACHABLE if "TimeoutError" not in names else ce.TIMEOUT
        if "ResponseError" in names and "NOPERM" in str(exc).upper():
            return ce.PERMISSION_DENIED
    # ClickHouse (clickhouse-connect)
    if module.startswith("clickhouse_connect"):
        text = str(exc)
        if re.search(r"\bCode: 516\b|Authentication failed", text):
            return ce.AUTH_FAILED
        if re.search(r"\bCode: 81\b|Database .* (?:doesn't|does not) exist", text):
            return ce.DATABASE_NOT_FOUND
        if re.search(r"\bCode: 60\b|Table .* (?:doesn't|does not) exist", text):
            return COLLECTION_NOT_FOUND
        if re.search(r"\bCode: 497\b|ACCESS_DENIED", text):
            return ce.PERMISSION_DENIED
    # Trino / Presto
    if module.startswith(("trino", "prestodb")):
        st = _status(exc)
        if st in _HTTP_CODES:
            return _HTTP_CODES[st]
        if "TrinoUserError" in names or "PrestoUserError" in names:
            text = str(exc).lower()
            if "does not exist" in text or "not found" in text:
                return COLLECTION_NOT_FOUND
            if "access denied" in text or "permission" in text:
                return ce.PERMISSION_DENIED
    # httpx (REST, Elasticsearch / OpenSearch, Google Sheets REST)
    if module.startswith("httpx"):
        if names & {"ConnectError", "ConnectTimeout"}:
            return ce.HOST_UNREACHABLE if "ConnectError" in names else ce.TIMEOUT
        if names & {"ReadTimeout", "WriteTimeout", "PoolTimeout"}:
            return ce.TIMEOUT
        if "HTTPStatusError" in names:
            return _HTTP_CODES.get(_status(exc) or 0)
    # pyodbc: a driver that is not installed
    if module.startswith("pyodbc") and "Can't open lib" in str(exc):
        return ODBC_DRIVER_MISSING
    # Azure AD / Entra
    if module.startswith("azure") and "ClientAuthenticationError" in names:
        return IAM_AUTH_FAILED
    # google-auth / google.api_core
    if module.startswith("google"):
        if "TransportError" in names:
            return ce.HOST_UNREACHABLE
        text = str(exc).lower()
        if "has not been used in project" in text or "api has not been enabled" in text:
            return API_NOT_ENABLED
        if "resourceexhausted" in {n.lower() for n in names} or "quota" in text:
            return QUOTA_EXCEEDED
    # botocore: IAM / expired token / throttling
    if module.startswith(("botocore", "boto3")):
        resp = getattr(exc, "response", None)
        err = str(((resp or {}).get("Error") or {}).get("Code") or "") if isinstance(resp, dict) else ""
        if err in {"ExpiredTokenException", "ExpiredToken", "RequestExpired"}:
            return TOKEN_EXPIRED
        if err in {"UnrecognizedClientException", "InvalidSignatureException", "AccessDeniedException"}:
            return IAM_AUTH_FAILED if err != "AccessDeniedException" else ce.PERMISSION_DENIED
        if err in {"ThrottlingException", "ProvisionedThroughputExceededException",
                   "RequestLimitExceeded", "TooManyRequestsException"}:
            return QUOTA_EXCEEDED
        if err in {"ResourceNotFoundException", "EntityNotFoundException"}:
            return COLLECTION_NOT_FOUND
    return None


register_classifier(_by_library)


def extra_code(exc: BaseException) -> str | None:
    """A connect-error code for an exception of a connector library, ``None`` when unknown.

    Called by ``connect_errors._structured`` for every exception in the chain.
    """
    for fn in _CLASSIFIERS:
        try:
            code = fn(exc)
        except Exception:  # noqa: BLE001 - a classifier must never break a connection test
            code = None
        if code:
            return code
    return None


def describe(code: str) -> str:
    """English text of a code (tests, logs)."""
    return ce.MESSAGES.get(code, code)


def scrub(value: Any, secrets: list[str | None]) -> str:
    """``value`` as text with secret values masked (for logs)."""
    return ce.scrubbed_detail(value if isinstance(value, str) else str(value), secrets)
