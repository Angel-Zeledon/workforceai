"""Feature platform: transforms, Redis online store, stream ingestion, warehouse joins,
quarantine, suite import and text / embedding drift."""

from __future__ import annotations

import json

import pandas as pd
import pytest
from _project_world import client, make_world  # noqa: F401
from test_feature_store import (  # noqa: F401
    API,
    _create,
    _features_table,
    _make_deployment,
    _upload,
    w,
)

# ------------------------------------------------------------------ transforms


def test_transform_formulas_run_without_code_execution():
    from pycaret_server.errors import ApiError
    from pycaret_server.featstore import transforms

    ins, outs = transforms.validate(
        [{"name": "amount", "dtype": "float"}, {"name": "items", "dtype": "int"}],
        [
            {"name": "per_item", "expr": "amount / items"},
            {"name": "big", "expr": "if(per_item > 10, 'yes', 'no')", "dtype": "string"},
        ],
    )
    values, errors = transforms.run([{"amount": 100, "items": 5}, {"amount": 5, "items": 5}], ins, outs)
    assert values == [{"per_item": 20.0, "big": "yes"}, {"per_item": 1.0, "big": "no"}]
    assert errors == {}
    for bad in ("__import__('os').system('x')", "amount.real", "open('f')"):
        with pytest.raises(ApiError):
            transforms.validate([{"name": "amount"}], [{"name": "x", "expr": bad}])
    with pytest.raises(ApiError) as exc:
        transforms.validate([{"name": "amount"}], [{"name": "x", "expr": "nothere + 1"}])
    assert exc.value.code == "transform_unknown_field"


