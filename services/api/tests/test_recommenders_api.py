"""Recommenders API: build from an uploaded table, test results, serve, cold start, roles, limits."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401

from test_recsys_engine import _orders

API = "/api/v1"


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return make_world(client)


def _upload(w: World, df: pd.DataFrame, name: str = "orders") -> str:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/data-sources/upload",
        files={"file": (f"{name}.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": name},
        headers=w.h("admin"),
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _build(w: World, ds: str, who: str = "admin", **over):
    body = {
        "name": "shop",
        "data_source_id": ds,
        "user_column": "customer",
        "item_column": "product",
        "value_column": "qty",
        "method": "als",
        "k": 5,
        **over,
    }
    return w.client.post(f"{API}/workspaces/{w.ws}/recommenders", json=body, headers=w.h(who))


def test_build_then_serve(w):
    ds = _upload(w, _orders())
    r = _build(w, ds)
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["n_users"] == 240 and rec["n_items"] == 30
    ev = rec["metrics"]["evaluation"]
    assert ev["beats_popularity"] and ev["model"]["precision"] > ev["popularity"]["precision"]
    assert "model_blob" not in rec

    got = w.client.post(
        f"{API}/recommenders/{rec['id']}/recommend", json={"user": "C0", "k": 3}, headers=w.h("admin")
    )
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["known"] is True and body["source"] == "model" and len(body["items"]) == 3

    cold = w.client.post(
        f"{API}/recommenders/{rec['id']}/recommend", json={"user": "brand-new", "k": 4}, headers=w.h("admin")
    ).json()
    assert cold["known"] is False and cold["source"] == "popular" and len(cold["items"]) == 4

    sim = w.client.post(
        f"{API}/recommenders/{rec['id']}/similar", json={"item": "P0", "k": 3}, headers=w.h("admin")
    )
    assert sim.status_code == 200 and len(sim.json()["items"]) == 3
    miss = w.client.post(
        f"{API}/recommenders/{rec['id']}/similar", json={"item": "zzz"}, headers=w.h("admin")
    )
    assert miss.status_code == 404 and miss.json()["code"] == "recsys_item_unknown"

    lst = w.client.get(f"{API}/workspaces/{w.ws}/recommenders", headers=w.h("viewer")).json()
    assert [x["id"] for x in lst] == [rec["id"]]
    assert w.client.get(f"{API}/recommenders/{rec['id']}", headers=w.h("viewer")).status_code == 200


def test_latency_is_small(w):
    import time

    ds = _upload(w, _orders())
    rid = _build(w, ds).json()["id"]
    url = f"{API}/recommenders/{rid}/recommend"
    w.client.post(url, json={"user": "C1"}, headers=w.h("admin"))  # warm the cache
    t = time.perf_counter()
    for _ in range(5):
        assert w.client.post(url, json={"user": "C1"}, headers=w.h("admin")).status_code == 200
    assert (time.perf_counter() - t) / 5 < 0.2


def test_roles_and_isolation(w):
    ds = _upload(w, _orders())
    assert _build(w, ds, who="wsviewer").status_code == 403
    assert _build(w, ds, who="outsider").status_code == 403
    rid = _build(w, ds, who="editor").json()["id"]
    assert w.client.delete(f"{API}/recommenders/{rid}", headers=w.h("wsviewer")).status_code == 403
    assert (
        w.client.post(f"{API}/recommenders/{rid}/recommend", json={"user": "C0"}, headers=w.h("outsider")).status_code
        == 404
    )
    assert w.client.delete(f"{API}/recommenders/{rid}", headers=w.h("editor")).status_code == 204
    r = w.client.get(f"{API}/recommenders/{rid}", headers=w.h("admin"))
    assert r.status_code == 404 and r.json()["code"] == "recsys_not_found"


def test_refusals(w):
    ds = _upload(w, _orders())
    r = _build(w, ds, user_column="nope")
    assert r.status_code == 422 and r.json()["code"] == "recsys_columns_invalid"
    r = _build(w, ds, item_column="customer")
    assert r.status_code == 422 and r.json()["code"] == "recsys_same_column"
    tiny = _upload(w, pd.DataFrame({"customer": ["a", "b"], "product": ["x", "y"]}), "tiny")
    r = _build(w, tiny, value_column=None)
    assert r.status_code == 422 and r.json()["code"] == "recsys_too_few_interactions"
    assert _build(w, ds).status_code == 201
    dup = _build(w, ds)
    assert dup.status_code == 409 and dup.json()["code"] == "recsys_name_taken"
    r = _build(w, "00000000-0000-4000-8000-000000000000", name="other")
    assert r.status_code == 404


def test_workspace_cap(w, monkeypatch):
    monkeypatch.setenv("PYCARET_RECSYS_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    ds = _upload(w, _orders())
    assert _build(w, ds).status_code == 201
    r = _build(w, ds, name="second")
    assert r.status_code == 409 and r.json()["code"] == "recsys_limit"


def test_one_build_per_workspace(w):
    from pycaret_server.api import recommenders as R

    ds = _upload(w, _orders())
    R._begin_build(w.ws)
    try:
        r = _build(w, ds)
        assert r.status_code == 429 and r.json()["code"] == "recsys_build_busy"
    finally:
        R._end_build(w.ws)
    assert _build(w, ds).status_code == 201


def test_global_build_cap(w, monkeypatch):
    from pycaret_server.api import recommenders as R

    ds = _upload(w, _orders())
    monkeypatch.setattr(R, "MAX_BUILDS", 1)
    R._begin_build("another-workspace")
    try:
        r = _build(w, ds)
        assert r.status_code == 429 and r.json()["code"] == "recsys_build_busy"
    finally:
        R._end_build("another-workspace")


def test_full_build_stores_the_row(w):
    ds = _upload(w, _orders())
    r = _build(w, ds, name="Mine ")
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "Mine"
    from pycaret_server.api import recommenders as R

    assert not R._building  # the lock is always released


def test_time_budget(w, monkeypatch):
    monkeypatch.setenv("PYCARET_RECSYS_TRAIN_SECONDS", "0.000001")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    ds = _upload(w, _orders())
    r = _build(w, ds)
    assert r.status_code == 408 and r.json()["code"] == "recsys_time_budget"


def test_time_column_uses_a_time_split(w):
    ds = _upload(w, _orders(with_time=True))
    r = _build(w, ds, time_column="day")
    assert r.status_code == 201, r.text
    assert r.json()["metrics"]["evaluation"]["split"] == "time"


def test_sampling_is_reported(w, monkeypatch):
    monkeypatch.setenv("PYCARET_RECSYS_MAX_USERS", "100")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    ds = _upload(w, _orders())
    r = _build(w, ds)
    assert r.status_code == 201, r.text
    m = r.json()["metrics"]
    assert "users_sampled" in m["notes"] and m["sampling"]["after"]["users"] <= 100


def test_predict_only_key_scope():
    from pycaret_server.auth.scopes import required_scopes

    assert required_scopes("POST", "/api/v1/recommenders/{recommender_id}/recommend") == {"read", "predict"}


# ------------------------------------------------------- business rules (BA-P8)

from test_recsys_engine import _repeat_orders  # noqa: E402


def _recommend(w, rid, user="C0", **body):
    r = w.client.post(
        f"{API}/recommenders/{rid}/recommend", json={"user": user, "k": 30, **body}, headers=w.h("admin")
    )
    assert r.status_code == 200, r.text
    return r.json()


def _ids(resp):
    return [x["item"] for x in resp["items"]]


def test_catalogue_hides_unavailable_and_discontinued(w):
    rid = _build(w, _upload(w, _orders())).json()["id"]
    top = _ids(_recommend(w, rid))[:2]
    put = w.client.put(
        f"{API}/recommenders/{rid}/catalog",
        json={
            "items": [
                {"item": top[0], "available": False},
                {"item": top[1], "discontinued": True},
                {"item": "P29", "category": "g2", "margin": 3.5},
            ]
        },
        headers=w.h("admin"),
    )
    assert put.status_code == 200, put.text
    assert put.json()["summary"]["count"] == 3 and put.json()["summary"]["hidden"] == 2
    for user in ("C0", "C7", "brand-new"):
        assert not set(_ids(_recommend(w, rid, user))) & set(top)
    sim = w.client.post(
        f"{API}/recommenders/{rid}/similar", json={"item": "P0", "k": 29}, headers=w.h("admin")
    ).json()
    assert not {x["item"] for x in sim["items"]} & set(top)
    got = w.client.get(f"{API}/recommenders/{rid}/catalog", headers=w.h("viewer")).json()
    assert got["summary"]["hidden"] == 2 and got["items"][0]["item"] in top
    assert w.client.get(f"{API}/recommenders/{rid}", headers=w.h("viewer")).json()["catalog"]["count"] == 3
    # removing the catalogue brings them back
    assert w.client.delete(f"{API}/recommenders/{rid}/catalog", headers=w.h("admin")).status_code == 204
    assert set(top) <= set(_ids(_recommend(w, rid)))
    assert w.client.get(f"{API}/recommenders/{rid}", headers=w.h("viewer")).json()["catalog"] is None


def test_catalogue_roles_and_validation(w):
    rid = _build(w, _upload(w, _orders())).json()["id"]
    url = f"{API}/recommenders/{rid}/catalog"
    assert w.client.put(url, json={"items": []}, headers=w.h("wsviewer")).status_code == 403
    assert w.client.delete(url, headers=w.h("wsviewer")).status_code == 403
    bad = w.client.put(url, json={"items": [{"item": "   "}]}, headers=w.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "recsys_catalog_invalid"
    assert w.client.put(url, json={"items": [{"item": "x", "margin": 1}] * 2}, headers=w.h("admin")).status_code == 200
    assert w.client.get(url, headers=w.h("outsider")).status_code == 404


def test_catalogue_too_big(w, monkeypatch):
    from pycaret_server.api import recommenders as R

    rid = _build(w, _upload(w, _orders())).json()["id"]
    monkeypatch.setattr(R, "MAX_CATALOG", 2)
    r = w.client.put(
        f"{API}/recommenders/{rid}/catalog",
        json={"items": [{"item": f"x{i}"} for i in range(3)]},
        headers=w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "recsys_catalog_too_big"


def test_new_products_appear_without_history(w):
    rid = _build(w, _upload(w, _orders())).json()["id"]
    w.client.put(
        f"{API}/recommenders/{rid}/catalog",
        json={"items": [{"item": "NEW-1", "category": "g0", "margin": 2}, {"item": "NEW-2", "available": False}]},
        headers=w.h("admin"),
    )
    got = _recommend(w, rid, k=10)
    new = [x for x in got["items"] if x["source"] == "new"]
    assert [x["item"] for x in new] == ["NEW-1"] and len(got["items"]) == 10
    assert all(x["source"] == "model" for x in got["items"] if x["item"] != "NEW-1")
    assert "NEW-1" not in _ids(_recommend(w, rid, k=10, include_new=False))
    assert w.client.get(f"{API}/recommenders/{rid}", headers=w.h("admin")).json()["catalog"]["new"] == 1


def test_buy_again_default_follows_the_data_and_can_be_changed(w):
    plain = _build(w, _upload(w, _orders(), "a")).json()
    assert plain["repeat"]["detected"] is False and plain["repeat"]["effective"] is False
    assert _recommend(w, plain["id"])["exclude_seen"] is True

    ds = _upload(w, _repeat_orders(), "b")
    rec = _build(w, ds, name="consumables", value_column=None, time_column="day").json()
    assert rec["repeat"]["detected"] is True and rec["repeat"]["effective"] is True and rec["allow_repeat"] is None
    again = _recommend(w, rec["id"], k=3)
    assert again["exclude_seen"] is False
    # an explicit old-style request still wins
    assert _recommend(w, rec["id"], k=3, exclude_seen=True)["exclude_seen"] is True
    assert set(_ids(_recommend(w, rec["id"], k=3, exclude_seen=False))) != set(
        _ids(_recommend(w, rec["id"], k=3, exclude_seen=True))
    )
    # the person turns it off, then back to automatic
    off = w.client.patch(f"{API}/recommenders/{rec['id']}", json={"allow_repeat": False}, headers=w.h("admin"))
    assert off.status_code == 200 and off.json()["repeat"]["effective"] is False
    assert _recommend(w, rec["id"], k=3)["exclude_seen"] is True
    auto = w.client.patch(f"{API}/recommenders/{rec['id']}", json={"allow_repeat": None}, headers=w.h("admin"))
    assert auto.json()["allow_repeat"] is None and auto.json()["repeat"]["effective"] is True
    # leaving the field out keeps it
    w.client.patch(f"{API}/recommenders/{rec['id']}", json={"allow_repeat": True}, headers=w.h("admin"))
    kept = w.client.patch(f"{API}/recommenders/{rec['id']}", json={"auto_refresh": True}, headers=w.h("admin"))
    assert kept.json()["allow_repeat"] is True and kept.json()["auto_refresh"] is True
    assert w.client.patch(f"{API}/recommenders/{rec['id']}", json={}, headers=w.h("wsviewer")).status_code == 403


def test_create_with_choices(w):
    r = _build(w, _upload(w, _orders()), allow_repeat=True, auto_refresh=True).json()
    assert r["allow_repeat"] is True and r["auto_refresh"] is True and r["repeat"]["effective"] is True


def _point_source_at(w, ds_id: str, other_ds_id: str) -> None:
    """Simulate a refresh: the source's stored file becomes the other table's file."""
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        other = db.get(DataSource, other_ds_id)
        ds = db.get(DataSource, ds_id)
        cfg = dict(ds.config)
        for key in ("path", "stored_path", "uri"):
            if key in other.config:
                cfg[key] = other.config[key]
        ds.config = cfg
        db.commit()


def test_auto_refresh_learns_new_products_when_the_source_refreshes(w):
    from pycaret_server import data_refresh as DR
    from pycaret_server.db import DataSource, Recommender
    from pycaret_server.db import session as sess_mod

    base = _orders()
    ds = _upload(w, base, "live")
    auto = _build(w, ds, name="auto", auto_refresh=True).json()
    manual = _build(w, ds, name="manual").json()
    assert auto["n_items"] == 30
    fresh = pd.concat(
        [
            base,
            pd.DataFrame(
                {"customer": [f"C{u}" for u in range(0, 60, 3)], "product": "P-NEW", "qty": 2, "day": None}
            ),
        ]
    )
    _point_source_at(w, ds, _upload(w, fresh, "fresh"))
    with sess_mod.session_factory() as db:
        src = db.get(DataSource, ds)
        res = DR.RefreshResult(data_source_id=ds, status="updated", dataset=None)
        out = DR.run_after_refresh(db, src, res, None, "someone")
        assert [(x["recommender_id"], x["status"]) for x in out["recommenders"]] == [(auto["id"], "ok")]
        # unchanged data starts nothing
        same = DR.RefreshResult(data_source_id=ds, status="unchanged", dataset=None)
        assert DR.run_after_refresh(db, src, same, None, "someone")["recommenders"] == []
        row = db.get(Recommender, auto["id"])
        assert row.n_items == 31 and row.refresh_info["status"] == "ok" and row.refresh_info["trigger"] == "data_refresh"
        assert db.get(Recommender, manual["id"]).n_items == 30  # not set to follow: untouched
    got = w.client.get(f"{API}/recommenders/{auto['id']}", headers=w.h("admin")).json()
    assert got["n_items"] == 31 and got["id"] == auto["id"]
    sim = w.client.post(
        f"{API}/recommenders/{auto['id']}/similar", json={"item": "P-NEW", "k": 3}, headers=w.h("admin")
    )
    assert sim.status_code == 200  # the new product now exists in the model


def test_failed_auto_refresh_keeps_the_previous_model(w):
    from pycaret_server import data_refresh as DR
    from pycaret_server.db import DataSource, Recommender
    from pycaret_server.db import session as sess_mod

    ds = _upload(w, _orders(), "live")
    rid = _build(w, ds, auto_refresh=True).json()["id"]
    _point_source_at(w, ds, _upload(w, pd.DataFrame({"customer": ["a", "b"], "product": ["x", "y"], "qty": 1}), "tiny"))
    with sess_mod.session_factory() as db:
        res = DR.RefreshResult(data_source_id=ds, status="updated", dataset=None)
        out = DR.run_after_refresh(db, db.get(DataSource, ds), res, None, "someone")
        assert out["recommenders"][0]["code"] == "recsys_too_few_interactions"
        row = db.get(Recommender, rid)
        assert row.refresh_info["status"] == "failed" and row.n_items == 30
    assert len(_ids(_recommend(w, rid, k=5))) == 5


def test_manual_refresh_endpoint(w):
    ds = _upload(w, _orders(), "live")
    rid = _build(w, ds).json()["id"]
    more = pd.concat([_orders(), pd.DataFrame({"customer": [f"C{u}" for u in range(30)], "product": "P-NEW", "qty": 1, "day": None})])
    _point_source_at(w, ds, _upload(w, more, "more"))
    assert w.client.post(f"{API}/recommenders/{rid}/refresh", headers=w.h("wsviewer")).status_code == 403
    r = w.client.post(f"{API}/recommenders/{rid}/refresh", headers=w.h("admin"))
    assert r.status_code == 200, r.text
    assert r.json()["n_items"] == 31 and r.json()["refresh"]["trigger"] == "manual"
    from pycaret_server.api import recommenders as R

    assert not R._building


def test_deleting_removes_the_catalogue(w):
    from sqlalchemy import func, select

    from pycaret_server.db import RecommenderCatalogItem
    from pycaret_server.db import session as sess_mod

    rid = _build(w, _upload(w, _orders())).json()["id"]
    w.client.put(f"{API}/recommenders/{rid}/catalog", json={"items": [{"item": "a"}]}, headers=w.h("admin"))
    assert w.client.delete(f"{API}/recommenders/{rid}", headers=w.h("admin")).status_code == 204
    with sess_mod.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(RecommenderCatalogItem)) == 0


def test_migration_is_reversible(tmp_path, monkeypatch):
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, inspect

    import pycaret_server
    from pycaret_server.db.bootstrap import _run_alembic

    root = Path(pycaret_server.__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "pycaret_server" / "migrations"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    _run_alembic("upgrade", "head", url=url)
    eng = create_engine(url, future=True)
    insp = inspect(eng)
    assert {"allow_repeat", "auto_refresh", "catalog_summary"} <= {c["name"] for c in insp.get_columns("recommenders")}
    assert "recommender_catalog_items" in insp.get_table_names()
    eng.dispose()
    _run_alembic("downgrade", "e4b7c9d2a6f1", url=url)
    eng = create_engine(url, future=True)
    insp = inspect(eng)
    assert "recommender_catalog_items" not in insp.get_table_names()
    assert "allow_repeat" not in {c["name"] for c in insp.get_columns("recommenders")}
    eng.dispose()


def test_manual_data_refresh_also_updates_recommenders(w):
    base = _orders()
    ds = _upload(w, base, "live")
    auto = _build(w, ds, name="auto", auto_refresh=True).json()
    manual = _build(w, ds, name="manual").json()
    fresh = pd.concat(
        [base, pd.DataFrame({"customer": [f"C{u}" for u in range(0, 60, 3)], "product": "P-NEW", "qty": 2, "day": None})]
    )
    _point_source_at(w, ds, _upload(w, fresh, "fresh"))
    r = w.client.post(f"{API}/data-sources/{ds}/refresh", headers=w.h("admin"))
    assert r.status_code == 201, r.text
    assert r.json()["refresh"]["changed"] is True
    assert [(x["recommender_id"], x["status"]) for x in r.json()["refresh"]["recommenders"]] == [(auto["id"], "ok")]
    assert w.client.get(f"{API}/recommenders/{auto['id']}", headers=w.h("admin")).json()["n_items"] == 31
    assert w.client.get(f"{API}/recommenders/{manual['id']}", headers=w.h("admin")).json()["n_items"] == 30
