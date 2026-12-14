"""bi-depth: chart kinds, calculated fields, conditional formats, cross-filter and drill-through, freshness,
semantic and pivot panels, templates, themes, annotations, mobile, PNG / PDF export and the public page."""

from __future__ import annotations

import json

import pytest
from test_dashboards import API, _create, _panel, _render, _world_with_metrics, spec_of
from test_dashboards import client as _client_fixture
from test_security_datasources import _user

from pycaret_server.dashboards import calc, charts, geo
from pycaret_server.dashboards import spec as specmod
from pycaret_server.dashboards.spec import SpecError

client = _client_fixture


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", "https://app.example.test")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_CREATE", "1000")


def plan_panel(ds, pid, kind, plan, **extra):
    return {"id": pid, "kind": kind, "title": pid, "data_source_id": ds, "plan": plan, **extra}


SUM = {"fn": "sum", "column": "total_price", "as": "total"}


def doc(ds, panels, **extra):
    d = {"title": "Depth", "filters": [{"id": "region", "type": "categorical", "label": "Region", "column": "region"}], "panels": panels}
    d.update(extra)
    return d


# ------------------------------------------------------------------ grammar


def test_new_kinds_validate_and_structural_rules():
    ds = "ds1"
    by_region = {"group_by": [{"column": "region"}], "aggregations": [SUM]}
    for kind in ("bar", "line", "pie", "area", "stacked_bar", "stacked_area", "combo", "funnel", "map"):
        specmod.validate(doc(ds, [plan_panel(ds, "p", kind, by_region)]))
    specmod.validate(doc(ds, [plan_panel(ds, "g", "gauge", {"aggregations": [SUM]})]))
    two = {"group_by": [{"column": "region"}, {"column": "status"}], "aggregations": [SUM]}
    specmod.validate(doc(ds, [plan_panel(ds, "h", "heatmap", two)]))
    specmod.validate(doc(ds, [plan_panel(ds, "s", "scatter", {"select": ["total_price", "total_tax"]})]))
    for bad in (
        plan_panel(ds, "h", "heatmap", by_region),  # one group only
        plan_panel(ds, "g", "gauge", by_region),  # grouped gauge
        plan_panel(ds, "r", "retention", by_region),  # retention needs a cohort pivot
        plan_panel(ds, "m", "bar", by_region, map_region="world"),  # option for another kind
        plan_panel(ds, "m", "map", by_region, map_region="mars"),
        plan_panel(ds, "b", "bar", by_region, gauge={"max": 10}),
        plan_panel(ds, "b", "bar", by_region, line_series=["x"]),
        plan_panel(ds, "k", "gauge", {"aggregations": [SUM]}, gauge={"min": 5, "max": 5}),
        plan_panel(ds, "k", "kpi", {"aggregations": [SUM]}, on_click="drill"),
        plan_panel(ds, "b", "bar", by_region, on_click="explode"),
        plan_panel(ds, "b", "bar", by_region, drill={"to": "dashboard"}),
        plan_panel(ds, "b", "bar", by_region, drill={"to": "rows", "dashboard_id": "x"}),
        plan_panel(ds, "b", "bar", by_region, stale_after_hours=0),
        plan_panel(ds, "b", "bar", by_region, mobile={"order": 0}),
        plan_panel(ds, "b", "bar", by_region, mobile={"hide": "yes"}),
        plan_panel(ds, "b", "bar", by_region, calc=["nope"]),
        plan_panel(ds, "b", "bar", by_region, format=[{"op": "gt", "value": 1, "tone": "purple"}]),
        plan_panel(ds, "b", "bar", by_region, format=[{"op": "between", "value": [3, 1], "tone": "good"}]),
        plan_panel(ds, "b", "bar", by_region, format=[{"op": "gt", "value": "x", "tone": "good"}]),
        plan_panel(ds, "b", "bar", by_region, format=[{"op": "gt", "value": 1, "tone": "good"}] * 7),
    ):
        with pytest.raises(SpecError):
            specmod.validate(doc(ds, [bad]))


def test_defaults_gauge_and_map_options_and_theme():
    ds = "ds1"
    out = specmod.validate(
        doc(
            ds,
            [
                plan_panel(ds, "g", "gauge", {"aggregations": [SUM]}),
                plan_panel(ds, "m", "map", {"group_by": [{"column": "region"}], "aggregations": [SUM]}),
            ],
            theme={"palette": "ocean", "accent": "#AA0000"},
        )
    )
    assert out["panels"][0]["gauge"] == {"min": 0, "max": 100}
    assert out["panels"][1]["map_region"] == "world"
    assert out["theme"] == {"palette": "ocean", "accent": "#aa0000"}
    for bad in ({"palette": "neon"}, {"palette": "ocean", "accent": "red"}, {"palette": "ocean", "x": 1}, "ocean"):
        with pytest.raises(SpecError):
            specmod.validate(doc(ds, [], theme=bad))


