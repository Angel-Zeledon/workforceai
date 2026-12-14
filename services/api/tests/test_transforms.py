"""Transform layer: references, DAG, engines, materialization, tests, backfill, pipeline steps."""

from __future__ import annotations

import threading
from collections.abc import Generator
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from pycaret_server.transforms import backfill as bf
from pycaret_server.transforms import jobs, model_tests, refs

API = "/api/v1"


# ------------------------------------------------------------------ pure units


def test_parse_and_dependencies():
    sql = "select * from [[model:a]] join [[data:Shop orders]] o on 1=1 where d > [[var:start]] and t = [[table:WH/public.t]]"
    deps = refs.dependencies(sql)
    assert deps == {"models": ["a"], "data": ["Shop orders"], "tables": ["WH/public.t"], "vars": ["start"]}
    assert refs.split_table("My WH/public.orders") == ("My WH", "public.orders")
    with pytest.raises(refs.RefError):
        refs.split_table("no-slash")


def test_check_syntax_rejects_bad_references():
    for bad in ("", "select [[model:Bad-Name]]", "select [[var:Start]]", "select [[model:a", "select [[table:x]]"):
        with pytest.raises(refs.RefError):
            refs.check_syntax(bad)
    refs.check_syntax("select 1 as x")


def test_substitute_aliases_subqueries_and_literals():
    out = refs.substitute(
        "select * from [[model:a]] where d >= [[var:start]]",
        {("model", "a"): "(select 1 as d)"},
        {"start": "2025-01-02"},
    )
    assert out == "select * from (select 1 as d) AS \"t_a\" where d >= '2025-01-02'"
    # the SQL already gives an alias: none is added
    out = refs.substitute("select x.d from [[model:a]] x", {("model", "a"): "(select 1 as d)"}, {})
    assert out == "select x.d from (select 1 as d) x"
    assert refs.literal(5) == "5" and refs.literal("12.5") == "12.5"
    for bad in ("1; drop table x", "a' or '1'='1", "x" * 200):
        with pytest.raises(refs.RefError):
            refs.literal(bad)
    with pytest.raises(refs.RefError):
        refs.substitute("select [[var:nope]]", {}, {})


def test_dag_order_layers_cycle_and_closure():
    g = {"c": ["b"], "b": ["a"], "a": [], "d": ["a"], "x": []}
    dag = refs.build_dag(g)
    assert dag["order"].index("a") < dag["order"].index("b") < dag["order"].index("c")
    assert dag["layers"][0] == ["a", "x"] and "d" in dag["layers"][1]
    assert refs.closure(g, ["b"], upstream=True, downstream=False) == ["a", "b"]
    assert refs.closure(g, ["b"], upstream=False, downstream=True) == ["b", "c"]
    assert refs.closure(g, ["b"], upstream=True, downstream=True) == ["a", "b", "c"]
    with pytest.raises(refs.RefError) as ei:
        refs.build_dag({"a": ["b"], "b": ["a"]})
    assert ei.value.code == "transform_cycle"


def test_partitions():
    d = bf.partitions("2025-01-30", "2025-02-02", "day", cap=50)
    assert [p["key"] for p in d] == ["2025-01-30", "2025-01-31", "2025-02-01", "2025-02-02"]
    assert d[-1] == {"key": "2025-02-02", "start": "2025-02-02", "end": "2025-02-03"}
    m = bf.partitions("2025-01-15", "2025-03-10", "month", cap=50)
    assert [p["key"] for p in m] == ["2025-01", "2025-02", "2025-03"]
    assert m[0]["end"] == "2025-02-01" and m[2]["end"] == "2025-03-11"
    w = bf.partitions("2025-01-01", "2025-01-15", "week", cap=50)
    assert len(w) == 3 and w[2]["end"] == "2025-01-16"
    h = bf.partitions("2025-01-01T00", "2025-01-01T02", "hour", cap=50)
    assert [p["key"] for p in h] == ["2025-01-01T00:00", "2025-01-01T01:00", "2025-01-01T02:00"]
    with pytest.raises(Exception) as e1:
        bf.partitions("2025-01-05", "2025-01-01", "day", cap=10)
    assert e1.value.code == "backfill_range_invalid"
    with pytest.raises(Exception) as e2:
        bf.partitions("2025-01-01", "2025-03-01", "day", cap=10)
    assert e2.value.code == "backfill_too_many_partitions"