def test_transform_api_and_deployment_enrichment(w):
    base = f"{API}/workspaces/{w.ws}/feature-transforms"
    body = {
        "name": "ratios",
        "inputs": [{"name": "spend_90d", "dtype": "float"}, {"name": "n", "dtype": "float"}],
        "outputs": [{"name": "spend_per_n", "expr": "spend_90d / n"}],
    }
    assert w.client.post(base, json=body, headers=w.h("wsviewer")).status_code == 403
    r = w.client.post(base, json=body, headers=w.h("editor"))
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    dup = w.client.post(base, json=body, headers=w.h("editor"))
    assert dup.status_code == 409 and dup.json()["code"] == "featstore_transform_name_taken"
    prev = w.client.post(
        f"{base}/preview",
        json={**{k: body[k] for k in ("inputs", "outputs")}, "rows": [{"spend_90d": 10, "n": 4}, {"n": 0}]},
        headers=w.h("wsviewer"),
    )
    assert prev.status_code == 200, prev.text
    assert prev.json()["rows"][0]["spend_per_n"] == 2.5
    assert prev.json()["rows"][1]["spend_per_n"] is None
    bad = w.client.post(base, json={**body, "name": "bad", "outputs": [{"name": "x", "expr": "foo(1)"}]}, headers=w.h("editor"))
    assert bad.status_code == 422

    dep = _make_deployment(w.ws)
    url = f"{API}/deployments/{dep}/feature-transforms"
    r = w.client.put(url, json={"transforms": [{"transform_id": tid}]}, headers=w.h("editor"))
    assert r.status_code == 200 and r.json()["items"][0]["name"] == "ratios"

    from pycaret_server.db import Deployment, get_session
    from pycaret_server.featstore.online import enrich_frame, enrich_rows

    s = get_session()
    try:
        d = s.get(Deployment, dep)
        rows = [{"spend_90d": 9.0, "n": 3}, {"spend_90d": 1.0, "n": 1, "spend_per_n": 99}]
        info = enrich_rows(s, d, rows)
        assert rows[0]["spend_per_n"] == 3.0 and rows[1]["spend_per_n"] == 99  # a sent value wins
        assert info["transforms"]["sets"] == ["ratios"]
        out, finfo = enrich_frame(s, d, pd.DataFrame({"spend_90d": [8.0], "n": [2]}))
        assert out["spend_per_n"].tolist() == [4.0] and finfo["transforms"]["errors"] == {}
    finally:
        s.close()
    # In use: cannot delete.
    r = w.client.delete(f"{API}/feature-transforms/{tid}", headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "featstore_transform_in_use"
    w.client.put(url, json={"transforms": []}, headers=w.h("editor"))
    assert w.client.delete(f"{API}/feature-transforms/{tid}", headers=w.h("admin")).status_code == 204


# ----------------------------------------------------------------- Redis store


class FakeRedis:
    def __init__(self) -> None:
        self.h: dict[str, dict[str, str]] = {}

    def hmget(self, name, keys):
        return [self.h.get(name, {}).get(k) for k in keys]

    def hset(self, name, mapping):
        d = self.h.setdefault(name, {})
        n = sum(1 for k in mapping if k not in d)
        d.update(mapping)
        return n

    def hscan_iter(self, name, count=0):
        yield from list(self.h.get(name, {}).items())

    def unlink(self, *names):
        for n in names:
            self.h.pop(n, None)

    def hlen(self, name):
        return len(self.h.get(name, {}))

    def hkeys(self, name):
        return list(self.h.get(name, {}))

    def ping(self):
        return True

    def close(self):
        pass


@pytest.fixture
def fake_redis(monkeypatch):
    from pycaret_server.featstore import stores

    fake = FakeRedis()
    monkeypatch.setenv("PYCARET_FEATURE_REDIS_URL", "redis://fake:6379/0")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    stores.reset_clients()
    monkeypatch.setattr(stores, "_client_factory", lambda url: fake)
    stores.CACHE.clear()
    yield fake
    stores.reset_clients()
    stores.CACHE.clear()


def test_redis_store_end_to_end(w, fake_redis):
    b = w.client.get(f"{API}/feature-store/backends", headers=w.h("wsviewer")).json()
    assert b["db"]["available"] is True and b["redis"]["available"] is True
    ds = _upload(w, _features_table(), "customer_features")
    r = _create(w, ds, online_store="redis", materialize=True)
    assert r.status_code == 201, r.text
    fv = r.json()
    assert fv["online_store"] == "redis" and fv["online_row_count"] == 40
    assert any(n.startswith("mymlflow:fs:") for n in fake_redis.h)
    got = w.client.post(
        f"{API}/feature-views/{fv['id']}/online", json={"entities": [{"customer_id": "C1"}]}, headers=w.h("admin")
    ).json()["results"]
    assert got[0]["status"] == "found" and got[0]["values"]["orders_90d"] == 31
    # Refresh writes a new generation and drops the old one.
    assert w.client.post(f"{API}/feature-views/{fv['id']}/materialize", headers=w.h("admin")).status_code == 200
    assert len(fake_redis.h) == 1
    bench = w.client.get(f"{API}/feature-views/{fv['id']}/online-benchmark?samples=10", headers=w.h("admin"))
    assert bench.status_code == 200 and bench.json()["store"] == "redis" and bench.json()["p50_ms"] is not None
    # Switching back to the table store empties redis.
    p = w.client.patch(f"{API}/feature-views/{fv['id']}", json={"online_store": "db"}, headers=w.h("admin"))
    assert p.status_code == 200, p.text
    assert fake_redis.h == {}


def test_redis_refused_when_not_configured(w):
    ds = _upload(w, _features_table(), "customer_features")
    r = _create(w, ds, online_store="redis")
    assert r.status_code == 409 and r.json()["code"] == "featstore_redis_unavailable"
    assert _create(w, ds, name="other", online_store="bogus").status_code == 422


# ------------------------------------------------------------ stream ingestion


def test_stream_ingest_upserts_rejects_and_quarantines(w):
    from pycaret_server.db import get_session
    from pycaret_server.db import session as sess_mod
    from pycaret_server.featstore import stores
    from pycaret_server.featstore.models import FeatureStreamIngest
    from pycaret_server.featstore.streaming import IngestRunner
    from pycaret_server.serving_ops.streams.sources import MemorySource

    ds = _upload(w, _features_table(), "customer_features")
    fv = _create(w, ds, materialize=True).json()
    # Streams list works and reports limits.
    lst = w.client.get(f"{API}/feature-views/{fv['id']}/streams", headers=w.h("wsviewer"))
    assert lst.status_code == 200 and lst.json()["items"] == []

    s = get_session()
    try:
        c = FeatureStreamIngest(
            workspace_id=w.ws,
            feature_view_id=fv["id"],
            name="live",
            kind="redis_streams",
            config={"input": "feat", "max_batch": 50, "max_per_second": 1000},
            enabled=True,
            state="stopped",
        )
        s.add(c)
        s.commit()
        cid = c.id
    finally:
        s.close()

    src = MemorySource(
        [
            json.dumps({"rows": [{"customer_id": "C1", "as_of": "2026-06-01", "orders_90d": 999}]}),
            json.dumps({"customer_id": "NEW", "as_of": "2026-06-01", "orders_90d": 1, "spend_90d": 2.0}),
            json.dumps({"rows": [{"orders_90d": 5}]}),  # no key: rejected
            json.dumps({"rows": [{"customer_id": "C2", "as_of": "not a date", "orders_90d": 5}]}),
        ]
    )
    runner = IngestRunner(cid, sess_mod.session_factory, source=src)
    assert runner.run_batch() == 4
    s = get_session()
    try:
        c = s.get(FeatureStreamIngest, cid)
        assert c.processed_rows == 2 and c.rejected_rows == 2
        codes = {r["code"] for r in c.recent_rejects}
        assert {"feature_row_missing_key", "feature_row_bad_time"} <= codes
        from pycaret_server.db import FeatureView

        view = s.get(FeatureView, fv["id"])
        got = stores.store_for(view).fetch(s, view, [k for k in stores.store_for(view).sample_keys(s, view, 100)])
        vals = {k: v.values for k, v in got.items()}
        # C1 keeps its other feature (partial update) and has the new orders value.
        assert any(v.get("orders_90d") == 999 and v.get("spend_90d") is not None for v in vals.values())
    finally:
        s.close()
    assert len(src.acked) == 4
    api = w.client.get(f"{API}/feature-streams/{cid}", headers=w.h("wsviewer")).json()
    assert api["rejected_rows"] == 2 and api["has_secret"] is False


def test_stream_create_validation(w):
    ds = _upload(w, _features_table(), "customer_features")
    fv = _create(w, ds).json()
    url = f"{API}/feature-views/{fv['id']}/streams"
    r = w.client.post(url, json={"name": "a", "kind": "nope", "input": "x"}, headers=w.h("editor"))
    assert r.status_code == 400 and r.json()["code"] == "stream_kind_invalid"
    r = w.client.post(url, json={"name": "a", "kind": "platform", "input": "x"}, headers=w.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "stream_backend_unavailable"
    r = w.client.post(
        url, json={"name": "a", "kind": "redis_streams", "input": "x", "url": "redis://redis.example.com:6379/0"},
        headers=w.h("wsviewer"),
    )
    assert r.status_code == 403


# ------------------------------------------------------------- warehouse joins


def _views():
    from pycaret_server.featstore.offline import ViewInput

    return [
        ViewInput(
            view_id="v1", name="stats", entity_keys=["customer_id"], timestamp_column="as_of",
            ttl_seconds=3600, frame=None, features=["orders_90d"],
        ),
        ViewInput(
            view_id="v2", name="static", entity_keys=["customer_id"], timestamp_column=None,
            ttl_seconds=None, frame=None, features=["segment"],
        ),
    ]


@pytest.mark.parametrize(
    ("dialect", "q"),
    [("postgres", '"'), ("mysql", "`"), ("sqlserver", "["), ("bigquery", "`"), ("oracle", '"'), ("snowflake", '"')],
)
def test_warehouse_sql_per_dialect_passes_the_guard(dialect, q):
    from pycaret_server.datasources import sql_guard
    from pycaret_server.featstore import warehouse as wh

    views = _views()
    label = wh.SourceSpec(kind=dialect, config={}, select="SELECT * FROM labels")
    spec = wh.SourceSpec(kind=dialect, config={}, select="SELECT * FROM feats")
    plan = wh.build_sql(
        dialect=dialect,
        label=label,
        label_columns=["client", "label_time", "churned"],
        key_map={"customer_id": "client"},
        label_time_column="label_time",
        views=[(v, spec) for v in views],
    )
    assert "ROW_NUMBER() OVER (PARTITION BY" in plan.sql and "LEFT JOIN" in plan.sql
    assert q in plan.sql and "WITH " not in plan.sql
    # Fail-closed validator accepts it as one read-only query.
    sql_guard.validate_readonly_query(plan.sql, dialect=dialect)
    assert set(plan.match_columns) == {"v1", "v2"}


def test_warehouse_quoting_refuses_unquotable_names_and_connection_rules():
    from pycaret_server.featstore import warehouse as wh

    with pytest.raises(wh.NotPushable):
        wh.quote("postgres", 'a"b')
    with pytest.raises(wh.NotPushable):
        wh.quote("mysql", "a`b")
    a = wh.SourceSpec("postgres", {"connection_id": "c1"})
    assert wh.same_endpoint(a, wh.SourceSpec("postgres", {"connection_id": "c1"}))
    assert not wh.same_endpoint(a, wh.SourceSpec("postgres", {"connection_id": "c2"}))
    assert not wh.same_endpoint(a, wh.SourceSpec("mysql", {"connection_id": "c1"}))


def test_training_set_engine_validation_and_sql_endpoint(w):
    ds = _upload(w, _features_table(), "customer_features")
    fv = _create(w, ds).json()
    labels = _upload(w, pd.DataFrame({"client": ["C1"], "t": ["2026-02-15"]}), "labels")
    body = {"label_data_source_id": labels, "features": [{"feature_view_id": fv["id"]}]}
    r = w.client.post(f"{API}/workspaces/{w.ws}/training-sets/sql", json=body, headers=w.h("wsviewer"))
    assert r.status_code == 200 and r.json()["pushable"] is False  # csv uploads are not warehouses
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/training-sets",
        json={**body, "name": "x", "key_map": {"customer_id": "client"}, "timestamp_column": "t", "engine": "warehouse"},
        headers=w.h("editor"),
    )
    assert r.status_code == 409 and r.json()["code"] == "featstore_warehouse_unavailable"
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/training-sets",
        json={**body, "name": "x", "key_map": {"customer_id": "client"}, "timestamp_column": "t", "engine": "zzz"},
        headers=w.h("editor"),
    )
    assert r.status_code == 422 and r.json()["code"] == "featstore_engine_invalid"


