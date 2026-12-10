"""Responsible AI routes on a really trained model: overview, explain, PDP, importance, errors, counterfactuals, scorecard."""

from __future__ import annotations

import pytest
from _monitor_kit import make_deployment, train
from _project_world import World, client  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return train(client)


def _url(w: World, tail: str = "") -> str:
    return f"/api/v1/runs/{w.run}/trials/{w.trial}/rai{tail}"


def _wi(w: World, tail: str) -> str:
    return f"/api/v1/runs/{w.run}/trials/{w.trial}/whatif{tail}"


def _post(w: World, tail: str, body: dict, who: str = "admin"):
    return w.client.post(_url(w, tail), json=body, headers=w.h(who))


def _declined_row(w: World) -> dict:
    ov = w.client.get(_url(w), headers=w.h("admin")).json()
    row = dict(ov["samples"][0]["values"])
    row.update(income=30.0, debt=30.0)
    return row


def _additive(e: dict, tol: float = 1e-6) -> None:
    total = e["base_value"] + sum(c["contribution"] for c in e["contributions"])
    assert abs(total - e["value"]) < tol, (total, e["value"])


def _code(r, status: int = 422) -> str:
    assert r.status_code == status, (r.status_code, r.text)
    return r.json()["code"]


def test_overview(world: World) -> None:
    r = world.client.get(_url(world), headers=world.h("admin"))
    assert r.status_code == 200, r.text
    ov = r.json()
    assert ov["task"] == "classification" and ov["target"] == "y" and ov["classes"] == ["no", "yes"]
    assert ov["holdout_rows"] > 0 and 0 < len(ov["samples"]) <= 20 and "values" in ov["samples"][0]
    by = {f["name"]: f for f in ov["features"]}
    assert set(by) == {"income", "debt", "age", "region"}
    assert by["age"]["blocked"] == "protected" and by["age"]["changeable"] is False
    assert by["income"]["changeable"] is True and by["income"]["kind"] == "number"
    assert by["income"]["min"] < by["income"]["max"]
    assert by["region"]["kind"] == "choice" and sorted(by["region"]["choices"]) == ["north", "south"]
    target = ov["data_balance"]["target"]
    assert target["kind"] == "classes" and target["positive_class"] == "yes"
    assert {c["value"] for c in target["classes"]} == {"no", "yes"}
    assert sum(c["share"] for c in target["classes"]) == pytest.approx(1.0, abs=1e-4)
    cols = {c["column"]: c for c in ov["data_balance"]["columns"]}
    assert cols["age"]["protected_like"] is True and "region" in cols
    assert ov["fairness"]["status"] == "not_assessed" and ov["fairness"]["attributes"] == []
    assert ov["uplift"]["available"] is False and ov["uplift"]["columns"] == []
    assert ov["monitoring"] == [] and "stored_importance" in ov
    # Members read it, strangers do not.
    for who in ("viewer", "wsviewer", "editor"):
        assert world.client.get(_url(world), headers=world.h(who)).status_code == 200, who
    assert world.client.get(_url(world), headers=world.h("outsider")).status_code in (403, 404)
    assert world.client.get(_url(world)).status_code == 401


def test_overview_lists_the_deployments_of_the_model(world: World) -> None:
    dep = make_deployment(world, "rai-dep")
    ov = world.client.get(_url(world), headers=world.h("admin")).json()
    (snap,) = ov["monitoring"]
    assert snap["deployment_id"] == dep and snap["endpoint_slug"] == "rai-dep"
    assert snap["window"] is None and snap["open_alerts"] == []