def test_model_tests_normalize_and_run():
    tests = model_tests.normalize(
        [
            {"type": "not_null", "column": "id"},
            {"type": "unique", "columns": ["id"], "severity": "warn"},
            {"type": "relationships", "column": "cid", "to_model": "customers", "to_column": "id"},
        ]
    )
    assert [t["type"] for t in tests] == ["not_null", "unique", "relationships"]
    df = pd.DataFrame({"id": [1, 1, None], "cid": [1, 2, 9]})
    other = pd.DataFrame({"id": [1, 2]})
    status, results = model_tests.run(df, tests, load_other=lambda t: other)
    by = {r["type"]: r for r in results}
    assert status == "fail"
    assert by["not_null"]["status"] == "fail"
    assert by["unique"]["status"] == "warn"
    assert by["relationships"]["status"] == "fail" and by["relationships"]["count"] == 1
    assert model_tests.run(df, [], load_other=lambda t: None)[0] == "none"
    with pytest.raises(Exception) as ei:
        model_tests.normalize([{"type": "nope"}])
    assert ei.value.code == "transform_test_invalid"


def test_local_engine_joins_and_caps_rows():
    from pycaret_server.transforms import localsql
    from pycaret_server.transforms.errors import TransformError

    a = pd.DataFrame({"id": [1, 2, 3], "v": [1.0, 2.0, 3.0]})
    b = pd.DataFrame({"id": [1, 2], "w": ["x", "y"]})
    out, eng = localsql.run(
        'select a.id, a.v, b.w from "i_0" a join "i_1" b on a.id = b.id order by a.id',
        {"i_0": a, "i_1": b},
        timeout_seconds=20,
        max_rows=100,
    )
    assert eng in ("duckdb", "sqlite") and list(out["id"]) == [1, 2] and list(out["w"]) == ["x", "y"]
    with pytest.raises(TransformError) as ei:
        localsql.run('select * from "i_0"', {"i_0": a}, timeout_seconds=20, max_rows=2)
    assert ei.value.code == "transform_output_too_large"
    with pytest.raises(TransformError) as e2:
        localsql.run("select nope from missing_table", {}, timeout_seconds=20, max_rows=10)
    assert e2.value.code == "transform_sql_failed"


# ------------------------------------------------------------------ fixtures


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    sess_mod.session_factory = sessionmaker(bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False)
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    jobs.set_inline(True)
    with TestClient(create_app()) as c:
        yield c
    jobs.set_inline(False)
    get_settings.cache_clear()


@pytest.fixture
def env(client):
    r = client.post(
        f"{API}/setup/bootstrap",
        json={"email": "admin@example.com", "password": "supersecret", "display_name": "Admin", "workspace_name": "Default"},
    )
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=headers).json()[0]["id"]
    me = client.get(f"{API}/auth/me", headers=headers).json()["id"]
    return client, headers, ws, me


def _session():
    from pycaret_server.db import get_session

    return get_session()


