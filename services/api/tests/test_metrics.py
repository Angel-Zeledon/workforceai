"""Governed metric definitions: grammar, versioning, approval, seeds, Ask your data, drivers."""

from __future__ import annotations

import io

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_ask_data_api import Scripted, _enable_llm, _say, scripted  # noqa: F401
from test_security_datasources import _admin, _user, _ws
from test_security_datasources import client as _client_fixture

from pycaret_server.metrics import expr

client = _client_fixture

API = "/api/v1"
ORDERS = """order_id,customer_id,created_at,region,total_price,total_tax,status
o1,c1,2025-10-03,north,121,21,paid
o2,c2,2025-10-10,south,242,42,paid
o3,c1,2025-11-02,north,60.5,10.5,cancelled
o4,c3,2025-11-05,north,121,21,paid
o5,c2,2025-11-20,south,181.5,31.5,paid
o6,c4,2025-11-25,south,121,21,refunded
o7,c5,2025-12-01,north,121,21,paid
o8,c1,2025-12-15,south,242,42,paid
"""


def _orders(client: TestClient, h: dict, ws: str, name: str = "orders") -> str:
    r = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers=h,
        data={"name": name},
        files={"file": ("orders.csv", io.BytesIO(ORDERS.encode()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _world(client: TestClient):
    h = _admin(client)
    ws = _ws(client, h)
    return h, ws, _orders(client, h, ws)


def _approved_set(client: TestClient, h: dict, ds: str) -> dict[str, dict]:
    r = client.post(f"{API}/data-sources/{ds}/metric-definitions/suggest", headers=h)
    assert r.status_code == 200, r.text
    out = {}
    for m in r.json()["created"]:
        a = client.post(f"{API}/metric-definitions/{m['id']}/approve", headers=h)
        assert a.status_code == 200, a.text
        out[m["slug"]] = a.json()
    return out


NET = {
    "name": "Net sales",
    "synonyms": {"en": ["sales"], "es": ["ventas"]},
    "aggregation": "sum",
    "expression": "total_price - coalesce(total_tax, 0)",
    "filters": [{"column": "status", "op": "eq", "value": "paid"}],
    "time_column": "created_at",
    "unit": "money",
    "currency": "eur",
}


# ------------------------------------------------------------------ grammar


def test_formula_grammar_is_safe_and_exact():
    df = pd.DataFrame({"total": [10.0, 20.0], "tax": [1.0, None], "Ship Cost": [1.0, 1.0], "a": [2.0, 1.0]})
    tree = expr.parse('total - coalesce(tax, 0) - "Ship Cost" * 2 / (a - 1)')
    assert expr.evaluate(tree, df).tolist()[0] == 10 - 1 - 2.0
    assert pd.isna(expr.evaluate(tree, df).tolist()[1])  # division by zero is missing, not an error
    assert expr.parse(expr.to_text(tree)) == tree
    assert expr.evaluate(expr.parse("abs(-a) + max(total, 15)"), df).tolist() == [17.0, 21.0]
    for bad in ['__import__("os")', "a; b", "1 +", "foo(1)", "a b", "total.__class__()", "x" * 400, "((((((((((a))))))))))+1"]:
        with pytest.raises(expr.ExprError):
            expr.parse(bad)
    with pytest.raises(expr.ExprError) as e:
        expr.check("missing + 1", {"total": "numeric"})
    assert e.value.kind == "unknown_column"
    with pytest.raises(expr.ExprError) as e:
        expr.check("name + 1", {"name": "categorical"})
    assert e.value.kind == "not_numeric"


# --------------------------------------------------------------- lifecycle


def test_draft_edit_approve_and_versions(client):
    h, ws, ds = _world(client)
    r = client.post(f"{API}/workspaces/{ws}/metric-definitions", headers=h, json={"data_source_id": ds, "spec": NET})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["status"] == "draft" and m["slug"] == "net_sales" and m["spec"]["currency"] == "EUR"
    assert m["approved_version"] is None and m["latest_version"] == 1
    mid = m["id"]
    # A draft is edited in place.
    r = client.patch(f"{API}/metric-definitions/{mid}", headers=h, json={"spec": {"description": "Paid orders, no tax"}})
    assert r.status_code == 200 and r.json()["latest_version"] == 1
    # A member (writer) cannot approve; an admin can.
    _uid, hm = _user("member@example.com", ws, "member")
    denied = client.post(f"{API}/metric-definitions/{mid}/approve", headers=hm)
    assert denied.status_code == 403 and denied.json()["code"] == "workspace_admin_required"
    ok = client.post(f"{API}/metric-definitions/{mid}/approve", headers=h)
    assert ok.status_code == 200 and ok.json()["status"] == "approved" and ok.json()["approved_by"] == "Admin"
    assert client.post(f"{API}/metric-definitions/{mid}/approve", headers=h).json()["code"] == "metrics_nothing_to_approve"
    # Editing an approved metric makes version 2 as a draft; version 1 stays in force.
    r = client.patch(
        f"{API}/metric-definitions/{mid}",
        headers=hm,
        json={"spec": {"expression": "total_price"}, "note": "include tax"},
    )
    body = r.json()
    assert r.status_code == 200 and body["approved_version"] == 1 and body["latest_version"] == 2
    assert body["has_pending_draft"] and body["spec"]["expression"].startswith("total_price - ")
    assert body["draft_spec"]["expression"] == "total_price"
    listed = client.get(f"{API}/workspaces/{ws}/metric-definitions?status=approved", headers=hm).json()
    assert listed["can_write"] and not listed["can_approve"]
    assert listed["items"][0]["approved_version"] == 1
    done = client.post(f"{API}/metric-definitions/{mid}/approve", headers=h).json()
    assert [v["status"] for v in done["versions"]] == ["superseded", "approved"]
    assert done["approved_version"] == 2 and done["spec"]["expression"] == "total_price"
    # Audit trail.
    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        actions = [a for a in db.scalars(select(AuditLog.action).where(AuditLog.target_id == mid)).all() if a.startswith("metrics.")]
    assert actions.count("metrics.create") == 1 and actions.count("metrics.edit") == 2
    assert actions.count("metrics.approve") == 2


def test_validation_errors_are_coded(client):
    h, ws, ds = _world(client)

    def post(spec):
        return client.post(f"{API}/workspaces/{ws}/metric-definitions", headers=h, json={"data_source_id": ds, "spec": spec})

    base = {"name": "X", "aggregation": "sum", "expression": "total_price"}
    assert post({**base, "expression": "nope + 1"}).json()["code"] == "metrics_column_unknown"
    assert post({**base, "expression": "region + 1"}).json()["code"] == "metrics_column_not_numeric"
    assert post({**base, "expression": "total_price; drop table"}).json()["code"] == "metrics_formula_invalid"
    assert post({**base, "expression": "__import__('os')"}).json()["code"] == "metrics_formula_invalid"
    assert post({**base, "filters": [{"column": "ghost", "op": "eq", "value": 1}]}).json()["code"] == "metrics_column_unknown"
    assert post({**base, "aggregation": "median"}).json()["code"] == "metrics_spec_invalid"
    assert post({**base, "sql": "select 1"}).json()["code"] == "metrics_spec_invalid"
    assert post({**base, "time_column": "region"}).json()["code"] == "metrics_spec_invalid"
    assert post({"name": "R", "aggregation": "ratio", "numerator": "a", "denominator": "b"}).json()["code"] == "metrics_component_invalid"
    # Viewers cannot write; strangers see nothing.
    _uid, hv = _user("viewer@example.com", ws, "viewer")
    assert client.post(f"{API}/workspaces/{ws}/metric-definitions", headers=hv, json={"data_source_id": ds, "spec": base}).status_code == 403
    assert client.get(f"{API}/workspaces/{ws}/metric-definitions", headers=hv).status_code == 200
    _uid, ho = _user("stranger@example.com")
    assert client.get(f"{API}/workspaces/{ws}/metric-definitions", headers=ho).status_code == 403


def test_ratio_needs_approved_parts_and_words_are_unique(client):
    h, ws, ds = _world(client)

    def post(spec):
        r = client.post(f"{API}/workspaces/{ws}/metric-definitions", headers=h, json={"data_source_id": ds, "spec": spec})
        assert r.status_code == 201, r.text
        return r.json()

    net = post(NET)
    cnt = post({"name": "Orders", "aggregation": "count_distinct", "column": "order_id", "synonyms": {"en": ["Sales"], "es": []}})
    aov = post({"name": "AOV", "aggregation": "ratio", "numerator": "net_sales", "denominator": "orders"})
    res = client.post(f"{API}/metric-definitions/{aov['id']}/approve", headers=h)
    assert res.status_code == 409 and res.json()["code"] == "metrics_component_not_approved"
    assert client.post(f"{API}/metric-definitions/{net['id']}/approve", headers=h).status_code == 200
    # "sales" already means Net sales: a word has one definition.
    res = client.post(f"{API}/metric-definitions/{cnt['id']}/approve", headers=h)
    assert res.status_code == 409 and res.json()["code"] == "metrics_word_taken"
    client.patch(f"{API}/metric-definitions/{cnt['id']}", headers=h, json={"spec": {"synonyms": {"en": [], "es": []}}})
    assert client.post(f"{API}/metric-definitions/{cnt['id']}/approve", headers=h).status_code == 200
    assert client.post(f"{API}/metric-definitions/{aov['id']}/approve", headers=h).status_code == 200
    # A metric another one is built on cannot be archived.
    res = client.delete(f"{API}/metric-definitions/{net['id']}", headers=h)
    assert res.status_code == 409 and res.json()["code"] == "metrics_in_use"
    assert client.delete(f"{API}/metric-definitions/{aov['id']}", headers=h).status_code == 204
    assert client.delete(f"{API}/metric-definitions/{net['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/metric-definitions/{net['id']}", headers=h).status_code == 404


def test_a_member_may_remove_only_a_never_approved_draft(client):
    h, ws, ds = _world(client)
    _uid, hm = _user("member@example.com", ws, "member")
    m = client.post(f"{API}/workspaces/{ws}/metric-definitions", headers=hm, json={"data_source_id": ds, "spec": NET}).json()
    assert client.delete(f"{API}/metric-definitions/{m['id']}", headers=hm).status_code == 204
    m = client.post(f"{API}/workspaces/{ws}/metric-definitions", headers=hm, json={"data_source_id": ds, "spec": NET}).json()
    client.post(f"{API}/metric-definitions/{m['id']}/approve", headers=h)
    assert client.delete(f"{API}/metric-definitions/{m['id']}", headers=hm).status_code == 403


# -------------------------------------------------------------------- seeds


def test_suggested_drafts_for_an_orders_table_are_idempotent(client):
    h, ws, ds = _world(client)
    r = client.post(f"{API}/data-sources/{ds}/metric-definitions/suggest", headers=h).json()
    by = {m["slug"]: m for m in r["created"]}
    assert set(by) == {"net_sales", "orders", "customers", "average_order_value"}
    assert all(m["status"] == "draft" and m["seeded"] for m in by.values())
    net = by["net_sales"]["spec"]
    assert net["expression"] == "total_price - coalesce(total_tax, 0)"
    assert net["filters"] == [{"column": "status", "op": "not_in", "value": ["cancelled", "refunded"]}]
    assert net["time_column"] == "created_at"
    assert by["orders"]["spec"]["column"] == "order_id"
    assert by["average_order_value"]["spec"]["numerator"] == "net_sales"
    again = client.post(f"{API}/data-sources/{ds}/metric-definitions/suggest", headers=h).json()
    assert again["created"] == [] and len(again["skipped"]) == 4
    # Nothing is approved: answers do not use drafts.
    schema = client.get(f"{API}/data-sources/{ds}/ask/schema", headers=h).json()
    assert schema["metrics"] == []


# ------------------------------------------------------------ ask your data


def _net_plan(extra=None):
    plan = {"aggregations": [{"fn": "metric", "metric": "net_sales"}]}
    plan.update(extra or {})
    return plan


def test_builder_runs_approved_metrics_with_filters_ratio_and_groups(client):
    h, ws, ds = _world(client)
    _approved_set(client, h, ds)
    r = client.post(f"{API}/data-sources/{ds}/ask/run", headers=h, json={"plan": _net_plan()})
    assert r.status_code == 200, r.text
    turn = r.json()
    # paid orders only: 100 + 200 + 100 + 150 + 100 + 200
    assert turn["result"]["rows"] == [[850.0]]
    info = turn["metric_info"]
    assert info["used"][0]["slug"] == "net_sales" and info["used"][0]["version"] == 1
    assert info["used"][0]["approved_by"] == "Admin" and info["adhoc"] is False
    plan = {
        "group_by": [{"column": "region"}],
        "aggregations": [
            {"fn": "metric", "metric": "net_sales", "as": "net"},
            {"fn": "metric", "metric": "orders", "as": "n"},
            {"fn": "metric", "metric": "average_order_value", "as": "aov"},
            {"fn": "metric", "metric": "customers", "as": "buyers"},
        ],
    }
    rows = client.post(f"{API}/data-sources/{ds}/ask/run", headers=h, json={"plan": plan}).json()["result"]
    assert rows["columns"] == ["region", "net", "n", "aov", "buyers"]
    by = {r[0]: r[1:] for r in rows["rows"]}
    assert by["north"] == [300.0, 3.0, 100.0, 3.0] and by["south"] == [550.0, 3.0, pytest.approx(183.333333, rel=1e-5), 2.0]
    # The user's own filter combines with the definition's filters.
    nov = _net_plan({"filters": [{"column": "created_at", "part": "month", "op": "eq", "value": 11}]})
    assert client.post(f"{API}/data-sources/{ds}/ask/run", headers=h, json={"plan": nov}).json()["result"]["rows"] == [[250.0]]
    # Unknown or draft metrics are refused with a code.
    bad = {"aggregations": [{"fn": "metric", "metric": "gross_sales"}]}
    res = client.post(f"{API}/data-sources/{ds}/ask/run", headers=h, json={"plan": bad})
    assert res.status_code == 422 and res.json()["code"] == "ask_plan_unknown_metric"
    schema = client.get(f"{API}/data-sources/{ds}/ask/schema", headers=h).json()
    assert {m["slug"] for m in schema["metrics"]} == {"net_sales", "orders", "customers", "average_order_value"}


def test_a_question_uses_the_approved_definition_and_says_so(client, scripted):
    h, ws, ds = _world(client)
    _enable_llm(client, h, ws)
    _approved_set(client, h, ds)
    draft = {**NET, "name": "Secret draft metric", "synonyms": {"en": ["zzz"], "es": []}}
    assert client.post(f"{API}/workspaces/{ws}/metric-definitions", headers=h, json={"data_source_id": ds, "spec": draft}).status_code == 201
    prov = scripted([_say(_net_plan({"filters": [{"column": "created_at", "part": "month", "op": "eq", "value": 11}]})), _say(None, "Net sales in November were 250.")])
    r = client.post(f"{API}/llm/data-sources/{ds}/ask", headers=h, json={"question": "What were sales in November?"})
    assert r.status_code == 200, r.text
    turn = r.json()
    assert turn["result"]["rows"] == [[250.0]]
    assert turn["metric_info"]["used"][0]["name"] == "Net sales" and turn["metric_info"]["adhoc"] is False
    assert turn["metric_info"]["matched"] == ["net_sales"]
    system, user = prov.calls[0]
    assert "net_sales" in user and "Secret draft metric" not in user  # approved definitions only, as text
    assert "cannot create, change or approve" in system
    # Spanish synonym, same definition.
    scripted([_say(_net_plan()), _say(None, "x")])
    r = client.post(f"{API}/llm/data-sources/{ds}/ask", headers=h, json={"question": "¿Cuántas ventas hubo?"})
    assert r.json()["metric_info"]["matched"] == ["net_sales"]


def test_the_answer_flags_an_ad_hoc_computation(client, scripted):
    h, ws, ds = _world(client)
    _enable_llm(client, h, ws)
    _approved_set(client, h, ds)
    gross = {"aggregations": [{"fn": "sum", "column": "total_price", "as": "gross"}]}
    # The question names a defined metric but the model keeps summing a column: one retry, then flagged.
    prov = scripted([_say(gross), _say(gross), _say(None, "x")])
    r = client.post(f"{API}/llm/data-sources/{ds}/ask", headers=h, json={"question": "total sales please"})
    info = r.json()["metric_info"]
    assert info["adhoc"] is True and info["reason"] == "matched_not_used" and info["used"] == []
    assert len(prov.calls) == 3 and "did not use" in prov.calls[1][1]
    # No definition fits the question at all.
    scripted([_say({"aggregations": [{"fn": "mean", "column": "total_tax", "as": "avg tax"}]}), _say(None, "x")])
    r = client.post(f"{API}/llm/data-sources/{ds}/ask", headers=h, json={"question": "average tax per row"})
    info = r.json()["metric_info"]
    assert info["adhoc"] is True and info["reason"] == "no_definition" and info["defined"] == 4
    # Raw rows are not a computation.
    scripted([_say({"select": ["order_id"], "limit": 3}), _say(None, "x")])
    r = client.post(f"{API}/llm/data-sources/{ds}/ask", headers=h, json={"question": "list the rows"})
    assert r.json()["metric_info"] is None
    # History keeps the record.
    turns = client.get(f"{API}/data-sources/{ds}/ask/turns", headers=h).json()
    assert turns[0]["metric_info"]["reason"] == "matched_not_used"


def test_the_model_cannot_reach_any_metric_write_route(client):
    paths = [r for r in client.app.routes if "metric" in getattr(r, "path", "")]
    assert paths and not [r.path for r in paths if "/llm/" in r.path]
    from pycaret_server import demo

    for m, p in [
        ("POST", "/workspaces/{workspace_id}/metric-definitions"),
        ("PATCH", "/metric-definitions/{metric_id}"),
        ("POST", "/metric-definitions/{metric_id}/approve"),
        ("DELETE", "/metric-definitions/{metric_id}"),
        ("POST", "/data-sources/{data_source_id}/metric-definitions/suggest"),
    ]:
        assert demo.route_restriction(m, p), (m, p)


# ------------------------------------------------------------------ drivers


def test_drivers_use_the_approved_definition(client):
    h, ws, ds = _world(client)
    _approved_set(client, h, ds)
    cfg = {
        "metric_definition": "net_sales",
        "date_column": "created_at",
        "compare": {"mode": "last_period", "unit": "month"},
        "dimensions": ["region"],
    }
    r = client.post(f"{API}/data-sources/{ds}/drivers/analyze", headers=h, json={"config": cfg})
    assert r.status_code == 200, r.text
    a = r.json()["analysis"]
    assert a["metric_definition"]["slug"] == "net_sales" and a["metric_definition"]["version"] == 1
    # October paid net sales 300, November 250 (the cancelled and refunded orders are out).
    assert a["totals"]["baseline"] == 300 and a["totals"]["current"] == 250
    assert a["metric"]["label"] == "Net sales"
    rr = client.post(
        f"{API}/data-sources/{ds}/drivers/analyze",
        headers=h,
        json={"config": {**cfg, "metric_definition": "average_order_value"}},
    )
    assert rr.status_code == 200, rr.text
    ratio = rr.json()["analysis"]
    assert ratio["totals"]["baseline"] == 150 and ratio["totals"]["current"] == 125
    # Columns of the hidden metric never show up as dimensions.
    schema = client.get(f"{API}/data-sources/{ds}/drivers/schema", headers=h).json()
    assert not [c for c in schema["columns"] if c["name"].startswith("__m_")]
    bad = client.post(f"{API}/data-sources/{ds}/drivers/analyze", headers=h, json={"config": {**cfg, "metric_definition": "ghost"}})
    assert bad.status_code == 422 and bad.json()["code"] == "drivers_metric_unavailable"
    distinct = client.post(f"{API}/data-sources/{ds}/drivers/analyze", headers=h, json={"config": {**cfg, "metric_definition": "customers"}})
    assert distinct.status_code == 422 and distinct.json()["code"] == "drivers_metric_unsupported"
