"""Real-database integration tests for the Postgres and MySQL connectors.

Marked ``integration`` and skipped unless the services are reachable. Locally:
``docker compose -f infra/docker/docker-compose.integration.yml up -d --wait``.
Connection details come from ``PYCARET_IT_{PG,MYSQL}_{HOST,PORT}`` (defaults
match the compose file); CI points them at its service containers.
"""

from __future__ import annotations

import os
import socket
import uuid

import pytest

from pycaret_server.datasources import get_driver

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _allow_private_egress(monkeypatch):
    """The services run on loopback: open the egress guard's self-hosted switch."""
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_ALLOW_PRIVATE_EGRESS", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


PASSWORD = "pycaret"


def _reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.5):
            return True
    except OSError:
        return False


def _cfg(prefix: str, default_port: int, user: str) -> dict:
    host = os.environ.get(f"PYCARET_IT_{prefix}_HOST", "127.0.0.1")
    port = int(os.environ.get(f"PYCARET_IT_{prefix}_PORT", default_port))
    if not _reachable(host, port):
        pytest.skip(f"{prefix} integration service not reachable at {host}:{port}")
    return {"host": host, "port": port, "database": "pycaret_it", "user": user}


@pytest.fixture(params=["postgres", "mysql"])
def backend(request):
    """Yield ``(kind, config, table)`` with a seeded table, dropped afterwards."""
    from sqlalchemy import create_engine, text

    kind = request.param
    cfg = _cfg("PG", 55432, "pycaret") if kind == "postgres" else _cfg("MYSQL", 53306, "root")
    driver = get_driver(kind)
    table = f"it_{uuid.uuid4().hex[:10]}"
    try:
        from pycaret_server.datasources import mysql_driver, postgres_driver

        url = (
            postgres_driver._build_url(cfg, PASSWORD)
            if kind == "postgres"
            else mysql_driver._build_url(cfg, PASSWORD)
        )
        eng = create_engine(url)
        with eng.begin() as conn:
            conn.execute(
                text(f"CREATE TABLE {table} (id INT PRIMARY KEY, name VARCHAR(20), score FLOAT)")
            )
            for i in range(1, 6):
                conn.execute(
                    text(f"INSERT INTO {table} VALUES (:i, :n, :s)"),
                    {"i": i, "n": None if i == 3 else f"n{i}", "s": i * 1.5},
                )
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"{kind} service reachable but not usable: {exc}")
    yield kind, driver, {**cfg, "table": table}
    with eng.begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
    eng.dispose()


def test_test_connection_ok_and_wrong_password(backend):
    _, driver, cfg = backend
    assert driver.test_connection(config=cfg, secret_value=PASSWORD) == (True, None)
    ok, err = driver.test_connection(config=cfg, secret_value="definitely-wrong")
    assert not ok
    assert err


def test_list_tables_contains_the_seeded_table(backend):
    _, driver, cfg = backend
    tables = driver.list_tables(config=cfg, secret_value=PASSWORD)
    assert any(t.endswith("." + cfg["table"]) for t in tables)


def test_introspect_reports_schema_rowcount_and_sample(backend):
    _, driver, cfg = backend
    schema = driver.introspect(config=cfg, secret_value=PASSWORD, sample_rows=2)
    assert schema.row_count == 5
    assert [c["name"] for c in schema.columns] == ["id", "name", "score"]
    assert len(schema.sample_rows) == 2


def test_read_full_returns_every_row_with_nulls(backend):
    _, driver, cfg = backend
    df = driver.read_full(config=cfg, secret_value=PASSWORD)
    assert len(df) == 5
    assert df["name"].isna().sum() == 1
    assert df["score"].sum() == pytest.approx(22.5)


def test_custom_query_is_honoured(backend):
    _, driver, cfg = backend
    q = {k: v for k, v in cfg.items() if k != "table"}
    q["query"] = f"SELECT id FROM {cfg['table']} WHERE id > 3 ORDER BY id"
    df = driver.read_full(config=q, secret_value=PASSWORD)
    assert df["id"].tolist() == [4, 5]


def test_missing_table_fails_loudly(backend):
    from sqlalchemy.exc import DBAPIError

    _, driver, cfg = backend
    with pytest.raises(DBAPIError) as ei:
        driver.read_full(config={**cfg, "table": "does_not_exist_xyz"}, secret_value=PASSWORD)
    # Postgres: "relation ... does not exist"; MySQL: "Table ... doesn't exist".
    assert "does_not_exist_xyz" in str(ei.value)
    assert "exist" in str(ei.value)


