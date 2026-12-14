"""Redis connector against a fake client."""

from __future__ import annotations

import sys
import types

import pytest

from pycaret_server.connectors import common
from pycaret_server.connectors.nosql import redis_kv
from pycaret_server.datasources.sql_guard import RowCapExceededError

DATA = {
    b"user:1": ("hash", {b"name": b"ann", b"age": b"30"}),
    b"user:2": ("hash", {b"name": b"bob", b"age": b"41"}),
    b"cfg:mode": ("string", b"fast"),
    b"q:jobs": ("list", [b"a", b"b"]),
    b"z:rank": ("zset", [(b"x", 1.0)]),
}


class FakePipe:
    def __init__(self, store):
        self.store, self.ops = store, []

    def type(self, k):
        self.ops.append(("type", k))

    def get(self, k):
        self.ops.append(("val", k))

    def hgetall(self, k):
        self.ops.append(("val", k))

    def lrange(self, k, *_a):
        self.ops.append(("val", k))

    def srandmember(self, k, *_a):
        self.ops.append(("val", k))

    def zrange(self, k, *_a, **_kw):
        self.ops.append(("val", k))

    def xrange(self, k, *_a, **_kw):
        self.ops.append(("val", k))

    def execute(self):
        out = []
        for op, k in self.ops:
            out.append(self.store[k][0].encode() if op == "type" else self.store[k][1])
        return out


class FakeRedis:
    def __init__(self, store=DATA):
        self.store, self.scans, self.cmds = store, [], []

    def ping(self):
        return True

    def dbsize(self):
        return len(self.store)

    def scan_iter(self, match="*", count=None):
        self.scans.append((match, count))
        import fnmatch

        for k in self.store:
            if fnmatch.fnmatch(k.decode(), match):
                yield k

    def pipeline(self, transaction=False):
        return FakePipe(self.store)

    def keys(self, *a):  # pragma: no cover
        raise AssertionError("KEYS must never be used")

    def close(self):
        pass


@pytest.fixture
def driver(monkeypatch):
    d = redis_kv.RedisDriver()
    r = FakeRedis()
    monkeypatch.setattr(d, "_connect", lambda config, secret: r)
    return d, r


def test_hash_keys_become_rows_with_columns(driver):
    d, r = driver
    df = d.read_full(config={"key_pattern": "user:*"}, secret_value=None)
    assert sorted(df["key"]) == ["user:1", "user:2"]
    assert set(df["name"]) == {"ann", "bob"} and "age" in df.columns
    assert r.scans[0][0] == "user:*"


def test_mixed_types_value_is_text(driver):
    d, _ = driver
    df = d.read_full(config={}, secret_value=None)
    row = df.set_index("key")
    assert row.loc["cfg:mode", "value"] == "fast"
    assert row.loc["q:jobs", "value"] == '["a", "b"]'
    assert row.loc["q:jobs", "type"] == "list"


def test_list_tables_samples_prefixes(driver):
    d, _ = driver
    assert d.list_tables(config={}, secret_value=None) == ["*", "cfg:*", "q:*", "user:*", "z:*"]


def test_estimate_and_describe(driver):
    d, _ = driver
    assert d.introspect(config={}, secret_value=None).row_count == 5
    cols = d.describe_table(config={}, secret_value=None, table="user:*")
    assert {"key", "type", "name"} <= {c["name"] for c in cols}


def test_limit_and_cap(driver):
    d, _ = driver
    assert len(d.read_full(config={"limit": 2}, secret_value=None)) == 2
    with pytest.raises(RowCapExceededError):
        d.read_full(config={common.ROW_CAP_KEY: 2}, secret_value=None)


def test_incremental_is_compared_on_the_client(driver):
    d, _ = driver
    df = d.read_full(
        config={"key_pattern": "user:*", common.INCREMENT_KEY: {"key": "age", "after": 35}},
        secret_value=None,
    )
    assert list(df["key"]) == ["user:2"]


def test_connect_checks_egress(monkeypatch):
    seen = []
    monkeypatch.setattr(redis_kv.netutil, "check_host_port", lambda h, p=None: seen.append((h, p)) or h)
    made = {}
    monkeypatch.setitem(sys.modules, "redis", types.SimpleNamespace(Redis=lambda **kw: made.update(kw)))
    redis_kv.RedisDriver()._connect({"host": "r.example.com", "db": 2, "tls": "true", "user": "u"}, "pw")
    assert seen == [("r.example.com", 6379)]
    assert made["db"] == 2 and made["ssl"] is True and made["password"] == "pw"
