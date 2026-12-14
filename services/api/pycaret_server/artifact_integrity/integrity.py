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
    digest = hashlib.sha256(blob).hexdigest()
    mac = hmac.new(_key(), digest.encode(), hashlib.sha256).hexdigest()
    return json.dumps({"sha256": digest, "hmac": mac, "v": 1}).encode()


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
