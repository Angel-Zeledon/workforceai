"""Ed25519 signing of evidence-pack manifests with a server key.

The private key is derived (HKDF-SHA256) from ``PYCARET_EVIDENCE_SIGNING_KEY`` when set, else from
``PYCARET_SECRETS_KEY``, else from the JWT secret (development only). Nothing is stored. The public
key is published by ``GET /evidence/public-key`` so an auditor can pin its ``key_id``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

ALGORITHM = "Ed25519"
_INFO = b"mlflow-es/evidence/v1"


def key_id_of(public_raw: bytes) -> str:
    """First 16 hex characters of the SHA-256 of the raw public key."""
    return hashlib.sha256(public_raw).hexdigest()[:16]


@lru_cache(maxsize=8)
def _private(ikm: bytes) -> Ed25519PrivateKey:
    seed = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO).derive(ikm)
    return Ed25519PrivateKey.from_private_bytes(seed)


def _ikm() -> bytes:
    from pycaret_server.config import get_settings

    s = get_settings()
    for value in (s.evidence_signing_key, s.secrets_key, s.jwt_secret):
        if value:
            return str(value).encode("utf-8")
    raise RuntimeError("no secret available to derive the evidence signing key")


def public_raw() -> bytes:
    return _private(_ikm()).public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )


def server_key_id() -> str:
    return key_id_of(public_raw())


def public_info() -> dict[str, str]:
    raw = public_raw()
    return {
        "algorithm": ALGORITHM,
        "key_id": key_id_of(raw),
        "public_key": base64.b64encode(raw).decode("ascii"),
    }


def sign(manifest: bytes) -> dict[str, Any]:
    """The signature document for the exact ``manifest`` bytes."""
    key = _private(_ikm())
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return {
        "algorithm": ALGORITHM,
        "key_id": key_id_of(raw),
        "public_key": base64.b64encode(raw).decode("ascii"),
        "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
        "signature": base64.b64encode(key.sign(manifest)).decode("ascii"),
        "signed_at": datetime.now(UTC).isoformat(),
    }


def check(doc: Any, manifest: bytes) -> tuple[bool, str | None]:
    """``(valid, reason)``: ``doc`` is a genuine signature of ``manifest`` by the key it carries."""
    if not isinstance(doc, dict) or doc.get("algorithm") != ALGORITHM:
        return False, "signature_unsupported"
    try:
        raw = base64.b64decode(str(doc.get("public_key", "")), validate=True)
        sig = base64.b64decode(str(doc.get("signature", "")), validate=True)
    except ValueError:
        return False, "signature_malformed"
    if len(raw) != 32 or not hmac.compare_digest(key_id_of(raw), str(doc.get("key_id", ""))):
        return False, "key_id_mismatch"
    if not hmac.compare_digest(hashlib.sha256(manifest).hexdigest(), str(doc.get("manifest_sha256", ""))):
        return False, "manifest_hash_mismatch"
    try:
        Ed25519PublicKey.from_public_bytes(raw).verify(sig, manifest)
    except (InvalidSignature, ValueError):
        return False, "signature_invalid"
    return True, None
