"""MongoDB against a real server; opt-in with TEST_MONGO_URL=mongodb://host:27017."""

from __future__ import annotations

import os
from urllib.parse import urlparse

import pytest

pymongo = pytest.importorskip("pymongo")
URL = os.environ.get("TEST_MONGO_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_MONGO_URL not set")


def test_roundtrip(monkeypatch):
    from pycaret_server.connectors.nosql import mongodb

    u = urlparse(URL)
    monkeypatch.setattr(mongodb.netutil, "check_host_port", lambda h, p=None: h)
    raw = pymongo.MongoClient(URL, serverSelectionTimeoutMS=5000)
    raw["w1conn"].drop_collection("people")
    raw["w1conn"]["people"].insert_many(
        [{"name": f"p{i}", "age": i, "addr": {"city": "x"}} for i in range(25)]
    )
    d = mongodb.MongoDriver()
    cfg = {"host": u.hostname, "port": u.port or 27017, "database": "w1conn", "collection": "people"}
    d.check_connection(config=cfg, secret_value=None)
    assert "people" in d.list_tables(config=cfg, secret_value=None)
    df = d.read_full(config={**cfg, "filter": '{"age": {"$gte": 20}}'}, secret_value=None)
    assert len(df) == 5 and "addr.city" in df.columns
    assert d.introspect(config=cfg, secret_value=None).row_count == 25
    raw.drop_database("w1conn")