# ------------------------------------------------------------ quarantine + import


def test_expression_and_aggregate_rules_and_quarantine_plan():
    from pycaret_server.dataval import rules

    df = pd.DataFrame({"a": [1, 2, 3, -4], "b": [10, 20, 30, 40]})
    plan = [
        {"id": "r1", "type": "expression", "params": {"expr": "a > 0"}},
        {"id": "r2", "type": "aggregate", "params": {"stat": "mean", "column": "b", "min": 0, "max": 100}},
    ]
    items, total, mask = rules.quarantine_plan(df, plan, limit=10)
    assert total == 1 and mask.tolist() == [False, False, False, True]
    assert items[0]["reasons"][0]["rule_id"] == "r1"


def test_import_great_expectations_and_pandera_without_the_packages():
    from pycaret_server.dataval import importers

    ge = json.dumps(
        {
            "expectation_suite_name": "orders",
            "expectations": [
                {"expectation_type": "expect_column_values_to_not_be_null", "kwargs": {"column": "id"}},
                {"expectation_type": "expect_column_values_to_be_between", "kwargs": {"column": "n", "min_value": 0, "max_value": 9}},
                {"expectation_type": "expect_column_values_to_be_in_set", "kwargs": {"column": "s", "value_set": ["a", "b"]}},
                {"expectation_type": "expect_something_custom_python", "kwargs": {}},
            ],
        }
    )
    res = importers.import_suite(ge, "great_expectations")
    assert len(res.rules) == 3 and len(res.skipped) == 1 and res.total == 4
    yml = (
        "schema_type: dataframe\nversion: 0.18.0\ncolumns:\n  id:\n    dtype: int64\n    nullable: false\n    unique: true\n"
        "  s:\n    dtype: str\n    checks:\n      isin: [a, b]\n"
    )
    res = importers.import_suite(yml, "pandera")
    assert res.rules and not [s for s in res.skipped if "isin" in json.dumps(s)]
    assert importers.detect(importers.parse_document(ge)) == "great_expectations"
    with pytest.raises(importers.ImportFailed):
        importers.import_suite("not: [valid", "pandera")


