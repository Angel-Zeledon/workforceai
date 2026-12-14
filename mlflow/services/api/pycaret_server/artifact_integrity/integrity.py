"""Signed checksums for serialized artifacts (pickle, joblib, keras).

Why: the server unpickles model bytes from the object store. Anyone who can
write there could otherwise get code executed on the API host. Every serialized
artifact written through an ObjectStore gets a sidecar ``<key>.sig`` holding
``{"sha256", "hmac"}``; the loader recomputes both before ``loads``.

The HMAC key is derived from the server secret, so a writer who cannot read
the server secret cannot forge a valid signature. A *missing* sidecar is
allowed (artifacts created before this existed) unless
``PYCARET_ARTIFACT_REQUIRE_SIGNATURE=true``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os

SERIALIZED_SUFFIXES = (".pkl", ".pickle", ".joblib", ".keras", ".h5")
SIG_SUFFIX = ".sig"


class ArtifactIntegrityError(RuntimeError):
    """The artifact bytes do not match the signature recorded when it was written."""

    code = "artifact_integrity_failed"


def is_serialized(key: str) -> bool:
    return key.lower().endswith(SERIALIZED_SUFFIXES)


def _key() -> bytes:
    from pycaret_server.config import get_settings

    secret = (get_settings().jwt_secret or "").encode()
    return hashlib.sha256(b"mlflow-es/artifact-integrity/v1|" + secret).digest()


def sign(blob: bytes) -> bytes:
    """Return the sidecar content for ``blob``."""
    return sign_digest(hashlib.sha256(blob).hexdigest())


def sign_digest(digest: str) -> bytes:
    """Sidecar content for a SHA-256 hex digest computed while streaming (``put_file``)."""
    mac = hmac.new(_key(), digest.encode(), hashlib.sha256).hexdigest()
    return json.dumps({"sha256": digest, "hmac": mac, "v": 1}).encode()


class HashingReader:
    """File wrapper that hashes what is read through it (streamed uploads are signed too)."""

    def __init__(self, fp) -> None:  # noqa: ANN001
        self._fp = fp
        self._h = hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        chunk = self._fp.read(size)
        if chunk:
            self._h.update(chunk)
        return chunk

    def hexdigest(self) -> str:
        return self._h.hexdigest()


def read_verified(uri: str, store=None) -> bytes:  # noqa: ANN001
    """Bytes of a stored artifact, refused unless they match their sidecar (INT22 seam).

    For every reader that hands stored model bytes to ``pickle`` / ``cloudpickle``
    outside ``serving.DeploymentRegistry`` (scale batch scoring, scale agent tasks).
    """
    if store is None:
        from pycaret_server.storage import get_object_store

        store = get_object_store()
    blob = store.get_bytes(uri)
    try:
        sidecar = store.get_bytes(uri + SIG_SUFFIX)
    except Exception:  # noqa: BLE001 - no signature stored (older artifact)
        sidecar = None
    verify(blob, sidecar, name=uri)
    return blob


def verify(blob: bytes, sidecar: bytes | None, *, name: str = "artifact") -> None:
    """Raise :class:`ArtifactIntegrityError` unless ``blob`` matches ``sidecar``.

    ``sidecar is None`` (no signature stored) passes unless signatures are required.
    """
    if sidecar is None:
        if os.environ.get("PYCARET_ARTIFACT_REQUIRE_SIGNATURE", "").lower() in ("1", "true", "yes"):
            raise ArtifactIntegrityError(f"{name}: signature required but missing")
        return
    try:
        meta = json.loads(sidecar)
        want_digest, want_mac = str(meta["sha256"]), str(meta["hmac"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ArtifactIntegrityError(f"{name}: unreadable signature") from exc
    digest = hashlib.sha256(blob).hexdigest()
    mac = hmac.new(_key(), digest.encode(), hashlib.sha256).hexdigest()
    if not (hmac.compare_digest(digest, want_digest) and hmac.compare_digest(mac, want_mac)):
        raise ArtifactIntegrityError(f"{name}: checksum or signature mismatch")


def to_api_error(exc: BaseException):
    """A coded 409 for a refused artifact (the stored bytes were changed)."""
    from fastapi import status

    from pycaret_server.errors import ApiError

    return ApiError(
        status.HTTP_409_CONFLICT,
        "artifact_integrity_failed",
        "The stored model file does not match its signature, so it was not loaded.",
    )
