"""Two-factor authentication: TOTP (RFC 6238), recovery codes and WebAuthn second factors.

Own code on the standard library plus ``cryptography`` (no new dependency):

* **TOTP** -- HMAC-SHA1, 6 digits, 30 s steps, +-1 step of clock drift. A code
  is consumed with a conditional ``UPDATE ... WHERE last_step < :step``, so the
  same code is refused the second time on any replica.
* **Recovery codes** -- 10 single-use codes, only SHA-256 hashes stored; a code
  is consumed with a conditional ``UPDATE ... WHERE used_at IS NULL``.
* **WebAuthn** -- security keys and passkeys as a *second factor*. We ask for
  attestation ``none`` and do not verify attestation statements (no device
  allow-list); we do verify the client data (type, challenge, origin), the RP
  id hash, the user-presence flag, the signature with the registered COSE key
  (ES256, RS256, EdDSA) and the signature counter.
* **Challenges** live in short-lived signed tokens (JWT with the server
  secret), never in process memory, so any replica can finish a ceremony.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlsplit

import jwt
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server import crypto
from pycaret_server.config import get_settings
from pycaret_server.db import UserMfaFactor, UserRecoveryCode

TOTP_PERIOD = 30
TOTP_DIGITS = 6
TOTP_DRIFT_STEPS = 1
RECOVERY_CODE_COUNT = 10
MFA_TOKEN_TTL_S = 300
CEREMONY_TTL_S = 300
MAX_WEBAUTHN_FACTORS = 10
_RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


class MfaError(Exception):
    """A refused second factor (``code`` is stable: ``mfa_code_invalid`` ...)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


# ----------------------------------------------------------------- helpers


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    text = (text or "").strip()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _now() -> datetime:
    return datetime.now(UTC)


# -------------------------------------------------------------------- TOTP


def new_totp_secret() -> str:
    """A 160-bit base32 secret (what authenticator apps expect)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _b32(secret: str) -> bytes:
    s = secret.strip().replace(" ", "").upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def totp_code(secret: str, step: int) -> str:
    digest = hmac.new(_b32(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10**TOTP_DIGITS)).zfill(TOTP_DIGITS)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // TOTP_PERIOD)


def match_totp(secret: str, code: str, *, now: float | None = None) -> int | None:
    """The step ``code`` belongs to (within the drift window), else ``None``."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != TOTP_DIGITS:
        return None
    base = current_step(now)
    found = None
    for step in range(base - TOTP_DRIFT_STEPS, base + TOTP_DRIFT_STEPS + 1):
        if hmac.compare_digest(totp_code(secret, step), code):
            found = step
    return found


def otpauth_uri(secret: str, account: str, issuer: str = "mymlflow") -> str:
    label = quote(f"{issuer}:{account}", safe="@:")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD}"
    )


def consume_totp(db: Session, factor: UserMfaFactor, code: str, *, now: float | None = None) -> bool:
    """Accept ``code`` once (caller commits). False for a wrong or already used code."""
    try:
        secret = crypto.decrypt(factor.secret_enc or "")
    except Exception:  # noqa: BLE001 - a key rotation must refuse, not 500
        return False
    step = match_totp(secret, code, now=now)
    if step is None:
        return False
    result = db.execute(
        update(UserMfaFactor)
        .where(UserMfaFactor.id == factor.id, UserMfaFactor.last_step < step)
        .values(last_step=step, last_used_at=_now())
    )
    return bool(result.rowcount)


# ---------------------------------------------------------- recovery codes


def _normalise_recovery(code: str) -> str:
    return "".join(ch for ch in str(code or "").lower() if ch.isalnum())


def _hash_recovery(code: str) -> str:
    return hashlib.sha256(_normalise_recovery(code).encode("utf-8")).hexdigest()


def new_recovery_codes(db: Session, user_id: str) -> list[str]:
    """Replace the user's recovery codes; returns the plaintext (shown once)."""
    for old in db.scalars(select(UserRecoveryCode).where(UserRecoveryCode.user_id == user_id)):
        db.delete(old)
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
        code = f"{raw[:5]}-{raw[5:]}"
        codes.append(code)
        db.add(UserRecoveryCode(user_id=user_id, code_hash=_hash_recovery(code)))
    return codes


