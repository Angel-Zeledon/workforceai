"""Real-database checks of the shared connector behaviour (opt-in, run in Docker).

Each test needs a container and is skipped without its variable (see
``handoff/testrig/services.sh conn <name>``); the run also sets
``PYCARET_ALLOW_PRIVATE_EGRESS=true`` because the containers sit on a private network.

* ``TEST_PG_URL``        postgresql+psycopg://test:test@pg:5432/test
* ``TEST_MYSQL_URL``     mysql://test:test@mysql:3306/test
* ``TEST_MARIADB_URL``   mariadb://test:test@mariadb:3306/test
* ``TEST_CLICKHOUSE_URL`` clickhouse://test:test@clickhouse:8123/test
* ``TEST_MONGO_URL``     mongodb://mongo:27017 (no auth)
"""

from __future__ import annotations

import json
import os
from urllib.parse import urlsplit

import pytest

pd = pytest.importorskip("pandas")


@pytest.fixture(autouse=True)
def _private_egress(monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_ALLOW_PRIVATE_EGRESS", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _url(name: str):
    raw = os.environ.get(name)
    if not raw:
        pytest.skip(f"{name} not set")
    return urlsplit(raw)


def _sql_flow(driver, cfg, secret, ddl: list[str]) -> None:
    """Create a table, read it, then read only the rows newer than a watermark."""
    from pycaret_server.connectors.spec import spec_for  # noqa: F401 - registry import side effects

    for stmt in ddl:
        _exec(driver, cfg, secret, stmt)
    names = driver.list_tables(config=cfg, secret_value=secret)
    assert any(n.endswith("w1_orders") for n in names), names
    from pycaret_server.connectors import browse

    cols = browse.describe_table(
        driver, cfg, secret, next(n for n in names if n.endswith("w1_orders"))
    )
    assert {c["name"].lower() for c in cols} >= {"id", "amount"}
    table_cfg = {**cfg, "table": "w1_orders"}
    full = driver.read_full(config=table_cfg, secret_value=secret)
    assert sorted(full["id"].tolist()) == [1, 2, 3]
    inc = driver.read_full(
        config={**table_cfg, "_increment": {"key": "id", "after": 2}}, secret_value=secret
    )
    assert inc["id"].tolist() == [3]
    q = driver.introspect(
        config={**cfg, "query": "SELECT id, amount FROM w1_orders WHERE amount > 1"},
        secret_value=secret,
        sample_rows=5,
    )
    assert q.row_count == 2
    from pycaret_server.datasources.sql_guard import RowCapExceededError, row_cap_scope

    capped_cfg = {**table_cfg, "_row_cap": 2}
    with row_cap_scope(capped_cfg), pytest.raises(RowCapExceededError):
        driver.read_full(config=capped_cfg, secret_value=secret)


def _exec(driver, cfg, secret, sql: str) -> None:
    """Run DDL / inserts with a plain connection (the drivers themselves are read-only)."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import NullPool

    url = driver._url(cfg, secret)  # noqa: SLF001
    eng = create_engine(url, poolclass=NullPool)
    with eng.begin() as conn:
        conn.execute(text(sql))


def _ddl() -> list[str]:
    return [
        "DROP TABLE IF EXISTS w1_orders",
        "CREATE TABLE w1_orders (id INTEGER PRIMARY KEY, amount INTEGER)",
        "INSERT INTO w1_orders (id, amount) VALUES (1, 1), (2, 5), (3, 9)",
    ]


def test_postgres_real_incremental_and_describe() -> None:
    from pycaret_server.datasources.postgres_driver import PostgresDriver

    u = _url("TEST_PG_URL")
    cfg = {"host": u.hostname, "port": u.port or 5432, "database": u.path.lstrip("/"), "user": u.username}
    _sql_flow(PostgresDriver(), cfg, u.password, _ddl())


def test_mysql_real_incremental_and_describe() -> None:
    from pycaret_server.datasources.mysql_driver import MySQLDriver

    u = _url("TEST_MYSQL_URL")
    cfg = {"host": u.hostname, "port": u.port or 3306, "database": u.path.lstrip("/"), "user": u.username}
    _sql_flow(MySQLDriver(), cfg, u.password, _ddl())


def test_mariadb_real_incremental_and_describe() -> None:
    from pycaret_server.connectors.sql.mariadb import MariaDBDriver

    u = _url("TEST_MARIADB_URL")
    cfg = {"host": u.hostname, "port": u.port or 3306, "database": u.path.lstrip("/"), "user": u.username}
    _sql_flow(MariaDBDriver(), cfg, u.password, _ddl())


def test_clickhouse_real_incremental() -> None:
    from pycaret_server.connectors.sql.clickhouse import ClickHouseDriver

    u = _url("TEST_CLICKHOUSE_URL")
    clickhouse_connect = pytest.importorskip("clickhouse_connect")
    admin = clickhouse_connect.get_client(
        host=u.hostname, port=u.port or 8123, username=u.username, password=u.password,
        database=u.path.lstrip("/") or "default",
    )
    admin.command("DROP TABLE IF EXISTS w1_orders")
    admin.command("CREATE TABLE w1_orders (id Int32, amount Int32) ENGINE = MergeTree ORDER BY id")
    admin.command("INSERT INTO w1_orders VALUES (1, 1), (2, 5), (3, 9)")
    cfg = {"host": u.hostname, "port": u.port or 8123, "database": u.path.lstrip("/") or "default",
           "user": u.username, "table": "w1_orders"}
    d = ClickHouseDriver()
    assert sorted(d.read_full(config=cfg, secret_value=u.password)["id"].tolist()) == [1, 2, 3]
    inc = d.read_full(config={**cfg, "_increment": {"key": "id", "after": 2}}, secret_value=u.password)
    assert inc["id"].tolist() == [3]
    # A file / network table function is refused before it reaches the server.
    from pycaret_server.datasources.sql_guard import QueryRejectedError

    with pytest.raises(QueryRejectedError):
        d.introspect(config={**cfg, "query": "SELECT * FROM file('/etc/passwd')"}, secret_value=u.password)


def test_mongo_real_filter_incremental_and_sample_schema() -> None:
    pymongo = pytest.importorskip("pymongo")
    from pycaret_server.connectors.nosql.mongodb import MongoDriver

    u = _url("TEST_MONGO_URL")
    admin = pymongo.MongoClient(u.hostname, u.port or 27017)
    admin.drop_database("w1")
    admin["w1"]["orders"].insert_many(
        [{"n": i, "meta": {"k": i % 2}, "tags": ["a", "b"]} for i in range(1, 6)]
    )
    cfg = {"host": u.hostname, "port": u.port or 27017, "database": "w1"}
    d = MongoDriver()
    d.check_connection(config=cfg, secret_value=None)
    assert d.list_tables(config=cfg, secret_value=None) == ["orders"]
    cols = {c["name"] for c in d.describe_table(config=cfg, secret_value=None, table="orders")}
    assert {"n", "meta.k", "tags"} <= cols
    got = d.read_full(config={**cfg, "collection": "orders", "filter": json.dumps({"n": {"$gt": 3}})}, secret_value=None)
    assert sorted(got["n"].tolist()) == [4, 5]
    inc = d.read_full(config={**cfg, "collection": "orders", "_increment": {"key": "n", "after": 4}}, secret_value=None)
    assert inc["n"].tolist() == [5]
    from pycaret_server.datasources.object_errors import IntegrationError

    with pytest.raises(IntegrationError):
        d.read_full(config={**cfg, "collection": "orders", "filter": '{"$where": "1"}'}, secret_value=None)
