"""Semantic models from code (mocked HTTP)."""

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
    c = Client(BASE, api_key="pck_test", max_retries=0)
    c._http.sleep = lambda s: None
    return c


@respx.mock
def test_list_get_and_vocabulary(client):
    respx.get(f"{API}/workspaces/w1/semantic-models").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "m1", "name": "Shop"}], "can_write": True})
    )
    respx.get(f"{API}/workspaces/w1/semantic-models/m1").mock(return_value=httpx.Response(200, json={"id": "m1", "spec": {}}))
    voc = respx.get(f"{API}/workspaces/w1/semantic-models/m1/ask/schema").mock(
        return_value=httpx.Response(200, json={"measures": [{"key": "revenue"}], "llm_available": False})
    )
    assert client.semantic.list("w1") == [{"id": "m1", "name": "Shop"}]
    assert client.semantic.get("w1", "m1")["id"] == "m1"
    assert client.semantic.vocabulary("w1", "m1")["measures"][0]["key"] == "revenue" and voc.called


@respx.mock
def test_query_sends_the_request_and_frame_builds_a_table(client):
    route = respx.post(f"{API}/workspaces/w1/semantic-models/m1/query").mock(
        return_value=httpx.Response(
            200,
            json={
                "columns": [{"key": "orders.region", "label": "Region"}, {"key": "revenue", "label": "Revenue"}],
                "rows": [["north", 423.5], ["south", 666.5]],
                "row_count": 2,
                "truncated": False,
            },
        )
    )
    dims = [{"entity": "orders", "column": "region"}]
    out = client.semantic.query("w1", "m1", measures=["revenue"], dimensions=dims, filters=[{"entity": "orders", "column": "status", "op": "eq", "value": "paid"}], limit=10, version=3)
    sent = json.loads(route.calls[0].request.content)
    assert sent == {
        "request": {
            "measures": ["revenue"],
            "dimensions": dims,
            "filters": [{"entity": "orders", "column": "status", "op": "eq", "value": "paid"}],
            "limit": 10,
        },
        "version": 3,
    }
    assert out["row_count"] == 2
    pd = pytest.importorskip("pandas")
    df = client.semantic.frame("w1", "m1", measures=["revenue"], dimensions=dims)
    assert isinstance(df, pd.DataFrame) and list(df.columns) == ["Region", "Revenue"] and df["Revenue"].sum() == 1090.0
    # only the asked keys are sent
    assert json.loads(route.calls[1].request.content) == {"request": {"measures": ["revenue"], "dimensions": dims}}


@respx.mock
def test_ask_posts_the_question(client):
    route = respx.post(f"{API}/llm/workspaces/w1/semantic-models/m1/ask").mock(
        return_value=httpx.Response(200, json={"request": {"measures": ["revenue"]}, "result": {"rows": []}, "summary": "x", "error_code": None})
    )
    out = client.semantic.ask("w1", "m1", "total revenue")
    assert json.loads(route.calls[0].request.content) == {"question": "total revenue"} and out["summary"] == "x"
