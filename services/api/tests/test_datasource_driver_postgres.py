"""Postgres driver URL-building tests.

``postgres_driver.py`` predates the other SQL drivers and didn't have a
dedicated test file. This one is scoped to the connection-string
construction covered by the code-review finding: a username or password
containing URL-reserved characters (``@``, ``:``, ``/``, ``%``) must be
percent-encoded before interpolation into the ``postgresql+psycopg://``
URL, otherwise ``make_url`` misparses the host/port (or silently drops
part of the password). ``RedshiftDriver`` inherits ``_build_url`` from
this module unchanged (see ``test_datasource_driver_redshift.py``), so
this coverage protects both drivers.
"""

from __future__ import annotations

import pytest
from sqlalchemy.engine import make_url

from pycaret_server.datasources._sql_common import render_url
from pycaret_server.datasources.postgres_driver import _build_url


def test_build_url_with_password():
    url = _build_url(
        {"host": "db.internal", "port": 5432, "database": "orders", "user": "app"},
        "s3cret",
    )
    assert render_url(url) == "postgresql+psycopg://app:s3cret@db.internal:5432/orders"


def test_build_url_defaults_port_and_user():
    url = _build_url({"database": "orders"}, None)
    assert render_url(url) == "postgresql+psycopg://postgres@localhost:5432/orders"


def test_build_url_missing_database_raises():
    from pycaret_server.datasources.base import DatasourceDriverError

    try:
        _build_url({}, None)
        raise AssertionError("expected DatasourceDriverError")
    except DatasourceDriverError:
        pass


def test_build_url_encodes_reserved_characters_in_password():
    """A password containing URL-reserved characters (``@``, ``:``,
    ``/``, ``%``) must not corrupt the connection URL -- it needs to be
    percent-encoded before interpolation, otherwise ``make_url`` misparses
    the host/port (or worse, silently connects with the wrong password)."""
    url = _build_url(
        {"host": "db.internal", "port": 5432, "database": "orders", "user": "app"},
        "p@ss:word/x%y",
    )
    parsed = make_url(url)
    assert parsed.password == "p@ss:word/x%y"
    assert parsed.username == "app"
    assert parsed.host == "db.internal"
    assert parsed.port == 5432
    assert parsed.database == "orders"


def test_build_url_encodes_reserved_characters_in_username():
    url = _build_url(
        {"host": "db.internal", "database": "orders", "user": "a@b:c/d"},
        "pw",
    )
    parsed = make_url(url)
    assert parsed.username == "a@b:c/d"


def test_real_dialect_parses_the_url():
    """Sanity check: the real psycopg dialect accepts the URL we build
    (no network I/O -- create_engine is lazy). Needs the `postgres` extra:
    SQLAlchemy imports the DBAPI module while resolving the dialect."""
    pytest.importorskip("psycopg")

    from sqlalchemy import create_engine

    eng = create_engine(_build_url({"database": "orders"}, "pw"))
    assert eng.dialect.name == "postgresql"
    eng.dispose()