def test_explain_holdout_rows_and_given_rows(world: World) -> None:
    r = _post(world, "/explain", {"sample_indexes": [0, 1, 2], "method": "kernel"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["task"] == "classification" and body["classes"] == ["no", "yes"]
    assert len(body["explanations"]) == 3
    for e in body["explanations"]:
        assert e["method"] == "kernel" and e["class"] in ("no", "yes")
        assert set(e["row"]) == {"income", "debt", "age", "region"}
        assert sorted(x["feature"] for x in e["contributions"]) == ["age", "debt", "income", "region"]
        _additive(e)
    row = _declined_row(world)
    r = _post(world, "/explain", {"rows": [row, row], "class": "yes", "method": "kernel", "top": 2})
    assert r.status_code == 200, r.text
    for e in r.json()["explanations"]:
        assert e["class"] == "yes" and e["row"]["income"] == 30.0
        assert len(e["contributions"]) == 3 and e["contributions"][-1]["feature"] == "(other)"
        _additive(e)
        assert e["value"] < 0.5  # a declined row
    # The same row twice gives the same answer (seeded).
    a, b = r.json()["explanations"]
    assert a["contributions"] == b["contributions"]
    perm = _post(world, "/explain", {"rows": [row], "method": "permutation"}).json()["explanations"][0]
    assert perm["method"] == "permutation" and abs(perm["additivity_gap"]) < 0.2


def test_explain_refuses_bad_requests(world: World) -> None:
    row = _declined_row(world)
    assert _code(_post(world, "/explain", {"rows": [row], "class": "maybe"})) == "explain_bad_class"
    assert _code(_post(world, "/explain", {"rows": [row], "method": "magic"})) == "explain_bad_method"
    assert _code(_post(world, "/explain", {"rows": [row] * 11})) == "explain_too_many_rows"
    assert _code(_post(world, "/explain", {"rows": []})) == "explain_too_many_rows"
    assert _code(_post(world, "/explain", {"sample_indexes": list(range(11))})) == "explain_too_many_rows"
    assert _code(_post(world, "/explain", {"sample_indexes": [10**6]})) == "explain_too_many_rows"
    assert _code(_post(world, "/explain", {"sample_indexes": [True]})) == "explain_too_many_rows"
    assert _code(_post(world, "/explain", {"rows": [{"ghost": 1}]})) == "whatif_unknown_feature"
    assert _code(_post(world, "/explain", {"rows": [{"income": "lots"}]})) == "whatif_bad_value"
    from pycaret_server.config import get_settings

    get_settings().explain_max_rows = 2
    assert _code(_post(world, "/explain", {"sample_indexes": [0, 1, 2]})) == "explain_too_many_rows"
    assert _post(world, "/explain", {"sample_indexes": [0, 1]}).status_code == 200


def test_pdp_and_ice(world: World) -> None:
    r = _post(world, "/pdp", {"feature": "income", "grid_points": 8, "ice_rows": 5})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["feature"] == "income" and p["kind"] == "number" and p["class"] == "yes"
    assert len(p["grid"]) == len(p["pdp"]) == 8 and p["grid"] == sorted(p["grid"])
    assert len(p["ice"]) == p["ice_rows"] == 5 and all(len(line) == 8 for line in p["ice"])
    assert p["centered"] is False and p["rows"] > 0
    assert p["pdp"][-1] > p["pdp"][0]  # more income, more "yes"
    cen = _post(world, "/pdp", {"feature": "income", "grid_points": 6, "ice_rows": 4, "centered": True}).json()
    assert cen["centered"] is True and all(line[0] == 0.0 for line in cen["ice"])
    no = _post(world, "/pdp", {"feature": "income", "class": "no", "grid_points": 6}).json()
    assert no["class"] == "no" and no["pdp"][-1] < no["pdp"][0]
    reg = _post(world, "/pdp", {"feature": "region", "ice_rows": 0}).json()
    assert reg["kind"] == "choice" and sorted(reg["grid"]) == ["north", "south"]
    assert len(reg["pdp"]) == 2 and reg["ice"] == []

    two = _post(world, "/pdp", {"feature": "income", "feature2": "debt", "grid_points": 4})
    assert two.status_code == 200, two.text
    t = two.json()
    assert t["feature"] == "income" and t["feature2"] == "debt"
    assert len(t["grid"]) == 4 and len(t["grid2"]) == 4
    assert len(t["values"]) == 4 and all(len(row) == 4 for row in t["values"])
    assert t["values"][-1][0] > t["values"][0][-1]  # rich and indebted-free vs poor and indebted


def test_pdp_refuses_bad_requests(world: World) -> None:
    def code(body):
        return _code(_post(world, "/pdp", body))

    assert code({"feature": "income", "feature2": "income"}) == "explain_same_feature"
    assert code({"feature": "ghost"}) == "explain_unknown_feature"
    assert code({}) == "explain_unknown_feature"
    assert code({"feature": "income", "feature2": "ghost"}) == "explain_unknown_feature"
    assert code({"feature": "income", "class": "maybe"}) == "explain_bad_class"
    for bad in (1, 41, "x", True, 2.5):
        assert code({"feature": "income", "grid_points": bad}) == "rai_bad_parameter", bad
    assert code({"feature": "income", "ice_rows": 51}) == "rai_bad_parameter"
    assert code({"feature": "income", "feature2": "debt", "grid_points": 13}) == "rai_bad_parameter"


def test_importance_is_sorted_and_shares_add_up(world: World) -> None:
    c, h = world.client, world.h("admin")
    r = c.get(_url(world, "/importance"), headers=h)
    assert r.status_code == 200, r.text
    imp = r.json()
    feats = imp["features"]
    assert imp["class"] == "yes" and imp["rows"] > 0
    assert sorted(f["feature"] for f in feats) == ["age", "debt", "income", "region"]
    vals = [f["mean_abs"] for f in feats]
    assert vals == sorted(vals, reverse=True)
    assert sum(f["share"] for f in feats) == pytest.approx(1.0, abs=1e-4)
    assert {feats[0]["feature"], feats[1]["feature"]} == {"income", "debt"}
    assert c.get(_url(world, "/importance"), headers=h).json() == imp  # cached
    no = c.get(_url(world, "/importance?class=no"), headers=h).json()
    assert no["class"] == "no"
    perm = c.get(_url(world, "/importance?method=permutation"), headers=h).json()
    assert perm["method"] == "permutation"
    assert c.get(_url(world, "/importance?method=bogus"), headers=h).status_code == 422
    assert _code(c.get(_url(world, "/importance?class=maybe"), headers=h)) == "explain_bad_class"


def test_error_analysis(world: World) -> None:
    r = _post(world, "/error-analysis", {"heat_x": "income", "heat_y": "region"})
    assert r.status_code == 200, r.text
    ea = r.json()
    assert ea["task"] == "classification" and ea["rows"] >= 20
    assert ea["error_definition"] == {"kind": "misclassified"}
    assert ea["error_rate"] == pytest.approx(ea["errors"] / ea["rows"], abs=1e-5)
    assert sorted(ea["features"]) == ["age", "debt", "income", "region"]
    if 0 < ea["errors"] < ea["rows"]:
        assert ea["nodes"] and ea["cohorts"]
        root = ea["nodes"][0]
        assert root["id"] == 0 and root["parent"] is None and root["depth"] == 0
        assert root["condition"] is None and root["n"] == ea["rows"]
        rates = [x["error_rate"] for x in ea["cohorts"]]
        assert rates == sorted(rates, reverse=True)
        assert all(x["conditions"] and x["n"] > 0 for x in ea["cohorts"])
        assert sum(x["n"] for x in ea["cohorts"]) == ea["rows"]
    heat = ea["heatmap"]
    assert heat["x"] == "income" and heat["y"] == "region"
    assert 1 <= len(heat["x_bins"]) <= 9 and set(heat["y_bins"]) <= {"north", "south", "(other)", "(missing)"}
    assert len(heat["cells"]) == len(heat["x_bins"]) * len(heat["y_bins"])
    assert sum(cell["n"] for cell in heat["cells"]) == ea["rows"]
    one = _post(world, "/error-analysis", {"heat_x": "debt"}).json()["heatmap"]
    assert one["y_bins"] == ["(all)"] and one["y"] is None
    plain = _post(world, "/error-analysis", {"max_depth": 1, "features": ["income", "debt"]}).json()
    assert "heatmap" not in plain and plain["features"] == ["income", "debt"]
    assert len(plain["cohorts"]) <= 2


def test_error_analysis_refuses_bad_requests(world: World) -> None:
    def code(body):
        return _code(_post(world, "/error-analysis", body))

    assert code({"max_depth": 9}) == "rai_bad_parameter"
    assert code({"max_depth": 0}) == "rai_bad_parameter"
    assert code({"max_depth": "3"}) == "rai_bad_parameter"
    assert code({"features": "income"}) == "rai_bad_parameter"
    assert code({"error_threshold": -1}) == "rai_bad_parameter"
    assert code({"min_leaf_rows": 2}) == "rai_bad_parameter"
    assert code({"features": ["ghost"]}) == "explain_unknown_feature"
    assert code({"heat_x": "ghost"}) == "explain_unknown_feature"


def test_counterfactuals_respect_the_constraints(world: World) -> None:
    row = _declined_row(world)
    goal = {"class": "yes"}
    r = _post(world, "/counterfactuals", {"row": row, "goal": goal})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["already"] is False and res["current_prediction"] == "no" and res["found"] is True
    assert "age" in res["immutable"] and "age" not in res["changeable"]
    assert 1 <= len(res["counterfactuals"]) <= 3
    for cf in res["counterfactuals"]:
        assert cf["prediction"] == "yes" and cf["n_changes"] == len(cf["changes"]) <= 3
        assert "age" not in {ch["feature"] for ch in cf["changes"]}
        assert cf["text"]["en"] and cf["text"]["es"]
        assert all(ch["from"] != ch["to"] for ch in cf["changes"])
    costs = [cf["cost"] for cf in res["counterfactuals"]]
    assert costs == sorted(costs)

    imm = _post(world, "/counterfactuals", {"row": row, "goal": goal, "immutable": ["debt", "region"]}).json()
    assert imm["found"] is True and {"debt", "region", "age"} <= set(imm["immutable"])
    for cf in imm["counterfactuals"]:
        assert {ch["feature"] for ch in cf["changes"]} == {"income"}

    rng = _post(
        world, "/counterfactuals", {"row": row, "goal": goal, "ranges": {"income": {"min": 0, "max": 60}}}
    ).json()
    assert rng["found"] is True
    for cf in rng["counterfactuals"]:
        for ch in cf["changes"]:
            assert ch["feature"] != "age"
            if ch["feature"] == "income":
                assert 0 <= ch["to"] <= 60
    # Allowing a range on a protected input does not make it changeable.
    prot = _post(
        world, "/counterfactuals", {"row": row, "goal": goal, "ranges": {"age": {"min": 20, "max": 30}}}
    ).json()
    assert all("age" not in {ch["feature"] for ch in cf["changes"]} for cf in prot["counterfactuals"])

    yes_row = dict(row, income=90.0, debt=5.0)
    done = _post(world, "/counterfactuals", {"row": yes_row, "goal": goal}).json()
    assert done["already"] is True and done["found"] is False and done["counterfactuals"] == []


def test_counterfactuals_refuse_bad_requests(world: World) -> None:
    row = _declined_row(world)
    goal = {"class": "yes"}

    def code(**kw):
        return _code(_post(world, "/counterfactuals", {"row": row, "goal": goal, **kw}))

    assert code(ranges={"income": {"min": 50, "max": 10}}) == "cf_bad_range"
    assert code(ranges={"income": "x"}) == "cf_bad_range"
    assert code(ranges={"region": {"choices": []}}) == "cf_bad_range"
    assert code(ranges=["income"]) == "cf_bad_constraints"
    assert code(immutable="debt") == "cf_bad_constraints"
    assert code(immutable=["ghost"]) == "explain_unknown_feature"
    assert code(ranges={"ghost": {"min": 1}}) == "explain_unknown_feature"
    assert code(max_changes=9) == "rai_bad_parameter"
    assert code(count=0) == "rai_bad_parameter"
    assert code(goal={"class": "maybe"}) == "whatif_bad_goal"
    assert _code(_post(world, "/counterfactuals", {"row": "x", "goal": goal})) == "whatif_row_too_large"


def test_whatif_explain_and_counterfactuals_on_trial_and_deployment(world: World) -> None:
    c = world.client
    row = _declined_row(world)
    r = c.post(_wi(world, "/explain"), json={"row": row, "method": "kernel"}, headers=world.h("viewer"))
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["task"] == "classification" and e["class"] == "no" and e["index"] == 0
    _additive(e)
    r = c.post(_wi(world, "/explain"), json={"row": row, "class": "yes"}, headers=world.h("admin"))
    assert r.json()["class"] == "yes"
    assert c.post(_wi(world, "/explain"), json={"row": row}, headers=world.h("outsider")).status_code in (403, 404)
    assert _code(c.post(_wi(world, "/explain"), json={"row": row, "class": "x"}, headers=world.h("admin"))) == "explain_bad_class"

    body = {"row": row, "goal": {"class": "yes"}}
    cf = c.post(_wi(world, "/counterfactuals"), json=body, headers=world.h("viewer"))
    assert cf.status_code == 200, cf.text
    assert cf.json()["found"] is True and cf.json()["counterfactuals"][0]["prediction"] == "yes"

    dep = make_deployment(world, "rai-dep")
    base = f"/api/v1/deployments/{dep}/whatif"
    r = c.post(base + "/explain", json={"row": row, "method": "kernel"}, headers=world.h("viewer"))
    assert r.status_code == 200, r.text
    assert r.json()["class"] == "no" and r.json()["task"] == "classification"
    _additive(r.json())
    r = c.post(base + "/counterfactuals", json=body, headers=world.h("viewer"))
    assert r.status_code == 200 and r.json()["found"] is True
    assert all("age" not in {ch["feature"] for ch in x["changes"]} for x in r.json()["counterfactuals"])
    assert c.post(base + "/explain", json={"row": row}, headers=world.h("outsider")).status_code in (403, 404)
    assert c.post(base + "/counterfactuals", json=body, headers=world.h("outsider")).status_code in (403, 404)
    assert c.post(base + "/explain", json={"row": row}).status_code == 401


def test_scorecard_json(world: World) -> None:
    r = world.client.get(_url(world, "/scorecard.json"), headers=world.h("viewer"))
    assert r.status_code == 200, r.text
    sc = r.json()
    assert sc["schema"] == "mymlflow.rai.scorecard" and sc["schema_version"] == 1
    assert sc["model"]["trial_id"] == world.trial and sc["model"]["run_id"] == world.run
    assert sc["model"]["task"] == "classification" and sc["model"]["target"] == "y"
    perf = sc["performance"]
    assert perf["rows"] > 0 and perf["positive_class"] == "yes"
    assert 0.5 < perf["metrics"]["accuracy"] <= 1.0 and perf["metrics"]["auc"] is not None
    assert sc["fairness"]["status"] == "not_assessed"
    assert "fairness" in sc["not_assessed"] and "monitoring" in sc["not_assessed"]
    assert "explanations" not in sc["not_assessed"]
    assert len(sc["explanations"]["features"]) == 4
    assert "nodes" not in sc["error_analysis"] and len(sc["error_analysis"].get("cohorts", [])) <= 5
    assert sc["data_balance"]["target"]["kind"] == "classes"
    assert sc["monitoring"] == [] and sc["treatment_effect"]["available"] is False


def test_scorecard_pdf(world: World) -> None:
    c, h = world.client, world.h("admin")
    for lang in ("en", "es"):
        r = c.get(_url(world, f"/scorecard.pdf?lang={lang}"), headers=h)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("application/pdf")
        assert r.content[:4] == b"%PDF" and len(r.content) > 1000
        assert f"lr_rai_scorecard_{lang}.pdf" in r.headers["content-disposition"]
    default = c.get(_url(world, "/scorecard.pdf"), headers=h)
    assert default.status_code == 200 and "_es.pdf" in default.headers["content-disposition"]
    assert c.get(_url(world, "/scorecard.pdf?lang=fr"), headers=h).status_code == 422


def test_strangers_are_refused_everywhere(world: World) -> None:
    c = world.client
    row = _declined_row(world)
    calls = [
        ("get", _url(world), None),
        ("post", _url(world, "/explain"), {"rows": [row]}),
        ("post", _url(world, "/pdp"), {"feature": "income"}),
        ("get", _url(world, "/importance"), None),
        ("post", _url(world, "/error-analysis"), {}),
        ("post", _url(world, "/counterfactuals"), {"row": row, "goal": {"class": "yes"}}),
        ("get", _url(world, "/scorecard.json"), None),
        ("get", _url(world, "/scorecard.pdf?lang=en"), None),
    ]
    for method, url, body in calls:
        kw = {"json": body} if body is not None else {}
        out = getattr(c, method)(url, headers=world.h("outsider"), **kw)
        assert out.status_code in (403, 404), (url, out.status_code)
        anon = getattr(c, method)(url, **kw)
        assert anon.status_code == 401, (url, anon.status_code)


def test_rate_limit_per_user_and_overview_is_free(world: World) -> None:
    from pycaret_server.config import get_settings

    s = get_settings()
    assert s.rate_limit_rai_demo < 20
    s.rate_limit_rai = 1
    c = world.client
    body = {"feature": "income", "grid_points": 4}
    assert _post(world, "/pdp", body).status_code == 200
    assert _post(world, "/pdp", body).status_code == 429
    assert c.get(_url(world, "/importance"), headers=world.h("admin")).status_code == 429
    assert _post(world, "/pdp", body, "viewer").status_code == 200
    for _ in range(3):  # the overview is not rate limited
        assert c.get(_url(world), headers=world.h("admin")).status_code == 200


def test_regression_model(client) -> None:  # noqa: F811
    w = train(client, "regression")
    c, h = w.client, w.h("admin")
    ov = c.get(_url(w), headers=h)
    assert ov.status_code == 200, ov.text
    ov = ov.json()
    assert ov["task"] == "regression" and not ov["classes"]
    assert ov["data_balance"]["target"]["kind"] == "number"
    row = dict(ov["samples"][0]["values"])
    r = _post(w, "/explain", {"rows": [row], "method": "kernel"})
    assert r.status_code == 200, r.text
    e = r.json()["explanations"][0]
    assert e["class"] is None
    _additive(e)
    pdp = _post(w, "/pdp", {"feature": "income", "grid_points": 5}).json()
    assert pdp["class"] is None and pdp["pdp"][-1] > pdp["pdp"][0]
    ea = _post(w, "/error-analysis", {}).json()
    assert ea["error_definition"]["kind"] == "abs_error_above" and ea["error_definition"]["source"] == "p75"
    given = _post(w, "/error-analysis", {"error_threshold": 1000}).json()
    assert given["error_definition"]["source"] == "given" and given["errors"] == 0
    sc = c.get(_url(w, "/scorecard.json"), headers=h).json()
    assert sc["model"]["task"] == "regression"
    assert sc["performance"]["metrics"]["mae"] is not None and "accuracy" not in sc["performance"]["metrics"]
    pdf = c.get(_url(w, "/scorecard.pdf?lang=en"), headers=h)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