# ------------------------------------------- driver-level SQL guards (fix round 2)


def _row_count(kind: str, cfg: dict) -> int:
    from sqlalchemy import create_engine, text

    from pycaret_server.datasources import mysql_driver, postgres_driver

    build = postgres_driver._build_url if kind == "postgres" else mysql_driver._build_url
    eng = create_engine(build(cfg, PASSWORD))
    try:
        with eng.connect() as conn:
            return int(conn.execute(text(f"SELECT COUNT(*) FROM {cfg['table']}")).scalar())
    finally:
        eng.dispose()


@pytest.fixture
def no_lexer(monkeypatch):
    """Turn the lexer into a no-op to prove the driver layer holds on its own."""
    from pycaret_server.datasources import sql_guard

    monkeypatch.setattr(sql_guard, "validate_readonly_query", lambda q, *, dialect: str(q).strip())


def test_multi_statement_is_refused_by_the_driver_without_the_lexer(backend, no_lexer):
    kind, driver, cfg = backend
    table = cfg["table"]
    # Wrapped as SELECT * FROM (<q>) AS _pc_src LIMIT n this is three valid statements;
    # COMMIT would end the read-only transaction before the DELETE.
    payload = f"SELECT 1 AS a) AS q; COMMIT; DELETE FROM {table}; SELECT * FROM (SELECT 1 AS b"
    q = {k: v for k, v in cfg.items() if k != "table"}
    q["query"] = payload
    import psycopg
    import pymysql

    driver_errors = (psycopg.Error, pymysql.err.Error)
    with pytest.raises(driver_errors) as ei:
        driver.read_full(config=q, secret_value=PASSWORD)
    with pytest.raises(driver_errors):
        driver.introspect(config=q, secret_value=PASSWORD, sample_rows=5)
    if kind == "postgres":
        assert "multiple commands" in str(ei.value)
    assert _row_count(kind, cfg) == 5


def test_read_only_transaction_blocks_writes_without_the_lexer(backend, no_lexer):
    kind, driver, cfg = backend
    if kind != "postgres":
        pytest.skip("Postgres-only: MySQL SELECTs cannot call a writing function here")
    from sqlalchemy import create_engine, text

    from pycaret_server.datasources import postgres_driver

    table = cfg["table"]
    fn = f"{table}_wipe"
    eng = create_engine(postgres_driver._build_url(cfg, PASSWORD))
    with eng.begin() as conn:
        conn.execute(
            text(
                f"CREATE FUNCTION {fn}() RETURNS int LANGUAGE sql AS "
                f"'DELETE FROM {table}; SELECT 1'"
            )
        )
    try:
        # A single SELECT the wrapper accepts, but the function it calls writes.
        q = {k: v for k, v in cfg.items() if k != "table"}
        q["query"] = f"SELECT {fn}() AS wiped"
        with pytest.raises(Exception, match="read-only transaction"):
            driver.read_full(config=q, secret_value=PASSWORD)
        assert _row_count(kind, cfg) == 5
    finally:
        with eng.begin() as conn:
            conn.execute(text(f"DROP FUNCTION IF EXISTS {fn}()"))
        eng.dispose()


def test_statement_timeout_bounds_user_queries(backend, monkeypatch):
    kind, driver, cfg = backend
    if kind != "postgres":
        pytest.skip("pg_sleep is Postgres syntax")
    from pycaret_server.datasources import sql_guard

    monkeypatch.setattr(sql_guard, "query_timeout_s", lambda: 1)
    q = {k: v for k, v in cfg.items() if k != "table"}
    q["query"] = "SELECT pg_sleep(5) AS s"
    with pytest.raises(Exception, match="statement timeout"):
        driver.read_full(config=q, secret_value=PASSWORD)


def test_percent_signs_survive_the_extended_protocol(backend):
    _, driver, cfg = backend
    q = {k: v for k, v in cfg.items() if k != "table"}
    q["query"] = f"SELECT name FROM {cfg['table']} WHERE name LIKE 'n%' ORDER BY name"
    df = driver.read_full(config=q, secret_value=PASSWORD)
    assert df["name"].tolist() == ["n1", "n2", "n4", "n5"]
