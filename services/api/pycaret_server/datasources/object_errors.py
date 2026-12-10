"""Coded failures of the integrations (object storage, Databricks, hubs).

The cloud client libraries raise their own exception types (botocore ``ClientError``,
``google.api_core`` errors, ``azure.core`` errors, the Databricks connector's ``Error``).
:func:`translate` maps them, by class name, module and error code (never by importing the
library), to an :class:`IntegrationError` whose ``code`` is one of the connect-error codes in
:mod:`pycaret_server.datasources.connect_errors` and whose text is written here, so the
client never sees a bucket name, account id or request id from the vendor's message.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources.base import DatasourceDriverError


class IntegrationError(DatasourceDriverError):
    """A failure with a stable ``code`` (see ``connect_errors.MESSAGES``).

    ``detail=True`` means the text carries a specific, server-written explanation that should be
    shown instead of the generic message of the code.
    """

    def __init__(self, code: str, message: str | None = None, *, detail: bool = False) -> None:
        super().__init__(message or ce.MESSAGES.get(code, code))
        self.code = code
        self.detail = detail and message is not None


class ObjectTooLargeError(IntegrationError):
    """The data is bigger than the configured cap."""

    def __init__(self, message: str) -> None:
        super().__init__(ce.INVALID_CONFIG, message, detail=True)


# botocore / S3-compatible error codes -> connect code.
_S3_CODES: dict[str, str] = {
    "InvalidAccessKeyId": ce.AUTH_FAILED,
    "SignatureDoesNotMatch": ce.AUTH_FAILED,
    "InvalidToken": ce.AUTH_FAILED,
    "ExpiredToken": ce.AUTH_FAILED,
    "TokenRefreshRequired": ce.AUTH_FAILED,
    "AuthorizationHeaderMalformed": ce.INVALID_CONFIG,
    "InvalidClientTokenId": ce.AUTH_FAILED,
    "AccessDenied": ce.PERMISSION_DENIED,
    "AllAccessDisabled": ce.PERMISSION_DENIED,
    "AccountProblem": ce.PERMISSION_DENIED,
    "403": ce.PERMISSION_DENIED,
    "NoSuchBucket": ce.BUCKET_NOT_FOUND,
    "404": ce.BUCKET_NOT_FOUND,
    "NoSuchKey": ce.OBJECT_NOT_FOUND,
    "PermanentRedirect": ce.INVALID_CONFIG,
    "301": ce.INVALID_CONFIG,
}

_GOOGLE_NAMES: dict[str, str] = {
    "Unauthorized": ce.AUTH_FAILED,
    "Unauthenticated": ce.AUTH_FAILED,
    "RefreshError": ce.AUTH_FAILED,
    "DefaultCredentialsError": ce.CREDENTIALS_MISSING,
    "Forbidden": ce.PERMISSION_DENIED,
    "PermissionDenied": ce.PERMISSION_DENIED,
    "NotFound": ce.BUCKET_NOT_FOUND,
    "DeadlineExceeded": ce.TIMEOUT,
    "ServiceUnavailable": ce.HOST_UNREACHABLE,
}

_AZURE_CODES: dict[str, str] = {
    "ContainerNotFound": ce.BUCKET_NOT_FOUND,
    "BlobNotFound": ce.OBJECT_NOT_FOUND,
    "ResourceNotFound": ce.OBJECT_NOT_FOUND,
    "AuthenticationFailed": ce.AUTH_FAILED,
    "AuthorizationFailure": ce.PERMISSION_DENIED,
    "AuthorizationPermissionMismatch": ce.PERMISSION_DENIED,
    "AuthorizationPermissionDenied": ce.PERMISSION_DENIED,
    "InvalidAuthenticationInfo": ce.AUTH_FAILED,
    "AccountIsDisabled": ce.PERMISSION_DENIED,
    "InvalidResourceName": ce.INVALID_CONFIG,
}
_AZURE_NAMES: dict[str, str] = {
    "ClientAuthenticationError": ce.AUTH_FAILED,
    "ResourceNotFoundError": ce.OBJECT_NOT_FOUND,
    "ServiceRequestError": ce.HOST_UNREACHABLE,
    "CredentialUnavailableError": ce.CREDENTIALS_MISSING,
}


def _status(exc: BaseException) -> int | None:
    resp = getattr(exc, "response", None)
    if isinstance(resp, dict):
        meta = resp.get("ResponseMetadata") or {}
        code = meta.get("HTTPStatusCode")
        return int(code) if isinstance(code, int) else None
    for attr in ("status_code", "code", "http_status"):
        v = getattr(exc, attr, None)
        if isinstance(v, int) and 100 <= v < 600:
            return v
    return None


def code_of(exc: BaseException) -> str | None:
    """The connect-error code for a cloud-library exception (``None`` when unknown)."""
    names = {c.__name__ for c in type(exc).__mro__}
    module = type(exc).__module__ or ""
    # botocore: ClientError carries the S3 error code in ``response``.
    if module.startswith(("botocore", "boto3")):
        resp = getattr(exc, "response", None)
        if isinstance(resp, dict):
            err = str(((resp.get("Error") or {}).get("Code")) or "")
            if err in _S3_CODES:
                return _S3_CODES[err]
        if "NoCredentialsError" in names or "PartialCredentialsError" in names:
            return ce.CREDENTIALS_MISSING
        if names & {"EndpointConnectionError", "ConnectionClosedError", "NameResolutionError"}:
            return ce.HOST_UNREACHABLE
        if names & {"ConnectTimeoutError", "ReadTimeoutError"}:
            return ce.TIMEOUT
        if "SSLError" in names:
            return ce.SSL_FAILED
        if "ParamValidationError" in names or "InvalidRegionError" in names:
            return ce.INVALID_CONFIG
        st = _status(exc)
        if st in (401,):
            return ce.AUTH_FAILED
        if st == 403:
            return ce.PERMISSION_DENIED
        if st == 404:
            return ce.BUCKET_NOT_FOUND
        return None
    if module.startswith(("google.", "google_")):
        for name, code in _GOOGLE_NAMES.items():
            if name in names:
                return code
        return None
    if module.startswith("azure"):
        err = getattr(exc, "error_code", None)
        err = getattr(err, "value", err)
        if isinstance(err, str) and err in _AZURE_CODES:
            return _AZURE_CODES[err]
        for name, code in _AZURE_NAMES.items():
            if name in names:
                return code
        st = _status(exc)
        if st == 401:
            return ce.AUTH_FAILED
        if st == 403:
            return ce.PERMISSION_DENIED
        if st == 404:
            return ce.OBJECT_NOT_FOUND
        return None
    return None


def translate(exc: BaseException) -> BaseException:
    """``exc`` as an :class:`IntegrationError` when its code is recognised, else unchanged."""
    if isinstance(exc, IntegrationError):
        return exc
    code = code_of(exc)
    if code is None:
        return exc
    out = IntegrationError(code)
    out.__cause__ = exc
    return out


def raise_translated(exc: BaseException) -> Any:
    """Raise the translated form of ``exc`` (for ``except Exception as exc`` handlers)."""
    t = translate(exc)
    if t is exc:
        raise exc
    raise t from exc
