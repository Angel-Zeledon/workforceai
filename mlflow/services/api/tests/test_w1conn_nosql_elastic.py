"""Elasticsearch / OpenSearch connectors over an httpx MockTransport."""

from __future__ import annotations

import json

import httpx
import pytest

from pycaret_server.connectors import common
from pycaret_server.connectors.nosql import elastic
from pycaret_server.datasources.sql_guard import RowCapExceededError

HITS = [{"_id": str(i), "_source": {"n": i, "o": {"k": f"v{i}"}}} for i in range(5)]


def make_handler(log):
    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else None
        log.append((req.method, req.url.path, dict(req.url.params), body, dict(req.headers)))
        p = req.url.path
        if p == "/":
            return httpx.Response(200, json={"version": {}})
        if p == "/_cat/indices":
            return httpx.Response(200, json=[{"index": "logs"}, {"index": ".kibana"}])
        if p == "/logs/_count":
            return httpx.Response(200, json={"count": 5})
        if p == "/logs/_mapping":
            return httpx.Response(
                200, json={"logs": {"mappings": {"properties": {"n": {"type": "long"}, "o": {"properties": {"k": {"type": "keyword"}}}}}}}
            )
        if p == "/logs/_search":
            size = body["size"]
            return httpx.Response(200, json={"_scroll_id": "s1", "hits": {"hits": HITS[:size]}})
        if p == "/_search/scroll":
            # The first scroll page has the rest of the hits, the next one is empty.
            first = not any(e[1] == "/_search/scroll" for e in log[:-1])
            return httpx.Response(200, json={"_scroll_id": "s1", "hits": {"hits": HITS[2:] if first else []}})
        return httpx.Response(404, json={})

    return handler


@pytest.fixture
def setup(monkeypatch):
    log = []
    clients = []

    def new_client(base_url, headers, auth, verify):
        c = httpx.Client(
            base_url=base_url, headers=headers, auth=auth, transport=httpx.MockTransport(make_handler(log))
        )
        clients.append((base_url, auth, verify))
        return c

    monkeypatch.setattr(elastic, "_new_client", new_client)
    seen = []
    monkeypatch.setattr(elastic.netutil, "check_host_port", lambda h, p=None: seen.append((h, p)) or h)
    return log, clients, seen


CFG = {"host": "es.example.com", "index": "logs"}


def test_check_and_egress(setup):
    log, clients, seen = setup
    elastic.ElasticsearchDriver().check_connection(config=CFG, secret_value=None)
    assert seen == [("es.example.com", 9200)]
    assert clients[0][0] == "https://es.example.com:9200" and clients[0][2] is True


def test_basic_auth_and_api_key(setup):
    log, clients, _ = setup
    d = elastic.ElasticsearchDriver()
    d.check_connection(config=CFG, secret_value="u:p")
    assert clients[-1][1] == ("u", "p")
    d.check_connection(config=CFG, secret_value="QUJD")
    assert log[-1][4]["authorization"] == "ApiKey QUJD"
    elastic.OpenSearchDriver().check_connection(config=CFG, secret_value="tok")
    assert log[-1][4]["authorization"] == "Bearer tok"


def test_names_hide_dot_indices(setup):
    d = elastic.ElasticsearchDriver()
    assert d.list_tables(config=CFG, secret_value=None) == ["logs"]
    assert ".kibana" in d.list_tables(config={**CFG, "include_hidden": True}, secret_value=None)


def test_read_scrolls_and_flattens(setup):
    log, _, _ = setup
    df = elastic.ElasticsearchDriver().read_full(config={**CFG, "limit": 5}, secret_value=None)
    assert len(df) == 5 and "o.k" in df.columns and "_id" in df.columns


def test_incremental_range_and_projection(setup):
    log, _, _ = setup
    cfg = {**CFG, "projection": "n", "filter": '{"match": {"a": 1}}', common.INCREMENT_KEY: {"key": "n", "after": 3}}
    elastic.ElasticsearchDriver().read_full(config=cfg, secret_value=None)
    body = [x for x in log if x[1] == "/logs/_search"][0][3]
    assert body["query"]["bool"]["filter"] == [{"range": {"n": {"gt": 3}}}]
    assert body["query"]["bool"]["must"] == [{"match": {"a": 1}}]
    assert body["_source"] == ["n"]


@pytest.mark.parametrize("flt", ['{"script": {"source": "1"}}', '{"bool": {"must": [{"script_score": {}}]}}', '{"runtime_mappings": {}}'])
def test_scripts_rejected(setup, flt):
    with pytest.raises(Exception) as ei:
        elastic.ElasticsearchDriver().read_full(config={**CFG, "filter": flt}, secret_value=None)
    assert ei.value.code == "invalid_filter"


def test_estimate_describe(setup):
    d = elastic.ElasticsearchDriver()
    assert d.introspect(config=CFG, secret_value=None).row_count == 5
    cols = d.describe_table(config=CFG, secret_value=None, table="logs")
    assert {(c["name"], c["dtype"]) for c in cols} == {("n", "long"), ("o.k", "keyword")}


def test_cap_and_write_paths_refused(setup):
    with pytest.raises(RowCapExceededError):
        elastic.ElasticsearchDriver().read_full(config={**CFG, common.ROW_CAP_KEY: 2}, secret_value=None)
    d = elastic.ElasticsearchDriver()
    with pytest.raises(Exception):
        d._request(object(), "POST", "/logs/_delete_by_query")
    with pytest.raises(Exception):
        d._request(object(), "DELETE", "/logs")


def test_invalid_index_name(setup):
    with pytest.raises(Exception):
        elastic.ElasticsearchDriver().read_full(config={**CFG, "index": "a/../b"}, secret_value=None)