def test_sources_are_exclusive_and_checked():
    ds = "ds1"
    sem = {"model_id": "m1", "request": {"measures": ["revenue"]}}
    ok = {"id": "p", "kind": "table", "title": "T", "semantic": sem}
    assert specmod.validate(doc(ds, [ok]))["panels"][0]["semantic"] == sem
    for bad in (
        {**ok, "data_source_id": ds},
        {**ok, "metric": "x"},
        {"id": "p", "kind": "table", "title": "T", "semantic": {"model_id": "m1"}},
        {"id": "p", "kind": "table", "title": "T", "pivot_id": "a", "pivot_spec": {}, "data_source_id": ds},
        {"id": "p", "kind": "table", "title": "T", "pivot_id": "a", "data_source_id": ds},
        {"id": "p", "kind": "table", "title": "T", "pivot_spec": {"kind": "cohort"}},  # no data source
        {"id": "p", "kind": "retention", "title": "T", "semantic": sem},
    ):
        with pytest.raises(SpecError):
            specmod.validate(doc(ds, [bad]))
    assert specmod.validate(doc(ds, [{"id": "r", "kind": "retention", "title": "T", "pivot_id": "abc"}]))["panels"][0]["pivot_id"] == "abc"


def test_calculations_grammar():
    ok = {"id": "margin", "label": "Margin", "formula": "safe_div(total - cost, total)", "decimals": 3, "unit": "percent"}
    assert specmod.validate({"title": "T", "calculations": [ok], "panels": []})["calculations"][0]["decimals"] == 3
    for bad in (
        {**ok, "formula": "yoy(total)"},  # no calendar in a result
        {**ok, "formula": "total +"},
        {**ok, "formula": "__import__('os')"},
        {**ok, "id": "Bad Id"},
        {**ok, "unit": "weird"},
        {**ok, "extra": 1},
    ):
        with pytest.raises(SpecError):
            specmod.validate({"title": "T", "calculations": [bad], "panels": []})
    with pytest.raises(SpecError):
        specmod.validate({"title": "T", "calculations": [ok, ok], "panels": []})  # duplicate id


def test_calc_engine_row_by_row():
    cols = ["region", "Net sales", "Cost"]
    kinds = {"region": "categorical", "Net sales": "numeric", "Cost": "numeric"}
    rows = [["n", 100.0, 40.0], ["s", 0.0, 5.0], ["x", 50.0, None]]
    c = [{"id": "m", "label": "Margin", "formula": "safe_div(net_sales - cost, net_sales)", "decimals": 2}]
    new_cols, new_kinds, new_rows, facts = calc.add_columns(c, cols, kinds, rows)
    assert new_cols[-1] == "Margin" and new_kinds["Margin"] == "numeric"
    assert [r[-1] for r in new_rows] == [0.6, None, None]  # zero denominator and a missing input are empty, not errors
    assert facts[0]["id"] == "m"
    with pytest.raises(calc.CalcError) as e:
        calc.add_columns([{"id": "z", "label": "Z", "formula": "ghost + 1"}], cols, kinds, rows)
    assert e.value.kind == "unknown_column"


def test_conditional_format_tones():
    rules = [
        {"op": "lt", "value": 10, "tone": "bad"},
        {"op": "between", "value": [10, 20], "tone": "warn"},
        {"op": "gte", "value": 20, "tone": "good", "column": "Total"},
    ]
    assert charts.tone_of(5, rules) == "bad"
    assert charts.tone_of(15, rules) == "warn"
    assert charts.tone_of(25, rules, "Total") == "good"
    assert charts.tone_of(25, rules, "Other") is None  # the rule is for another column
    assert charts.tone_of("x", rules) is None and charts.tone_of(True, rules) is None


def test_geo_matching_and_bundled_maps():
    w = geo.load("world")
    assert len(w["features"]) > 150 and w["viewBox"][2] > 0
    assert geo.match("world", "es")["id"] == "ES"
    assert geo.match("world", "ESP")["id"] == "ES"
    assert geo.match("world", "Spain")["id"] == "ES" and geo.match("world", "españa")["id"] == "ES"
    assert geo.match("world", "United States of America")["id"] == "US"
    assert geo.match("world", "Atlantis") is None
    assert geo.match("us", "tx")["id"] == "TX" and geo.match("us", "Texas")["id"] == "TX"
    regs, unmatched = geo.regions_of("world", ["ES", "Spain", "Atlantis", None], [10, 5, 3, 1])
    assert regs == [{"id": "ES", "name": "Spain", "value": 15}] and unmatched == 2  # an unknown name and an empty cell