def consume_recovery_code(db: Session, user_id: str, code: str) -> bool:
    if len(_normalise_recovery(code)) != 10:
        return False
    result = db.execute(
        update(UserRecoveryCode)
        .where(
            UserRecoveryCode.user_id == user_id,
            UserRecoveryCode.code_hash == _hash_recovery(code),
            UserRecoveryCode.used_at.is_(None),
        )
        .values(used_at=_now())
    )
    return bool(result.rowcount)


def recovery_codes_left(db: Session, user_id: str) -> int:
    return len(
        list(
            db.scalars(
                select(UserRecoveryCode.id).where(
                    UserRecoveryCode.user_id == user_id, UserRecoveryCode.used_at.is_(None)
                )
            )
        )
    )


# ----------------------------------------------------------------- factors


def factors(db: Session, user_id: str, *, confirmed_only: bool = True) -> list[UserMfaFactor]:
    q = select(UserMfaFactor).where(UserMfaFactor.user_id == user_id)
    if confirmed_only:
        q = q.where(UserMfaFactor.confirmed_at.is_not(None))
    return list(db.scalars(q.order_by(UserMfaFactor.created_at)))


def has_factor(db: Session, user_id: str) -> bool:
    return (
        db.scalar(
            select(UserMfaFactor.id).where(
                UserMfaFactor.user_id == user_id, UserMfaFactor.confirmed_at.is_not(None)
            )
        )
        is not None
    )


def methods(db: Session, user_id: str) -> list[str]:
    kinds = {f.kind for f in factors(db, user_id)}
    out = [k for k in ("totp", "webauthn") if k in kinds]
    if out:
        out.append("recovery_code")
    return out


# ------------------------------------------------------------ signed tokens


def _encode(claims: dict[str, Any], ttl: int) -> str:
    s = get_settings()
    now = int(time.time())
    return jwt.encode({**claims, "iat": now, "exp": now + ttl}, s.jwt_secret, algorithm=s.jwt_algorithm)


