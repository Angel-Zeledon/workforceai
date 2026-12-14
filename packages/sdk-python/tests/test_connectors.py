"""``client.connectors``: endpoint mapping for browsing, previewing and importing (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


@respx.mock
def test_catalog_and_kinds_by_group(client):
    respx.get(f"{API}/connectors/catalog").mock(
        return_value=httpx.Response(
            200,
            json={
                "groups": ["databases", "nosql"],
                "connectors": [
                    {"kind": "mongodb", "group": "nosql", "also_in": [], "registered": True},
                    {"kind": "dynamodb", "group": "aws", "also_in": ["nosql"], "registered": True},
                    {"kind": "file_csv", "group": "files", "also_in": [], "registered": False},
                    {"kind": "postgres", "group": "databases", "also_in": [], "registered": True},
                ],
                "gaps": [],
            },
        )
    )
    assert client.connectors.kinds() == ["dynamodb", "mongodb", "postgres"]
    assert client.connectors.kinds("nosql") == ["dynamodb", "mongodb"]


@respx.mock
def test_create_test_tables_describe(client):
    create = respx.post(f"{API}/workspaces/w1/connections").mock(
        return_value=httpx.Response(201, json={"id": "c1", "kind": "mongodb"})
    )
    respx.post(f"{API}/workspaces/w1/connections/c1/test").mock(
        return_value=httpx.Response(200, json={"ok": True, "error": None, "error_code": None})
    )
    respx.get(f"{API}/workspaces/w1/connections/c1/tables").mock(
        return_value=httpx.Response(200, json={"connection_id": "c1", "kind": "mongodb", "tables": ["orders"]})
    )
    describe = respx.get(f"{API}/workspaces/w1/connections/c1/describe").mock(
        return_value=httpx.Response(200, json={"columns": [{"name": "_id", "dtype": "object"}]})
    )
    conn = client.connectors.create(
        "w1", name="db", kind="mongodb", config={"host": "h"}, secret_id="s1"
    )
    assert conn["id"] == "c1"
    assert json.loads(create.calls[0].request.content) == {
        "name": "db",
        "kind": "mongodb",
        "config": {"host": "h"},
        "secret_id": "s1",
    }
    assert client.connectors.test("w1", "c1")["ok"] is True
    assert client.connectors.tables("w1", "c1") == ["orders"]
    assert client.connectors.describe("w1", "c1", "orders")[0]["name"] == "_id"
    assert describe.calls[0].request.url.params["table"] == "orders"


@respx.mock
def test_preview_import_and_refresh_send_options(client):
    prev = respx.post(f"{API}/workspaces/w1/connections/c1/preview").mock(
        return_value=httpx.Response(
            200,
            json={"columns": [{"name": "a"}, {"name": "b"}], "row_count": 2, "sample_rows": [{"a": 1, "b": 2}]},
        )
    )
    imp = respx.post(f"{API}/workspaces/w1/data-sources/from-connection").mock(
        return_value=httpx.Response(201, json={"id": "d1", "name": "orders", "kind": "mongodb"})
    )
    ref = respx.post(f"{API}/data-sources/d1/refresh").mock(return_value=httpx.Response(200, json={"status": "updated"}))
    out = client.connectors.preview("w1", "c1", table="orders", limit=5, options={"filter": '{"a":1}'})
    assert out["row_count"] == 2
    assert json.loads(prev.calls[0].request.content) == {
        "limit": 5,
        "table": "orders",
        "options": {"filter": '{"a":1}'},
    }
    ds = client.connectors.import_table(
        "w1", "c1", table="orders", name="orders", options={"incremental_key": "updated_at"}
    )
    assert ds.id == "d1"
    body = json.loads(imp.calls[0].request.content)
    assert body["options"] == {"incremental_key": "updated_at"} and body["snapshot"] is True
    assert client.connectors.refresh("d1")["status"] == "updated"
    assert ref.called


@respx.mock
def test_read_returns_a_dataframe(client):
    pd = pytest.importorskip("pandas")
    respx.post(f"{API}/workspaces/w1/connections/c1/preview").mock(
        return_value=httpx.Response(
            200, json={"columns": [{"name": "a"}, {"name": "b"}], "sample_rows": [{"a": 1, "b": "x"}]}
        )
    )
    df = client.connectors.read("w1", "c1", query="SELECT 1")
    assert isinstance(df, pd.DataFrame) and list(df.columns) == ["a", "b"] and len(df) == 1