# ------------------------------------------------------------------ render


def test_chart_kinds_render_their_shapes(client):
    h, ws, ds = _world_with_metrics(client)
    by_region = {"group_by": [{"column": "region"}], "aggregations": [SUM, {"fn": "mean", "column": "total_price", "as": "avg"}]}
    heat_plan = {"group_by": [{"column": "region"}, {"column": "status"}], "aggregations": [SUM]}
    spec = doc(
        ds,
        [
            plan_panel(ds, "area", "area", by_region),
            plan_panel(ds, "stack", "stacked_bar", by_region),
            plan_panel(ds, "combo", "combo", by_region, line_series=["avg"]),
            plan_panel(ds, "funnel", "funnel", {**by_region, "sort": [{"by": "total", "direction": "desc"}]}),
            plan_panel(ds, "gauge", "gauge", {"aggregations": [SUM]}, gauge={"min": 0, "max": 2000}),
            plan_panel(ds, "heat", "heatmap", heat_plan),
            plan_panel(ds, "scatter", "scatter", {"select": ["total_price", "total_tax", "region"], "limit": 50}),
            plan_panel(ds, "map", "map", {"group_by": [{"column": "region"}], "aggregations": [SUM]}),
        ],
    )
    # the region column holds "north" / "south": not countries, so the map shows none and counts them
    d = _create(client, h, ws, spec)
    body = _render(client, h, d["id"])
    for p in body["panels"]:
        assert p["error"] is None, p
    area = _panel(body, "area")
    assert area["x"] == "region" and area["series"] == ["total", "avg"]
    assert _panel(body, "combo")["line_series"] == ["avg"]
    f = _panel(body, "funnel")
    assert [s["label"] for s in f["steps"]][0] == "south" and f["steps"][0]["pct_first"] == 1
    assert f["steps"][1]["pct_prev"] == pytest.approx(f["steps"][1]["value"] / f["steps"][0]["value"])
    g = _panel(body, "gauge")
    assert g["min"] == 0 and g["max"] == 2000 and g["value"] > 0
    heat = _panel(body, "heat")["heat"]
    assert set(heat["ys"]) == {"north", "south"} and "paid" in heat["xs"]
    assert len(heat["values"]) == len(heat["ys"]) and len(heat["values"][0]) == len(heat["xs"])
    sc = _panel(body, "scatter")
    assert sc["points"] and {"x", "y", "label"} <= set(sc["points"][0])
    m = _panel(body, "map")
    assert m["map_region"] == "world" and m["regions"] == [] and m["unmatched"] == 2


def test_map_with_country_codes(client):
    h, ws, ds = _world_with_metrics(client)
    import io

    csv = "country,amount\nES,10\nSpain,5\nFR,7\nXX,1\n"
    r = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload", headers=h, data={"name": "geo"},
        files={"file": ("geo.csv", io.BytesIO(csv.encode()), "text/csv")},
    )
    geo_ds = r.json()["id"]
    plan = {"group_by": [{"column": "country"}], "aggregations": [{"fn": "sum", "column": "amount", "as": "total"}]}
    d = _create(client, h, ws, doc(geo_ds, [plan_panel(geo_ds, "map", "map", plan)], filters=[]))
    m = _panel(_render(client, h, d["id"]), "map")
    assert {x["id"]: x["value"] for x in m["regions"]} == {"ES": 15, "FR": 7} and m["unmatched"] == 1
    got = client.get(f"{API}/dashboard-maps/world", headers=h)
    assert got.status_code == 200 and got.json()["features"]
    assert client.get(f"{API}/dashboard-maps/mars", headers=h).status_code == 404


def test_calculated_fields_and_tones_in_render(client):
    h, ws, ds = _world_with_metrics(client)
    plan = {"group_by": [{"column": "region"}], "aggregations": [SUM, {"fn": "sum", "column": "total_tax", "as": "tax"}]}
    spec = doc(
        ds,
        [
            plan_panel(
                ds, "t", "table", plan, calc=["rate"],
                format=[{"op": "lt", "value": 0.2, "tone": "bad", "column": "Tax rate"}],
            ),
            plan_panel(ds, "k", "kpi", {"aggregations": [SUM]}, format=[{"op": "gt", "value": 100, "tone": "good"}]),
        ],
        calculations=[{"id": "rate", "label": "Tax rate", "formula": "safe_div(tax, total)", "decimals": 4, "unit": "percent"}],
        theme={"palette": "forest"},
    )
    d = _create(client, h, ws, spec)
    body = _render(client, h, d["id"])
    t = _panel(body, "t")
    assert t["columns"][-1] == "Tax rate" and all(0.1 < r[-1] < 0.3 for r in t["rows"])
    assert t["cell_tones"] and t["cell_tones"][0][-1] == "bad" and t["cell_tones"][0][0] is None
    assert _panel(body, "k")["tone"] == "good"
    assert body["theme"] == {"palette": "forest"} and body["calculations"][0]["id"] == "rate"


