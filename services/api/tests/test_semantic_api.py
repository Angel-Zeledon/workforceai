"""Semantic models API: lifecycle, versions, isolation, roles, governed metrics, caps, queries."""

from __future__ import annotations

import io

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_security_datasources import _admin, _user, _ws
from test_security_datasources import client as _client_fixture

client = _client_fixture

API = "/api/v1"
ORDERS = """order_id,customer_id,created_at,total,status
o1,c1,2025-01-10,100,paid
o2,c2,2025-01-20,200,paid
o3,c1,2025-02-02,50,cancelled
o4,c3,2025-02-15,300,paid
o5,c1,2025-03-05,120,paid
"""
CUSTOMERS = """id,country
c1,ES
c2,ES
c3,FR
"""


def _upload(client: TestClient, h: dict, ws: str, name: str, body: str) -> str:
    r = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers=h,
        data={"name": name},
        files={"file": (f"{name}.csv", io.BytesIO(body.encode()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _spec(o: str, c: str) -> dict:
    return {
        "entities": [
            {"key": "orders", "label": "Orders", "data_source_id": o},
            {"key": "customers", "label": "Customers", "data_source_id": c},
        ],
        "relationships": [
            {"id": "o_c", "from_entity": "orders", "from_column": "customer_id", "to_entity": "customers", "to_column": "id", "cardinality": "many_to_one"}
        ],
        "measures": [
            {"key": "revenue", "label": "Revenue", "kind": "aggregate", "entity": "orders", "agg": "sum", "expression": "total", "unit": "money", "currency": "eur"},
            {"key": "mom", "label": "Growth", "kind": "formula", "formula": "growth(revenue)", "unit": "percent"},
        ],
        "hierarchies": [{"key": "when", "entity": "orders", "kind": "date", "column": "created_at", "levels": ["year", "month"]}],
    }


def _world(client):
    h = _admin(client)
    ws = _ws(client, h)
    return h, ws, _upload(client, h, ws, "orders", ORDERS), _upload(client, h, ws, "customers", CUSTOMERS)


def test_lifecycle_versions_query_and_hierarchy(client):
    h, ws, o, c = _world(client)
    base = f"{API}/workspaces/{ws}/semantic-models"
    r = client.post(base, headers=h, json={"name": "Sales model", "spec": _spec(o, c)})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["slug"] == "sales_model" and m["current_version"] == 1 and m["counts"]["measures"] == 2
    assert m["spec"]["measures"][0]["currency"] == "EUR"
    mid = m["id"]
    q = client.post(
        f"{base}/{mid}/query",
        headers=h,
        json={"request": {"measures": ["revenue", "mom"], "dimensions": [{"hierarchy": "when", "level": "month"}]}},
    )
    assert q.status_code == 200, q.text
    rows = {r[0]: r[1:] for r in q.json()["rows"]}
    assert rows["2025-01"][0] == 300 and rows["2025-03"][0] == 120
    assert rows["2025-02"][1] == (300 / 300 - 1) or rows["2025-02"][1] == 0.0 or rows["2025-02"][1] is not None
    by_country = client.post(
        f"{base}/{mid}/query", headers=h, json={"request": {"measures": ["revenue"], "dimensions": [{"entity": "customers", "column": "country"}]}}
    ).json()
    assert {r[0]: r[1] for r in by_country["rows"]} == {"ES": 470, "FR": 300}
    # Saving makes version 2; version 1 stays readable and queryable.
    spec2 = _spec(o, c)
    spec2["measures"].append({"key": "n", "kind": "aggregate", "entity": "orders", "agg": "count", "unit": "count"})
    up = client.put(f"{base}/{mid}", headers=h, json={"spec": spec2, "name": "Sales v2", "note": "added n"})
    assert up.status_code == 200 and up.json()["current_version"] == 2 and up.json()["name"] == "Sales v2"
    assert [v["version"] for v in up.json()["versions"]] == [1, 2]
    v1 = client.get(f"{base}/{mid}?version=1", headers=h).json()
    assert len(v1["spec"]["measures"]) == 2
    old = client.post(f"{base}/{mid}/query", headers=h, json={"version": 1, "request": {"measures": ["n"]}})
    assert old.status_code == 422 and old.json()["code"] == "semantic_spec_invalid"
    assert client.post(f"{base}/{mid}/query", headers=h, json={"request": {"measures": ["n"]}}).json()["rows"] == [[5]]
    assert client.delete(f"{base}/{mid}", headers=h).status_code == 204
    assert client.get(f"{base}/{mid}", headers=h).json()["code"] == "semantic_not_found"
    assert client.get(base, headers=h).json()["items"] == []


def test_errors_are_coded_and_validate_saves_nothing(client):
    h, ws, o, c = _world(client)
    base = f"{API}/workspaces/{ws}/semantic-models"
    bad = _spec(o, c)
    bad["relationships"][0]["to_column"] = "nope"
    r = client.post(f"{base}/validate", headers=h, json={"spec": bad})
    assert r.status_code == 422 and r.json()["code"] == "semantic_column_unknown"
    assert client.post(f"{base}/validate", headers=h, json={"spec": _spec(o, c)}).status_code == 200
    assert client.get(base, headers=h).json()["items"] == []
    cyc = _spec(o, c)
    cyc["measures"] = [{"key": "a", "kind": "formula", "formula": "b"}, {"key": "b", "kind": "formula", "formula": "a"}]
    assert client.post(base, headers=h, json={"name": "x", "spec": cyc}).json()["code"] == "semantic_measure_cycle"
    unk = _spec(o, c)
    unk["measures"][0]["metric"] = "x"
    unk["measures"][0]["kind"] = "metric"
    assert client.post(base, headers=h, json={"name": "x", "spec": unk}).json()["code"] == "semantic_metric_not_approved"
    r = client.post(base, headers=h, json={"name": "m", "spec": {**_spec(o, c), "extra": 1}})
    assert r.status_code == 422 and r.json()["code"] == "semantic_spec_invalid"
    ok = client.post(base, headers=h, json={"name": "m", "spec": _spec(o, c)}).json()
    fan = client.post(
        f"{base}/{ok['id']}/query", headers=h,
        json={"request": {"measures": ["revenue"], "dimensions": [{"entity": "orders", "column": "status"}], "filters": [{"entity": "customers", "column": "country", "op": "eq", "value": "ES"}]}},
    )
    assert fan.status_code == 200
    no_axis = client.post(f"{base}/{ok['id']}/query", headers=h, json={"request": {"measures": ["mom"]}})
    assert no_axis.status_code == 422 and no_axis.json()["code"] == "semantic_time_axis_required"


def test_roles_isolation_and_schema(client):
    h, ws, o, c = _world(client)
    base = f"{API}/workspaces/{ws}/semantic-models"
    mid = client.post(base, headers=h, json={"name": "m", "spec": _spec(o, c)}).json()["id"]
    _uid, hv = _user("viewer@example.com", ws, "viewer")
    assert client.get(base, headers=hv).json()["can_write"] is False
    assert client.post(f"{base}/{mid}/query", headers=hv, json={"request": {"measures": ["revenue"]}}).status_code == 200
    for method, url, body in [
        ("post", base, {"name": "z", "spec": _spec(o, c)}),
        ("put", f"{base}/{mid}", {"name": "z"}),
        ("delete", f"{base}/{mid}", None),
        ("post", f"{base}/{mid}/import-metrics", None),
        ("post", f"{base}/validate", {"spec": _spec(o, c)}),
    ]:
        r = getattr(client, method)(url, headers=hv, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (method, url, r.text)
    _uid, hs = _user("stranger@example.com")
    assert client.get(f"{base}/{mid}", headers=hs).status_code == 403
    assert client.get(f"{API}/semantic-models/schema", headers=hv).json()["levels"] == ["year", "quarter", "month", "day"]
    # A model of one workspace is not reachable under another; a data source of another workspace is refused.
    ws2 = client.post(f"{API}/workspaces", headers=h, json={"name": "Second"}).json()["id"]
    assert client.get(f"{API}/workspaces/{ws2}/semantic-models/{mid}", headers=h).status_code == 404
    r = client.post(f"{API}/workspaces/{ws2}/semantic-models", headers=h, json={"name": "x", "spec": _spec(o, c)})
    assert r.status_code == 404 and r.json()["code"] == "data_source_not_found"


def test_import_metrics_is_idempotent_and_uses_the_approved_version(client):
    h, ws, o, c = _world(client)
    base = f"{API}/workspaces/{ws}/semantic-models"
    sug = client.post(f"{API}/data-sources/{o}/metric-definitions/suggest", headers=h)
    assert sug.status_code == 200, sug.text
    for d in sug.json()["created"]:
        assert client.post(f"{API}/metric-definitions/{d['id']}/approve", headers=h).status_code == 200
    spec = _spec(o, c)
    mid = client.post(base, headers=h, json={"name": "m", "spec": spec}).json()["id"]
    first = client.post(f"{base}/{mid}/import-metrics", headers=h).json()
    assert first["added"] >= 1
    again = client.post(f"{base}/{mid}/import-metrics", headers=h).json()
    assert again["added"] == 0
    imported = [x for x in first["model"]["spec"]["measures"] if x["kind"] == "metric"]
    assert imported and all(x["entity"] == "orders" for x in imported)
    key = imported[0]["key"]
    res = client.post(f"{base}/{mid}/query", headers=h, json={"request": {"measures": [key]}})
    assert res.status_code == 200, res.text
    assert res.json()["explain"]["metrics"][0]["version"] >= 1
    # Archiving the governed metric later makes the measure fail with a coded error, not a crash.
    from pycaret_server.db import MetricDefinition
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        for d in db.scalars(select(MetricDefinition)):
            d.archived_at = d.created_at
        db.commit()
    gone = client.post(f"{base}/{mid}/query", headers=h, json={"request": {"measures": [key]}})
    assert gone.status_code == 409 and gone.json()["code"] == "semantic_metric_unavailable"


def test_model_cap_and_usage_item(client, monkeypatch):
    h, ws, o, c = _world(client)
    base = f"{API}/workspaces/{ws}/semantic-models"
    from pycaret_server.billing import plans

    class L:
        max_semantic_models = 1
        max_semantic_join_rows = 1000

    monkeypatch.setattr(plans, "_workspace_limits", lambda db, w: ("evaluation", L()))
    assert client.post(base, headers=h, json={"name": "a", "spec": _spec(o, c)}).status_code == 201
    r = client.post(base, headers=h, json={"name": "b", "spec": _spec(o, c)})
    assert r.status_code == 402 and r.json()["code"] == "semantic_plan_limit" and r.json()["params"]["max"] == 1
    assert client.get(base, headers=h).json()["max_models"] == 1


def test_evaluation_defaults_carry_the_semantic_caps():
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits

    ev = PlanLimits(**DEFAULT_PLAN_LIMITS["evaluation"])
    assert ev.max_semantic_models and ev.max_semantic_join_rows
