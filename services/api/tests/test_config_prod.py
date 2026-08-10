"""Production configuration guards.

The dev defaults are deliberately weak. These tests pin the boundary
where that stops being acceptable, so a prod deploy fails at startup
instead of silently running on a public-knowledge JWT secret or losing
every encrypted secret on restart.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from pycaret_server.config import Settings

_GOOD_KEY = "sJ8kK4h1mVxQ0pR2tY6uZ9wC3eF5gH7jL0nP8sT4vX0="


def test_prod_rejects_the_default_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="PYCARET_JWT_SECRET"):
        Settings(environment="prod", secrets_key=_GOOD_KEY)


def test_prod_rejects_a_missing_secrets_key() -> None:
    with pytest.raises(ValidationError, match="PYCARET_SECRETS_KEY"):
        Settings(environment="prod", jwt_secret="a-real-secret")


def test_prod_accepts_a_well_formed_config() -> None:
    s = Settings(environment="prod", jwt_secret="a-real-secret", secrets_key=_GOOD_KEY)
    assert s.environment == "prod"


def test_dev_stays_permissive() -> None:
    """The whole point of the dev defaults is that `pycaret-server serve` just runs."""
    s = Settings()
    assert s.environment == "dev"
    assert s.secrets_key is None


def test_staging_is_not_prod() -> None:
    """Only `prod` is guarded; staging keeps the dev ergonomics."""
    assert Settings(environment="staging").environment == "staging"


def test_prod_guard_is_not_case_sensitive() -> None:
    """`PROD` must not slip past the guard.

    An exact-match comparison would let a capitalised env var boot a real
    deploy on the dev secrets — the exact failure this module exists to stop.
    """
    with pytest.raises(ValidationError, match="PYCARET_JWT_SECRET"):
        Settings(environment="PROD")


def test_prod_guard_ignores_surrounding_whitespace() -> None:
    """A stray space in a compose file or `.env` must not disarm the guard."""
    with pytest.raises(ValidationError, match="PYCARET_SECRETS_KEY"):
        Settings(environment=" prod ", jwt_secret="a-real-secret")


def test_environment_is_normalized() -> None:
    """The stored value is folded, so downstream reads compare against `prod`."""
    s = Settings(environment="  PROD  ", jwt_secret="a-real-secret", secrets_key=_GOOD_KEY)
    assert s.environment == "prod"
