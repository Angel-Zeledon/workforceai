"""S3-compatible ObjectStore driver.

Used for both AWS S3 and MinIO (the latter via ``endpoint_url``).
``boto3`` is an optional dependency — kept out of the base install so a
SQLite + local-fs dev path doesn't pay the cost.

The constructor refuses to start without an explicit ``bucket`` —
losing the bucket name silently was the most common foot-gun in v1.
"""

from __future__ import annotations

from typing import BinaryIO
from urllib.parse import urlparse

from pycaret_server.storage.base import ObjectStore, ObjectStoreError


def resolve_signing_endpoint(
    *, public_endpoint_url: str | None, endpoint_url: str | None
) -> tuple[bool, str | None]:
    """Decide whether a presigned URL would be reachable by a browser.

    Returns ``(can_presign, endpoint_to_sign_against)``.

    Keys off whether a *custom* endpoint is configured rather than off the
    backend name: ``storage/factory.py`` resolves ``s3`` and ``minio``
    through the same branch, so the driver never learns which one the
    operator wrote.

    A custom endpoint that happens to be public is treated as unreachable
    until ``PYCARET_STORAGE_PUBLIC_ENDPOINT_URL`` says otherwise. That is
    the safe direction to be wrong in — the caller falls back to streaming
    through the API, so a slow download beats a dead redirect.
    """
    if public_endpoint_url:
        return True, public_endpoint_url
    if endpoint_url:
        return False, None
    return True, None


class S3ObjectStore(ObjectStore):
    """Boto3-backed ObjectStore. Stores blobs at ``s3://<bucket>/<key>``."""

    scheme = "s3"

    def __init__(
        self,
        *,
        bucket: str,
        region: str = "us-east-1",
        endpoint_url: str | None = None,
        public_endpoint_url: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
    ) -> None:
        if not bucket:
            raise ObjectStoreError(
                "S3ObjectStore requires a bucket name (set PYCARET_STORAGE_BUCKET)"
            )
        try:
            import boto3  # type: ignore[import-not-found]
        except ImportError as exc:  # noqa: BLE001
            raise ObjectStoreError(
                "boto3 is not installed; pip install pycaret-server[s3]"
            ) from exc
        self._bucket = bucket
        self._client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
        )
        self._can_presign, signing_endpoint = resolve_signing_endpoint(
            public_endpoint_url=public_endpoint_url, endpoint_url=endpoint_url
        )
        # Presigned URLs are signed for a specific host (SigV4 covers the
        # Host header), so signing for a public endpoint needs its own
        # client. Reuse the main one when the endpoint is unchanged.
        if self._can_presign and signing_endpoint not in (None, endpoint_url):
            self._signing_client = boto3.client(
                "s3",
                region_name=region,
                endpoint_url=signing_endpoint,
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
            )
        else:
            self._signing_client = self._client

    # ─────────────────────────────────────────────────── URI helpers

    def _uri_for(self, key: str) -> str:
        return f"s3://{self._bucket}/{key.lstrip('/')}"

    def _key_for(self, uri: str) -> str:
        parsed = urlparse(uri)
        if parsed.scheme != "s3":
            raise ObjectStoreError(f"not an s3 URI: {uri}")
        if parsed.netloc != self._bucket:
            raise ObjectStoreError(
                f"URI bucket {parsed.netloc!r} != driver bucket {self._bucket!r}"
            )
        return parsed.path.lstrip("/")

    # ─────────────────────────────────────────────────── protocol impl

    def put_bytes(self, key: str, blob: bytes) -> str:
        self._client.put_object(Bucket=self._bucket, Key=key.lstrip("/"), Body=blob)
        from pycaret_server.artifact_integrity import integrity

        if integrity.is_serialized(key):
            self._client.put_object(
                Bucket=self._bucket,
                Key=key.lstrip("/") + integrity.SIG_SUFFIX,
                Body=integrity.sign(blob),
            )
        return self._uri_for(key)

    def put_file(self, key: str, fp: BinaryIO) -> str:
        from pycaret_server.artifact_integrity import integrity

        if not integrity.is_serialized(key):
            self._client.upload_fileobj(fp, self._bucket, key.lstrip("/"))
            return self._uri_for(key)
        src = integrity.HashingReader(fp)
        self._client.upload_fileobj(src, self._bucket, key.lstrip("/"))
        self._client.put_object(
            Bucket=self._bucket,
            Key=key.lstrip("/") + integrity.SIG_SUFFIX,
            Body=integrity.sign_digest(src.hexdigest()),
        )
        return self._uri_for(key)

    def get_bytes(self, uri: str) -> bytes:
        key = self._key_for(uri)
        resp = self._client.get_object(Bucket=self._bucket, Key=key)
        return resp["Body"].read()

    def open(self, uri: str) -> BinaryIO:
        # boto3's StreamingBody quacks like a file enough for our reads.
        key = self._key_for(uri)
        resp = self._client.get_object(Bucket=self._bucket, Key=key)
        return resp["Body"]  # type: ignore[no-any-return]

    def exists(self, uri: str) -> bool:
        try:
            self._client.head_object(Bucket=self._bucket, Key=self._key_for(uri))
            return True
        except Exception:  # noqa: BLE001 — botocore.exceptions.ClientError 404 etc
            return False

    def delete(self, uri: str) -> None:
        try:
            self._client.delete_object(Bucket=self._bucket, Key=self._key_for(uri))
        except Exception:  # noqa: BLE001
            pass  # idempotent

    def size(self, uri: str) -> int | None:
        try:
            resp = self._client.head_object(Bucket=self._bucket, Key=self._key_for(uri))
            return int(resp["ContentLength"])
        except Exception:  # noqa: BLE001
            return None

    def presigned_url(self, uri: str, *, expires_in: int = 3600) -> str | None:
        """Return a browser-usable URL, or ``None`` to make the caller stream.

        ``None`` is not an error path — ``api/runs.py`` falls back to
        streaming the object through the API, which is correct for an
        object store that is only reachable inside the deploy's network.
        """
        if not self._can_presign:
            return None
        try:
            return self._signing_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._bucket, "Key": self._key_for(uri)},
                ExpiresIn=expires_in,
            )
        except Exception:  # noqa: BLE001
            return None