def upload(env, name: str, df: pd.DataFrame) -> str:
    client, h, ws, _me = env
    r = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers=h,
        files={"file": (f"{name}.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": name},
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def mk_model(env, name: str, sql: str, **kw):
    client, h, ws, _me = env
    return client.post(f"{API}/workspaces/{ws}/transforms/models", headers=h, json={"name": name, "sql": sql, **kw})


def run_models(env, **body):
    client, h, ws, _me = env
    r = client.post(f"{API}/workspaces/{ws}/transforms/runs", headers=h, json=body)
    assert r.status_code == 202, r.text
    return client.get(f"{API}/transforms/runs/{r.json()['id']}", headers=h).json()


def model_status(run, name):
    return next(m for m in run["models"] if m["model_name"] == name)


RAW = pd.DataFrame({"id": [1, 2, 3, 4], "amount": [10.0, 20.0, 30.0, 40.0], "city": ["a", "b", "a", "c"], "day": ["2025-01-01", "2025-01-02", "2025-01-02", "2025-01-03"]})


# ------------------------------------------------------------------ models, versions, runs


def test_model_lifecycle_versions_and_dataset_versions(env):
    client, h, ws, _me = env
    upload(env, "raw", RAW)
    r = mk_model(env, "sales_by_city", "select city, sum(amount) as total from [[data:raw]] group by city", description="Totals", tags=["daily"])
    assert r.status_code == 201, r.text
    model = r.json()
    assert model["deps"]["data"] == ["raw"] and model["latest_version"] == 1

    run = run_models(env, models=["sales_by_city"])
    assert run["status"] == "succeeded", run
    m = model_status(run, "sales_by_city")
    assert m["status"] == "succeeded" and m["rows_out"] == 3 and m["dataset_version"] == 1
    assert m["engine"] in ("duckdb", "sqlite") and "i_0" in m["compiled_sql"]

    # same data again: no new version
    again = run_models(env, models=["sales_by_city"])
    assert model_status(again, "sales_by_city")["status"] == "unchanged"

    # a new SQL is a new model version and a new dataset version
    r = client.put(f"{API}/transforms/models/{model['id']}", headers=h, json={"sql": "select city, count(*) as n from [[data:raw]] group by city"})
    assert r.status_code == 200 and r.json()["latest_version"] == 2
    run3 = run_models(env, models=["sales_by_city"])
    assert model_status(run3, "sales_by_city")["dataset_version"] == 2
    vers = client.get(f"{API}/transforms/models/{model['id']}/versions", headers=h).json()
    assert [v["version"] for v in vers["items"]] == [2, 1] and "sum(amount)" in vers["items"][1]["sql"]

    # the output is a normal dataset
    cur = client.get(f"{API}/transforms/models/{model['id']}", headers=h).json()
    assert cur["data_source_id"] and cur["freshness"]["status"] == "fresh"
    ds = client.get(f"{API}/workspaces/{ws}/transforms/dag", headers=h).json()
    assert {n["id"] for n in ds["nodes"]} == {"model:sales_by_city", "data:raw"}
    # history
    hist = client.get(f"{API}/workspaces/{ws}/transforms/runs", headers=h).json()
    assert hist["total"] == 3


def test_dag_selection_view_inlining_and_order(env):
    client, h, ws, _me = env
    upload(env, "raw", RAW)
    assert mk_model(env, "clean", "select id, amount, city from [[data:raw]] where amount > 10").status_code == 201
    assert mk_model(env, "big", "select id, amount from [[model:clean]] where amount >= 30", materialize="view").status_code == 201
    assert mk_model(env, "report", "select count(*) as n, sum(amount) as total from [[model:big]]").status_code == 201

    dag = client.get(f"{API}/workspaces/{ws}/transforms/dag", headers=h).json()
    order = dag["order"]
    assert order.index("clean") < order.index("big") < order.index("report")
    assert {"from": "model:clean", "to": "model:big"} in dag["edges"]

    run = run_models(env)  # everything
    assert run["status"] == "succeeded", run
    assert run["plan"] == order
    assert model_status(run, "big")["dataset_id"] is None  # a view keeps nothing
    assert model_status(run, "report")["rows_out"] == 1

    only_report = run_models(env, models=["report"], upstream=True)
    assert only_report["plan"] == ["clean", "big", "report"]
    assert run_models(env, models=["clean"], downstream=True)["plan"] == ["clean", "big", "report"]


def test_cycle_unknown_ref_and_delete_in_use_are_refused(env):
    client, h, ws, _me = env
    upload(env, "raw", RAW)
    a = mk_model(env, "a", "select * from [[data:raw]]").json()
    assert mk_model(env, "b", "select * from [[model:a]]").status_code == 201
    r = client.put(f"{API}/transforms/models/{a['id']}", headers=h, json={"sql": "select * from [[model:b]]"})
    assert r.status_code == 422 and r.json()["code"] == "transform_cycle"
    r = mk_model(env, "c", "select * from [[model:ghost]]")
    assert r.status_code == 422 and r.json()["code"] == "transform_model_not_found"
    r = client.delete(f"{API}/transforms/models/{a['id']}", headers=h)
    assert r.status_code == 409 and r.json()["code"] == "transform_model_in_use"
    r = mk_model(env, "d", "select 1; drop table x")
    assert r.status_code == 201  # syntax is checked when it runs, against the engine's guard
    run = run_models(env, models=["d"])
    assert run["status"] == "failed" and model_status(run, "d")["error_code"] == "transform_sql_rejected"
    assert mk_model(env, "a", "select 1").json()["code"] == "transform_name_taken"
    assert mk_model(env, "Bad Name", "select 1").json()["code"] == "transform_model_name_invalid"


def test_failure_skips_downstream_and_run_is_partial(env):
    upload(env, "raw", RAW)
    assert mk_model(env, "ok_model", "select id from [[data:raw]]").status_code == 201
    assert mk_model(env, "broken", "select nope from [[data:raw]]").status_code == 201
    assert mk_model(env, "after_broken", "select * from [[model:broken]]").status_code == 201
    run = run_models(env)
    assert run["status"] == "partial"
    assert model_status(run, "broken")["status"] == "failed" and model_status(run, "broken")["error_code"] == "transform_sql_failed"
    after = model_status(run, "after_broken")
    assert after["status"] == "skipped" and after["error_code"] == "transform_upstream_failed"
    assert model_status(run, "ok_model")["status"] == "succeeded"
    assert run["summary"]["failed"] == 1 and run["summary"]["skipped"] == 1


def test_tests_gate_the_output(env):
    client, h, ws, _me = env
    upload(env, "raw", pd.DataFrame({"id": [1, 2, None], "city": ["a", "b", "c"]}))
    r = mk_model(env, "strict", "select id, city from [[data:raw]]", tests=[{"type": "not_null", "column": "id"}])
    assert r.status_code == 201
    run = run_models(env, models=["strict"])
    m = model_status(run, "strict")
    assert m["status"] == "failed" and m["error_code"] == "transform_tests_failed" and m["tests_status"] == "fail"
    assert m["dataset_id"] is None  # nothing was published
    assert any(t["status"] == "fail" for t in m["tests"])
    # a warn-only test publishes and reports
    mid = r.json()["id"]
    client.put(f"{API}/transforms/models/{mid}", headers=h, json={"tests": [{"type": "not_null", "column": "id", "severity": "warn"}]})
    run = run_models(env, models=["strict"])
    m = model_status(run, "strict")
    assert m["status"] == "succeeded" and m["tests_status"] == "warn" and m["dataset_version"] == 1
    # tests can be run on the stored output
    t = client.post(f"{API}/transforms/models/{mid}/test", headers=h).json()
    assert t["status"] == "warn" and t["rows"] == 3


def test_preview_and_docs(env):
    client, h, ws, _me = env
    upload(env, "raw", RAW)
    r = client.post(f"{API}/workspaces/{ws}/transforms/preview", headers=h, json={"sql": "select city, count(*) as n from [[data:raw]] group by city order by city"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [c["name"] for c in body["columns"]] == ["city", "n"] and body["rows"][0]["city"] == "a"
    r = client.post(f"{API}/workspaces/{ws}/transforms/preview", headers=h, json={"sql": "select * from [[data:missing]]"})
    assert r.status_code == 422 and r.json()["code"] == "transform_data_not_found"

    mk_model(env, "m1", "select city, sum(amount) as total from [[data:raw]] group by city", description="Totals per city", column_docs={"total": "Sum of amount"})
    mk_model(env, "m2", "select * from [[model:m1]]")
    run_models(env)
    docs = client.get(f"{API}/workspaces/{ws}/transforms/docs", headers=h).json()
    by = {d["name"]: d for d in docs["items"]}
    assert by["m1"]["read_by"] == ["m2"] and by["m2"]["reads"]["models"] == ["m1"]
    cols = {c["name"]: c for c in by["m1"]["columns"]}
    assert cols["total"]["description"] == "Sum of amount" and cols["city"]["dtype"]
    md = client.get(f"{API}/workspaces/{ws}/transforms/docs", headers=h, params={"format": "markdown"})
    assert md.status_code == 200 and "## m1" in md.text and "Sum of amount" in md.text


def test_lineage_edges_input_to_output(env):
    from pycaret_server.db import Lineage

    raw = upload(env, "raw", RAW)
    mk_model(env, "m1", "select * from [[data:raw]]")
    run_models(env)
    client, h, ws, _me = env
    out = client.get(f"{API}/workspaces/{ws}/transforms/models", headers=h).json()["items"][0]["data_source_id"]
    with _session() as s:
        edge = s.scalar(select(Lineage).where(Lineage.source_id == raw, Lineage.target_id == out))
        assert edge is not None and edge.relation == "derived_into" and edge.metadata_json == {"transform_model": "m1"}


# ------------------------------------------------------------------ sources with a driver


class QueryDriver:
    """A database that answers SQL (SQLite) and records what is written to it."""

    kind = "postgres"

    def __init__(self, path: Path) -> None:
        self.path = path
        self.queries: list[str] = []
        self.writes: list[tuple] = []

    def read_full(self, *, config, secret_value):
        q = config.get("query") or 'SELECT * FROM "orders"'
        self.queries.append(q)
        eng = create_engine(f"sqlite:///{self.path}")
        try:
            return pd.read_sql(q, eng)
        finally:
            eng.dispose()

    def write_frame(self, conn, table, frame, mode="append", keys=None):
        self.writes.append((conn.name, table, mode, keys, len(frame)))
        return len(frame)

    def write(self, df: pd.DataFrame) -> None:
        eng = create_engine(f"sqlite:///{self.path}")
        df.to_sql("orders", eng, index=False, if_exists="replace")
        eng.dispose()


@pytest.fixture
def database(tmp_path, monkeypatch):
    drv = QueryDriver(tmp_path / "shop.sqlite")
    drv.write(pd.DataFrame({"id": [1, 2, 3], "v": [10, 20, 30], "u": [1, 2, 3]}))
    import pycaret_server.datasources as ds_pkg

    original = ds_pkg.get_driver
    monkeypatch.setattr(ds_pkg, "get_driver", lambda kind: drv if kind == "postgres" else original(kind))
    return drv


def make_db_source(env, name="orders", config=None) -> str:
    from pycaret_server.db import DataSource

    _c, _h, ws, me = env
    with _session() as s:
        ds = DataSource(workspace_id=ws, name=name, kind="postgres", config=config or {"table": "orders"}, created_by=me)
        s.add(ds)
        s.commit()
        return ds.id


def refresh(ds_id, me, **kw):
    from pycaret_server import data_refresh as dr

    with _session() as s:
        return dr.refresh_data_source(s, ds_id, user_id=me, **kw)


def test_incremental_model_merges_by_key(env, database):
    client, h, ws, me = env
    src = make_db_source(env)
    refresh(src, me)
    r = mk_model(env, "inc", "select id, v, u from [[data:orders]]", materialize="incremental", unique_key=["id"], incremental_column="u")
    assert r.status_code == 201, r.text
    first = run_models(env, models=["inc"])
    assert model_status(first, "inc")["rows_out"] == 3 and model_status(first, "inc")["dataset_version"] == 1

    database.write(pd.DataFrame({"id": [1, 2, 3, 4], "v": [10, 21, 30, 40], "u": [1, 5, 3, 6]}))
    refresh(src, me)
    second = run_models(env, models=["inc"])
    m = model_status(second, "inc")
    assert m["rows_added"] == 2 and m["rows_out"] == 4 and m["dataset_version"] == 2
    from pycaret_server.api.data_sources import read_source_frame
    from pycaret_server.db import DataSource

    with _session() as s:
        out = s.get(DataSource, client.get(f"{API}/workspaces/{ws}/transforms/models", headers=h).json()["items"][0]["data_source_id"])
        df = read_source_frame(s, out).sort_values("id")
    assert list(df["id"]) == [1, 2, 3, 4] and list(df["v"]) == [10, 21, 30, 40]

    # full refresh rebuilds from scratch and finds the same content: no new version
    third = run_models(env, models=["inc"], full_refresh=True)
    assert model_status(third, "inc")["status"] == "unchanged"


def test_pushdown_to_the_source_and_write_back(env, database):
    from pycaret_server.db import Connection

    client, h, ws, me = env
    with _session() as s:
        conn = Connection(workspace_id=ws, name="Warehouse", kind="postgres", config={"host": "x"}, created_by=me)
        s.add(conn)
        s.commit()
        conn_id = conn.id
    r = mk_model(
        env, "pushed", "select id, v from [[table:Warehouse/orders]] where v >= [[var:min_v]]",
        engine="source", write_to={"connection_id": conn_id, "table": "analytics.pushed", "mode": "merge", "keys": ["id"]},
    )
    assert r.status_code == 201, r.text
    run = run_models(env, models=["pushed"], variables={"min_v": 20})
    m = model_status(run, "pushed")
    assert run["status"] == "succeeded", run
    assert m["engine"] == "source" and m["rows_out"] == 2 and m["rows_in"] == 0
    assert any('"orders"' in q and "v >= 20" in q for q in database.queries)  # filtered where the data lives
    assert database.writes == [("Warehouse", "analytics.pushed", "merge", ["id"], 2)]
    # a table reference cannot run locally
    bad = mk_model(env, "local_bad", "select * from [[table:Warehouse/orders]]", engine="duckdb")
    assert bad.status_code == 201
    run2 = run_models(env, models=["local_bad"])
    assert model_status(run2, "local_bad")["error_code"] == "transform_table_needs_source"


def test_write_back_without_driver_support_is_a_coded_failure(env, database, monkeypatch):
    from pycaret_server.db import Connection

    client, h, ws, me = env
    monkeypatch.setattr(type(database), "write_frame", None, raising=False)
    with _session() as s:
        conn = Connection(workspace_id=ws, name="WH", kind="postgres", config={}, created_by=me)
        s.add(conn)
        s.commit()
        cid = conn.id
    mk_model(env, "w", "select id from [[table:WH/orders]]", engine="source", write_to={"connection_id": cid, "table": "t.x", "mode": "append"})
    run = run_models(env, models=["w"])
    assert model_status(run, "w")["error_code"] == "transform_write_unavailable"


def test_incremental_sync_of_a_source(env, database):
    from pycaret_server.db import DataSource

    client, h, ws, me = env
    src = make_db_source(env)
    r = client.put(f"{API}/data-sources/{src}/sync", headers=h, json={"mode": "incremental", "cursor_column": "u", "keys": ["id"]})
    assert r.status_code == 200 and r.json()["supported"] and r.json()["sync"]["mode"] == "incremental"
    refresh(src, me)
    assert client.get(f"{API}/data-sources/{src}/sync", headers=h).json()["state"]["cursor"] == 3
    database.queries.clear()

    database.write(pd.DataFrame({"id": [1, 2, 3, 4, 5], "v": [10, 99, 30, 40, 50], "u": [1, 2, 3, 4, 5]}))
    res = refresh(src, me)
    assert res.status == "updated"
    assert any("WHERE" in q and '"u" > 3' in q for q in database.queries)  # only the delta was asked for
    state = client.get(f"{API}/data-sources/{src}/sync", headers=h).json()["state"]
    assert state["cursor"] == 5 and state["delta_rows"] == 2 and state["full"] is False
    # the stored copy has all five rows (id 2 keeps the old value: its cursor did not move)
    from pycaret_server import data_refresh as dr

    with _session() as s:
        snap = dr.active_snapshot(s, s.get(DataSource, src))
        assert snap.row_count == 5

    # full forces a complete read
    database.queries.clear()
    refresh(src, me, full=True)
    assert all("WHERE" not in q for q in database.queries)
    assert client.get(f"{API}/data-sources/{src}/sync/reset", headers=h).status_code in (404, 405)
    assert client.post(f"{API}/data-sources/{src}/sync/reset", headers=h).json()["state"] is None
    bad = client.put(f"{API}/data-sources/{src}/sync", headers=h, json={"mode": "incremental", "cursor_column": "u"})
    assert bad.status_code == 422 and bad.json()["code"] == "sync_invalid"
    up = upload(env, "csv", RAW)
    unsupported = client.put(f"{API}/data-sources/{up}/sync", headers=h, json={"mode": "append", "cursor_column": "id"})
    assert unsupported.status_code == 422 and unsupported.json()["code"] == "sync_unsupported_source"


# ------------------------------------------------------------------ backfill


def test_backfill_models_by_partition_with_retry(env, monkeypatch):
    client, h, ws, _me = env
    upload(env, "raw", RAW)
    mk_model(env, "daily", "select id, amount, day from [[data:raw]] where day >= [[var:start]] and day < [[var:end]]")
    from pycaret_server.transforms import runner

    real = runner.run_model
    calls: dict[str, int] = {}

    def flaky(db, ctx, model, **kw):
        key = str(ctx.vars.get("key"))
        calls[key] = calls.get(key, 0) + 1
        if key == "2025-01-02" and calls[key] == 1:
            raise runner.TransformError("transform_source_failed", "boom", retryable=False)
        return real(db, ctx, model, **kw)

    monkeypatch.setattr(runner, "run_model", flaky)
    r = client.post(
        f"{API}/workspaces/{ws}/transforms/backfills", headers=h,
        json={"start": "2025-01-01", "end": "2025-01-03", "granularity": "day", "selection": {"models": ["daily"]}, "concurrency": 2, "max_retries": 1},
    )
    assert r.status_code == 202, r.text
    bid = r.json()["id"]
    body = r.json()
    for _ in range(12):
        if body["status"] != "running":
            break
        body = client.get(f"{API}/transforms/backfills/{bid}", headers=h).json()
    assert body["status"] == "succeeded", body
    assert body["counts"]["succeeded"] == 3 and calls["2025-01-02"] == 2  # retried once
    p = {x["key"]: x for x in body["partitions"]}
    assert p["2025-01-02"]["attempts"] == 2 and p["2025-01-01"]["attempts"] == 1
    runs = client.get(f"{API}/workspaces/{ws}/transforms/runs", headers=h).json()["items"]
    assert {r["partition_key"] for r in runs} == {"2025-01-01", "2025-01-02", "2025-01-03"}
    assert all(r["trigger"] == "backfill" for r in runs)


def test_backfill_gives_up_after_retries_and_validates_range(env, monkeypatch):
    client, h, ws, _me = env
    upload(env, "raw", RAW)
    mk_model(env, "daily", "select id from [[data:raw]] where day = [[var:key]]")
    from pycaret_server.transforms import runner

    def always(db, ctx, model, **kw):
        raise runner.TransformError("transform_sql_failed", "bad", reason="x")

    monkeypatch.setattr(runner, "run_model", always)
    r = client.post(f"{API}/workspaces/{ws}/transforms/backfills", headers=h, json={"start": "2025-01-01", "end": "2025-01-01", "selection": {"models": ["daily"]}, "max_retries": 1})
    body = r.json()
    for _ in range(8):
        if body["status"] != "running":
            break
        body = client.get(f"{API}/transforms/backfills/{body['id']}", headers=h).json()
    assert body["status"] == "failed" and body["partitions"][0]["attempts"] == 2
    bad = client.post(f"{API}/workspaces/{ws}/transforms/backfills", headers=h, json={"start": "2025-02-01", "end": "2025-01-01", "selection": {"models": ["daily"]}})
    assert bad.status_code == 422 and bad.json()["code"] == "backfill_range_invalid"
    many = client.post(f"{API}/workspaces/{ws}/transforms/backfills", headers=h, json={"start": "2020-01-01", "end": "2025-01-01", "selection": {"models": ["daily"]}})
    assert many.status_code == 422 and many.json()["code"] == "backfill_too_many_partitions"


# ------------------------------------------------------------------ pipeline steps


def _ctx(db, ws, user, type_, params, run_params=None):
    from pycaret_server.pipedag.steps import StepContext

    return StepContext(
        db=db, run_id="r1", workspace_id=ws, pipeline_id="p1", user_id=user, step_id="s", key="s", type=type_,
        attempt=1, params=params, run_params=run_params or {}, upstream={}, cancel_event=threading.Event(),
    )


def test_steps_are_registered_in_the_catalogue():
    from pycaret_server.pipedag import catalog, steps

    for t in ("sql_model", "sync_source", "export", "wait_for", "for_each"):
        assert t in catalog.STEP_TYPES and t in steps.HANDLERS
    assert next(s for s in catalog.step_type_catalog() if s["type"] == "wait_for")["waits"] is True


def test_for_each_and_sql_model_steps(env):
    from pycaret_server.pipedag import steps_data

    client, h, ws, me = env
    upload(env, "raw", RAW)
    mk_model(env, "daily", "select id, day from [[data:raw]] where day >= [[var:start]] and day < [[var:end]]")
    with _session() as s:
        out = steps_data.for_each(_ctx(s, ws, me, "for_each", {"start": "2025-01-01", "end": "2025-01-03"}))
        assert out["count"] == 3 and out["items"][1] == {"key": "2025-01-02", "start": "2025-01-02", "end": "2025-01-03"}
        res = steps_data.sql_model(
            _ctx(s, ws, me, "sql_model", {"models": ["daily"]}, {"partition_start": "2025-01-02", "partition_end": "2025-01-03", "partition_key": "2025-01-02"})
        )
        assert res["status"] == "succeeded" and res["models"][0]["rows_out"] == 2
        bad = _ctx(s, ws, me, "sql_model", {"models": ["nope"]})
        with pytest.raises(Exception) as ei:
            steps_data.sql_model(bad)
        assert ei.value.code == "transform_model_not_found"
    # a pipeline can contain these steps
    spec = {"name": "p_de", "steps": [
        {"id": "parts", "type": "for_each", "params": {"start": "2025-01-01", "end": "2025-01-03"}},
        {"id": "build", "type": "sql_model", "needs": ["parts"], "foreach": "{{ steps.parts.output.items }}", "params": {"models": ["daily"], "variables": {"start": "{{ item.start }}", "end": "{{ item.end }}"}}},
        {"id": "wait", "type": "wait_for", "needs": ["build"], "params": {"data_source_id": "x", "max_age_hours": 1}},
    ]}
    r = client.post(f"{API}/workspaces/{ws}/orchestration/pipelines", headers=h, json={"spec": spec})
    assert r.status_code == 201, r.text


def test_wait_for_step_waits_then_passes(env):
    from pycaret_server.pipedag import steps_data
    from pycaret_server.pipedag.steps import Waiting

    client, h, ws, me = env
    ds = upload(env, "raw", RAW)
    with _session() as s:
        ctx = _ctx(s, ws, me, "wait_for", {"data_source_id": ds, "since_run_start": True, "poll_seconds": 1})
        first = steps_data.wait_for(ctx)
        assert isinstance(first, Waiting) and first.release  # nothing newer than the start of the run
        done = steps_data.wait_for(_ctx(s, ws, me, "wait_for", {"data_source_id": ds, "max_age_hours": 1}))
        assert done["fresh"] is True


def test_sync_source_step(env, database):
    from pycaret_server.pipedag import steps_data

    _c, _h, ws, me = env
    src = make_db_source(env)
    with _session() as s:
        out = steps_data.sync_source(_ctx(s, ws, me, "sync_source", {"data_source_id": src}))
    assert out["status"] == "updated" and out["version"] == 1 and out["changed"] is True


def test_export_step_uses_the_driver_seam(env, database):
    from pycaret_server.db import Connection
    from pycaret_server.pipedag import steps_data

    _c, _h, ws, me = env
    ds = upload(env, "raw", RAW)
    with _session() as s:
        conn = Connection(workspace_id=ws, name="WH", kind="postgres", config={}, created_by=me)
        s.add(conn)
        s.commit()
        cid = conn.id
    with _session() as s:
        out = steps_data.export(_ctx(s, ws, me, "export", {"data_source_id": ds, "connection_id": cid, "table": "out.raw", "mode": "merge", "keys": ["id"]}))
    assert out["rows"] == 4 and database.writes[-1] == ("WH", "out.raw", "merge", ["id"], 4)


def test_pipeline_backfill_runs_once_per_partition(env):
    from pycaret_server.pipedag import engine
    from pycaret_server.pipedag.models import PipedagRun

    client, h, ws, _me = env
    engine.set_inline(True)
    try:
        spec = {"name": "p_bf", "steps": [{"id": "n", "type": "notify", "params": {"message": "partition"}}]}
        pid = client.post(f"{API}/workspaces/{ws}/orchestration/pipelines", headers=h, json={"spec": spec}).json()["id"]
        r = client.post(f"{API}/workspaces/{ws}/transforms/backfills", headers=h, json={"start": "2025-01-01", "end": "2025-01-02", "pipeline_id": pid, "concurrency": 1})
        assert r.status_code == 202, r.text
        body = r.json()
        for _ in range(10):
            if body["status"] != "running":
                break
            body = client.get(f"{API}/transforms/backfills/{body['id']}", headers=h).json()
        assert body["status"] == "succeeded", body
        with _session() as s:
            runs = list(s.scalars(select(PipedagRun).where(PipedagRun.trigger_kind == "backfill").order_by(PipedagRun.created_at)))
        assert [r.params["partition_start"] for r in runs] == ["2025-01-01", "2025-01-02"]
    finally:
        engine.set_inline(False)


def test_caps_are_enforced_and_listed(env, monkeypatch):
    client, h, ws, _me = env
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    lim = PlanLimits(max_transform_models=1, max_transform_runs_per_day=1, max_backfill_partitions=2)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws_id: ("free", lim))
    upload(env, "raw", RAW)
    assert mk_model(env, "one", "select id from [[data:raw]]").status_code == 201
    r = mk_model(env, "two", "select id from [[data:raw]]")
    assert r.status_code == 402 and r.json()["code"] == "transform_model_limit_reached"
    assert "upgrade" not in r.json()["detail"].lower()
    run_models(env, models=["one"])
    r = client.post(f"{API}/workspaces/{ws}/transforms/runs", headers=h, json={"models": ["one"]})
    assert r.status_code == 429 and r.json()["code"] == "transform_runs_per_day_reached"
    r = client.post(f"{API}/workspaces/{ws}/transforms/backfills", headers=h, json={"start": "2025-01-01", "end": "2025-01-05", "selection": {"models": ["one"]}})
    assert r.status_code == 422 and r.json()["code"] == "backfill_too_many_partitions"
    usage = client.get(f"{API}/workspaces/{ws}/transforms/usage", headers=h).json()
    assert usage["models"] == 1 and usage["models_max"] == 1 and usage["backfill_partitions_max"] == 2
    billing = client.get(f"{API}/workspaces/{ws}/billing", headers=h)
    if billing.status_code == 200:
        keys = {u["key"] for u in billing.json().get("usage", [])}
        assert {"transform_models", "transform_runs_today", "data_contracts"} <= keys
