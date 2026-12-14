"""MongoDB connector against a fake client (no server needed)."""

from __future__ import annotations

import datetime as dt
import sys
import types

import pytest

from pycaret_server.connectors import common, errors as cerr
from pycaret_server.connectors.nosql import mongodb
from pycaret_server.datasources.sql_guard import RowCapExceededError


class FakeCursor:
    def __init__(self, docs):
        self.docs, self.n = docs, None
        self.calls = {}

    def limit(self, n):
        self.n = n
        return self

    def batch_size(self, n):
        self.calls["batch"] = n
        return self

    def max_time_ms(self, ms):
        self.calls["max_ms"] = ms
        return self

    def __iter__(self):
        return iter(self.docs[: self.n])


class FakeColl:
    def __init__(self, docs):
        self.docs, self.last = docs, None

    def find(self, flt, proj=None):
        self.last = (flt, proj)
        self.cursor = FakeCursor(self.docs)
        return self.cursor

    def estimated_document_count(self):
        return len(self.docs)


class FakeDb(dict):
    def list_collection_names(self):
        return ["orders", "system.views"]


class FakeAdmin:
    def command(self, name):
        assert name == "ping"


class FakeClient:
    def __init__(self, coll):
        self.admin = FakeAdmin()
        self.db = FakeDb(orders=coll)
        self.closed = False

    def __getitem__(self, name):
        return self.db

    def close(self):
        self.closed = True


DOCS = [
    {"_id": "a", "n": 1, "user": {"name": "ann", "geo": {"lat": 1.5}}, "tags": ["x", "y"], "t": dt.datetime(2026, 1, 1)},
    {"_id": "b", "n": 2, "user": {"name": "bob"}, "extra": True},
    {"_id": "c", "n": 3},
]


@pytest.fixture
def driver(monkeypatch):
    coll = FakeColl(list(DOCS))
    client = FakeClient(coll)
    d = mongodb.MongoDriver()
    monkeypatch.setattr(d, "_connect", lambda config, secret: client)
    return d, coll, client


CFG = {"host": "h", "database": "d", "collection": "orders"}


def test_read_full_flattens_nested_documents(driver):
    d, coll, client = driver
    df = d.read_full(config=CFG, secret_value=None)
    assert {"user.name", "user.geo.lat", "tags", "extra", "n"} <= set(df.columns)
    assert df.loc[0, "tags"] == '["x", "y"]'
    assert df.loc[0, "t"] == "2026-01-01T00:00:00"
    assert client.closed and len(df) == 3


def test_list_tables_hides_system_collections(driver):
    d, _, _ = driver
    assert d.list_tables(config=CFG, secret_value=None) == ["orders"]


def test_introspect_is_sample_based_and_counts(driver):
    d, _, _ = driver
    desc = d.introspect(config={**CFG, "sample_size": 2}, secret_value=None, sample_rows=1)
    names = [c["name"] for c in desc.columns]
    assert "extra" in names and "tags" in names  # first two docs only
    assert desc.row_count == 3
    assert len(desc.sample_rows) == 1


def test_describe_table(driver):
    d, _, _ = driver
    cols = d.describe_table(config=CFG, secret_value=None, table="orders")
    assert any(c["name"] == "user.name" for c in cols)


@pytest.mark.parametrize("flt", ['{"$where": "sleep(1000)"}', '{"a": {"$expr": {"$function": {}}}}', '{"$out": "x"}', '{"$merge": {}}'])
def test_filter_rejects_server_side_code_and_writes(driver, flt):
    d, _, _ = driver
    with pytest.raises(Exception) as ei:
        d.read_full(config={**CFG, "filter": flt}, secret_value=None)
    assert getattr(ei.value, "code", None) == cerr.INVALID_FILTER


def test_filter_must_be_valid_json_object(driver):
    d, _, _ = driver
    with pytest.raises(Exception) as ei:
        d.read_full(config={**CFG, "filter": "{nope"}, secret_value=None)
    assert ei.value.code == cerr.INVALID_FILTER
    with pytest.raises(Exception) as ei:
        d.read_full(config={**CFG, "filter": "[1]"}, secret_value=None)
    assert ei.value.code == cerr.INVALID_FILTER


