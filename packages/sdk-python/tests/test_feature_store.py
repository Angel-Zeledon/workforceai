"""Feature store namespace: request shapes and typed models (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client, FeatureView, OnlineFeatures, TrainingSet

BASE = "https://api.test"
API = f"{BASE}/api/v1"

VIEW = {
    "id": "fv1",
    "workspace_id": "w1",
    "name": "customer_stats",
    "version": 2,
    "entity_keys": ["customer_id"],
    "timestamp_column": "as_of",
    "features": [{"name": "orders_90d", "dtype": "int"}, {"name": "spend_90d", "dtype": "float"}],
    "freshness": {"state": "fresh"},
    "brand_new": True,
}


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


@respx.mock
def test_create_feature_view_sends_the_definition(client):
    route = respx.post(f"{API}/workspaces/w1/feature-views").mock(
        return_value=httpx.Response(201, json=VIEW)
    )
    fv = client.feature_store.create_feature_view(
        "w1",
        "customer_stats",
        "ds1",
        ["customer_id"],
        timestamp_column="as_of",
        features=["orders_90d", {"name": "spend_90d", "description": "money"}],
        every_minutes=60,
        materialize=True,
    )
    body = json.loads(route.calls[0].request.content)
    assert body["entity_keys"] == ["customer_id"] and body["timestamp_column"] == "as_of"
    assert body["features"] == [{"name": "orders_90d"}, {"name": "spend_90d", "description": "money"}]
    assert body["schedule"] == {"every_minutes": 60} and body["materialize"] is True
    assert isinstance(fv, FeatureView) and fv.version == 2
    assert fv.feature_names == ["orders_90d", "spend_90d"] and fv.raw["brand_new"] is True


@respx.mock
def test_list_find_and_get(client):
    respx.get(f"{API}/workspaces/w1/feature-views").mock(
        return_value=httpx.Response(200, json={"items": [VIEW]})
    )
    respx.get(f"{API}/feature-views/fv1").mock(return_value=httpx.Response(200, json=VIEW))
    assert [v.id for v in client.feature_store.list_feature_views("w1", q="cust")] == ["fv1"]
    assert client.feature_store.find_feature_view("w1", "customer_stats").id == "fv1"
    assert client.feature_store.find_feature_view("w1", "other") is None
    assert client.feature_store.get_feature_view("fv1").freshness["state"] == "fresh"


@respx.mock
def test_online_features_and_training_set(client):
    respx.post(f"{API}/feature-views/fv1/online").mock(
        return_value=httpx.Response(
            200,
            json={
                "feature_view_id": "fv1",
                "name": "customer_stats",
                "version": 2,
                "results": [
                    {"entity": {"customer_id": "C1"}, "status": "found", "values": {"orders_90d": 3}},
                    {"entity": {"customer_id": "C9"}, "status": "missing", "values": None},
                ],
            },
        )
    )
    got = client.feature_store.get_online_features("fv1", [{"customer_id": "C1"}, {"customer_id": "C9"}])
    assert isinstance(got, OnlineFeatures) and got.to_rows() == [{"orders_90d": 3}, None]

    build = respx.post(f"{API}/workspaces/w1/training-sets").mock(
        return_value=httpx.Response(
            201, json={"id": "ts1", "name": "churn", "data_source_id": "ds9", "row_count": 10}
        )
    )
    ts = client.feature_store.build_training_set(
        "w1", "labels", ["fv1"], name="churn", timestamp_column="label_time"
    )
    body = json.loads(build.calls[0].request.content)
    assert body["features"] == [{"feature_view_id": "fv1"}] and body["timestamp_column"] == "label_time"
    assert isinstance(ts, TrainingSet) and ts.data_source_id == "ds9" and ts.row_count == 10

    respx.post(f"{API}/workspaces/w1/training-sets/preview").mock(
        return_value=httpx.Response(200, json={"columns": ["a"], "rows": [], "summary": {"rows": 0}})
    )
    prev = client.feature_store.build_training_set("w1", "labels", ["fv1"], preview=True)
    assert prev["columns"] == ["a"]


@respx.mock
def test_feature_lookups_and_materialize(client):
    put = respx.put(f"{API}/deployments/d1/feature-lookups").mock(
        return_value=httpx.Response(200, json={"items": [{"feature_view_id": "fv1"}]})
    )
    items = client.feature_store.set_feature_lookups(
        "d1", [{"feature_view_id": "fv1", "key_map": {"customer_id": "client"}}]
    )
    assert items == [{"feature_view_id": "fv1"}]
    assert json.loads(put.calls[0].request.content)["lookups"][0]["key_map"] == {"customer_id": "client"}
    respx.post(f"{API}/feature-views/fv1/materialize").mock(
        return_value=httpx.Response(200, json={"materialization": {"status": "ok", "rows_written": 5}})
    )
    assert client.feature_store.materialize("fv1")["rows_written"] == 5
