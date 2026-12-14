"""Authentication helpers.

- Password hashing (bcrypt).
- JWT access-token + refresh-token encoding / decoding.
- FastAPI dependencies for current-user resolution.

Trusted publisher / OAuth integrations come later as plugins.
"""

from pycaret_server.auth.deps import (
    CurrentUser,
    CurrentUserAllowUnverified,
    bump_token_version,
    get_current_user,
    get_current_user_allow_unverified,
    require_admin,
    token_is_current,
)
from pycaret_server.auth.passwords import hash_password, verify_password
from pycaret_server.auth.tokens import (
    TokenPayload,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_refresh_token,
)

__all__ = [
    "CurrentUser",
    "CurrentUserAllowUnverified",
    "TokenPayload",
    "create_access_token",
    "create_refresh_token",
    "decode_token",
    "get_current_user",
    "get_current_user_allow_unverified",
    "hash_password",
    "hash_refresh_token",
    "bump_token_version",
    "require_admin",
    "token_is_current",
    "verify_password",
]
