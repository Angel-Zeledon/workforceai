"""Entity graph: the registry, ``entities.link``, lineage for every kind, global search, hand-made links."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401
from sqlalchemy import select

API = "/api/v1"


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _source(w: World, name: str = "orders") -> str:
    from pycaret_server.db import DataSource

    with _session() as s:
        ds = DataSource(
            workspace_id=w.ws, name=name, kind="postgres", config={"table": "t"}, created_by=w.ids["admin"]
        )
        s.add(ds)
        s.commit()
        return ds.id


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture
def private_world(client, monkeypatch) -> World:  # noqa: F811
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_PROJECT_DEFAULT_ROLE", "none")
    get_settings.cache_clear()
    return make_world(client)


# ------------------------------------------------------------------ registry


def test_registry_is_consistent():
    from pycaret_server.dataval import lineage
    from pycaret_server.entities import registry

    seen = set()
    for kind, spec in registry.REGISTRY.items():
        assert kind == spec.kind and kind not in seen
        seen.add(kind)
        assert len(kind) <= registry.KIND_MAX and registry.RELATION_RE.match(kind)
        assert spec.group in registry.GROUPS
        if spec.url:
            assert {p for p in ("ws", "id", "project", "parent") if "{" + p + "}" in spec.url}
        if spec.via:
            assert spec.via[1] in registry.REGISTRY
    assert set(registry.kind_ids()) <= set(lineage.KINDS)
    # the kinds the owner named are all there
    for kind in (
        "data_source", "dataset_version", "feature_view", "run", "registered_model", "deployment", "notebook",
        "workflow", "query", "dashboard", "report", "rag_index", "prompt", "agent",
    ):
        assert kind in registry.REGISTRY


def test_url_and_label_builders():
    from pycaret_server.entities import registry

    exp = registry.REGISTRY["experiment"]
    assert exp.url_for("w1", "e1", project_id="p1") == "/workspaces/w1/projects/p1/experiments/e1"
    assert exp.url_for("w1", "e1") is None  # the project is needed
    assert registry.REGISTRY["run"].url_for(None, "r1") == "/runs/r1"
    assert registry.REGISTRY["trial"].url_for("w", "t1", parent_id="r1") == "/runs/r1/trials/t1"
    view = registry.REGISTRY["feature_view"]
    assert view.label_for("abcdef123456", {"name": "clicks", "version": 3}) == "clicks v3"
    assert registry.REGISTRY["run"].label_for("abcdef123456", {}) == "run abcdef12"
    assert registry.REGISTRY["dataset_version"].label_for("x" * 8, {"name": None, "version": 4}) == "v4"


def test_missing_optional_package_is_unavailable_not_an_error():
    from pycaret_server.entities import registry

    spec = registry.EntityKind("ghost", "other", "no_such_module.models:Ghost", optional=True)
    assert spec.cls() is None and not spec.available
    assert registry.get("ghost") is None  # not registered unless asked


def test_search_scoring_order():
    from pycaret_server.entities.search import score

    order = [score("orders", t, "zz") for t in ("orders", "orders-eu", "eu orders", "backorders")]
    assert order == sorted(order, reverse=True)
    assert score("abc123", "", "abc123ffff") > score("abc123", "", "zzzz")


# ------------------------------------------------------------------ entities.link


def test_link_is_idempotent_and_infers_the_workspace(world: World):
    from pycaret_server.db import Lineage
    from pycaret_server.entities import link

    ds = _source(world)
    with _session() as db:
        a = link(db, ("data_source", ds), ("experiment", world.experiment), "feeds", meta={"n": 1})
        b = link(db, ("data_source", ds), ("experiment", world.experiment), "feeds", meta={"m": 2})
        assert a is b  # the second call finds the pending row
        db.commit()
        again = link(db, ("data_source", ds), ("experiment", world.experiment), "feeds")
        db.commit()
        rows = db.scalars(select(Lineage).where(Lineage.workspace_id == world.ws)).all()
        assert len(rows) == 1 and rows[0].id == again.id
        assert rows[0].metadata_json == {"n": 1, "m": 2}


def test_link_refuses_nonsense_with_coded_errors(world: World):
    from pycaret_server.entities import link
    from pycaret_server.errors import ApiError

    ds = _source(world)
    with _session() as db:
        for src, dst, rel, code in (
            (("bogus", ds), ("experiment", world.experiment), "feeds", "entity_kind_unknown"),
            (("data_source", ds), ("experiment", world.experiment), "Feeds It", "entity_link_invalid"),
            (("data_source", ds), ("data_source", ds), "feeds", "entity_link_invalid"),
            (("data_source", "x" * 40), ("experiment", world.experiment), "feeds", "entity_link_invalid"),
        ):
            with pytest.raises(ApiError) as exc:
                link(db, src, dst, rel)
            assert exc.value.code == code
        assert link(db, ("data_source", ds), ("data_source", ds), "feeds", strict=False) is None
        with pytest.raises(ApiError) as exc:
            link(db, ("data_source", ds), ("experiment", world.experiment), "feeds", workspace_id="other", verify=True)
        assert exc.value.code == "entity_not_found"
        with pytest.raises(ApiError) as exc:  # a kind without a table needs the workspace spelled out
            link(db, ("pipeline", "p1"), ("external_model_version", "e1"), "feeds")
        assert exc.value.code == "entity_link_invalid"


def test_unlink_and_links_of(world: World):
    from pycaret_server.entities import link, links_of, unlink

    ds = _source(world)
    with _session() as db:
        link(db, ("data_source", ds), ("experiment", world.experiment), "feeds")
        link(db, ("data_source", ds), ("experiment", world.experiment), "documents")
        db.commit()
        assert len(links_of(db, world.ws, ("experiment", world.experiment))) == 2
        assert unlink(db, ("data_source", ds), ("experiment", world.experiment), "feeds", workspace_id=world.ws) == 1
        db.commit()
        assert [r.relation for r in links_of(db, world.ws, ("data_source", ds))] == ["documents"]


# ------------------------------------------------------------------ lineage for every kind


def test_graph_names_pages_and_foreign_key_edges(world: World):
    from pycaret_server.db import Experiment

    ds = _source(world, "orders")
    with _session() as db:
        db.get(Experiment, world.experiment).data_source_id = ds
        db.commit()
    g = world.client.get(f"{API}/workspaces/{world.ws}/lineage/graph", headers=world.h("admin")).json()
    nodes = {(n["kind"], n["id"]): n for n in g["nodes"]}
    exp = nodes[("experiment", world.experiment)]
    assert exp["label"] == "E" and exp["group"] == "ml"
    assert exp["url"] == f"/workspaces/{world.ws}/projects/{world.project}/experiments/{world.experiment}"
    assert nodes[("data_source", ds)]["url"] == f"/workspaces/{world.ws}/datasets/{ds}"
    assert nodes[("run", world.run)]["url"] == f"/runs/{world.run}"
    assert any(
        e["relation"] == "used_by" and e["source"]["id"] == ds and e["target"]["id"] == world.experiment
        for e in g["edges"]
    )


def test_impact_counts_the_new_kinds(world: World):
    ds = _source(world)
    r = world.client.post(
        f"{API}/workspaces/{world.ws}/lineage/links",
        json={"source": {"kind": "data_source", "id": ds}, "target": {"kind": "experiment", "id": world.experiment},
              "relation": "feeds"},
        headers=world.h("admin"),
    )
    assert r.status_code == 201, r.text
    imp = world.client.get(
        f"{API}/workspaces/{world.ws}/lineage/impact",
        params={"node_kind": "data_source", "node_id": ds}, headers=world.h("admin"),
    ).json()
    s = imp["summary"]
    assert s["runs"] == 1
    for key in ("dashboards", "reports", "agents", "queries", "notebooks", "workflows", "features"):
        assert s[key] == 0


def test_stale_stored_edges_are_marked_not_leaked(world: World):
    from pycaret_server.entities import link

    with _session() as db:
        link(db, ("run", "does-not-exist"), ("data_source", "ghost"), "reads", workspace_id=world.ws)
        db.commit()
    g = world.client.get(f"{API}/workspaces/{world.ws}/lineage/graph", headers=world.h("admin")).json()
    ghost = next(n for n in g["nodes"] if n["id"] == "ghost")
    assert ghost["stale"] is True and ghost["url"] is None


def test_private_projects_are_masked_in_the_graph(private_world: World):
    w = private_world
    admin = w.client.get(f"{API}/workspaces/{w.ws}/lineage/graph", headers=w.h("admin")).json()
    assert any(n["id"] == w.experiment and n["label"] == "E" for n in admin["nodes"])
    for who in ("editor", "wsviewer"):  # no grant on the project
        g = w.client.get(f"{API}/workspaces/{w.ws}/lineage/graph", headers=w.h(who)).json()
        node = next(n for n in g["nodes"] if n["id"] == w.experiment)
        assert node["restricted"] is True and node["label"].startswith("experiment ") and node["url"] is None
    g = w.client.get(f"{API}/workspaces/{w.ws}/lineage/graph", headers=w.h("viewer")).json()
    assert next(n for n in g["nodes"] if n["id"] == w.experiment)["label"] == "E"


# ------------------------------------------------------------------ search


def _names(resp) -> set[tuple[str, str]]:
    return {(r["kind"], r["label"]) for r in resp.json()["results"]}


def test_search_finds_every_kind_by_name_and_ranks(world: World):
    c, h = world.client, world.h("admin")
    _source(world, "orders")
    _source(world, "orders-eu")
    _source(world, "backorders")
    pid = c.post(f"{API}/workspaces/{world.ws}/projects", json={"name": "Churn project"}, headers=h).json()["id"]
    c.post(f"{API}/projects/{pid}/experiments", json={"name": "churn-exp", "task": "classification", "target": "y"}, headers=h)
    r = c.get(f"{API}/workspaces/{world.ws}/search", params={"q": "orders"}, headers=h)
    assert r.status_code == 200, r.text
    labels = [x["label"] for x in r.json()["results"] if x["kind"] == "data_source"]
    assert labels == ["orders", "orders-eu", "backorders"]
    r = c.get(f"{API}/workspaces/{world.ws}/search", params={"q": "churn"}, headers=h)
    assert {("project", "Churn project"), ("experiment", "churn-exp")} <= _names(r)
    hit = next(x for x in r.json()["results"] if x["kind"] == "experiment")
    assert hit["url"].startswith(f"/workspaces/{world.ws}/projects/{pid}/experiments/") and hit["group"] == "ml"
    # a run is found by the start of its id
    r = c.get(f"{API}/workspaces/{world.ws}/search", params={"q": world.run[:8]}, headers=h)
    assert ("run", f"run {world.run[:8]}") in _names(r)
    assert next(x for x in r.json()["results"] if x["kind"] == "run")["url"] == f"/runs/{world.run}"


def test_search_filters_and_errors(world: World):
    c, h = world.client, world.h("admin")
    _source(world, "orders")
    base = f"{API}/workspaces/{world.ws}/search"
    assert c.get(base, params={"q": "o"}, headers=h).json()["too_short"] is True
    assert c.get(base, headers=h).json()["results"] == []
    only = c.get(base, params={"q": "orders", "kinds": "project"}, headers=h).json()
    assert only["results"] == []
    bad = c.get(base, params={"q": "orders", "kinds": "nope"}, headers=h)
    assert bad.status_code == 422 and bad.json()["code"] == "entity_kind_unknown"
    # wildcard characters are text, not patterns
    assert c.get(base, params={"q": "%%"}, headers=h).json()["results"] == []
    assert c.get(base, params={"q": "orders"}, headers=world.h("outsider")).status_code == 403
    assert c.get(base, params={"q": "orders"}).status_code == 401


def test_search_hides_private_projects(private_world: World):
    w = private_world
    _source(w, "churn-data")
    base = f"{API}/workspaces/{w.ws}/search"
    mine = w.client.get(base, params={"q": "E"}, headers=w.h("admin")).json()
    assert mine["too_short"] is True
    r = w.client.get(base, params={"q": w.experiment[:8]}, headers=w.h("editor"))
    assert not [x for x in r.json()["results"] if x["kind"] in ("experiment", "run")]
    # an experiment with a longer name, in the private project
    w.client.post(
        f"{API}/projects/{w.project}/experiments",
        json={"name": "secret-exp", "task": "classification", "target": "y"}, headers=w.h("admin"),
    )
    assert ("experiment", "secret-exp") in _names(w.client.get(base, params={"q": "secret"}, headers=w.h("viewer")))
    assert ("experiment", "secret-exp") not in _names(w.client.get(base, params={"q": "secret"}, headers=w.h("editor")))
    assert ("data_source", "churn-data") in _names(w.client.get(base, params={"q": "churn"}, headers=w.h("editor")))


def test_search_is_rate_limited(client, monkeypatch):  # noqa: F811
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SEARCH", "2")
    get_settings.cache_clear()
    w = make_world(client)
    url = f"{API}/workspaces/{w.ws}/search"
    codes = [client.get(url, params={"q": "orders"}, headers=w.h("admin")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# ------------------------------------------------------------------ entity pages, side panel, manual links


def test_entity_resolve_and_lineage_panel(world: World):
    c, h = world.client, world.h("admin")
    ds = _source(world, "orders")
    one = c.get(f"{API}/workspaces/{world.ws}/entities/data_source/{ds}", headers=h)
    assert one.status_code == 200 and one.json()["label"] == "orders"
    assert c.get(f"{API}/workspaces/{world.ws}/entities/bogus/{ds}", headers=h).json()["code"] == "entity_kind_unknown"
    missing = c.get(f"{API}/workspaces/{world.ws}/entities/data_source/nope", headers=h)
    assert missing.status_code == 404 and missing.json()["code"] == "entity_not_found"
    link = c.post(
        f"{API}/workspaces/{world.ws}/lineage/links",
        json={"source": {"kind": "data_source", "id": ds}, "target": {"kind": "experiment", "id": world.experiment},
              "relation": "feeds", "note": "weekly export"},
        headers=h,
    )
    assert link.status_code == 201, link.text
    panel = c.get(f"{API}/workspaces/{world.ws}/entities/data_source/{ds}/lineage", headers=h).json()
    assert panel["entity"]["label"] == "orders"
    assert [n["id"] for n in panel["downstream"]["experiment"]] == [world.experiment]
    assert panel["downstream"]["experiment"][0]["hops"] == 1
    assert [n["id"] for n in panel["downstream"]["run"]] == [world.run]
    assert panel["impact"]["runs"] == 1
    assert panel["links"][0]["manual"] is True and panel["links"][0]["direction"] == "down"
    up = c.get(f"{API}/workspaces/{world.ws}/entities/experiment/{world.experiment}/lineage", headers=h).json()
    assert [n["id"] for n in up["upstream"]["data_source"]] == [ds]
    # an entity nothing is linked to still answers, with empty lists
    lone = _source(world, "lonely")
    empty = c.get(f"{API}/workspaces/{world.ws}/entities/data_source/{lone}/lineage", headers=h).json()
    assert empty["upstream"] == {} and empty["downstream"] == {} and empty["links"] == []


def test_manual_links_are_checked_limited_and_removable(world: World, monkeypatch):
    from pycaret_server import entities
    from pycaret_server.entities import limits

    c, h = world.client, world.h("admin")
    ds, ds2 = _source(world, "a1"), _source(world, "a2")
    url = f"{API}/workspaces/{world.ws}/lineage/links"
    body = {"source": {"kind": "data_source", "id": ds}, "target": {"kind": "data_source", "id": ds2}, "relation": "feeds"}
    # unknown ids and read-only roles
    bad = c.post(url, json={**body, "target": {"kind": "data_source", "id": "nope"}}, headers=h)
    assert bad.status_code == 404 and bad.json()["code"] == "entity_not_found"
    assert c.post(url, json=body, headers=world.h("wsviewer")).status_code == 403
    assert c.post(url, json={**body, "relation": "Not Valid"}, headers=h).json()["code"] == "entity_link_invalid"
    made = c.post(url, json=body, headers=h)
    assert made.status_code == 201
    again = c.post(url, json=body, headers=h)
    assert again.json()["id"] == made.json()["id"]  # idempotent
    monkeypatch.setattr(limits, "cap", lambda db, ws: 1)
    full = c.post(url, json={**body, "relation": "documents"}, headers=h)
    assert full.status_code == 402 and full.json()["code"] == "entity_link_limit"
    assert c.post(url, json=body, headers=h).status_code == 201  # an existing link is not a new one
    # automatic edges are not removed by hand
    with _session() as db:
        auto = entities.link(db, ("data_source", ds2), ("data_source", ds), "audited", workspace_id=world.ws)
        db.commit()
        auto_id = auto.id
    nope = c.delete(f"{url}/{auto_id}", headers=h)
    assert nope.status_code == 409 and nope.json()["code"] == "entity_link_not_manual"
    assert c.delete(f"{url}/{made.json()['id']}", headers=h).status_code == 204
    assert c.delete(f"{url}/{made.json()['id']}", headers=h).json()["code"] == "entity_link_not_found"


def test_manual_links_show_in_the_usage_cap(world: World):
    from pycaret_server.entities import limits

    ds, ds2 = _source(world, "u1"), _source(world, "u2")
    world.client.post(
        f"{API}/workspaces/{world.ws}/lineage/links",
        json={"source": {"kind": "data_source", "id": ds}, "target": {"kind": "data_source", "id": ds2}, "relation": "feeds"},
        headers=world.h("admin"),
    )
    with _session() as db:
        assert limits.manual_link_count(db, world.ws) == 1


def test_kinds_endpoint_and_openapi_tag(world: World):
    r = world.client.get(f"{API}/workspaces/{world.ws}/entities/kinds", headers=world.h("admin")).json()
    by = {k["kind"]: k for k in r["kinds"]}
    assert by["data_source"]["searchable"] and by["run"]["searchable"] and not by["pipeline"]["has_page"]
    from pycaret_server.openapi import TAGS

    assert "entity-graph" in {t["name"] for t in TAGS}


def test_plan_limits_carry_the_cap():
    from pycaret_server.api.billing import PlanLimitsRead
    from pycaret_server.config import PlanLimits

    assert "max_manual_links" in PlanLimits.model_fields and "max_manual_links" in PlanLimitsRead.model_fields