def test_calc_naming_a_missing_column_fails_only_that_panel(client):
    h, ws, ds = _world_with_metrics(client)
    plan = {"group_by": [{"column": "region"}], "aggregations": [SUM]}
    spec = doc(
        ds,
        [plan_panel(ds, "t", "table", plan, calc=["bad"]), plan_panel(ds, "ok", "bar", plan)],
        calculations=[{"id": "bad", "label": "Bad", "formula": "ghost * 2"}],
    )
    d = _create(client, h, ws, spec)
    body = _render(client, h, d["id"])
    assert _panel(body, "t")["error"]["code"] == "dashboard_calc_unknown_column"
    assert _panel(body, "ok")["error"] is None


def test_cross_filter_applies_to_other_panels_not_the_source(client):
    h, ws, ds = _world_with_metrics(client)
    plan = {"group_by": [{"column": "region"}], "aggregations": [SUM]}
    spec = doc(
        ds,
        [
            plan_panel(ds, "by-region", "bar", plan, on_click="cross_filter"),
            plan_panel(ds, "total", "kpi", {"aggregations": [SUM]}),
            plan_panel(ds, "by-status", "bar", {"group_by": [{"column": "status"}], "aggregations": [SUM]}),
        ],
        filters=[],
    )
    d = _create(client, h, ws, spec)
    base = _render(client, h, d["id"])
    click = _panel(base, "by-region")["click"]
    assert click["column"] == "region" and click["action"] == "cross_filter"
    cross = {"cross": {"region": {"values": ["north"], "from": "by-region"}}}
    body = _render(client, h, d["id"], cross)
    assert {r[0] for r in _panel(body, "by-region")["rows"]} == {"north", "south"}  # the source keeps all marks
    assert _panel(body, "total")["value"] == pytest.approx(_panel(base, "total")["value"] * 0 + 121 + 60.5 + 121 + 121)
    assert body["filters"]["cross"]["region"]["values"] == ["north"]
    # a column the panel does not have is skipped and reported, never an error
    odd = _render(client, h, d["id"], {"cross": {"nothing": {"values": ["x"]}}})
    assert "cross:nothing" in _panel(odd, "total")["skipped_filters"] and _panel(odd, "total")["error"] is None
    for bad in ({"cross": {"region": {"values": []}}}, {"cross": {"region": {"values": ["a"], "from": "Bad Id"}}}, {"cross": []}):
        r = client.get(f"{API}/dashboards/{d['id']}/render", headers=h, params={"filters": json.dumps(bad)})
        assert r.status_code == 422 and r.json()["code"] == "dashboard_filters_invalid"


def test_drill_through_rows(client):
    h, ws, ds = _world_with_metrics(client)
    plan = {"group_by": [{"column": "region"}], "aggregations": [SUM], "filters": [{"column": "status", "op": "eq", "value": "paid"}]}
    other = {"id": "t2", "kind": "table", "title": "x", "data_source_id": ds, "plan": {"select": ["region"], "limit": 5}}
    spec = doc(ds, [plan_panel(ds, "by-region", "bar", plan, drill={"to": "rows"}), other, {"id": "n", "kind": "text", "text": "x"}])
    d = _create(client, h, ws, spec)
    url = f"{API}/dashboards/{d['id']}/panels/by-region/rows"
    r = client.post(url, headers=h, json={"select": {"region": ["north"]}})
    assert r.status_code == 200, r.text
    rows = r.json()
    ri = rows["columns"].index("region")
    si = rows["columns"].index("status")
    assert rows["matched_rows"] == 3 and {x[ri] for x in rows["rows"]} == {"north"} and {x[si] for x in rows["rows"]} == {"paid"}
    allr = client.post(url, headers=h, json={"filters": {"values": {"region": ["south"]}}}).json()
    assert {x[ri] for x in allr["rows"]} == {"south"}
    assert client.post(url, headers=h, json={"select": {"total_price": ["1"]}}).json()["code"] == "dashboard_filters_invalid"
    assert client.post(f"{API}/dashboards/{d['id']}/panels/n/rows", headers=h, json={}).json()["code"] == "dashboard_rows_unsupported"
    assert client.post(f"{API}/dashboards/{d['id']}/panels/zzz/rows", headers=h, json={}).status_code == 404
    _vid, viewer = _user("viewer-rows@example.com", ws, role="viewer")
    assert client.post(url, headers=viewer, json={}).status_code == 200  # reading is a read
    _oid, outsider = _user("out-rows@example.com")
    assert client.post(url, headers=outsider, json={}).status_code == 403


