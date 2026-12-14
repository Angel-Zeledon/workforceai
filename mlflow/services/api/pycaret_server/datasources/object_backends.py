"""Object-storage backends: one tiny interface over S3, GCS and Azure Blob.

The driver (``object_driver.py``) only needs five things from a store: list under a prefix
(one level or recursive, paged), read a byte range, learn an object's size, write an object and
check that the bucket answers. Each backend wraps the vendor's official client
(``boto3``, ``google-cloud-storage``, ``azure-storage-blob``); the clients are built by the
``_s3_client`` / ``_gcs_client`` / ``_azure_container`` factories so tests can replace them
with fakes (or ``moto`` for S3) without the real libraries being importable.

Credentials never live in the connection ``config``: the linked secret carries them
(``parse_*_secret``). Using the server's own cloud identity ("ambient": IAM role, instance
profile, managed identity) is the operator's switch (``object_allow_ambient_credentials``),
the same rule as BigQuery's Application Default Credentials.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources.object_errors import IntegrationError, raise_translated
from pycaret_server.security.egress import checked_bucket

KINDS = ("s3", "gcs", "azure_blob", "adls_gen2")

#: Seconds before a cloud call gives up (connect / read).
CONNECT_TIMEOUT_S = 10
READ_TIMEOUT_S = 60


@dataclass(frozen=True)
class ObjectInfo:
    key: str
    size: int | None = None
    modified: str | None = None


@dataclass
class Listing:
    prefixes: list[str] = field(default_factory=list)
    objects: list[ObjectInfo] = field(default_factory=list)
    next_cursor: str | None = None


class ObjectBackend:
    """What the object driver needs from a store (see the module docstring)."""

    def check(self, prefix: str = "") -> None:
        raise NotImplementedError

    def list(
        self, prefix: str = "", *, cursor: str | None = None, limit: int = 200, delimiter: bool = True
    ) -> Listing:
        raise NotImplementedError

    def read(self, key: str, offset: int = 0, length: int | None = None) -> bytes:
        raise NotImplementedError

    def size(self, key: str) -> int | None:
        raise NotImplementedError

    def write(self, key: str, data: bytes, content_type: str | None = None) -> None:
        raise NotImplementedError

    def exists(self, key: str) -> bool:
        try:
            return self.size(key) is not None
        except IntegrationError as exc:
            if exc.code == ce.OBJECT_NOT_FOUND:
                return False
            raise

    def walk(self, prefix: str, *, page_size: int = 500) -> Iterator[ObjectInfo]:
        """Every object under ``prefix``, recursively, in key order."""
        cursor: str | None = None
        while True:
            page = self.list(prefix, cursor=cursor, limit=page_size, delimiter=False)
            yield from page.objects
            cursor = page.next_cursor
            if not cursor:
                return


# ------------------------------------------------------------------ credentials


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def ambient_allowed(scope: str) -> None:
    """Raise unless the operator lets connections use the server's own cloud identity for ``scope``.

    ``scope`` is the bucket (S3 / GCS) or storage account (Azure) the connection names.
    """
    s = _settings()
    if not s.object_allow_ambient_credentials:
        raise IntegrationError(ce.AMBIENT_CREDENTIALS_DISABLED)
    scopes = {p.strip() for p in (s.object_ambient_scopes or "").split(",") if p.strip()}
    if scopes and scope not in scopes:
        raise IntegrationError(
            ce.AMBIENT_CREDENTIALS_DISABLED,
            "This bucket or account cannot use the server's own cloud identity. Link a secret "
            "with credentials, or ask the operator to add it to PYCARET_OBJECT_AMBIENT_SCOPES.",
            detail=True,
        )


def _json_object(secret: str | None) -> dict[str, Any] | None:
    if not secret or not secret.lstrip().startswith("{"):
        return None
    try:
        val = json.loads(secret)
    except json.JSONDecodeError as exc:
        raise IntegrationError(
            ce.INVALID_CONFIG, "The secret is not valid JSON.", detail=True
        ) from exc
    if not isinstance(val, dict):
        raise IntegrationError(ce.INVALID_CONFIG, "The secret must be a JSON object.", detail=True)
    return val


def parse_s3_secret(secret: str | None) -> dict[str, str] | None:
    """``{access_key_id, secret_access_key, session_token?}`` from the secret, ``None`` if absent.

    Accepts JSON with those fields (``AccessKeyId`` / ``SecretAccessKey`` spellings too) or
    ``ACCESS_KEY_ID:SECRET_ACCESS_KEY``.
    """
    if not secret or not secret.strip():
        return None
    obj = _json_object(secret)
    if obj is None:
        if ":" not in secret:
            raise IntegrationError(
                ce.INVALID_CONFIG,
                "The S3 secret must be JSON with access_key_id and secret_access_key, "
                "or ACCESS_KEY_ID:SECRET_ACCESS_KEY.",
                detail=True,
            )
        ak, sk = secret.strip().split(":", 1)
        obj = {"access_key_id": ak, "secret_access_key": sk}
    ak = obj.get("access_key_id") or obj.get("AccessKeyId") or obj.get("aws_access_key_id")
    sk = obj.get("secret_access_key") or obj.get("SecretAccessKey") or obj.get("aws_secret_access_key")
    if not ak or not sk:
        raise IntegrationError(
            ce.INVALID_CONFIG,
            "The S3 secret needs access_key_id and secret_access_key.",
            detail=True,
        )
    out = {"access_key_id": str(ak).strip(), "secret_access_key": str(sk).strip()}
    token = obj.get("session_token") or obj.get("SessionToken") or obj.get("aws_session_token")
    if token:
        out["session_token"] = str(token).strip()
    return out


_GOOGLE_TOKEN_URIS = frozenset(
    {
        "https://oauth2.googleapis.com/token",
        "https://accounts.google.com/o/oauth2/token",
        "https://www.googleapis.com/oauth2/v4/token",
    }
)


def parse_gcs_secret(secret: str | None) -> dict[str, Any] | None:
    """The service-account key with every endpoint pinned to Google, ``None`` if absent."""
    if not secret or not secret.strip():
        return None
    info = _json_object(secret)
    if info is None:
        raise IntegrationError(
            ce.INVALID_CONFIG,
            "The Google Cloud Storage secret must be the full service-account key file (JSON).",
            detail=True,
        )
    if str(info.get("token_uri") or "").strip() not in _GOOGLE_TOKEN_URIS:
        raise IntegrationError(
            ce.INVALID_CONFIG,
            "The service-account key's token_uri must be https://oauth2.googleapis.com/token.",
            detail=True,
        )
    if info.get("universe_domain") not in (None, "", "googleapis.com"):
        raise IntegrationError(
            ce.INVALID_CONFIG,
            "The service-account key's universe_domain must be googleapis.com.",
            detail=True,
        )
    return {**info, "token_uri": "https://oauth2.googleapis.com/token"}


def parse_azure_secret(secret: str | None) -> dict[str, str] | None:
    """``{account_key}`` | ``{sas_token}`` | ``{tenant_id, client_id, client_secret}``.

    A plain string is a SAS token when it starts with ``?`` or holds ``sig=``, else an account key.
    """
    if not secret or not secret.strip():
        return None
    obj = _json_object(secret)
    if obj is None:
        text = secret.strip()
        if text.startswith("?") or "sig=" in text:
            return {"sas_token": text.lstrip("?")}
        return {"account_key": text}
    out: dict[str, str] = {}
    for key in ("account_key", "sas_token", "tenant_id", "client_id", "client_secret"):
        if obj.get(key):
            out[key] = str(obj[key]).strip()
    if "sas_token" in out:
        out["sas_token"] = out["sas_token"].lstrip("?")
    if "connection_string" in obj:
        raise IntegrationError(
            ce.INVALID_CONFIG,
            "Connection strings are not accepted (they can name any endpoint). Use the account "
            "key, a SAS token or a service principal.",
            detail=True,
        )
    sp = {"tenant_id", "client_id", "client_secret"}
    if not (out.get("account_key") or out.get("sas_token") or sp <= set(out)):
        raise IntegrationError(
            ce.INVALID_CONFIG,
            "The Azure secret needs account_key, sas_token, or tenant_id + client_id + client_secret.",
            detail=True,
        )
    return out


# ---------------------------------------------------------------------------- S3


def s3_endpoint(config: dict[str, Any]) -> tuple[str | None, str, str]:
    """``(endpoint_url, region, addressing_style)`` for an S3 connection (after the egress check)."""
    provider = str(config.get("provider") or "aws").lower()
    region = str(config.get("region") or "us-east-1").strip().lower()
    endpoint = str(config.get("endpoint_url") or "").strip() or None
    if provider == "aws":
        return endpoint, region, "path" if endpoint else "auto"
    if provider == "r2":
        acct = str(config.get("account_id") or "").strip().lower()
        return endpoint or f"https://{acct}.r2.cloudflarestorage.com", "auto", "path"
    if provider == "wasabi":
        return endpoint or f"https://s3.{region}.wasabisys.com", region, "path"
    return endpoint, region, "path"  # minio and other S3-compatible stores


def _s3_client(config: dict[str, Any], secret: str | None) -> Any:
    """A boto3 S3 client for the connection (replaced by tests)."""
    import boto3
    from botocore.config import Config

    bucket = checked_bucket(config.get("bucket"))
    creds = parse_s3_secret(secret)
    role_arn = str(config.get("role_arn") or "").strip()
    endpoint, region, style = s3_endpoint(config)
    base: dict[str, Any] = {}
    if creds:
        base = {
            "aws_access_key_id": creds["access_key_id"],
            "aws_secret_access_key": creds["secret_access_key"],
        }
        if creds.get("session_token"):
            base["aws_session_token"] = creds["session_token"]
    else:
        ambient_allowed(bucket)
    session = boto3.session.Session(region_name=region, **base)
    if role_arn:
        sts = session.client(
            "sts", config=Config(connect_timeout=CONNECT_TIMEOUT_S, read_timeout=READ_TIMEOUT_S)
        )
        params: dict[str, Any] = {
            "RoleArn": role_arn,
            "RoleSessionName": "mymlflow",
            "DurationSeconds": 3600,
        }
        if config.get("external_id"):
            params["ExternalId"] = str(config["external_id"])
        got = sts.assume_role(**params)["Credentials"]
        session = boto3.session.Session(
            region_name=region,
            aws_access_key_id=got["AccessKeyId"],
            aws_secret_access_key=got["SecretAccessKey"],
            aws_session_token=got["SessionToken"],
        )
    return session.client(
        "s3",
        endpoint_url=endpoint,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": style},
            connect_timeout=CONNECT_TIMEOUT_S,
            read_timeout=READ_TIMEOUT_S,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


class S3Backend(ObjectBackend):
    def __init__(self, client: Any, bucket: str) -> None:
        self._c = client
        self._bucket = bucket

    def check(self, prefix: str = "") -> None:
        try:
            self._c.list_objects_v2(Bucket=self._bucket, Prefix=prefix, MaxKeys=1)
        except Exception as exc:  # noqa: BLE001
            # A policy that only allows reading one file still lets that file be read.
            code = str(((getattr(exc, "response", None) or {}).get("Error") or {}).get("Code") or "")
            if code in ("AccessDenied", "403") and prefix and not prefix.endswith("/"):
                try:
                    self._c.head_object(Bucket=self._bucket, Key=prefix)
                    return
                except Exception as exc2:  # noqa: BLE001
                    raise_translated(exc2)
            raise_translated(exc)

    def list(
        self, prefix: str = "", *, cursor: str | None = None, limit: int = 200, delimiter: bool = True
    ) -> Listing:
        kw: dict[str, Any] = {"Bucket": self._bucket, "Prefix": prefix, "MaxKeys": int(limit)}
        if delimiter:
            kw["Delimiter"] = "/"
        if cursor:
            kw["ContinuationToken"] = cursor
        try:
            resp = self._c.list_objects_v2(**kw)
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)
        out = Listing()
        for p in resp.get("CommonPrefixes") or []:
            out.prefixes.append(str(p["Prefix"]))
        for o in resp.get("Contents") or []:
            lm = o.get("LastModified")
            out.objects.append(
                ObjectInfo(
                    str(o["Key"]),
                    int(o["Size"]) if o.get("Size") is not None else None,
                    lm.isoformat() if hasattr(lm, "isoformat") else (str(lm) if lm else None),
                )
            )
        out.next_cursor = resp.get("NextContinuationToken") if resp.get("IsTruncated") else None
        return out

    def read(self, key: str, offset: int = 0, length: int | None = None) -> bytes:
        kw: dict[str, Any] = {"Bucket": self._bucket, "Key": key}
        if offset or length is not None:
            end = "" if length is None else str(offset + length - 1)
            kw["Range"] = f"bytes={offset}-{end}"
        try:
            return self._c.get_object(**kw)["Body"].read()
        except Exception as exc:  # noqa: BLE001
            code = str(((getattr(exc, "response", None) or {}).get("Error") or {}).get("Code") or "")
            if code == "InvalidRange":
                return b""
            raise_translated(exc)

    def size(self, key: str) -> int | None:
        try:
            return int(self._c.head_object(Bucket=self._bucket, Key=key)["ContentLength"])
        except Exception as exc:  # noqa: BLE001
            code = str(((getattr(exc, "response", None) or {}).get("Error") or {}).get("Code") or "")
            if code in ("404", "NoSuchKey", "NotFound"):
                raise IntegrationError(ce.OBJECT_NOT_FOUND) from exc
            raise_translated(exc)

    def write(self, key: str, data: bytes, content_type: str | None = None) -> None:
        kw: dict[str, Any] = {"Bucket": self._bucket, "Key": key, "Body": data}
        if content_type:
            kw["ContentType"] = content_type
        try:
            self._c.put_object(**kw)
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)


# --------------------------------------------------------------------------- GCS


def _gcs_client(config: dict[str, Any], secret: str | None) -> Any:
    """A google-cloud-storage client (replaced by tests)."""
    from google.cloud import storage

    bucket = checked_bucket(config.get("bucket"))
    info = parse_gcs_secret(secret)
    project = config.get("project_id") or (info or {}).get("project_id")
    if info:
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/devstorage.read_write"]
        )
        return storage.Client(project=project, credentials=creds)
    ambient_allowed(bucket)
    return storage.Client(project=project)


class GcsBackend(ObjectBackend):
    def __init__(self, client: Any, bucket: str) -> None:
        self._c = client
        self._name = bucket

    def check(self, prefix: str = "") -> None:
        try:
            next(iter(self._c.list_blobs(self._name, prefix=prefix, max_results=1)), None)
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)

    def list(
        self, prefix: str = "", *, cursor: str | None = None, limit: int = 200, delimiter: bool = True
    ) -> Listing:
        try:
            it = self._c.list_blobs(
                self._name,
                prefix=prefix,
                delimiter="/" if delimiter else None,
                max_results=int(limit),
                page_token=cursor or None,
            )
            page = next(iter(it.pages), [])
            blobs = list(page)
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)
        out = Listing()
        out.prefixes = sorted(str(p) for p in (getattr(it, "prefixes", None) or ()))
        for b in blobs:
            upd = getattr(b, "updated", None)
            out.objects.append(
                ObjectInfo(
                    str(b.name),
                    int(b.size) if getattr(b, "size", None) is not None else None,
                    upd.isoformat() if hasattr(upd, "isoformat") else None,
                )
            )
        out.next_cursor = getattr(it, "next_page_token", None) or None
        return out

    def read(self, key: str, offset: int = 0, length: int | None = None) -> bytes:
        try:
            blob = self._c.bucket(self._name).blob(key)
            end = None if length is None else offset + length - 1
            return blob.download_as_bytes(start=offset or None, end=end)
        except Exception as exc:  # noqa: BLE001
            if type(exc).__name__ == "RequestRangeNotSatisfiable":
                return b""
            raise_translated(exc)

    def size(self, key: str) -> int | None:
        try:
            blob = self._c.bucket(self._name).get_blob(key)
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)
        if blob is None:
            raise IntegrationError(ce.OBJECT_NOT_FOUND)
        return int(blob.size) if blob.size is not None else None

    def write(self, key: str, data: bytes, content_type: str | None = None) -> None:
        try:
            self._c.bucket(self._name).blob(key).upload_from_string(
                data, content_type=content_type or "application/octet-stream"
            )
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)


# ------------------------------------------------------------------------- Azure


def azure_account_url(config: dict[str, Any]) -> str:
    endpoint = str(config.get("endpoint_url") or "").strip()
    if endpoint:
        return endpoint.rstrip("/")
    suffix = str(config.get("endpoint_suffix") or "core.windows.net").strip().lower()
    return f"https://{str(config.get('account') or '').strip().lower()}.blob.{suffix}"


def _azure_container(config: dict[str, Any], secret: str | None) -> Any:
    """An azure-storage-blob ``ContainerClient`` (replaced by tests)."""
    from azure.storage.blob import ContainerClient

    container = checked_bucket(config.get("container") or config.get("bucket"))
    account = str(config.get("account") or "").strip().lower()
    creds = parse_azure_secret(secret)
    url = azure_account_url(config)
    credential: Any
    if creds is None:
        ambient_allowed(account)
        from azure.identity import DefaultAzureCredential

        credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
    elif creds.get("account_key"):
        credential = {"account_name": account, "account_key": creds["account_key"]}
    elif creds.get("sas_token"):
        credential = creds["sas_token"]
    else:
        from azure.identity import ClientSecretCredential

        credential = ClientSecretCredential(
            creds["tenant_id"], creds["client_id"], creds["client_secret"]
        )
    return ContainerClient(
        url,
        container_name=container,
        credential=credential,
        connection_timeout=CONNECT_TIMEOUT_S,
        read_timeout=READ_TIMEOUT_S,
    )


class AzureBackend(ObjectBackend):
    def __init__(self, container: Any) -> None:
        self._c = container

    def check(self, prefix: str = "") -> None:
        try:
            next(iter(self._c.list_blobs(name_starts_with=prefix or None, results_per_page=1)), None)
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)

    def list(
        self, prefix: str = "", *, cursor: str | None = None, limit: int = 200, delimiter: bool = True
    ) -> Listing:
        out = Listing()
        try:
            if delimiter:
                pager = self._c.walk_blobs(
                    name_starts_with=prefix or None, delimiter="/", results_per_page=int(limit)
                ).by_page(continuation_token=cursor or None)
            else:
                pager = self._c.list_blobs(
                    name_starts_with=prefix or None, results_per_page=int(limit)
                ).by_page(continuation_token=cursor or None)
            items = list(next(iter(pager), []))
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)
        for it in items:
            if not (type(it).__name__ == "BlobPrefix" or hasattr(it, "prefix")):
                lm = getattr(it, "last_modified", None)
                out.objects.append(
                    ObjectInfo(
                        str(it.name),
                        int(it.size) if getattr(it, "size", None) is not None else None,
                        lm.isoformat() if hasattr(lm, "isoformat") else None,
                    )
                )
            else:  # BlobPrefix
                out.prefixes.append(str(it.name))
        out.next_cursor = getattr(pager, "continuation_token", None) or None
        return out

    def read(self, key: str, offset: int = 0, length: int | None = None) -> bytes:
        try:
            kw: dict[str, Any] = {}
            if offset or length is not None:
                kw = {"offset": offset, "length": length}
            return self._c.download_blob(key, **kw).readall()
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) == 416:
                return b""
            raise_translated(exc)

    def size(self, key: str) -> int | None:
        try:
            props = self._c.get_blob_client(key).get_blob_properties()
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)
        return int(props.size) if getattr(props, "size", None) is not None else None

    def write(self, key: str, data: bytes, content_type: str | None = None) -> None:
        try:
            kw: dict[str, Any] = {"overwrite": True}
            if content_type:
                from azure.storage.blob import ContentSettings

                kw["content_settings"] = ContentSettings(content_type=content_type)
            self._c.upload_blob(key, data, **kw)
        except Exception as exc:  # noqa: BLE001
            raise_translated(exc)


# ----------------------------------------------------------------------- factory


def build_backend(kind: str, config: dict[str, Any], secret: str | None) -> ObjectBackend:
    """The backend of a connection, after the egress check (raises ``EgressBlockedError``)."""
    from pycaret_server.security.egress import object_store_host

    object_store_host(kind, config)
    if kind == "s3":
        return S3Backend(_s3_client(config, secret), checked_bucket(config.get("bucket")))
    if kind == "gcs":
        return GcsBackend(_gcs_client(config, secret), checked_bucket(config.get("bucket")))
    if kind in ("azure_blob", "adls_gen2"):  # ADLS Gen2 is read through the same blob endpoint
        return AzureBackend(_azure_container(config, secret))
    raise IntegrationError(ce.INVALID_CONFIG, f"{kind} is not an object storage kind.", detail=True)
