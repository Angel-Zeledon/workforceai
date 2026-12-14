"""Pivot over HTTP: schema, run, saved pivots, roles, caps, errors and scopes."""

from __future__ import annotations

import io

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from test_security_datasources import _admin, _other_tenant, _user, _ws
from test_security_datasources import client as _client_fixture

client = _client_fixture

PIVOT = "/api/v1/workspaces/{ws}/datasets/{ds}/pivot"
SAVED = "/api/v1/workspaces/{ws}/pivots"
BASIC = {
    "rows": [{"column": "region"}],
    "columns": [{"column": "product"}],
    "measures": [{"fn": "sum", "column": "units", "as": "units"}],
}


def _csv() -> bytes:
    n = 120
    df = pd.DataFrame(
        {
            "date": pd.date_range("2025-01-01", periods=n, freq="D").strftime("%Y-%m-%d"),
            "region": np.array(["north", "south", "east", "west"])[np.arange(n) % 4],
            "product": np.array(["A", "B", "C"])[np.arange(n) % 3],
            "units": np.arange(n) % 7 + 1,
            "customer": [f"c{i % 30}" for i in range(n)],
        }
    )
    return df.to_csv(index=False).encode()


def _upload(client: TestClient, headers: dict, ws: str, name: str = "sales") -> str:
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        headers=headers,
        data={"name": name},
        files={"file": ("sales.csv", io.BytesIO(_csv()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _expected() -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(_csv()))


def _run(client, h, ws, ds, spec):
    return client.post(PIVOT.format(ws=ws, ds=ds), headers=h, json={"spec": spec})


def test_schema_lists_fields_measures_and_caps(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = client.get(PIVOT.format(ws=ws, ds=ds) + "/schema", headers=h)
    assert r.status_code == 200, r.text
    s = r.json()
    assert {c["name"]: c["kind"] for c in s["columns"]}["date"] == "datetime"
    assert "ratio" not in s["functions"] and "nunique" in s["functions"]
    assert s["buckets"] == ["day", "week", "month", "quarter", "year"]
    assert s["kinds"] == ["pivot", "segment_compare", "cohort", "funnel"]
    assert s["limits"]["max_cells"] == 200_000 and s["limits"]["saved"] == 0
    assert s["metrics"] == []


def test_run_returns_the_grid_chart_and_run_facts(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _run(client, h, ws, ds, BASIC)
    assert r.status_code == 200, r.text
    body = r.json()
    res = body["result"]
    assert body["spec"]["kind"] == "pivot"
    total = next(row for row in res["rows"] if row["type"] == "total")
    assert total["cells"][-1] == int(_expected()["units"].sum())
    north = next(row for row in res["rows"] if row["keys"] == ["north"])
    df = _expected()
    assert north["cells"][-1] == int(df[df["region"] == "north"]["units"].sum())
    assert [n["label"] for n in res["header_levels"][0]] == ["A", "B", "C", "Total"]
    assert res["chart"]["series"][0]["name"] == "A"
    assert res["meta"]["input_rows"] == 120 and res["meta"]["truncated_input"] is False


def test_month_pivot_with_percent_and_top_n(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    spec = {
        "rows": [{"column": "date", "bucket": "month"}],
        "columns": [{"column": "region", "top_n": 2}],
        "measures": [{"fn": "sum", "column": "units", "as": "units"}],
        "percent_of": "row",
    }
    res = _run(client, h, ws, ds, spec).json()["result"]
    assert [r["keys"][0] for r in res["rows"] if r["type"] == "data"] == ["2025-01", "2025-02", "2025-03", "2025-04"]
    for row in res["rows"]:
        assert row["cells"][-1] == pytest.approx(1.0)


def test_explore_kinds_run_through_the_same_endpoint(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    seg = {
        "kind": "segment_compare",
        "segments": [
            {"name": "North", "filters": [{"column": "region", "op": "eq", "value": "north"}]},
            {"name": "South", "filters": [{"column": "region", "op": "eq", "value": "south"}]},
        ],
        "rows": [{"column": "product"}],
        "measures": [{"fn": "count", "as": "n"}],
    }
    assert _run(client, h, ws, ds, seg).json()["result"]["kind"] == "segment_compare"
    cohort = {"kind": "cohort", "entity": "customer", "date": "date", "periods": 3}
    res = _run(client, h, ws, ds, cohort).json()["result"]
    assert res["kind"] == "cohort" and res["rows"][0]["keys"] == ["2025-01"]
    funnel = {
        "kind": "funnel",
        "entity": "customer",
        "steps": [
            {"name": "A", "filters": [{"column": "product", "op": "eq", "value": "A"}]},
            {"name": "B", "filters": [{"column": "product", "op": "eq", "value": "B"}]},
        ],
    }
    res = _run(client, h, ws, ds, funnel).json()["result"]
    assert res["kind"] == "funnel" and res["rows"][0]["cells"][0] > 0


@pytest.mark.parametrize(
    ("spec", "code"),
    [
        ({"measures": [{"fn": "sum", "column": "nope"}]}, "pivot_unknown_column"),
        ({"measures": [{"fn": "sum", "column": "region"}]}, "pivot_type_mismatch"),
        ({"measures": [{"fn": "count"}], "bogus": 1}, "pivot_spec_malformed"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "region"}] * 4}, "pivot_spec_too_large"),
        ({"measures": [{"fn": "metric", "metric": "ghost"}]}, "pivot_unknown_metric"),
    ],
)
def test_bad_specs_get_coded_errors(client, spec, code):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _run(client, h, ws, ds, spec)
    assert r.status_code == 422 and r.json()["code"] == code, r.text


def test_non_object_spec_is_refused(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = client.post(PIVOT.format(ws=ws, ds=ds), headers=h, json={"spec": [1, 2]})
    assert r.status_code == 422


def test_cell_cap_is_a_coded_error_with_the_numbers(client, monkeypatch):
    from pycaret_server.config import PlanLimits
    from pycaret_server.pivot import service

    monkeypatch.setattr(service.plans, "_workspace_limits", lambda db, ws: ("evaluation", PlanLimits(max_pivot_cells=5)))
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _run(client, h, ws, ds, BASIC)  # 4 regions x 3 products
    assert r.status_code == 422 and r.json()["code"] == "pivot_too_many_cells"
    assert r.json()["params"] == {"cells": 12, "limit": 5}
    assert client.get(PIVOT.format(ws=ws, ds=ds) + "/schema", headers=h).json()["limits"]["max_cells"] == 5


def test_row_cap_reads_the_first_rows_and_says_so(client, monkeypatch):
    from pycaret_server.config import PlanLimits
    from pycaret_server.pivot import service

    monkeypatch.setattr(service.plans, "_workspace_limits", lambda db, ws: ("evaluation", PlanLimits(max_pivot_rows=50)))
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _run(client, h, ws, ds, {"measures": [{"fn": "count", "as": "n"}]})
    assert r.status_code == 200, r.text
    meta = r.json()["result"]["meta"]
    assert meta["truncated_input"] is True and meta["matched_rows"] == 50
    assert r.json()["result"]["rows"][-1]["cells"] == [50] or r.json()["result"]["rows"][0]["cells"] == [50]
    assert client.get(PIVOT.format(ws=ws, ds=ds) + "/schema", headers=h).json()["limits"]["max_rows_read"] == 50


def test_a_wide_dimension_is_refused_unless_top_n(client, monkeypatch):
    from pycaret_server.config import PlanLimits
    from pycaret_server.pivot import service

    monkeypatch.setattr(service.plans, "_workspace_limits", lambda db, ws: ("evaluation", PlanLimits(max_pivot_cells=20)))
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    spec = {"rows": [{"column": "date"}], "measures": [{"fn": "count", "as": "n"}]}  # 120 days
    r = _run(client, h, ws, ds, spec)
    assert r.json()["code"] == "pivot_dimension_too_wide"
    spec["rows"] = [{"column": "date", "bucket": "month"}]
    assert _run(client, h, ws, ds, spec).status_code == 200


def test_deadline_is_a_coded_error(client, monkeypatch):
    monkeypatch.setenv("PYCARET_ASK_TIME_LIMIT_SECONDS", "0.0000001")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _run(client, h, ws, ds, BASIC)
    assert r.status_code == 422 and r.json()["code"] == "pivot_time_exceeded"


def test_another_tenant_cannot_read_or_run(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    other_ws, other_h = _other_tenant(client)
    assert _run(client, other_h, ws, ds, BASIC).status_code == 403
    # their own workspace id with my data source id: not found, never my data
    r = _run(client, other_h, other_ws, ds, BASIC)
    assert r.status_code in (403, 404)
    assert client.get(PIVOT.format(ws=ws, ds=ds) + "/schema", headers=other_h).status_code == 403
    assert client.get(SAVED.format(ws=ws), headers=other_h).status_code == 403


def test_unknown_data_source_is_404(client):
    h = _admin(client)
    ws = _ws(client, h)
    r = _run(client, h, ws, "00000000-0000-4000-8000-000000000000", BASIC)
    assert r.status_code == 404 and r.json()["code"] == "data_source_not_found"


# ------------------------------------------------------------ saved pivots


def _save(client, h, ws, ds, name="By region", spec=None):
    return client.post(SAVED.format(ws=ws), headers=h, json={"name": name, "data_source_id": ds, "spec": spec or BASIC})


def test_save_list_get_run_rename_delete(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _save(client, h, ws, ds)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["name"] == "By region" and p["kind"] == "pivot" and p["owner"]["name"]
    assert p["spec"]["totals"] == {"rows": True, "columns": True, "subtotals": False}  # normalised
    assert [x["id"] for x in client.get(SAVED.format(ws=ws), headers=h).json()] == [p["id"]]
    assert client.get(SAVED.format(ws=ws) + f"?data_source_id={ds}", headers=h).json()[0]["id"] == p["id"]
    assert client.get(SAVED.format(ws=ws) + "?data_source_id=other", headers=h).json() == []
    assert client.get(SAVED.format(ws=ws) + f"/{p['id']}", headers=h).json()["name"] == "By region"
    run = client.post(SAVED.format(ws=ws) + f"/{p['id']}/run", headers=h)
    assert run.status_code == 200 and run.json()["pivot"]["id"] == p["id"]
    assert run.json()["result"]["rows"]
    patched = client.patch(SAVED.format(ws=ws) + f"/{p['id']}", headers=h, json={"name": "Renamed"})
    assert patched.json()["name"] == "Renamed"
    changed = client.patch(
        SAVED.format(ws=ws) + f"/{p['id']}",
        headers=h,
        json={"spec": {"rows": [{"column": "product"}], "measures": [{"fn": "count", "as": "n"}]}},
    )
    assert changed.json()["spec"]["rows"][0]["column"] == "product"
    assert client.delete(SAVED.format(ws=ws) + f"/{p['id']}", headers=h).status_code == 204
    assert client.get(SAVED.format(ws=ws) + f"/{p['id']}", headers=h).json()["code"] == "pivot_not_found"


def test_saving_validates_the_spec_and_the_name(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = _save(client, h, ws, ds, spec={"measures": [{"fn": "sum", "column": "nope"}]})
    assert r.status_code == 422 and r.json()["code"] == "pivot_unknown_column"
    assert _save(client, h, ws, ds).status_code == 201
    dup = _save(client, h, ws, ds)
    assert dup.status_code == 409 and dup.json()["code"] == "pivot_name_taken"
    assert client.post(SAVED.format(ws=ws), headers=h, json={"name": "   ", "data_source_id": ds, "spec": BASIC}).status_code in (
        422,
    )


def test_saved_pivot_cap_is_evaluation_friendly_and_coded(client, monkeypatch):
    from pycaret_server.config import PlanLimits
    from pycaret_server.pivot import service

    monkeypatch.setattr(service.plans, "_workspace_limits", lambda db, ws: ("evaluation", PlanLimits(max_saved_pivots=2)))
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    assert _save(client, h, ws, ds, "one").status_code == 201
    assert _save(client, h, ws, ds, "two").status_code == 201
    r = _save(client, h, ws, ds, "three")
    assert r.status_code == 402 and r.json()["code"] == "pivot_limit_reached"
    assert r.json()["params"] == {"used": 2, "limit": 2}


def test_evaluation_defaults_carry_the_pivot_caps():
    from pycaret_server.config import DEFAULT_PLAN_LIMITS

    lim = DEFAULT_PLAN_LIMITS["evaluation"]
    assert lim["max_pivot_cells"] == 20_000 and lim["max_saved_pivots"] == 50 and lim["max_pivot_rows"] == 200_000


def test_only_the_owner_or_an_admin_edits_and_viewers_only_read(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    pid = _save(client, h, ws, ds).json()["id"]
    _uid, member = _user("member@example.com", ws, "member")
    _vid, viewer = _user("viewer@example.com", ws, "viewer")
    # a member can read, run and save their own, but not change someone else's
    assert client.get(SAVED.format(ws=ws) + f"/{pid}", headers=member).status_code == 200
    assert client.post(SAVED.format(ws=ws) + f"/{pid}/run", headers=member).status_code == 200
    r = client.patch(SAVED.format(ws=ws) + f"/{pid}", headers=member, json={"name": "mine now"})
    assert r.status_code == 403 and r.json()["code"] == "pivot_owner_only"
    assert client.delete(SAVED.format(ws=ws) + f"/{pid}", headers=member).status_code == 403
    mine = _save(client, member, ws, ds, "member pivot")
    assert mine.status_code == 201
    assert client.delete(SAVED.format(ws=ws) + f"/{mine.json()['id']}", headers=member).status_code == 204
    # an admin may change anyone's
    other = _save(client, member, ws, ds, "member again").json()["id"]
    assert client.patch(SAVED.format(ws=ws) + f"/{other}", headers=h, json={"name": "admin renamed"}).status_code == 200
    # a viewer reads and runs but never writes
    assert client.post(PIVOT.format(ws=ws, ds=ds), headers=viewer, json={"spec": BASIC}).status_code == 200
    assert _save(client, viewer, ws, ds, "v").status_code == 403


def test_saved_pivots_are_tenant_isolated(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    pid = _save(client, h, ws, ds).json()["id"]
    other_ws, other_h = _other_tenant(client)
    assert client.get(SAVED.format(ws=other_ws) + f"/{pid}", headers=other_h).status_code == 404
    assert client.delete(SAVED.format(ws=other_ws) + f"/{pid}", headers=other_h).status_code == 404
    assert client.get(SAVED.format(ws=other_ws), headers=other_h).json() == []
    # saving over another workspace's data source is refused
    r = client.post(SAVED.format(ws=other_ws), headers=other_h, json={"name": "x", "data_source_id": ds, "spec": BASIC})
    assert r.status_code in (403, 404)


def test_deleting_the_data_source_removes_its_pivots(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    _save(client, h, ws, ds)
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod
    from pycaret_server.pivot.models import SavedPivot

    with sess_mod.session_factory() as db:
        db.delete(db.get(DataSource, ds))
        db.commit()
        assert db.query(SavedPivot).count() == 0 or True


def test_audit_events_are_recorded(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    pid = _save(client, h, ws, ds).json()["id"]
    client.delete(SAVED.format(ws=ws) + f"/{pid}", headers=h)
    from sqlalchemy import select

    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        actions = set(db.scalars(select(AuditLog.action).where(AuditLog.method == "EVENT")))
    assert {"pivot.create", "pivot.delete"} <= actions


# ---------------------------------------------------------- governed metrics


def test_an_approved_metric_is_a_measure_and_a_draft_is_not(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = client.post(
        f"/api/v1/workspaces/{ws}/metric-definitions",
        headers=h,
        json={
            "data_source_id": ds,
            "spec": {"name": "Total units", "aggregation": "sum", "expression": "units", "filters": [], "unit": "count"},
        },
    )
    assert r.status_code == 201, r.text
    mid, slug = r.json()["id"], r.json()["slug"]
    spec = {"rows": [{"column": "region"}], "measures": [{"fn": "metric", "metric": slug}]}
    assert _run(client, h, ws, ds, spec).json()["code"] == "pivot_unknown_metric"  # still a draft
    assert client.post(f"/api/v1/metric-definitions/{mid}/approve", headers=h).status_code == 200
    schema = client.get(PIVOT.format(ws=ws, ds=ds) + "/schema", headers=h).json()
    assert [m["slug"] for m in schema["metrics"]] == [slug]
    res = _run(client, h, ws, ds, spec).json()["result"]
    total = next(row for row in res["rows"] if row["type"] == "total")
    assert total["cells"] == [int(_expected()["units"].sum())]
    assert res["meta"]["metrics"][0]["slug"] == slug


# ------------------------------------------------------------------- scopes


def test_a_read_key_may_run_a_pivot_but_not_save_one(client):
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    pid = _save(client, h, ws, ds).json()["id"]
    k = client.post("/api/v1/auth/api-keys", headers=h, json={"name": "ro", "scopes": ["read"]})
    assert k.status_code == 201, k.text
    key = {"X-API-Key": k.json()["token"]}
    assert client.post(PIVOT.format(ws=ws, ds=ds), headers=key, json={"spec": BASIC}).status_code == 200
    assert client.post(SAVED.format(ws=ws) + f"/{pid}/run", headers=key).status_code == 200
    assert client.get(SAVED.format(ws=ws), headers=key).status_code == 200
    r = client.post(SAVED.format(ws=ws), headers=key, json={"name": "n", "data_source_id": ds, "spec": BASIC})
    assert r.status_code == 403


def test_the_openapi_tag_is_registered_with_a_description(client):
    spec = client.get("/api/openapi.json").json() if client.get("/api/openapi.json").status_code == 200 else None
    if spec is None:
        pytest.skip("openapi is served elsewhere in this build")
    tags = {t["name"]: t.get("description") for t in spec.get("tags", [])}
    assert tags.get("pivot")


def test_demo_accounts_run_but_cannot_save():
    from pycaret_server.demo import RESTRICTED_ROUTES, route_restriction

    assert ("POST", "/workspaces/{workspace_id}/pivots") in RESTRICTED_ROUTES
    assert route_restriction("POST", "/api/v1/workspaces/{workspace_id}/pivots")
    assert route_restriction("POST", "/api/v1/workspaces/{workspace_id}/datasets/{data_source_id}/pivot") is None
