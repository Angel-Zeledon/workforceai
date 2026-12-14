"""Dashboards: document grammar, versioning, authz, server-side render with global filters, limits, public snapshot links."""

from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient
from test_metrics import _approved_set, _world
from test_metrics import client as _client_fixture
from test_security_datasources import _user

from pycaret_server.dashboards import spec as specmod
from pycaret_server.dashboards.spec import SpecError

client = _client_fixture

API = "/api/v1"
BASE = "https://app.example.test"
OTHER = "a,b\n1,x\n2,y\n"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_CREATE", "1000")


def _world_with_metrics(client: TestClient):
    h, ws, ds = _world(client)
    _approved_set(client, h, ds)
    return h, ws, ds


def _upload(client: TestClient, h: dict, ws: str, body: str, name: str) -> str:
    r = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers=h,
        data={"name": name},
        files={"file": (f"{name}.csv", io.BytesIO(body.encode()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def spec_of(ds: str, **extra) -> dict:
    doc = {
        "title": "Sales",
        "filters": [
            {"id": "period", "type": "date_range", "label": "Period"},
            {"id": "region", "type": "categorical", "label": "Region", "column": "region"},
        ],
        "panels": [
            {"id": "net", "kind": "kpi", "title": "Net sales", "data_source_id": ds, "metric": "net_sales"},
            {
                "id": "by-region",
                "kind": "bar",
                "title": "By region",
                "data_source_id": ds,
                "metric": "net_sales",
                "group_by": {"column": "region"},
            },
            {"id": "note", "kind": "text", "text": "Plain <b>text</b>"},
        ],
    }
    doc.update(extra)
    return doc


def _create(client, h, ws, spec, expect=201):
    r = client.post(f"{API}/workspaces/{ws}/dashboards", headers=h, json={"spec": spec})
    assert r.status_code == expect, r.text
    return r.json()


def _render(client, h, dash, filters=None, expect=200):
    params = {"filters": json.dumps(filters)} if filters is not None else {}
    r = client.get(f"{API}/dashboards/{dash}/render", headers=h, params=params)
    assert r.status_code == expect, r.text
    return r.json()


def _panel(body: dict, pid: str) -> dict:
    return next(p for p in body["panels"] if p["id"] == pid)


# ------------------------------------------------------------------ grammar


def test_valid_document_is_normalised_with_defaults():
    out = specmod.validate(spec_of("ds1"))
    assert out["panels"][0]["limit"] == 1 and out["panels"][0]["width"] == 6 and out["panels"][0]["height"] == 2
    assert out["panels"][1]["sort"] == "value_desc"
    assert out["panels"][2]["width"] == 12 and out["panels"][2]["text"] == "Plain <b>text</b>"
    assert out["description"] is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.update(extra=1),
        lambda s: s["panels"][0].update(kind="nonsense"),  # (gauge became a real kind in bi-depth)
        lambda s: s["panels"][0].update(evil=1),
        lambda s: s["panels"][1].update(id="net"),  # duplicate id
        lambda s: s["panels"][0].update(id="Bad Id"),
        lambda s: s["panels"][0].update(metric=None, plan=None),  # neither
        lambda s: s["panels"][0].update(plan={"select": ["a"]}),  # both
        lambda s: s["panels"][0].update(group_by={"column": "region"}),  # kpi grouped
        lambda s: s["panels"][1].pop("group_by"),  # chart ungrouped
        lambda s: s["panels"][1].update(kind="pie", limit=13),
        lambda s: s["panels"][2].update(data_source_id="x"),  # text with data
        lambda s: s["panels"][2].update(text="x" * 2001),
        lambda s: s["panels"][0].update(title="x" * 121),
        lambda s: s["panels"][0].update(width=13),
        lambda s: s["panels"][0].update(width=True),
        lambda s: s["panels"][0].update(sort="value_desc", plan=None) or s["panels"][0].update(metric="x" * 49),
        lambda s: s["filters"].append({"id": "d2", "type": "date_range", "label": "Again"}),
        lambda s: s["filters"][1].pop("column"),
        lambda s: s["filters"][0].update(default={"from": "2026-02-01", "to": "2026-01-01"}),
        lambda s: s["filters"][0].update(default={"last_days": 0}),
        lambda s: s["filters"][0].update(default={"from": "2026-13-45"}),
        lambda s: s["filters"][1].update(default=["a"] * 51),
        lambda s: s.update(panels=[{"id": f"p{i}", "kind": "text", "text": "x"} for i in range(25)]),
        lambda s: s.update(filters=[{"id": f"f{i}", "type": "categorical", "label": "x", "column": "c"} for i in range(7)]),
        lambda s: s["panels"][0].update(plan={"big": "x" * 9000}, metric=None),
    ],
)
def test_bad_documents_are_refused(mutate):
    doc = spec_of("ds1")
    mutate(doc)
    with pytest.raises(SpecError):
        specmod.validate(doc)


def test_text_is_plain_and_control_characters_are_removed():
    doc = {"title": "T‮\x00ok", "panels": [{"id": "t", "kind": "text", "text": "a​b\nc"}]}
    out = specmod.validate(doc)
    assert out["title"] == "Tok" and out["panels"][0]["text"] == "ab\nc"


def test_request_filters_grammar():
    assert specmod.request_filters(None) == {}
    assert specmod.request_filters({"date": {"last_days": 7}, "values": {"r": ["a"]}}) == {
        "date": {"last_days": 7},
        "values": {"r": ["a"]},
    }
    for bad in ({"x": 1}, {"date": {"from": "nope"}}, {"values": {"r": "a"}}, {"values": []}, "text"):
        with pytest.raises(SpecError):
            specmod.request_filters(bad)


# ------------------------------------------------------------------ CRUD


def test_create_get_list_patch_versions_restore_delete(client):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    assert d["current_version"] == 1 and d["panel_count"] == 3 and d["name"] == "Sales"
    got = client.get(f"{API}/dashboards/{d['id']}", headers=h).json()
    assert got["spec"]["panels"][0]["id"] == "net" and got["version"] == 1
    lst = client.get(f"{API}/workspaces/{ws}/dashboards", headers=h).json()
    assert [i["id"] for i in lst["items"]] == [d["id"]] and lst["can_write"] is True and lst["limits"]["panels"] == 24

    v2 = spec_of(ds, title="Sales v2")
    r = client.patch(f"{API}/dashboards/{d['id']}", headers=h, json={"spec": v2, "base_version": 1, "note": "rename"})
    assert r.status_code == 200 and r.json()["current_version"] == 2 and r.json()["name"] == "Sales v2"
    # a stale save is a conflict and changes nothing
    r = client.patch(f"{API}/dashboards/{d['id']}", headers=h, json={"spec": spec_of(ds, title="X"), "base_version": 1})
    assert r.status_code == 409 and r.json()["code"] == "dashboard_version_conflict" and r.json()["params"]["current"] == 2
    vs = client.get(f"{API}/dashboards/{d['id']}/versions", headers=h).json()
    assert [v["version"] for v in vs["items"]] == [2, 1] and vs["items"][0]["note"] == "rename"
    old = client.get(f"{API}/dashboards/{d['id']}", headers=h, params={"version": 1}).json()
    assert old["spec"]["title"] == "Sales" and old["version"] == 1
    assert client.get(f"{API}/dashboards/{d['id']}", headers=h, params={"version": 9}).json()["code"] == "dashboard_version_not_found"

    r = client.post(f"{API}/dashboards/{d['id']}/restore", headers=h, json={"version": 1})
    assert r.status_code == 200 and r.json()["current_version"] == 3 and r.json()["name"] == "Sales"
    assert client.post(f"{API}/dashboards/{d['id']}/restore", headers=h, json={"version": 7}).status_code == 404

    assert client.delete(f"{API}/dashboards/{d['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/dashboards/{d['id']}", headers=h).json()["code"] == "dashboard_not_found"
    assert client.get(f"{API}/workspaces/{ws}/dashboards", headers=h).json()["items"] == []


def test_old_versions_are_pruned(client, monkeypatch):
    monkeypatch.setenv("PYCARET_DASHBOARD_VERSIONS_KEEP", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    for n in (1, 2, 3):
        r = client.patch(f"{API}/dashboards/{d['id']}", headers=h, json={"spec": spec_of(ds, title=f"S{n}"), "base_version": n})
        assert r.status_code == 200, r.text
    vs = client.get(f"{API}/dashboards/{d['id']}/versions", headers=h).json()["items"]
    assert [v["version"] for v in vs] == [4, 3]


def test_deep_validation_against_real_sources(client):
    h, ws, ds = _world_with_metrics(client)

    def bad(panel_update, code):
        s = spec_of(ds)
        s["panels"][1].update(panel_update)
        body = _create(client, h, ws, s, expect=422)
        assert body["code"] == code, body
        return body

    assert bad({"metric": "nope"}, "dashboard_metric_unknown")["params"] == {"panel": "by-region", "metric": "nope"}
    assert bad({"group_by": {"column": "missing"}}, "dashboard_plan_invalid")["params"]["panel"] == "by-region"
    bad({"data_source_id": "not-a-source"}, "dashboard_source_invalid")
    # a plan panel is validated by the Ask grammar
    s = spec_of(ds)
    s["panels"][1].update(metric=None, group_by=None, plan={"group_by": [{"column": "region"}], "aggregations": [{"fn": "sum", "column": "nope"}]})
    s["panels"][1].pop("metric"), s["panels"][1].pop("group_by")
    assert _create(client, h, ws, s, expect=422)["code"] == "dashboard_plan_invalid"
    # a structural error has its own code and names the panel
    s = spec_of(ds)
    s["panels"][0]["kind"] = "nonsense"
    body = _create(client, h, ws, s, expect=422)
    assert body["code"] == "dashboard_panel_invalid" and body["params"]["panel"] == "net"
    s = spec_of(ds)
    s["panels"] = [{"id": f"p{i}", "kind": "text", "text": "x"} for i in range(25)]
    assert _create(client, h, ws, s, expect=422)["code"] == "dashboard_spec_limit"


def test_draft_metrics_cannot_be_used(client):
    h, ws, ds = _world(client)
    client.post(f"{API}/data-sources/{ds}/metric-definitions/suggest", headers=h)  # drafts only
    assert _create(client, h, ws, spec_of(ds), expect=422)["code"] == "dashboard_metric_unknown"


def test_other_workspace_source_is_refused(client):
    h, ws, ds = _world_with_metrics(client)
    other = client.post(f"{API}/workspaces", headers=h, json={"name": "Second"})
    if other.status_code not in (200, 201):
        pytest.skip("cannot create a second workspace here")
    ws2 = other.json()["id"]
    assert _create(client, h, ws2, spec_of(ds), expect=422)["code"] == "dashboard_source_invalid"


# ------------------------------------------------------------------ authz


def test_roles_and_membership(client):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    _vid, viewer = _user("viewer@example.com", ws, role="viewer")
    _oid, outsider = _user("out@example.com")
    assert client.get(f"{API}/dashboards/{d['id']}", headers=viewer).status_code == 200
    assert client.get(f"{API}/dashboards/{d['id']}/render", headers=viewer).status_code == 200
    assert client.get(f"{API}/workspaces/{ws}/dashboards", headers=viewer).json()["can_write"] is False
    for method, url, body in (
        ("post", f"{API}/workspaces/{ws}/dashboards", {"spec": spec_of(ds)}),
        ("patch", f"{API}/dashboards/{d['id']}", {"spec": spec_of(ds), "base_version": 1}),
        ("delete", f"{API}/dashboards/{d['id']}", None),
        ("post", f"{API}/dashboards/{d['id']}/restore", {"version": 1}),
        ("post", f"{API}/dashboards/{d['id']}/shares", {}),
    ):
        r = getattr(client, method)(url, headers=viewer, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (method, url, r.text)
    for url in (
        f"{API}/dashboards/{d['id']}",
        f"{API}/dashboards/{d['id']}/render",
        f"{API}/dashboards/{d['id']}/versions",
        f"{API}/dashboards/{d['id']}/shares",
        f"{API}/workspaces/{ws}/dashboards",
    ):
        assert client.get(url, headers=outsider).status_code == 403, url
    assert client.get(f"{API}/dashboards/{d['id']}").status_code == 401
    _eid, editor = _user("editor@example.com", ws, role="member")
    assert client.patch(f"{API}/dashboards/{d['id']}", headers=editor, json={"spec": spec_of(ds, title="E"), "base_version": 1}).status_code == 200


# ------------------------------------------------------------------ render


def test_render_computes_metrics_server_side(client):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    body = _render(client, h, d["id"])
    assert [p["id"] for p in body["panels"]] == ["net", "by-region", "note"]
    net = _panel(body, "net")
    assert net["value"] == pytest.approx(850.0) and net["error"] is None
    assert net["metric"]["slug"] == "net_sales" and net["unit"] == "other"  # no currency column in the fixture, so the suggestion has no unit
    bar = _panel(body, "by-region")
    assert bar["x"] == "region" and len(bar["series"]) == 1
    assert {r[0]: r[1] for r in bar["rows"]} == {"north": pytest.approx(300.0), "south": pytest.approx(550.0)}
    assert bar["rows"][0][0] == "south"  # value_desc
    note = _panel(body, "note")
    assert note["text"] == "Plain <b>text</b>"  # stored as plain text, never interpreted
    assert body["filter_defs"][0]["id"] == "period" and body["version"] == 1 and "elapsed_ms" in body


def test_global_filters_apply_to_every_panel(client):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    # the date range falls back to the metric's own time column (created_at)
    body = _render(client, h, d["id"], {"date": {"from": "2025-11-01", "to": "2025-11-30"}})
    assert _panel(body, "net")["value"] == pytest.approx(250.0)  # o4 100 + o5 150, the last day is inclusive
    assert {r[0]: r[1] for r in _panel(body, "by-region")["rows"]} == {"north": pytest.approx(100.0), "south": pytest.approx(150.0)}
    only_to = _render(client, h, d["id"], {"date": {"to": "2025-10-10"}})
    assert _panel(only_to, "net")["value"] == pytest.approx(300.0)  # o1 + o2, 10 Oct included
    cat = _render(client, h, d["id"], {"values": {"region": ["north"]}})
    assert _panel(cat, "net")["value"] == pytest.approx(300.0)
    both = _render(client, h, d["id"], {"date": {"from": "2025-12-01"}, "values": {"region": ["south"]}})
    assert _panel(both, "net")["value"] == pytest.approx(200.0)  # o8
    assert both["filters"]["values"] == {"region": ["south"]}
    empty = _render(client, h, d["id"], {"values": {"region": ["nowhere"]}})
    assert _panel(empty, "net")["error"] is None and _panel(empty, "by-region")["rows"] == []


def test_filter_defaults_and_overrides(client):
    h, ws, ds = _world_with_metrics(client)
    s = spec_of(ds)
    s["filters"][1]["default"] = ["north"]
    s["filters"][0]["default"] = {"from": "2025-12-01"}
    d = _create(client, h, ws, s)
    assert _panel(_render(client, h, d["id"]), "net")["value"] == pytest.approx(100.0)  # o7 only
    over = _render(client, h, d["id"], {"date": {"from": "2025-01-01"}, "values": {"region": ["north", "south"]}})
    assert _panel(over, "net")["value"] == pytest.approx(850.0)
    wide = _render(client, h, d["id"], {"date": {"last_days": 3650}})  # the region default (north) stays
    assert _panel(wide, "net")["value"] == pytest.approx(300.0)
    recent = _render(client, h, d["id"], {"date": {"last_days": 1}})  # relative to today: nothing that recent
    assert _panel(recent, "net")["value"] in (None, 0, 0.0)


def test_bad_filter_values_are_422(client):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    for raw in ("not json", json.dumps({"values": {"ghost": ["a"]}}), json.dumps({"date": {"from": "x"}}), json.dumps({"x": 1}), "x" * 4001):
        r = client.get(f"{API}/dashboards/{d['id']}/render", headers=h, params={"filters": raw})
        assert r.status_code == 422 and r.json()["code"] == "dashboard_filters_invalid", raw
    no_date = spec_of(ds)
    no_date["filters"] = no_date["filters"][1:]
    d2 = _create(client, h, ws, no_date)
    r = client.get(f"{API}/dashboards/{d2['id']}/render", headers=h, params={"filters": json.dumps({"date": {"last_days": 3}})})
    assert r.status_code == 422


def test_plan_panels_table_and_skipped_filters(client):
    h, ws, ds = _world_with_metrics(client)
    other = _upload(client, h, ws, OTHER, "other")
    s = spec_of(ds)
    s["panels"] = [
        {
            "id": "rev",
            "kind": "bar",
            "title": "Revenue",
            "data_source_id": ds,
            "plan": {"group_by": [{"column": "region"}], "aggregations": [{"fn": "sum", "column": "total_price", "as": "revenue"}], "sort": [{"by": "revenue", "direction": "desc"}]},
        },
        {"id": "rows", "kind": "table", "title": "Other", "data_source_id": other, "plan": {"select": ["a", "b"]}},
        {"id": "pie", "kind": "pie", "title": "Pie", "data_source_id": ds, "metric": "net_sales", "group_by": {"column": "region"}},
    ]
    d = _create(client, h, ws, s)
    body = _render(client, h, d["id"], {"values": {"region": ["north"]}, "date": {"from": "2025-11-01"}})
    rev = _panel(body, "rev")
    assert rev["rows"] == [["north", pytest.approx(423.5)]] and rev["skipped_filters"] == ["period"]
    other_panel = _panel(body, "rows")
    assert other_panel["columns"] == ["a", "b"] and len(other_panel["rows"]) == 2
    assert sorted(other_panel["skipped_filters"]) == ["period", "region"]
    pie = _panel(body, "pie")
    assert pie["series"] and pie["skipped_filters"] == [] and pie["rows"][0][1] == pytest.approx(200.0)


def _archive_net_sales(client, h, metrics) -> None:
    """Net sales is the base of Average order value: archive the ratio first."""
    for slug in ("average_order_value", "net_sales"):
        r = client.delete(f"{API}/metric-definitions/{metrics[slug]['id']}", headers=h)
        assert r.status_code in (200, 204), r.text


def test_a_failing_panel_does_not_fail_the_dashboard(client):
    h, ws, ds = _world(client)
    metrics = _approved_set(client, h, ds)
    d = _create(client, h, ws, spec_of(ds))
    _archive_net_sales(client, h, metrics)
    body = _render(client, h, d["id"])
    assert _panel(body, "net")["error"]["code"] == "dashboard_metric_unavailable"
    assert _panel(body, "by-region")["error"]["code"] == "dashboard_metric_unavailable"
    assert _panel(body, "note")["error"] is None


def test_too_many_filters_is_a_panel_error(client):
    h, ws, ds = _world_with_metrics(client)
    s = spec_of(ds)
    own = [{"column": "region", "op": "ne", "value": f"x{i}"} for i in range(8)]
    s["panels"] = [{"id": "t", "kind": "table", "title": "T", "data_source_id": ds, "plan": {"select": ["region"], "filters": own}}]
    d = _create(client, h, ws, s)
    ok = _render(client, h, d["id"])
    assert _panel(ok, "t")["error"] is None
    body = _render(client, h, d["id"], {"values": {"region": ["north"]}})
    assert _panel(body, "t")["error"]["code"] == "dashboard_panel_filter_limit"


def test_chart_without_numeric_result_is_a_panel_error(client):
    h, ws, ds = _world_with_metrics(client)
    s = spec_of(ds)
    s["panels"] = [
        {"id": "c", "kind": "bar", "title": "C", "data_source_id": ds, "plan": {"group_by": [{"column": "region"}], "aggregations": [{"fn": "min", "column": "created_at"}]}}
    ]
    d = _create(client, h, ws, s)
    assert _panel(_render(client, h, d["id"]), "c")["error"]["code"] == "dashboard_panel_not_chartable"


def test_whole_render_deadline(client, monkeypatch):
    monkeypatch.setenv("PYCARET_DASHBOARD_RENDER_SECONDS", "6")
    from pycaret_server.config import get_settings
    from pycaret_server.dashboards import render as renderer

    get_settings.cache_clear()
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))

    class Clock:
        n = -4.0

        @classmethod
        def monotonic(cls):
            cls.n += 4.0
            return cls.n

    monkeypatch.setattr(renderer, "time", Clock)
    body = _render(client, h, d["id"])
    assert _panel(body, "net")["error"] is None
    assert _panel(body, "by-region")["error"]["code"] == "dashboard_panel_deadline"


def test_panel_rows_are_capped(client, monkeypatch):
    monkeypatch.setenv("PYCARET_DASHBOARD_PANEL_MAX_ROWS", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    h, ws, ds = _world_with_metrics(client)
    s = spec_of(ds)
    s["panels"] = [{"id": "t", "kind": "table", "title": "T", "data_source_id": ds, "plan": {"select": ["order_id"], "limit": 50}}]
    d = _create(client, h, ws, s)
    assert len(_panel(_render(client, h, d["id"]), "t")["rows"]) == 1


def test_hostile_plans_never_evaluate(client):
    h, ws, ds = _world_with_metrics(client)
    s = spec_of(ds)
    s["panels"] = [{"id": "t", "kind": "table", "title": "T", "data_source_id": ds, "plan": {"select": ["__import__('os').system('id')"]}}]
    assert _create(client, h, ws, s, expect=422)["code"] == "dashboard_plan_invalid"
    s["panels"][0]["plan"] = {"aggregations": [{"fn": "exec", "column": "x"}]}
    assert _create(client, h, ws, s, expect=422)["code"] == "dashboard_plan_invalid"


def test_render_rate_limit(client, monkeypatch):
    monkeypatch.setenv("PYCARET_RATE_LIMIT_DASHBOARD_RENDER_USER", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    codes = [client.get(f"{API}/dashboards/{d['id']}/render", headers=h).status_code for _ in range(4)]
    assert codes[:2] == [200, 200] and 429 in codes[2:]


# ------------------------------------------------------------------ limits


def test_evaluation_cap_and_defaults(client, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits

    assert DEFAULT_PLAN_LIMITS["evaluation"]["max_dashboards"] == 10
    h, ws, ds = _world_with_metrics(client)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, w: ("evaluation", PlanLimits(max_dashboards=1)))
    first = _create(client, h, ws, spec_of(ds))
    body = _create(client, h, ws, spec_of(ds, title="Two"), expect=402)
    assert body["code"] == "dashboard_limit_reached" and body["params"] == {"used": 1, "cap": 1}
    assert client.get(f"{API}/workspaces/{ws}/dashboards", headers=h).json()["max_dashboards"] == 1
    # deleting frees the slot
    assert client.delete(f"{API}/dashboards/{first['id']}", headers=h).status_code == 204
    _create(client, h, ws, spec_of(ds, title="Two"))


def test_licensed_installs_have_no_cap(client):
    h, ws, ds = _world_with_metrics(client)
    for i in range(12):
        _create(client, h, ws, spec_of(ds, title=f"D{i}"))
    assert client.get(f"{API}/workspaces/{ws}/dashboards", headers=h).json()["max_dashboards"] is None


# ------------------------------------------------------------------ share links


def _share(client, h, dash, **body):
    r = client.post(f"{API}/dashboards/{dash}/shares", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_share_freezes_a_snapshot_without_internals(client):
    h, ws, ds = _world_with_metrics(client)
    s = spec_of(ds, title="Q4 <script>alert(1)</script>")
    d = _create(client, h, ws, s)
    sh = _share(client, h, d["id"], filters={"values": {"region": ["north"]}})
    token = sh["token"]
    assert sh["path"] == f"/s/d/{token}" and sh["url"] == f"{BASE}/s/d/{token}" and len(token) >= 43
    # only the hash is stored
    from pycaret_server.db import DashboardShare
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        row = db.get(DashboardShare, sh["id"])
        assert row.token_hash != token and token not in json.dumps(row.payload)

    pub = client.get(f"{API}/public/dashboards/{token}")
    assert pub.status_code == 200
    snap = pub.json()["snapshot"]
    assert snap["title"].startswith("Q4") and snap["panels"][0]["value"] == pytest.approx(300.0)
    assert snap["filters"] == [{"label": "Region", "value": ["north"]}]
    raw = json.dumps(pub.json())
    for secret in (ds, ws, "net_sales", "data_source_id", "admin@example.com", "total_price"):
        assert secret not in raw, secret
    assert "X-Robots-Tag" in pub.headers and "default-src 'none'" in pub.headers["Content-Security-Policy"]
    # the snapshot is frozen: new data or edits do not change it
    client.patch(f"{API}/dashboards/{d['id']}", headers=h, json={"spec": spec_of(ds, title="Changed"), "base_version": 1})
    assert client.get(f"{API}/public/dashboards/{token}").json()["snapshot"]["title"].startswith("Q4")

    page = client.get(f"/s/d/{token}")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "<script>alert" not in page.text and "&lt;script&gt;" in page.text
    assert "Plain &lt;b&gt;text&lt;/b&gt;" in page.text and "<meter" in page.text
    assert "script-src" not in page.headers["Content-Security-Policy"] and "'none'" in page.headers["Content-Security-Policy"]
    es = client.get(f"/s/d/{token}", params={"lang": "es"})
    assert "Instantánea" in es.text


def test_unknown_revoked_expired_and_disabled_links_look_the_same(client):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    unknown = client.get(f"{API}/public/dashboards/{'a' * 43}")
    assert unknown.status_code == 404 and unknown.json()["code"] == "share_not_found"
    assert client.get(f"{API}/public/dashboards/short").status_code == 404

    a = _share(client, h, d["id"])
    listed = client.get(f"{API}/dashboards/{d['id']}/shares", headers=h).json()
    assert [i["id"] for i in listed["items"]] == [a["id"]] and "token" not in listed["items"][0]
    assert client.delete(f"{API}/dashboard-shares/{a['id']}", headers=h).status_code == 204
    assert client.delete(f"{API}/dashboard-shares/{a['id']}", headers=h).status_code == 204  # idempotent
    gone = client.get(f"{API}/public/dashboards/{a['token']}")
    assert gone.status_code == 404 and gone.json() == unknown.json()
    assert client.get(f"/s/d/{a['token']}").status_code == 404
    assert client.get(f"{API}/dashboards/{d['id']}/shares", headers=h).json()["items"] == []
    from pycaret_server.db import DashboardShare
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        assert db.get(DashboardShare, a["id"]).payload == {}  # data deleted with the link

    b = _share(client, h, d["id"], expires_in_days=7)
    with sess_mod.session_factory() as db:
        from datetime import UTC, datetime, timedelta

        row = db.get(DashboardShare, b["id"])
        row.expires_at = datetime.now(UTC) - timedelta(days=1)
        db.commit()
    assert client.get(f"{API}/public/dashboards/{b['token']}").status_code == 404

    c = _share(client, h, d["id"])
    assert client.get(f"{API}/public/dashboards/{c['token']}").status_code == 200
    r = client.put(f"{API}/workspaces/{ws}/share-settings", headers=h, json={"public_sharing_enabled": False})
    assert r.status_code == 200, r.text
    assert client.get(f"{API}/public/dashboards/{c['token']}").status_code == 404
    blocked = client.post(f"{API}/dashboards/{d['id']}/shares", headers=h, json={})
    assert blocked.status_code == 403 and blocked.json()["code"] == "public_sharing_disabled"


def test_deleting_the_dashboard_or_the_creator_leaving_turns_links_off(client):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    t = _share(client, h, d["id"])["token"]
    assert client.get(f"{API}/public/dashboards/{t}").status_code == 200
    assert client.delete(f"{API}/dashboards/{d['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/public/dashboards/{t}").status_code == 404


def test_share_validation_limits_and_permissions(client, monkeypatch):
    monkeypatch.setenv("PYCARET_DASHBOARD_SHARE_MAX_ACTIVE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    r = client.post(f"{API}/dashboards/{d['id']}/shares", headers=h, json={"expires_in_days": 5})
    assert r.status_code == 422 and r.json()["code"] == "dashboard_share_expiry_invalid"
    bad = client.post(f"{API}/dashboards/{d['id']}/shares", headers=h, json={"filters": {"values": {"ghost": ["x"]}}})
    assert bad.json()["code"] == "dashboard_filters_invalid"
    first = _share(client, h, d["id"], expires_in_days=None)
    assert first["expires_at"] is None
    full = client.post(f"{API}/dashboards/{d['id']}/shares", headers=h, json={})
    assert full.status_code == 409 and full.json()["code"] == "dashboard_share_limit"
    # an editor who is not the creator and not admin cannot turn it off; an admin can
    _eid, editor = _user("ed@example.com", ws, role="member")
    r = client.delete(f"{API}/dashboard-shares/{first['id']}", headers=editor)
    assert r.status_code == 403 and r.json()["code"] == "share_revoke_not_allowed"
    assert client.delete(f"{API}/dashboard-shares/{first['id']}", headers=h).status_code == 204
    assert client.delete(f"{API}/dashboard-shares/nope", headers=h).status_code == 404


def test_share_without_public_address_is_unavailable(client, monkeypatch):
    monkeypatch.delenv("PYCARET_PUBLIC_BASE_URL")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    r = client.post(f"{API}/dashboards/{d['id']}/shares", headers=h, json={})
    assert r.status_code == 503 and r.json()["code"] == "public_sharing_unavailable"


def test_failed_panels_are_marked_in_the_snapshot_without_internals(client):
    h, ws, ds = _world(client)
    metrics = _approved_set(client, h, ds)
    d = _create(client, h, ws, spec_of(ds))
    _archive_net_sales(client, h, metrics)
    t = _share(client, h, d["id"])["token"]
    snap = client.get(f"{API}/public/dashboards/{t}").json()["snapshot"]
    assert snap["panels"][0]["failed"] is True and "rows" not in snap["panels"][0] and "error" not in snap["panels"][0]
    assert "could not be computed" in client.get(f"/s/d/{t}").text


def test_log_redaction_covers_dashboard_links():
    from pycaret_server.sharing.redact import redact_path

    tok = "A" * 43
    assert tok not in redact_path(f"GET /s/d/{tok} HTTP/1.1")
    assert tok not in redact_path(f"GET /api/v1/public/dashboards/{tok}?x=1")


# ------------------------------------------------------------------ demo and docs


def test_demo_accounts_cannot_write_dashboards():
    from pycaret_server import demo

    for key in (
        ("POST", "/workspaces/{workspace_id}/dashboards"),
        ("PATCH", "/dashboards/{dashboard_id}"),
        ("DELETE", "/dashboards/{dashboard_id}"),
        ("POST", "/dashboards/{dashboard_id}/restore"),
        ("POST", "/dashboards/{dashboard_id}/shares"),
        ("DELETE", "/dashboard-shares/{share_id}"),
    ):
        assert key in demo.RESTRICTED_ROUTES


def test_openapi_tag_is_documented(client):
    spec = client.get("/openapi.json").json()
    tags = {t["name"]: t.get("description") for t in spec["tags"]}
    assert tags.get("dashboards")
    used = {t for p in spec["paths"].values() for op in p.values() for t in op.get("tags", [])}
    assert "dashboards" in used
    assert "/api/v1/dashboards/{dashboard_id}/render" in spec["paths"]


# ----------------------------------------------------- saved-query seam


class _FakeRunner:
    def run(self, db, user, workspace_id, query_id, *, limit, viewer=None):
        return {
            "columns": ["region", "total"],
            "kinds": {"region": "text", "total": "numeric"},
            "rows": [["n", 3], ["s", 5], ["e", 7]],
        }


def _saved_spec() -> dict:
    return {
        "title": "Saved",
        "panels": [{"id": "sq", "kind": "bar", "title": "From a saved query", "saved_query_id": "q1", "limit": 2}],
    }


def test_saved_query_panel_grammar():
    ok = specmod.validate(_saved_spec())
    assert ok["panels"][0]["saved_query_id"] == "q1"
    bad = _saved_spec()
    bad["panels"][0]["metric"] = "m"
    with pytest.raises(SpecError):
        specmod.validate(bad)


def test_saved_query_panel_renders_through_the_seam(client):
    from pycaret_server.dashboards import query_seam

    h, ws, _ds = _world_with_metrics(client)
    d = _create(client, h, ws, _saved_spec())
    prev = query_seam.get_runner()  # the SQL editor registers the real runner at import (INT22b)
    query_seam.register_runner(None)
    err = _panel(_render(client, h, d["id"]), "sq")["error"]
    assert err["code"] == "dashboard_saved_query_unavailable"
    query_seam.register_runner(_FakeRunner())
    try:
        p = _panel(_render(client, h, d["id"]), "sq")
    finally:
        query_seam.register_runner(prev)
    assert p["error"] is None
    assert p["x"] == "region" and p["series"] == ["total"]
    assert len(p["rows"]) == 2


def test_saved_query_panels_take_global_filters_on_their_columns():
    """INT22b: categorical / date filters narrow a saved query's rows when the result has the column."""
    from datetime import date

    from pycaret_server.dashboards import render as renderer

    spec = {
        "filters": [
            {"id": "period", "type": "date_range", "label": "P", "column": "day"},
            {"id": "region", "type": "categorical", "label": "R", "column": "region"},
            {"id": "shop", "type": "categorical", "label": "S", "column": "shop"},
        ],
    }
    eff = renderer.effective_filters(
        spec, {"date": {"from": "2026-01-02", "to": "2026-01-03"}, "values": {"region": ["n"], "shop": ["x"]}}
    )
    rows = [["n", "2026-01-01", 1], ["n", "2026-01-02T10:00:00", 2], ["s", "2026-01-03", 3], ["n", "2026-01-04", 4]]
    kept, skipped = renderer.saved_query_filters(
        {"id": "sq"}, spec, eff, ["region", "day", "total"],
        {"region": "text", "day": "date", "total": "numeric"}, rows, date(2026, 1, 5),
    )
    assert kept == [["n", "2026-01-02T10:00:00", 2]]
    assert skipped == ["shop"]


def test_sql_editor_registers_the_saved_query_runner():
    from pycaret_server.api import queries  # noqa: F401  (registers at import)
    from pycaret_server.dashboards import query_seam

    assert query_seam.get_runner() is not None