def test_drill_to_missing_dashboard_is_refused(client):
    h, ws, ds = _world_with_metrics(client)
    plan = {"group_by": [{"column": "region"}], "aggregations": [SUM]}
    spec = doc(ds, [plan_panel(ds, "b", "bar", plan, drill={"to": "dashboard", "dashboard_id": "nope"})])
    assert _create(client, h, ws, spec, expect=422)["code"] == "dashboard_drill_target_invalid"
    target = _create(client, h, ws, doc(ds, [plan_panel(ds, "b", "bar", plan)]))
    spec = doc(ds, [plan_panel(ds, "b", "bar", plan, drill={"to": "dashboard", "dashboard_id": target["id"]})])
    d = _create(client, h, ws, spec)
    assert _panel(_render(client, h, d["id"]), "b")["click"]["drill"] == {"to": "dashboard", "dashboard_id": target["id"]}


def test_freshness_and_stale_badge(client):
    h, ws, ds = _world_with_metrics(client)
    plan = {"aggregations": [SUM]}
    spec = doc(ds, [plan_panel(ds, "fresh", "kpi", plan), plan_panel(ds, "old", "kpi", plan, stale_after_hours=1)], filters=[])
    d = _create(client, h, ws, spec)
    from sqlalchemy import select

    from pycaret_server.db import DataSource, get_session

    from datetime import UTC, datetime, timedelta

    with get_session() as db:
        row = db.scalar(select(DataSource).where(DataSource.id == ds))
        row.last_refresh_at = datetime.now(UTC) - timedelta(hours=5)
        db.commit()
    body = _render(client, h, d["id"])
    assert _panel(body, "fresh")["freshness"]["stale"] is None  # no limit set anywhere
    old = _panel(body, "old")["freshness"]
    assert old["stale"] is True and old["age_hours"] >= 5 and old["limit_hours"] == 1
    with get_session() as db:
        row = db.scalar(select(DataSource).where(DataSource.id == ds))
        row.config = {**(row.config or {}), "freshness_sla_hours": 2}
        row.last_refresh_status = "error"
        db.commit()
    fr = _panel(_render(client, h, d["id"]), "fresh")["freshness"]
    assert fr["stale"] is True and fr["limit_hours"] == 2 and fr["refresh_failed"] is True


def test_mobile_option_is_carried_to_the_panel(client):
    h, ws, ds = _world_with_metrics(client)
    plan = {"aggregations": [SUM]}
    spec = doc(ds, [plan_panel(ds, "a", "kpi", plan, mobile={"order": 2}), {"id": "t", "kind": "text", "text": "x", "mobile": {"hide": True}}], filters=[])
    d = _create(client, h, ws, spec)
    body = _render(client, h, d["id"])
    assert _panel(body, "a")["mobile"] == {"order": 2} and _panel(body, "t")["mobile"] == {"hide": True}


# ------------------------------------------------------------------ pivot and semantic panels


def test_pivot_panels_funnel_and_retention(client):
    h, ws, ds = _world_with_metrics(client)
    cohort = {"kind": "cohort", "entity": "customer_id", "date": "created_at", "period": "month", "periods": 3}
    funnel = {
        "kind": "funnel",
        "entity": "customer_id",
        "steps": [
            {"name": "ordered", "filters": [{"column": "status", "op": "in", "value": ["paid", "cancelled", "refunded"]}]},
            {"name": "paid", "filters": [{"column": "status", "op": "eq", "value": "paid"}]},
        ],
    }
    pv = {"kind": "pivot", "rows": [{"column": "region"}], "measures": [{"fn": "sum", "column": "total_price", "as": "total"}]}
    saved = client.post(f"{API}/workspaces/{ws}/pivots", headers=h, json={"name": "cohorts", "data_source_id": ds, "spec": cohort})
    assert saved.status_code == 201, saved.text
    spec = doc(
        ds,
        [
            {"id": "ret", "kind": "retention", "title": "Retention", "pivot_id": saved.json()["id"]},
            {"id": "ret2", "kind": "retention", "title": "Inline", "data_source_id": ds, "pivot_spec": cohort},
            {"id": "fun", "kind": "funnel", "title": "Funnel", "data_source_id": ds, "pivot_spec": funnel},
            {"id": "pv", "kind": "bar", "title": "Pivot", "data_source_id": ds, "pivot_spec": pv, "on_click": "cross_filter"},
        ],
    )
    d = _create(client, h, ws, spec)
    body = _render(client, h, d["id"])
    for p in body["panels"]:
        assert p["error"] is None, p
    ret = _panel(body, "ret")["heat"]
    assert ret["ys"] and ret["xs"] == ["0", "1", "2"] and ret["percent"] is True
    assert _panel(body, "ret2")["heat"]["ys"] == ret["ys"]
    steps = _panel(body, "fun")["steps"]
    assert [s["label"] for s in steps] == ["ordered", "paid"] and steps[0]["value"] >= steps[1]["value"]
    pv_panel = _panel(body, "pv")
    assert pv_panel["x"] == "region" and pv_panel["click"] == {"column": "region", "action": "cross_filter", "drill": None}
    # the dashboard filter reaches the pivot as an ordinary filter
    south = _render(client, h, d["id"], {"values": {"region": ["south"]}})
    assert {r[0] for r in _panel(south, "pv")["rows"]} == {"south"}
    # a retention panel needs a cohort pivot
    bad = client.post(f"{API}/workspaces/{ws}/pivots", headers=h, json={"name": "plain", "data_source_id": ds, "spec": pv})
    spec["panels"][0]["pivot_id"] = bad.json()["id"]
    assert _create(client, h, ws, spec, expect=422)["code"] == "dashboard_panel_invalid"
    spec["panels"][0]["pivot_id"] = "missing"
    assert _create(client, h, ws, spec, expect=422)["code"] == "dashboard_source_invalid"


