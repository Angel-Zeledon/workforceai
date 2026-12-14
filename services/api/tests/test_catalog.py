"""Trusted-data catalog: column index, notes, certification, sensitivity, glossary, search, usage."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401
from sqlalchemy import select

API = "/api/v1"
COLS = [
    {"name": "customer_id", "dtype": "int"},
    {"name": "email", "dtype": "str"},
    {"name": "amount", "dtype": "float"},
]


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _source(w: World, name: str = "orders", cols=None, sample=None) -> str:
    from pycaret_server.db import Dataset, DataSource

    with _session() as s:
        ds = DataSource(workspace_id=w.ws, name=name, kind="postgres", config={"table": "t"}, created_by=w.ids["admin"])
        s.add(ds)
        s.flush()
        s.add(
            Dataset(
                workspace_id=w.ws, data_source_id=ds.id, version=1, created_by=w.ids["admin"],
                schema_json={"columns": cols if cols is not None else COLS, "sample_rows": sample or []},
            )
        )
        s.commit()
        return ds.id


def _version(w: World, ds: str, version: int, cols, status: str = "active") -> None:
    from pycaret_server.db import Dataset

    with _session() as s:
        s.add(
            Dataset(
                workspace_id=w.ws, data_source_id=ds, version=version, created_by=w.ids["admin"], status=status,
                schema_json={"columns": cols},
            )
        )
        s.commit()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def get(w: World, who: str, path: str, **params):
    return w.client.get(f"{API}{path}", headers=w.h(who), params=params or None)


def put(w: World, who: str, path: str, body):
    return w.client.put(f"{API}{path}", headers=w.h(who), json=body)


def post(w: World, who: str, path: str, body=None):
    return w.client.post(f"{API}{path}", headers=w.h(who), json=body if body is not None else {})


def describe(w: World, ds: str, who: str = "admin", **body):
    body = {"description": "One row per order.", "owner_id": w.ids["editor"], **body}
    r = put(w, who, f"/data-sources/{ds}/catalog", body)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ column index


def test_columns_follow_the_newest_active_version(world: World):
    from pycaret_server.catalog.models import CatalogColumn

    ds = _source(world)
    with _session() as s:
        rows = {c.name: c for c in s.scalars(select(CatalogColumn).where(CatalogColumn.data_source_id == ds))}
        assert set(rows) == {"customer_id", "email", "amount"}
        assert rows["email"].asset_name == "orders" and rows["email"].present and rows["email"].dtype == "str"
    _version(world, ds, 2, [{"name": "customer_id", "dtype": "int"}, {"name": "country", "dtype": "str"}])
    with _session() as s:
        rows = {c.name: c for c in s.scalars(select(CatalogColumn).where(CatalogColumn.data_source_id == ds))}
        assert rows["country"].present and not rows["email"].present and not rows["amount"].present
    # a held version waits for a person: it does not rewrite the index
    _version(world, ds, 3, [{"name": "only_in_held", "dtype": "int"}], status="held")
    with _session() as s:
        assert s.scalar(select(CatalogColumn).where(CatalogColumn.name == "only_in_held")) is None


def test_old_datasets_are_indexed_lazily_and_renames_follow(world: World):
    from pycaret_server.catalog.models import CatalogColumn
    from pycaret_server.db import DataSource

    ds = _source(world)
    with _session() as s:
        for c in s.scalars(select(CatalogColumn)):
            s.delete(c)  # as if the dataset predated the catalog
        s.commit()
    r = get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false")
    assert r.status_code == 200
    assert [c["name"] for c in r.json()["columns_list"]] == ["customer_id", "email", "amount"]
    with _session() as s:
        s.get(DataSource, ds).name = "orders_v2"
        s.commit()
    names = {c["id"]: c for c in get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()["columns_list"]}
    assert names
    with _session() as s:
        assert {c.asset_name for c in s.scalars(select(CatalogColumn))} == {"orders_v2"}


# ------------------------------------------------------------------ notes


def test_describe_a_dataset_and_validate_it(world: World):
    ds = _source(world)
    body = describe(world, ds, tags=["Finance", " finance ", "daily load"], steward_id=world.ids["wsadmin"])
    assert body["tags"] == ["finance", "daily load"]
    assert body["owner"]["id"] == world.ids["editor"] and body["steward"]["id"] == world.ids["wsadmin"]
    assert body["description"] == "One row per order." and body["certification"] == "none"
    bad = put(world, "admin", f"/data-sources/{ds}/catalog", {"tags": ["bad;tag"]})
    assert bad.status_code == 422 and bad.json()["code"] == "catalog_tags_invalid"
    stranger = put(world, "admin", f"/data-sources/{ds}/catalog", {"owner_id": world.ids["outsider"]})
    assert stranger.status_code == 422 and stranger.json()["code"] == "catalog_person_invalid"
    long = put(world, "admin", f"/data-sources/{ds}/catalog", {"description": "x" * 4001})
    assert long.status_code == 422
    assert put(world, "wsviewer", f"/data-sources/{ds}/catalog", {"tags": ["x"]}).status_code == 403
    assert get(world, "outsider", f"/data-sources/{ds}/catalog").status_code == 403
    assert get(world, "wsviewer", f"/data-sources/{ds}/catalog").status_code == 200
    assert get(world, "admin", "/data-sources/nope/catalog").json()["code"] == "data_source_not_found"


def test_column_notes_and_sensitivity(world: World):
    ds = _source(world)
    r = put(world, "editor", f"/data-sources/{ds}/catalog/columns/email", {"description": " Billing email ", "sensitivity": "pii", "tags": ["contact"]})
    assert r.status_code == 200, r.text
    assert r.json()["description"] == "Billing email" and r.json()["sensitivity"] == "pii" and r.json()["sensitivity_source"] == "manual"
    assert put(world, "editor", f"/data-sources/{ds}/catalog/columns/email", {"sensitivity": "secret"}).json()["code"] == "catalog_sensitivity_invalid"
    assert put(world, "editor", f"/data-sources/{ds}/catalog/columns/nope", {"description": "x"}).json()["code"] == "catalog_column_not_found"
    cleared = put(world, "editor", f"/data-sources/{ds}/catalog/columns/email", {"sensitivity": None}).json()
    assert cleared["sensitivity"] is None and cleared["description"] == "Billing email"
    detail = get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()
    assert detail["columns_documented"] == 1 and detail["columns"] == 3


# ------------------------------------------------------------------ certification


def test_certification_needs_requirements_and_the_right_person(world: World):
    ds = _source(world)
    other = _source(world, "orders_old")
    first = post(world, "admin", f"/data-sources/{ds}/catalog/certify", {"note": "ok"})
    assert first.status_code == 409 and first.json()["code"] == "catalog_certify_requirements"
    assert set(first.json()["params"]["missing"]) == {"description", "owner"}
    describe(world, ds)  # editor becomes the owner
    # a member who neither owns nor administers cannot vouch for it
    assert post(world, "owner", f"/data-sources/{ds}/catalog/certify").json()["code"] == "catalog_certify_forbidden"
    ok = post(world, "editor", f"/data-sources/{ds}/catalog/certify", {"note": "Reviewed with finance"})
    assert ok.status_code == 200, ok.text
    cert = ok.json()["certification_detail"]
    assert ok.json()["certification"] == "certified" and cert["note"] == "Reviewed with finance" and cert["certified_by"]["id"] == world.ids["editor"]
    assert ok.json()["can_certify"] is True
    deprecated = post(world, "wsadmin", f"/data-sources/{ds}/catalog/deprecate", {"note": "Use the new table", "replaced_by_id": other})
    assert deprecated.status_code == 200 and deprecated.json()["certification"] == "deprecated"
    assert deprecated.json()["certification_detail"]["replaced_by"] == {"id": other, "name": "orders_old"}
    assert post(world, "admin", f"/data-sources/{ds}/catalog/deprecate", {"replaced_by_id": ds}).json()["code"] == "catalog_replacement_invalid"
    assert post(world, "admin", f"/data-sources/{ds}/catalog/deprecate", {"replaced_by_id": "nope"}).json()["code"] == "catalog_replacement_invalid"
    back = post(world, "admin", f"/data-sources/{ds}/catalog/uncertify")
    assert back.json()["certification"] == "none" and back.json()["certification_detail"]["replaced_by"] is None


# ------------------------------------------------------------------ sensitivity suggestions


def test_name_and_value_rules_in_english_and_spanish():
    from pycaret_server.catalog import sensitivity

    cols = [{"name": n} for n in (
        "Email", "customerEmail", "correo_cliente", "telefono", "diagnóstico", "password_hash", "api_key", "iban",
        "birth_date", "nombre", "product_name", "order_total", "contact", "card_no", "dni",
    )]
    got = {s["column"]: s["sensitivity"] for s in sensitivity.suggest(cols)}
    assert got["Email"] == got["customerEmail"] == got["correo_cliente"] == got["telefono"] == "pii"
    assert got["diagnóstico"] == "phi" and got["password_hash"] == got["api_key"] == "credential"
    assert got["iban"] == got["card_no"] == "financial" and got["birth_date"] == got["dni"] == got["nombre"] == "pii"
    assert "product_name" not in got and "order_total" not in got
    rows = [{"contact": "ana@example.com"}, {"contact": "bo@example.org"}]
    values = sensitivity.suggest([{"name": "contact"}], rows)
    assert values == [{"column": "contact", "sensitivity": "pii", "source": "rule", "rule": "email", "basis": "value"}]
    card = sensitivity.suggest([{"name": "ref"}], [["4111 1111 1111 1111"], ["5500005555555559"]])
    assert card and card[0]["sensitivity"] == "financial"
    assert sensitivity.suggest([{"name": "ref"}], [["1234 5678 9012 3456"], ["x"]]) == []  # not Luhn-valid


def test_llm_output_is_cleaned_to_real_columns_and_known_classes():
    from pycaret_server.catalog import sensitivity
    from pycaret_server.llm.schemas import LLMAdvice

    advice = LLMAdvice(
        suggested_config_json={"columns": [
            {"name": "email", "sensitivity": "PII", "reason": "contact"},
            {"name": "ghost", "sensitivity": "pii"},
            {"name": "amount", "sensitivity": "top-secret"},
            {"name": "email", "sensitivity": "financial"},
            "junk",
        ]}
    )
    assert sensitivity.clean_llm(advice, COLS) == [
        {"column": "email", "sensitivity": "pii", "source": "llm", "rule": None, "basis": "llm", "reason": "contact"}
    ]


def test_suggestions_route_accept_through_bulk_and_llm_fallback(world: World):
    ds = _source(world, cols=[{"name": "email", "dtype": "str"}, {"name": "qty", "dtype": "int"}, {"name": "dob", "dtype": "str"}])
    r = post(world, "editor", f"/data-sources/{ds}/catalog/sensitivity/suggestions", {})
    assert r.status_code == 200, r.text
    assert {s["column"]: s["sensitivity"] for s in r.json()["suggestions"]} == {"email": "pii", "dob": "pii"}
    assert r.json()["llm_fallback"] is None
    accepted = post(
        world, "editor", f"/data-sources/{ds}/catalog/columns/bulk",
        {"columns": [{"column": "email", "sensitivity": "pii", "sensitivity_source": "rule"}]},
    )
    assert accepted.json() == {"updated": 1}
    again = post(world, "editor", f"/data-sources/{ds}/catalog/sensitivity/suggestions", {}).json()
    assert [s["column"] for s in again["suggestions"]] == ["dob"]  # decided columns are not suggested again
    col = next(c for c in get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()["columns_list"] if c["name"] == "email")
    assert col["sensitivity"] == "pii" and col["sensitivity_source"] == "rule"
    missing = post(world, "editor", f"/data-sources/{ds}/catalog/columns/bulk", {"columns": [{"column": "zzz", "description": "x"}]})
    assert missing.json()["code"] == "catalog_column_not_found"
    llm = post(world, "editor", f"/data-sources/{ds}/catalog/sensitivity/suggestions", {"use_llm": True})
    assert llm.status_code == 200 and llm.json()["llm_fallback"] == "no_llm" and llm.json()["suggestions"]
    assert post(world, "wsviewer", f"/data-sources/{ds}/catalog/sensitivity/suggestions", {}).status_code == 403


def test_llm_daily_cap(world: World, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    ds = _source(world)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, w: ("free", PlanLimits(max_catalog_llm_per_day=0)))
    r = post(world, "editor", f"/data-sources/{ds}/catalog/sensitivity/suggestions", {"use_llm": True})
    assert r.status_code == 429 and r.json()["code"] == "catalog_llm_per_day_reached"


# ------------------------------------------------------------------ glossary


def test_glossary_terms_link_to_columns_and_datasets(world: World, monkeypatch):
    ds = _source(world)
    created = post(world, "editor", f"/workspaces/{world.ws}/glossary", {"name": "Churn", "definition": "A customer who left.", "synonyms": ["attrition"]})
    assert created.status_code == 201, created.text
    term = created.json()["id"]
    dup = post(world, "editor", f"/workspaces/{world.ws}/glossary", {"name": " churn "})
    assert dup.status_code == 409 and dup.json()["code"] == "catalog_term_exists"
    assert post(world, "editor", f"/workspaces/{world.ws}/glossary", {"name": ""}).json()["code"] == "catalog_term_invalid"
    assert post(world, "wsviewer", f"/workspaces/{world.ws}/glossary", {"name": "x"}).status_code == 403
    detail = get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()
    col = next(c for c in detail["columns_list"] if c["name"] == "customer_id")
    linked = post(world, "editor", f"/glossary/{term}/links", {"kind": "column", "id": col["id"]})
    assert linked.status_code == 201 and linked.json()["targets"] == [
        {"kind": "column", "id": col["id"], "label": "orders.customer_id", "data_source_id": ds}
    ]
    assert post(world, "editor", f"/glossary/{term}/links", {"kind": "column", "id": col["id"]}).status_code == 201  # idempotent
    assert len(get(world, "editor", f"/glossary/{term}").json()["targets"]) == 1
    miss = post(world, "editor", f"/glossary/{term}/links", {"kind": "dataset", "id": "nope"})
    assert miss.status_code == 404 and miss.json()["code"] == "entity_not_found"
    assert post(world, "editor", f"/glossary/{term}/links", {"kind": "dataset", "id": ds}).status_code == 201
    after = get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()
    assert after["terms"] == [{"id": term, "name": "Churn"}]
    assert next(c for c in after["columns_list"] if c["id"] == col["id"])["terms"] == [{"id": term, "name": "Churn"}]
    by_term = get(world, "editor", f"/workspaces/{world.ws}/catalog", term=term).json()
    assert [i["id"] for i in by_term["items"]] == [ds]
    # the link is an ordinary edge of the entity graph
    from pycaret_server.entities import links_of

    with _session() as s:
        assert {(r.source_kind, r.target_kind, r.relation) for r in links_of(s, world.ws, ("glossary_term", term))} == {
            ("glossary_term", "catalog_column", "defines"), ("glossary_term", "data_source", "defines"),
        }
    renamed = put(world, "editor", f"/glossary/{term}", {"status": "approved", "name": "Customer churn"})
    assert renamed.status_code == 200 and renamed.json()["status"] == "approved"
    unl = world.client.delete(f"{API}/glossary/{term}/links/column/{col['id']}", headers=world.h("editor"))
    assert unl.status_code == 200 and [t["kind"] for t in unl.json()["targets"]] == ["dataset"]
    assert world.client.delete(f"{API}/glossary/{term}", headers=world.h("editor")).status_code == 204
    with _session() as s:
        assert links_of(s, world.ws, ("glossary_term", term)) == []
    assert get(world, "editor", f"/glossary/{term}").json()["code"] == "catalog_term_not_found"


def test_glossary_term_cap(world: World, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    monkeypatch.setattr(plans, "_workspace_limits", lambda db, w: ("free", PlanLimits(max_glossary_terms=1)))
    assert post(world, "editor", f"/workspaces/{world.ws}/glossary", {"name": "A"}).status_code == 201
    r = post(world, "editor", f"/workspaces/{world.ws}/glossary", {"name": "B"})
    assert r.status_code == 402 and r.json()["code"] == "catalog_term_limit_reached"
    usage = get(world, "editor", f"/workspaces/{world.ws}/catalog/limits").json()
    assert usage["terms"] == 1 and usage["terms_max"] == 1 and "pii" in usage["classes"]


# ------------------------------------------------------------------ list, facets, search


def test_list_filters_and_facets(world: World):
    a = _source(world, "orders")
    b = _source(world, "customers", cols=[{"name": "email", "dtype": "str"}])
    c = _source(world, "legacy")
    describe(world, a, tags=["finance"])
    describe(world, b, tags=["crm", "finance"], owner_id=world.ids["wsadmin"])
    post(world, "editor", f"/data-sources/{a}/catalog/certify")
    put(world, "editor", f"/data-sources/{b}/catalog/columns/email", {"sensitivity": "pii"})
    base = f"/workspaces/{world.ws}/catalog"
    everything = get(world, "viewer", base).json()
    assert everything["total"] == 3 and [i["name"] for i in everything["items"]] == ["customers", "legacy", "orders"]
    f = everything["facets"]
    assert f["certification"] == {"none": 2, "certified": 1} or f["certification"] == {"certified": 1, "none": 2}
    assert f["tags"]["finance"] == 2 and f["sensitivity"] == {"pii": 1}
    assert {o["id"]: o["count"] for o in f["owners"]} == {world.ids["editor"]: 1, world.ids["wsadmin"]: 1}
    names = lambda **p: [i["name"] for i in get(world, "viewer", base, **p).json()["items"]]  # noqa: E731
    assert names(tag="finance") == ["customers", "orders"] and names(tag="crm") == ["customers"]
    assert names(certification="certified") == ["orders"] and names(certification="none") == ["customers", "legacy"]
    assert names(sensitivity="pii") == ["customers"]
    assert names(owner=world.ids["wsadmin"]) == ["customers"]
    assert names(q="leg") == ["legacy"]
    assert names(freshness="no_sla") == ["customers", "legacy", "orders"] and names(freshness="stale") == []
    assert get(world, "viewer", base, certification="weird").status_code == 422
    assert get(world, "outsider", base).status_code == 403
    assert c


def test_search_finds_datasets_by_column_description_tag_and_term(world: World):
    a = _source(world, "orders")
    b = _source(world, "customers", cols=[{"name": "email", "dtype": "str"}, {"name": "signup_ts", "dtype": "datetime"}])
    describe(world, b, tags=["crm"])
    put(world, "editor", f"/data-sources/{b}/catalog/columns/signup_ts", {"description": "When the visitor registered"})
    term = post(world, "editor", f"/workspaces/{world.ws}/glossary", {"name": "Acquisition", "definition": "How a customer arrived."}).json()["id"]
    col = next(c for c in get(world, "editor", f"/data-sources/{a}/catalog", lineage="false").json()["columns_list"] if c["name"] == "amount")
    post(world, "editor", f"/glossary/{term}/links", {"kind": "column", "id": col["id"]})
    base = f"/workspaces/{world.ws}/catalog/search"

    def found(q: str, **p):
        r = get(world, "viewer", base, q=q, **p)
        assert r.status_code == 200, r.text
        return {i["name"]: i for i in r.json()["items"]}

    hit = found("email")  # column name
    assert list(hit) == ["orders", "customers"] or set(hit) == {"orders", "customers"}
    assert any(m["type"] == "column" and m["name"] == "email" for m in hit["customers"]["matched"])
    assert set(found("registered")) == {"customers"}  # column description
    assert set(found("crm")) == {"customers"} and found("crm")["customers"]["matched"][0]["type"] == "tag"
    by_term = found("acquisition")  # glossary term -> the dataset that holds the linked column
    assert set(by_term) == {"orders"} and any(m["type"] == "term" for m in by_term["orders"]["matched"])
    assert get(world, "viewer", base, q="acquisition").json()["terms"][0]["name"] == "Acquisition"
    assert set(found("email", certification="certified")) == set()
    assert get(world, "viewer", base, q="x").json()["too_short"] is True
    assert get(world, "outsider", base, q="email").status_code == 403
    # the palette (entity graph) finds the column itself, labelled with its dataset
    pal = get(world, "viewer", f"/workspaces/{world.ws}/search", q="signup", kinds="catalog_column").json()["results"]
    assert [r["label"] for r in pal] == ["customers.signup_ts"]
    assert pal[0]["url"] == f"/workspaces/{world.ws}/catalog?asset={b}&column={pal[0]['id']}"
    gone = get(world, "viewer", f"/workspaces/{world.ws}/search", q="Acquisition", kinds="glossary_term").json()["results"]
    assert [r["label"] for r in gone] == ["Acquisition"]


def test_removed_columns_stay_out_of_search(world: World):
    ds = _source(world)
    _version(world, ds, 2, [{"name": "customer_id", "dtype": "int"}])
    r = get(world, "viewer", f"/workspaces/{world.ws}/search", q="email", kinds="catalog_column").json()["results"]
    assert r == []


# ------------------------------------------------------------------ trust score, freshness, usage, lineage


def test_trust_score_freshness_usage_and_consumers(world: World):
    from pycaret_server.contracts.models import DataContract
    from pycaret_server.db import Experiment

    ds = _source(world)
    bare = get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()
    parts = {p["key"]: p for p in bare["quality"]["parts"]}
    assert set(parts) == {"freshness", "contract", "documentation", "ownership"}  # no validation suites: not scored
    assert parts["contract"]["points"] == 0 and parts["freshness"]["hint"] == "no_sla"
    with _session() as s:
        s.add(DataContract(workspace_id=world.ws, data_source_id=ds, spec={"freshness_sla_hours": 48, "min_rows": 1}, last_status="ok"))
        s.commit()
    describe(world, ds)
    for name in ("customer_id", "email", "amount"):
        put(world, "editor", f"/data-sources/{ds}/catalog/columns/{name}", {"description": f"the {name}"})
    full = get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()
    assert full["freshness"]["status"] == "fresh" and full["freshness"]["sla_hours"] == 48
    assert full["contract"]["status"] == "ok" and full["quality"]["score"] > bare["quality"]["score"]
    got = {p["key"]: p["points"] for p in full["quality"]["parts"]}
    assert got["freshness"] == 25 and got["contract"] == 25 and got["documentation"] == 20 and got["ownership"] == 6
    # usage: a tracked open counts once per person per day, plain reads do not count
    for who in ("editor", "editor", "viewer"):
        get(world, who, f"/data-sources/{ds}/catalog", lineage="false", track="true")
    get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false")
    assert get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()["usage"]["views"] == 3
    assert get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()["usage"]["viewers"] == 2
    with _session() as s:
        s.get(Experiment, world.experiment).data_source_id = ds
        s.commit()
    withl = get(world, "editor", f"/data-sources/{ds}/catalog").json()
    assert withl["consumers"]["by_kind"].get("experiment") == 1 and withl["consumers"]["total"] >= 1


def test_suite_runs_feed_the_score(world: World):
    from pycaret_server.dataval.models import DataSuite, DataSuiteRun

    ds = _source(world)
    with _session() as s:
        suite = DataSuite(workspace_id=world.ws, data_source_id=ds, name="basics", rules=[], enabled=True)
        s.add(suite)
        s.flush()
        s.add(DataSuiteRun(workspace_id=world.ws, suite_id=suite.id, data_source_id=ds, stage="manual", status="fail", failed=1))
        s.commit()
    parts = {p["key"]: p for p in get(world, "editor", f"/data-sources/{ds}/catalog", lineage="false").json()["quality"]["parts"]}
    assert parts["validation"]["points"] == 0 and parts["validation"]["hint"] == "fail"


def test_every_route_is_documented_with_the_catalog_tag(world: World):
    spec = world.client.app.openapi()
    paths = [p for p in spec["paths"] if p.startswith(("/api/v1/data-sources/{source_id}/catalog", "/api/v1/workspaces/{workspace_id}/catalog", "/api/v1/glossary", "/api/v1/workspaces/{workspace_id}/glossary"))]
    assert len(paths) >= 10
    for p in paths:
        for op in spec["paths"][p].values():
            assert op["tags"] == ["catalog"], p


# ------------------------------------------------------------------ push to Purview


def test_purview_entities_carry_the_catalog_notes(world: World):
    from pycaret_server.db import Workspace
    from pycaret_server.govern2 import catalogs

    a = _source(world, "orders")
    _source(world, "legacy")  # no notes: not published
    describe(world, a, tags=["finance"])
    put(world, "editor", f"/data-sources/{a}/catalog/columns/email", {"sensitivity": "pii"})
    assert post(world, "editor", f"/data-sources/{a}/catalog/certify").status_code == 200
    with _session() as s:
        entities = {e["attributes"]["qualifiedName"]: e for e in catalogs.purview_entities(s, s.get(Workspace, world.ws))}
    qn = f"mymlflow://{world.ws}/datasource/orders"
    ent = entities[qn]
    assert ent["typeName"] == "DataSet" and ent["attributes"]["description"] == "One row per order."
    assert set(ent["labels"]) == {"finance", "certified", "sensitivity:pii"}
    assert "owner editor@example.com" in ent["attributes"]["userDescription"] and "certified" in ent["attributes"]["userDescription"]
    assert f"mymlflow://{world.ws}/datasource/legacy" not in entities