def _decode(token: str, typ: str) -> dict[str, Any]:
    s = get_settings()
    try:
        claims = jwt.decode(token or "", s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.ExpiredSignatureError as e:
        raise MfaError("mfa_token_expired") from e
    except jwt.InvalidTokenError as e:
        raise MfaError("mfa_token_invalid") from e
    if claims.get("typ") != typ:
        raise MfaError("mfa_token_invalid")
    return claims


def issue_mfa_token(user_id: str, token_version: int, auth_method: str = "pwd") -> str:
    """Proof that the first factor passed; exchanged at ``POST /auth/login/mfa``."""
    return _encode(
        {
            "typ": "mfa_pending",
            "sub": user_id,
            "tv": int(token_version),
            "am": auth_method,
            "jti": secrets.token_urlsafe(16),
        },
        MFA_TOKEN_TTL_S,
    )


def read_mfa_token(token: str) -> dict[str, Any]:
    return _decode(token, "mfa_pending")


# ---------------------------------------------------------------- WebAuthn


def rp_id() -> str | None:
    s = get_settings()
    if s.webauthn_rp_id:
        return s.webauthn_rp_id.strip().lower()
    base = s.public_base_url or ""
    return urlsplit(base).hostname if base else None


def expected_origins() -> set[str]:
    s = get_settings()
    out: set[str] = set()
    base = (s.public_base_url or "").rstrip("/")
    if base:
        parts = urlsplit(base)
        out.add(f"{parts.scheme}://{parts.netloc}")
    for item in (s.webauthn_origins or "").split(","):
        if item.strip():
            out.add(item.strip().rstrip("/"))
    return out


def webauthn_available() -> bool:
    return bool(rp_id()) and bool(expected_origins())


def registration_options(
    user: Any, existing: list[UserMfaFactor], *, passkey: bool = False
) -> tuple[dict, str]:
    """``(publicKey options for navigator.credentials.create, signed state)``.

    ``passkey``: a discoverable credential with user verification, which may
    later sign in on its own (no password, see :func:`verify_passkey`).
    """
    challenge = secrets.token_bytes(32)
    options = {
        "challenge": b64url(challenge),
        "rp": {"id": rp_id(), "name": "mymlflow"},
        "user": {
            "id": b64url(str(user.id).encode("utf-8")),
            "name": user.email,
            "displayName": user.display_name or user.email,
        },
        "pubKeyCredParams": [
            {"type": "public-key", "alg": -7},
            {"type": "public-key", "alg": -8},
            {"type": "public-key", "alg": -257},
        ],
        "timeout": CEREMONY_TTL_S * 1000,
        "attestation": "none",
        "authenticatorSelection": (
            {"userVerification": "required", "residentKey": "required", "requireResidentKey": True}
            if passkey
            else {"userVerification": "preferred", "residentKey": "preferred"}
        ),
        "excludeCredentials": [
            {"type": "public-key", "id": f.credential_id} for f in existing if f.credential_id
        ],
    }
    state = _encode(
        {"typ": "webauthn_reg", "sub": user.id, "ch": b64url(challenge), "pk": bool(passkey)},
        CEREMONY_TTL_S,
    )
    return options, state


def state_is_passkey(state: str) -> bool:
    """Whether a registration state was issued for a passkey (signed, so trusted)."""
    return bool(_decode(state, "webauthn_reg").get("pk"))


def passkey_options() -> tuple[dict, str]:
    """Challenge for a password-less sign-in: the browser offers any passkey for this site."""
    challenge = secrets.token_bytes(32)
    options = {
        "challenge": b64url(challenge),
        "rpId": rp_id(),
        "timeout": CEREMONY_TTL_S * 1000,
        "userVerification": "required",
        "allowCredentials": [],
    }
    state = _encode(
        {"typ": "passkey_auth", "ch": b64url(challenge), "jti": secrets.token_urlsafe(16)},
        CEREMONY_TTL_S,
    )
    return options, state


def read_passkey_state(state: str) -> dict[str, Any]:
    return _decode(state, "passkey_auth")


def authentication_options(user_id: str, creds: list[UserMfaFactor], mfa_jti: str) -> tuple[dict, str]:
    challenge = secrets.token_bytes(32)
    options = {
        "challenge": b64url(challenge),
        "rpId": rp_id(),
        "timeout": CEREMONY_TTL_S * 1000,
        "userVerification": "preferred",
        "allowCredentials": [
            {"type": "public-key", "id": f.credential_id} for f in creds if f.credential_id
        ],
    }
    state = _encode(
        {"typ": "webauthn_auth", "sub": user_id, "ch": b64url(challenge), "mj": mfa_jti},
        CEREMONY_TTL_S,
    )
    return options, state


# --- minimal CBOR (RFC 8949): what attestation objects and COSE keys use ----


class _Cbor:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def _take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise MfaError("webauthn_invalid", "truncated CBOR")
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    def _arg(self, info: int) -> int:
        if info < 24:
            return info
        sizes = {24: 1, 25: 2, 26: 4, 27: 8}
        if info not in sizes:
            raise MfaError("webauthn_invalid", "unsupported CBOR length")
        return int.from_bytes(self._take(sizes[info]), "big")

    def item(self, depth: int = 0) -> Any:
        if depth > 16:
            raise MfaError("webauthn_invalid", "CBOR too deep")
        head = self._take(1)[0]
        major, info = head >> 5, head & 0x1F
        if major == 7:
            if info == 20:
                return False
            if info == 21:
                return True
            if info in (22, 23):
                return None
            raise MfaError("webauthn_invalid", "unsupported CBOR simple value")
        n = self._arg(info)
        if major == 0:
            return n
        if major == 1:
            return -1 - n
        if major == 2:
            return self._take(n)
        if major == 3:
            return self._take(n).decode("utf-8")
        if major == 4:
            if n > 1000:
                raise MfaError("webauthn_invalid", "CBOR array too long")
            return [self.item(depth + 1) for _ in range(n)]
        if major == 5:
            if n > 1000:
                raise MfaError("webauthn_invalid", "CBOR map too long")
            out: dict[Any, Any] = {}
            for _ in range(n):
                k = self.item(depth + 1)
                out[k] = self.item(depth + 1)
            return out
        if major == 6:
            return self.item(depth + 1)  # tag: keep the tagged value
        raise MfaError("webauthn_invalid", "bad CBOR")


def cbor_decode(data: bytes, *, allow_trailing: bool = False) -> tuple[Any, int]:
    reader = _Cbor(data)
    value = reader.item()
    if not allow_trailing and reader.pos != len(data):
        raise MfaError("webauthn_invalid", "trailing CBOR bytes")
    return value, reader.pos


@dataclass(frozen=True)
class AuthData:
    rp_id_hash: bytes
    flags: int
    sign_count: int
    credential_id: bytes | None = None
    public_key_cbor: bytes | None = None

    @property
    def user_present(self) -> bool:
        return bool(self.flags & 0x01)

    @property
    def user_verified(self) -> bool:
        return bool(self.flags & 0x04)


def parse_auth_data(raw: bytes) -> AuthData:
    if len(raw) < 37:
        raise MfaError("webauthn_invalid", "authenticator data too short")
    rp_hash, flags, count = raw[:32], raw[32], int.from_bytes(raw[33:37], "big")
    if not flags & 0x40:  # no attested credential data
        return AuthData(rp_hash, flags, count)
    if len(raw) < 55:
        raise MfaError("webauthn_invalid", "attested data too short")
    cred_len = int.from_bytes(raw[53:55], "big")
    cred_id = raw[55 : 55 + cred_len]
    if len(cred_id) != cred_len or cred_len == 0:
        raise MfaError("webauthn_invalid", "bad credential id")
    _key, used = cbor_decode(raw[55 + cred_len :], allow_trailing=True)
    key_bytes = raw[55 + cred_len : 55 + cred_len + used]
    return AuthData(rp_hash, flags, count, cred_id, key_bytes)


def _verify_cose(cose_bytes: bytes, signature: bytes, signed: bytes) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa

    key, _ = cbor_decode(cose_bytes)
    if not isinstance(key, dict):
        raise MfaError("webauthn_invalid", "COSE key is not a map")
    kty, alg = key.get(1), key.get(3)
    try:
        if kty == 2 and alg == -7 and key.get(-1) == 1:
            pub = ec.EllipticCurvePublicNumbers(
                int.from_bytes(key[-2], "big"), int.from_bytes(key[-3], "big"), ec.SECP256R1()
            ).public_key()
            pub.verify(signature, signed, ec.ECDSA(hashes.SHA256()))
        elif kty == 3 and alg == -257:
            pub = rsa.RSAPublicNumbers(
                int.from_bytes(key[-2], "big"), int.from_bytes(key[-1], "big")
            ).public_key()
            pub.verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
        elif kty == 1 and alg == -8 and key.get(-1) == 6:
            ed25519.Ed25519PublicKey.from_public_bytes(key[-2]).verify(signature, signed)
        else:
            raise MfaError("webauthn_unsupported_key", f"kty={kty} alg={alg}")
    except InvalidSignature as e:
        raise MfaError("webauthn_invalid", "bad signature") from e
    except (KeyError, TypeError, ValueError) as e:
        raise MfaError("webauthn_invalid", "malformed COSE key") from e


def _client_data(raw_b64: str, typ: str, challenge_b64: str) -> bytes:
    raw = b64url_decode(raw_b64)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise MfaError("webauthn_invalid", "client data is not JSON") from e
    if not isinstance(data, dict) or data.get("type") != typ:
        raise MfaError("webauthn_invalid", "wrong ceremony type")
    if not hmac.compare_digest(str(data.get("challenge", "")), challenge_b64):
        raise MfaError("webauthn_invalid", "challenge mismatch")
    if str(data.get("origin", "")).rstrip("/") not in expected_origins():
        raise MfaError("webauthn_invalid", "origin mismatch")
    if data.get("crossOrigin") is True:
        raise MfaError("webauthn_invalid", "cross-origin ceremony")
    return raw


def verify_registration(state: str, user_id: str, credential: dict) -> tuple[str, str, int]:
    """``(credential_id b64url, COSE key b64url, sign_count)`` of a new authenticator."""
    claims = _decode(state, "webauthn_reg")
    if claims.get("sub") != user_id:
        raise MfaError("mfa_token_invalid")
    response = credential.get("response") or {}
    _client_data(str(response.get("clientDataJSON", "")), "webauthn.create", claims["ch"])
    att, _ = cbor_decode(b64url_decode(str(response.get("attestationObject", ""))))
    if not isinstance(att, dict) or not isinstance(att.get("authData"), bytes):
        raise MfaError("webauthn_invalid", "bad attestation object")
    auth = parse_auth_data(att["authData"])
    if not hmac.compare_digest(auth.rp_id_hash, hashlib.sha256((rp_id() or "").encode()).digest()):
        raise MfaError("webauthn_invalid", "rp id mismatch")
    if not auth.user_present or auth.credential_id is None or auth.public_key_cbor is None:
        raise MfaError("webauthn_invalid", "no user presence or no credential")
    if claims.get("pk") and not auth.user_verified:
        raise MfaError("webauthn_invalid", "a passkey must verify the user (PIN or biometrics)")
    # The key must be one we can verify with later.
    _check_cose_supported(auth.public_key_cbor)
    return b64url(auth.credential_id), b64url(auth.public_key_cbor), auth.sign_count


def _check_cose_supported(cose_bytes: bytes) -> None:
    key, _ = cbor_decode(cose_bytes)
    if not isinstance(key, dict) or (key.get(1), key.get(3)) not in ((2, -7), (3, -257), (1, -8)):
        raise MfaError("webauthn_unsupported_key", "unsupported authenticator key")


def verify_assertion(
    db: Session, state: str, user_id: str, mfa_jti: str, credential: dict
) -> UserMfaFactor:
    """Check a WebAuthn assertion against the user's registered keys (caller commits)."""
    claims = _decode(state, "webauthn_auth")
    if claims.get("sub") != user_id or claims.get("mj") != mfa_jti:
        raise MfaError("mfa_token_invalid")
    cred_id = str(credential.get("id") or credential.get("rawId") or "")
    factor = db.scalar(
        select(UserMfaFactor).where(
            UserMfaFactor.user_id == user_id,
            UserMfaFactor.kind == "webauthn",
            UserMfaFactor.credential_id == cred_id,
            UserMfaFactor.confirmed_at.is_not(None),
        )
    )
    if factor is None or not factor.public_key:
        raise MfaError("webauthn_invalid", "unknown credential")
    _check_assertion(db, factor, credential, claims["ch"], require_uv=False)
    return factor


def verify_passkey(db: Session, state: str, credential: dict) -> UserMfaFactor:
    """A password-less sign-in: find the passkey by its credential id and check it.

    The passkey must have been registered as one (discoverable, user
    verification) and must verify the user again now. Caller commits.
    """
    claims = read_passkey_state(state)
    cred_id = str(credential.get("id") or credential.get("rawId") or "")
    factor = db.scalar(
        select(UserMfaFactor).where(
            UserMfaFactor.kind == "webauthn",
            UserMfaFactor.passkey.is_(True),
            UserMfaFactor.credential_id == cred_id,
            UserMfaFactor.confirmed_at.is_not(None),
        )
    ) if cred_id else None
    if factor is None or not factor.public_key:
        raise MfaError("passkey_invalid", "unknown passkey")
    handle = (credential.get("response") or {}).get("userHandle")
    if handle and not hmac.compare_digest(str(handle), b64url(str(factor.user_id).encode("utf-8"))):
        raise MfaError("passkey_invalid", "user handle mismatch")
    _check_assertion(db, factor, credential, claims["ch"], require_uv=True)
    return factor


def _check_assertion(
    db: Session, factor: UserMfaFactor, credential: dict, challenge: str, *, require_uv: bool
) -> None:
    response = credential.get("response") or {}
    client_raw = _client_data(str(response.get("clientDataJSON", "")), "webauthn.get", challenge)
    auth_raw = b64url_decode(str(response.get("authenticatorData", "")))
    auth = parse_auth_data(auth_raw)
    if not hmac.compare_digest(auth.rp_id_hash, hashlib.sha256((rp_id() or "").encode()).digest()):
        raise MfaError("webauthn_invalid", "rp id mismatch")
    if not auth.user_present:
        raise MfaError("webauthn_invalid", "no user presence")
    if require_uv and not auth.user_verified:
        raise MfaError("webauthn_invalid", "the user was not verified")
    signed = auth_raw + hashlib.sha256(client_raw).digest()
    _verify_cose(b64url_decode(factor.public_key), b64url_decode(str(response.get("signature", ""))), signed)
    # Counter: authenticators that count must move forward (a clone would not).
    if (auth.sign_count or factor.sign_count) and auth.sign_count <= factor.sign_count:
        raise MfaError("webauthn_invalid", "signature counter did not increase")
    result = db.execute(
        update(UserMfaFactor)
        .where(UserMfaFactor.id == factor.id, UserMfaFactor.sign_count == factor.sign_count)
        .values(sign_count=auth.sign_count, last_used_at=_now())
    )
    if not result.rowcount:
        raise MfaError("webauthn_invalid", "concurrent use")