def test_incremental_is_ored_into_the_filter(driver):
    d, coll, _ = driver
    cfg = {**CFG, "filter": '{"n": {"$gte": 1}}', common.INCREMENT_KEY: {"key": "t", "after": "2026-01-01 00:00:00"}}
    d.read_full(config=cfg, secret_value=None)
    flt, _ = coll.last
    assert flt["$and"][0] == {"n": {"$gte": 1}}
    cond = flt["$and"][1]["t"]["$gt"]
    assert isinstance(cond, dt.datetime)


def test_incremental_numeric_without_filter(driver):
    d, coll, _ = driver
    d.read_full(config={**CFG, common.INCREMENT_KEY: {"key": "n", "after": 5}}, secret_value=None)
    assert coll.last[0] == {"n": {"$gt": 5}}


def test_projection_and_timeouts(driver):
    d, coll, _ = driver
    d.read_full(config={**CFG, "projection": "n, user"}, secret_value=None)
    assert coll.last[1] == {"n": 1, "user": 1}
    assert coll.cursor.calls["max_ms"] > 0 and coll.cursor.calls["batch"] == 1000


def test_user_limit_truncates_silently(driver):
    d, _, _ = driver
    assert len(d.read_full(config={**CFG, "limit": 2}, secret_value=None)) == 2


def test_row_cap_raises(driver):
    d, _, _ = driver
    with pytest.raises(RowCapExceededError):
        d.read_full(config={**CFG, common.ROW_CAP_KEY: 2}, secret_value=None)


def test_connect_checks_egress_and_builds_from_parts(monkeypatch):
    seen = []
    monkeypatch.setattr(mongodb.netutil, "check_host_port", lambda h, p=None: seen.append((h, p)) or h)
    made = {}

    class FakeMongoClient:
        def __init__(self, *a, **kw):
            made["a"], made["kw"] = a, kw

    monkeypatch.setitem(sys.modules, "pymongo", types.SimpleNamespace(MongoClient=FakeMongoClient))
    mongodb.MongoDriver()._connect(
        {"host": "a.example.com,b.example.com", "port": 27018, "database": "d", "user": "u", "tls": "true"},
        "s3cret",
    )
    assert seen == [("a.example.com", 27018), ("b.example.com", 27018)]
    assert made["kw"]["host"] == ["a.example.com:27018", "b.example.com:27018"]
    assert made["kw"]["username"] == "u" and made["kw"]["tls"] is True


def test_srv_takes_one_host_and_checks_it(monkeypatch):
    seen = []
    monkeypatch.setattr(mongodb.netutil, "check_host_port", lambda h, p=None: seen.append((h, p)) or h)
    made = {}
    monkeypatch.setitem(
        sys.modules, "pymongo", types.SimpleNamespace(MongoClient=lambda *a, **kw: made.update(a=a, kw=kw))
    )
    mongodb.MongoDriver()._connect({"host": "c.example.com", "srv": True, "database": "d"}, None)
    assert seen == [("c.example.com", None)] and made["a"] == ("mongodb+srv://c.example.com",)
    with pytest.raises(Exception):
        mongodb.MongoDriver()._connect({"host": "a,b", "srv": True, "database": "d"}, None)


def test_secret_never_in_error_text(monkeypatch):
    class Boom:
        def __init__(self, *a, **kw):
            raise RuntimeError("bad")

    monkeypatch.setattr(mongodb.netutil, "check_host_port", lambda h, p=None: h)
    monkeypatch.setitem(sys.modules, "pymongo", types.SimpleNamespace(MongoClient=Boom))
    ok, err = mongodb.MongoDriver().test_connection(
        config={"host": "h", "database": "d", "user": "u"}, secret_value="topsecret123"
    )
    assert not ok and "topsecret123" not in err
