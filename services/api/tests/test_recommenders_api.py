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
