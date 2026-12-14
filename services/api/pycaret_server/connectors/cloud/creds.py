"""Sign-in helpers shared by the cloud connectors.

Each helper turns the connection's secret (never logged) into a client credential. Without a
secret the server's own cloud identity is used only when the operator allowed it for that scope
(``object_backends.ambient_allowed``), the same rule the bucket connectors follow.
"""

from __future__ import annotations

import re
from typing import Any

from pycaret_server.connectors import errors as cerr
from pycaret_server.datasources.object_backends import (
    ambient_allowed,
    parse_azure_secret,
    parse_gcs_secret,
    parse_s3_secret,
)
from pycaret_server.datasources.sql_guard import InvalidNameError

_REGION = re.compile(r"[a-z]{2}(?:-[a-z]+)+-\d")
_AZURE_ENTRA_SCOPE = "https://ossrdbms-aad.database.windows.net/.default"
GOOGLE_READONLY = "https://www.googleapis.com/auth/cloud-platform.read-only"


def checked_region(config: dict[str, Any], key: str = "region") -> str:
    region = str(config.get(key) or "").strip().lower()
    if not _REGION.fullmatch(region):
        raise InvalidNameError("The region must look like us-east-1 or eu-west-2.")
    return region


def aws_session(config: dict[str, Any], secret: str | None, *, scope: str) -> Any:
    """A boto3 session from the AWS-keys secret (or the server's identity when allowed).

    ``role_arn`` (optional) is assumed on top, like the S3 connector does.
    """
    import boto3

    region = checked_region(config)
    creds = parse_s3_secret(secret)
    base: dict[str, Any] = {}
    if creds:
        base = {
            "aws_access_key_id": creds["access_key_id"],
            "aws_secret_access_key": creds["secret_access_key"],
        }
        if creds.get("session_token"):
            base["aws_session_token"] = creds["session_token"]
    else:
        ambient_allowed(scope)
    session = boto3.session.Session(region_name=region, **base)
    role_arn = str(config.get("role_arn") or "").strip()
    if role_arn:
        params: dict[str, Any] = {
            "RoleArn": role_arn,
            "RoleSessionName": "mymlflow",
            "DurationSeconds": 3600,
        }
        if config.get("external_id"):
            params["ExternalId"] = str(config["external_id"])
        got = session.client("sts").assume_role(**params)["Credentials"]
        session = boto3.session.Session(
            region_name=region,
            aws_access_key_id=got["AccessKeyId"],
            aws_secret_access_key=got["SecretAccessKey"],
            aws_session_token=got["SessionToken"],
        )
    return session


def aws_credentials_kwargs(config: dict[str, Any], secret: str | None, *, scope: str) -> dict[str, Any]:
    """Frozen credentials as keyword arguments for libraries that take keys (PyAthena)."""
    frozen = aws_session(config, secret, scope=scope).get_credentials()
    if frozen is None:
        raise cerr.coded(cerr.IAM_AUTH_FAILED)
    frozen = frozen.get_frozen_credentials()
    out = {
        "aws_access_key_id": frozen.access_key,
        "aws_secret_access_key": frozen.secret_key,
    }
    if frozen.token:
        out["aws_session_token"] = frozen.token
    return out


def google_credentials(secret: str | None, *, scopes: list[str], scope_name: str) -> Any:
    """Service-account credentials from the key secret, else the server identity if allowed."""
    info = parse_gcs_secret(secret)
    if info:
        from google.oauth2 import service_account

        return service_account.Credentials.from_service_account_info(info, scopes=scopes)
    ambient_allowed(scope_name)
    import google.auth

    creds, _project = google.auth.default(scopes=scopes)
    return creds


def google_project(config: dict[str, Any], secret: str | None) -> str | None:
    project = str(config.get("project_id") or "").strip()
    if project:
        return project
    info = parse_gcs_secret(secret)
    return (info or {}).get("project_id")


def azure_credential(secret: str | None, *, scope: str) -> Any:
    """A service-principal credential from the secret, else the server identity if allowed."""
    parsed = parse_azure_secret(secret)
    if parsed and {"tenant_id", "client_id", "client_secret"} <= set(parsed):
        from azure.identity import ClientSecretCredential

        return ClientSecretCredential(
            parsed["tenant_id"], parsed["client_id"], parsed["client_secret"]
        )
    if parsed is not None:
        raise cerr.coded(
            cerr.IAM_AUTH_FAILED,
            "This connection needs a service principal (tenant_id, client_id, client_secret).",
            detail=True,
        )
    ambient_allowed(scope)
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential(exclude_interactive_browser_credential=True)


def azure_db_token(config: dict[str, Any], secret: str | None, *, scope: str) -> str:
    """An Entra access token for Azure Database for PostgreSQL / MySQL (used as the password)."""
    auth = str(config.get("auth") or "password")
    if auth == "entra_token":
        if not secret or not secret.strip():
            raise cerr.coded(cerr.IAM_AUTH_FAILED)
        return secret.strip()
    if auth == "entra_msi":
        ambient_allowed(scope)
        from azure.identity import ManagedIdentityCredential

        client_id = str(config.get("client_id") or "").strip() or None
        cred: Any = ManagedIdentityCredential(client_id=client_id)
    elif auth == "entra_service_principal":
        cred = azure_credential(secret, scope=scope)
    else:
        raise InvalidNameError("This sign-in method is not available for this database.")
    return str(cred.get_token(_AZURE_ENTRA_SCOPE).token)