def _semantic_model(client, h, ws, ds):
    spec = {
        "entities": [
            {
                "key": "orders",
                "data_source_id": ds,
                "columns": [
                    {"name": "region", "role": "dimension"},
                    {"name": "status", "role": "dimension"},
                    {"name": "total_price", "role": "measure"},
                    {"name": "created_at", "role": "date"},
                ],
            }
        ],
        "relationships": [],
        "measures": [{"key": "revenue", "kind": "aggregate", "entity": "orders", "agg": "sum", "expression": "total_price"}],
        "hierarchies": [],
    }
    r = client.post(f"{API}/workspaces/{ws}/semantic-models", headers=h, json={"name": "Shop", "spec": spec})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_semantic_panel_with_global_and_cross_filters(client):
    h, ws, ds = _world_with_metrics(client)
    mid = _semantic_model(client, h, ws, ds)
    req = {"measures": ["revenue"], "dimensions": [{"entity": "orders", "column": "region"}]}
    spec = doc(
        ds,
        [
            {"id": "sem", "kind": "bar", "title": "Revenue", "semantic": {"model_id": mid, "request": req}, "on_click": "cross_filter"},
            {"id": "kpi", "kind": "kpi", "title": "Total", "semantic": {"model_id": mid, "request": {"measures": ["revenue"]}}},
        ],
    )
    d = _create(client, h, ws, spec)
    body = _render(client, h, d["id"])
    sem = _panel(body, "sem")
    assert sem["error"] is None and sem["x"] and {r[0] for r in sem["rows"]} == {"north", "south"}
    assert sem["click"]["column"] == "region" and sem["semantic_model"]["name"] == "Shop"
    assert _panel(body, "kpi")["value"] == pytest.approx(1210.0)
    north = _render(client, h, d["id"], {"values": {"region": ["north"]}})
    assert {r[0] for r in _panel(north, "sem")["rows"]} == {"north"} and _panel(north, "kpi")["value"] == pytest.approx(423.5)
    dated = _render(client, h, d["id"], {"cross": {"region": {"values": ["south"]}}})
    assert _panel(dated, "kpi")["value"] == pytest.approx(786.5)
    # unknown model / measure
    spec["panels"][1]["semantic"]["model_id"] = "ghost"
    assert _create(client, h, ws, spec, expect=422)["code"] == "dashboard_source_invalid"
    spec["panels"][1]["semantic"] = {"model_id": mid, "request": {"measures": ["nope"]}}
    assert _create(client, h, ws, spec, expect=422)["code"] == "dashboard_plan_invalid"


# ------------------------------------------------------------------ templates