# ------------------------------------------------------- text / embedding drift


def test_text_and_embedding_drift_detect_shift():
    from pycaret_server.monitor2 import embed

    base_texts = ["great product works well", "love it, works great", "fine quality product"] * 30
    prof = embed.text_profile(base_texts)
    same = embed.text_drift(prof, base_texts)
    assert same["token_js"] < 0.05 and same["oov_rate"] == 0
    shifted = embed.text_drift(prof, ["zzz qqq xxx completely different vocabulary " * 5] * 50)
    assert shifted["token_js"] > 0.5 and shifted["oov_rate"] > 0.5 and shifted["length_psi"] > 0.2

    import numpy as np

    rng = np.random.default_rng(0)
    a = (rng.normal(size=(200, 8)) + 3).tolist()
    eprof = embed.embedding_profile(a)
    near = embed.embedding_drift(eprof, (rng.normal(size=(200, 8)) + 3).tolist())
    far = embed.embedding_drift(eprof, (rng.normal(size=(200, 8)) - 3).tolist())
    assert near["centroid_distance"] < 0.05 and far["centroid_distance"] > 1.0
    assert far["mmd"] > near["mmd"]
    assert embed.embedding_drift(eprof, [[1.0, 2.0]]) is None  # wrong dimension


def test_monitor_config_accepts_text_and_embedding_columns():
    from pycaret_server.errors import ApiError
    from pycaret_server.monitor2 import config as C

    cfg = C.validate({"text_columns": ["review"], "embedding_columns": ["vec"]}, features=["review", "vec"], task=None)
    assert cfg["text_columns"] == ["review"] and cfg["embedding_columns"] == ["vec"]
    with pytest.raises(ApiError) as e:
        C.validate({"text_columns": ["nope"]}, features=["review"], task=None)
    assert e.value.code == "monitor_unknown_column"
    assert "embedding_mmd" in C.CATALOG and C.CATALOG["text_token_js"]["family"] == "text_drift"
