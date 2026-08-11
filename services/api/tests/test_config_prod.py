"""Production configuration guards.

The dev defaults are deliberately weak. These tests pin the boundary
where that stops being acceptable, so a prod deploy fails at startup
instead of silently running on a public-knowledge JWT secret or losing
every encrypted secret on restart.

Every ``Settings`` here is built through :func:`settings` rather than
called directly. ``Settings()`` reads ``.env`` and the ambient
environment, so a developer with ``PYCARET_JWT_SECRET`` exported made
this module fail spuriously — a guard test that depends on the machine
it runs on is not pinning anything.
"""

from __future__ import annotations

import os
from collections.abc import Callable

import pytest
from pydantic import ValidationError

from pycaret_server.config import Settings

_GOOD_KEY = "sJ8kK4h1mVxQ0pR2tY6uZ9wC3eF5gH7jL0nP8sT4vX0="
# 64 hex chars — what `secrets.token_hex(32)` produces, which is what the
# guard's own error message tells operators to run.
_GOOD_JWT = "9f2c1a7b4e6d8c0f3a5b7d9e1c3f5a7b9d1e3c5f7a9b1d3e5c7f9a1b3d5e7c9f"


@pytest.fixture
def settings(monkeypatch) -> Callable[..., Settings]:
    """Build a ``Settings`` from explicit kwargs only.

    Clears every ``PYCARET_`` var and disables ``.env`` loading, so the
    inputs under test are the only inputs.
    """
    for key in list(os.environ):
        if key.startswith("PYCARET_"):
            monkeypatch.delenv(key, raising=False)

    def _build(**kwargs) -> Settings:
        return Settings(_env_file=None, **kwargs)

    return _build


# ─────────────────────────────────────────────────── jwt secret


def test_prod_rejects_the_default_jwt_secret(settings) -> None:
    with pytest.raises(ValidationError, match="PYCARET_JWT_SECRET"):
        settings(environment="prod", secrets_key=_GOOD_KEY)


def test_prod_rejects_an_empty_jwt_secret(settings) -> None:
    """An empty secret is worse than the dev default, not better.

    The guard used to compare only against the dev default, so
    ``PYCARET_JWT_SECRET=""`` constructed cleanly and the server signed
    every token with an empty HMAC key — forgeable by anyone.
    """
    with pytest.raises(ValidationError, match="PYCARET_JWT_SECRET"):
        settings(environment="prod", jwt_secret="", secrets_key=_GOOD_KEY)


def test_prod_rejects_a_whitespace_only_jwt_secret(settings) -> None:
    """`PYCARET_JWT_SECRET="   "` is an empty secret wearing a hat."""
    with pytest.raises(ValidationError, match="PYCARET_JWT_SECRET"):
        settings(environment="prod", jwt_secret="   ", secrets_key=_GOOD_KEY)


def test_prod_rejects_a_too_short_jwt_secret(settings) -> None:
    """A handful of characters is brute-forceable offline from one token."""
    with pytest.raises(ValidationError, match="at least 32"):
        settings(environment="prod", jwt_secret="hunter2", secrets_key=_GOOD_KEY)


def test_prod_accepts_a_generated_length_jwt_secret(settings) -> None:
    """The length the guard's own error message tells you to generate."""
    s = settings(environment="prod", jwt_secret=_GOOD_JWT, secrets_key=_GOOD_KEY)
    assert s.jwt_secret == _GOOD_JWT


# ─────────────────────────────────────────────────── secrets key


def test_prod_rejects_a_missing_secrets_key(settings) -> None:
    with pytest.raises(ValidationError, match="PYCARET_SECRETS_KEY"):
        settings(environment="prod", jwt_secret=_GOOD_JWT)


def test_prod_accepts_a_well_formed_config(settings) -> None:
    s = settings(environment="prod", jwt_secret=_GOOD_JWT, secrets_key=_GOOD_KEY)
    assert s.environment == "prod"


# ─────────────────────────────────────────────────── environment names


def test_dev_stays_permissive(settings) -> None:
    """The whole point of the dev defaults is that `pycaret-server serve` just runs."""
    s = settings()
    assert s.environment == "dev"
    assert s.secrets_key is None


def test_staging_is_not_prod(settings) -> None:
    """Only `prod` is guarded; staging keeps the dev ergonomics."""
    assert settings(environment="staging").environment == "staging"


def test_prod_guard_is_not_case_sensitive(settings) -> None:
    """`PROD` must not slip past the guard.

    An exact-match comparison would let a capitalised env var boot a real
    deploy on the dev secrets — the exact failure this module exists to stop.
    """
    with pytest.raises(ValidationError, match="PYCARET_JWT_SECRET"):
        settings(environment="PROD")


def test_prod_guard_ignores_surrounding_whitespace(settings) -> None:
    """A stray space in a compose file or `.env` must not disarm the guard."""
    with pytest.raises(ValidationError, match="PYCARET_SECRETS_KEY"):
        settings(environment=" prod ", jwt_secret=_GOOD_JWT)


def test_environment_is_normalized(settings) -> None:
    """The stored value is folded, so downstream reads compare against `prod`."""
    s = settings(environment="  PROD  ", jwt_secret=_GOOD_JWT, secrets_key=_GOOD_KEY)
    assert s.environment == "prod"


@pytest.mark.parametrize("name", ["production", "prd", "live", "PRODUCTION", "Production"])
def test_unknown_environment_names_are_rejected(settings, name: str) -> None:
    """An unrecognised name must fail loudly, not silently skip the guard.

    `environment` was a free-form `str`, so `PYCARET_ENVIRONMENT=production`
    — a likelier spelling than the `PROD` case already handled — sailed past
    `_guard_production` and booted a real deploy on the dev JWT secret with
    no Fernet key.
    """
    with pytest.raises(ValidationError, match="environment"):
        settings(environment=name, jwt_secret=_GOOD_JWT, secrets_key=_GOOD_KEY)


def test_the_guard_is_not_disarmed_by_ambient_env(monkeypatch) -> None:
    """`PYCARET_ENVIRONMENT=production` in the real environment must fail.

    Covers the env-var path specifically: `Literal` coercion happens on the
    raw string pydantic-settings reads, not only on an explicit kwarg.
    """
    monkeypatch.setenv("PYCARET_ENVIRONMENT", "production")
    with pytest.raises(ValidationError, match="environment"):
        Settings(_env_file=None)