def test_builtin_templates_build_valid_dashboards(client):
    h, ws, ds = _world_with_metrics(client)
    cat = client.get(f"{API}/workspaces/{ws}/dashboard-templates", headers=h).json()
    ids = {t["id"] for t in cat["items"] if t["builtin"]}
    assert {"sales-overview", "activity-retention", "geo-overview"} <= ids
    r = client.post(
        f"{API}/workspaces/{ws}/dashboards/from-template", headers=h,
        json={"template_id": "sales-overview", "data_source_id": ds, "mapping": {"date": "created_at", "category": "region", "value": "total_price"}, "title": "My sales"},
    )
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["spec"]["title"] == "My sales" and d["panel_count"] >= 8 and d["spec"]["theme"] == {"palette": "default"}
    body = _render(client, h, d["id"])
    failed = [p for p in body["panels"] if p["error"]]
    assert not failed, failed
    kinds = {p["kind"] for p in body["panels"]}
    assert {"area", "gauge", "heatmap", "pie", "bar", "table", "kpi"} <= kinds
    ret = client.post(
        f"{API}/workspaces/{ws}/dashboards/from-template", headers=h,
        json={"template_id": "activity-retention", "data_source_id": ds, "mapping": {"entity": "customer_id", "date": "created_at"}},
    )
    assert ret.status_code == 201, ret.text
    assert not [p for p in _render(client, h, ret.json()["id"])["panels"] if p["error"]]
    # a mapping that misses a slot or has the wrong kind
    bad = client.post(
        f"{API}/workspaces/{ws}/dashboards/from-template", headers=h,
        json={"template_id": "sales-overview", "data_source_id": ds, "mapping": {"date": "region", "category": "region", "value": "total_price"}},
    )
    assert bad.status_code == 422 and bad.json()["code"] == "dashboard_template_mapping_invalid"
    miss = client.post(
        f"{API}/workspaces/{ws}/dashboards/from-template", headers=h,
        json={"template_id": "sales-overview", "data_source_id": ds, "mapping": {}},
    )
    assert miss.json()["code"] == "dashboard_template_mapping_invalid"
    assert client.post(
        f"{API}/workspaces/{ws}/dashboards/from-template", headers=h,
        json={"template_id": "nope", "data_source_id": ds, "mapping": {}},
    ).status_code == 404


def test_save_and_reuse_a_template_and_its_quota(client, monkeypatch):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    r = client.post(f"{API}/workspaces/{ws}/dashboard-templates", headers=h, json={"name": "Sales kit", "dashboard_id": d["id"]})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert client.post(f"{API}/workspaces/{ws}/dashboard-templates", headers=h, json={"name": "Sales kit", "dashboard_id": d["id"]}).json()["code"] == "dashboard_template_name_taken"
    items = client.get(f"{API}/workspaces/{ws}/dashboard-templates", headers=h).json()["items"]
    assert any(t["id"] == tid and not t["builtin"] for t in items)
    again = client.post(
        f"{API}/workspaces/{ws}/dashboards/from-template", headers=h,
        json={"template_id": tid, "data_source_id": ds, "title": "Copy"},
    )
    assert again.status_code == 201 and again.json()["spec"]["panels"][0]["data_source_id"] == ds
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    monkeypatch.setattr(plans, "_workspace_limits", lambda db, w: ("evaluation", PlanLimits(max_dashboard_templates=1)))
    capped = client.post(f"{API}/workspaces/{ws}/dashboard-templates", headers=h, json={"name": "Second", "dashboard_id": d["id"]})
    assert capped.status_code == 402 and capped.json()["code"] == "dashboard_template_limit_reached"
    assert client.delete(f"{API}/workspaces/{ws}/dashboard-templates/{tid}", headers=h).status_code == 204
    assert client.delete(f"{API}/workspaces/{ws}/dashboard-templates/{tid}", headers=h).status_code == 404
    _vid, viewer = _user("viewer-tpl@example.com", ws, role="viewer")
    assert client.post(f"{API}/workspaces/{ws}/dashboard-templates", headers=viewer, json={"name": "x", "dashboard_id": d["id"]}).status_code == 403
    assert client.get(f"{API}/workspaces/{ws}/dashboard-templates", headers=viewer).status_code == 200


def test_schema_endpoint(client):
    h, _ws, _ds = _world_with_metrics(client)
    s = client.get(f"{API}/dashboard-schema", headers=h).json()
    assert "heatmap" in s["kinds"] and "stacked_area" in s["kinds"] and {t["id"] for t in s["themes"]} >= {"default", "ocean", "contrast"}
    assert "safe_div" in s["calc_functions"] and s["map_regions"] == ["world", "us"] and "png" in s["export_formats"]


# ------------------------------------------------------------------ comments and annotations


def test_comments_and_annotations_on_a_dashboard(client):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    url = f"{API}/dashboards/{d['id']}/comments"
    r = client.post(url, headers=h, json={"body": "Check the dip"})
    assert r.status_code == 201 and r.json()["anchor"] is None and r.json()["target_type"] == "dashboard"
    a = client.post(url, headers=h, json={"body": "Black Friday", "anchor": "panel:by-region@2025-11"})
    assert a.status_code == 201 and a.json()["anchor"] == "panel:by-region@2025-11"
    allc = client.get(url, headers=h).json()
    assert allc["total"] == 2
    only = client.get(url, headers=h, params={"anchor": "panel:by-region@2025-11"}).json()
    assert only["total"] == 1 and only["items"][0]["body"] == "Black Friday"
    for bad in ("by-region", "panel:Bad Id", "x" * 97):
        assert client.post(url, headers=h, json={"body": "x", "anchor": bad}).status_code in (400, 422)
    # an anchor only makes sense on a dashboard
    assert client.post(f"{API}/deployments/nope/comments", headers=h, json={"body": "x", "anchor": "panel:a"}).status_code in (404, 422)
    _vid, viewer = _user("viewer-c@example.com", ws, role="viewer")
    assert client.get(url, headers=viewer).status_code == 200
    assert client.post(url, headers=viewer, json={"body": "hi"}).status_code == 403


