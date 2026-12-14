"""Cassandra connector: statement building and a fake session."""

from __future__ import annotations

from collections import namedtuple

import pytest

from pycaret_server.connectors import common
from pycaret_server.connectors.document import Increment
from pycaret_server.connectors.nosql import cassandra as cas
from pycaret_server.datasources.sql_guard import InvalidNameError

Row = namedtuple("Row", "id name")


class FakeSession:
    default_timeout = None

    def __init__(self):
        self.log = []

    def execute(self, cql, params=None):
        self.log.append((cql, params))
        if "system_schema.tables" in cql:
            return [namedtuple("T", "table_name")("users")]
        if "system_schema.keyspaces" in cql:
            return [namedtuple("K", "keyspace_name")("ks")]
        if "system_schema.columns" in cql:
            C = namedtuple("C", "column_name type kind")
            return [C("id", "int", "partition_key"), C("name", "text", "regular")]
        return [Row(1, "a"), Row(2, "b"), Row(3, "c")]


@pytest.fixture
def driver(monkeypatch):
    d = cas.CassandraDriver()
    sess = FakeSession()
    handle = cas._Handle(type("C", (), {"shutdown": lambda self: None})(), sess)
    monkeypatch.setattr(d, "_connect", lambda config, secret: handle)
    return d, sess


CFG = {"keyspace": "ks", "table": "users"}


def test_select_statement_quotes_and_binds():
    cql, params = cas.select_statement("ks", "users", 10, Increment("id", 5), True)
    assert cql == 'SELECT * FROM "ks"."users" WHERE "id" > %s LIMIT 10 ALLOW FILTERING'
    assert params == [5]
    cql, params = cas.select_statement("ks", "other.users", 3, None, True)
    assert cql == 'SELECT * FROM "other"."users" LIMIT 3' and params == []


@pytest.mark.parametrize("bad", ['x"; DROP TABLE y;--', "a b", "", "1abc"])
def test_identifiers_are_checked(bad):
    with pytest.raises(InvalidNameError):
        cas.quote(bad)


def test_read_flatten_and_limit(driver):
    d, sess = driver
    df = d.read_full(config={**CFG, "limit": 2}, secret_value=None)
    assert list(df["name"]) == ["a", "b"]
    assert sess.log[-1][0].endswith("LIMIT 3")  # limit + 1 to detect overflow


def test_incremental_passes_a_bound_parameter(driver):
    d, sess = driver
    d.read_full(config={**CFG, common.INCREMENT_KEY: {"key": "id", "after": 1}}, secret_value=None)
    assert sess.log[-1][1] == [1] and "%s" in sess.log[-1][0]


def test_tables_and_describe(driver):
    d, _ = driver
    assert d.list_tables(config=CFG, secret_value=None) == ["users"]
    cols = d.describe_table(config=CFG, secret_value=None, table="users")
    assert [c["name"] for c in cols] == ["id", "name"] and cols[0]["nullable"] is False


def test_ping_unknown_keyspace(driver, monkeypatch):
    d, sess = driver
    monkeypatch.setattr(sess, "execute", lambda cql, params=None: [])
    with pytest.raises(Exception) as ei:
        d.check_connection(config=CFG, secret_value=None)
    assert ei.value.code == "collection_not_found"