# ------------------------------------------------------------------ export and the public page


def test_png_and_pdf_export(client):
    h, ws, ds = _world_with_metrics(client)
    r = client.post(
        f"{API}/workspaces/{ws}/dashboards/from-template", headers=h,
        json={"template_id": "sales-overview", "data_source_id": ds, "mapping": {"date": "created_at", "category": "region", "value": "total_price"}},
    )
    d = r.json()
    png = client.post(f"{API}/dashboards/{d['id']}/export", headers=h, json={"format": "png", "lang": "es"})
    assert png.status_code == 200, png.text
    assert png.headers["content-type"] == "image/png" and png.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert 'filename="' in png.headers["content-disposition"] and png.headers["content-disposition"].endswith('.png"')
    from PIL import Image
    import io

    im = Image.open(io.BytesIO(png.content))
    assert im.width == 1200 and im.height > 400
    pdf = client.post(f"{API}/dashboards/{d['id']}/export", headers=h, json={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    assert client.post(f"{API}/dashboards/{d['id']}/export", headers=h, json={"format": "gif"}).status_code == 422


def test_export_quota_and_authz(client, monkeypatch):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    url = f"{API}/dashboards/{d['id']}/export"
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    monkeypatch.setattr(plans, "_workspace_limits", lambda db, w: ("evaluation", PlanLimits(max_dashboard_exports_per_day=1)))
    assert client.post(url, headers=h, json={"format": "png"}).status_code == 200
    capped = client.post(url, headers=h, json={"format": "png"})
    assert capped.status_code == 402 and capped.json()["code"] == "dashboard_export_limit_reached"
    usage = client.get(f"{API}/workspaces/{ws}/usage", headers=h)
    if usage.status_code == 200:
        item = next((i for i in usage.json().get("items", []) if i["key"] == "dashboard_exports"), None)
        assert item is None or (item["current"] == 1 and item["max"] == 1)
    _oid, outsider = _user("out-export@example.com")
    assert client.post(url, headers=outsider, json={"format": "png"}).status_code == 403
    assert client.post(url, json={"format": "png"}).status_code == 401


def test_export_failure_is_a_coded_error(client, monkeypatch):
    h, ws, ds = _world_with_metrics(client)
    d = _create(client, h, ws, spec_of(ds))
    from pycaret_server.dashboards import export

    class Boom:
        returncode = 1
        stdout = b""

    monkeypatch.setattr(export.subprocess, "run", lambda *a, **k: Boom())
    r = client.post(f"{API}/dashboards/{d['id']}/export", headers=h, json={"format": "png"})
    assert r.status_code == 422 and r.json()["code"] == "dashboard_export_failed"


def test_public_page_draws_new_kinds_themes_and_mobile(client):
    h, ws, ds = _world_with_metrics(client)
    plan = {"group_by": [{"column": "region"}], "aggregations": [SUM]}
    spec = doc(
        ds,
        [
            plan_panel(ds, "a", "area", plan),
            plan_panel(ds, "g", "gauge", {"aggregations": [SUM]}, gauge={"min": 0, "max": 2000}, format=[{"op": "gt", "value": 1, "tone": "good"}]),
            plan_panel(ds, "p", "pie", plan),
            plan_panel(ds, "f", "funnel", plan),
            plan_panel(ds, "h", "heatmap", {"group_by": [{"column": "region"}, {"column": "status"}], "aggregations": [SUM]}),
            plan_panel(ds, "m", "map", plan, mobile={"hide": True}),
            plan_panel(ds, "t", "table", plan, mobile={"order": 3}, format=[{"op": "gt", "value": 1, "tone": "warn", "column": "total"}]),
        ],
        theme={"palette": "ocean"},
    )
    d = _create(client, h, ws, spec)
    share = client.post(f"{API}/dashboards/{d['id']}/shares", headers=h, json={"expires_in_days": 7})
    assert share.status_code == 201, share.text
    token = share.json()["token"]
    page = client.get(f"/s/d/{token}")
    assert page.status_code == 200
    html = page.text
    assert html.count("<svg") >= 5 and "<script" not in html.lower() and "15803d" in html and "tone-warn" in html
    assert " mh" in html and " o3" in html and "0369a1" in html  # hidden on phones, ordered, themed
    snap = client.get(f"{API}/public/dashboards/{token}").json()["snapshot"]
    assert snap["theme"] == {"palette": "ocean"}
