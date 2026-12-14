"""Data at scale: storage, profile, sampling, push-down, memory guard, backends, migration."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pa = pytest.importorskip("pyarrow")

from pycaret_server.scale.errors import ScaleError  # noqa: E402

SERVER = Path(__file__).resolve().parents[1] / "pycaret_server"


@pytest.fixture
def scale_env(tmp_path, monkeypatch):
    """Object store + local cache under tmp, small partitions so tests stay tiny."""
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{tmp_path / 'scale.db'}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_SCALE_LOCAL_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("PYCARET_SCALE_PARTITION_ROWS", "1000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _frame(n: int = 5000, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    y = np.where(rng.random(n) < 0.05, "rare", "common")
    return pd.DataFrame(
        {
            "id": np.arange(n),
            "x": rng.normal(size=n),
            "cat": rng.choice(["a", "b", "c"], size=n),
            "y": y,
            "t": pd.date_range("2024-01-01", periods=n, freq="min"),
        }
    )


def _write(frame: pd.DataFrame, dataset_id: str = "d1", **kw):
    from pycaret_server.scale.store import PartitionWriter

    w = PartitionWriter("w1", dataset_id, partition_rows=1000, **kw)
    for a in range(0, len(frame), 700):
        w.write(frame.iloc[a : a + 700])
    return w.close()


# ------------------------------------------------------------------ store


def test_writer_splits_into_parts_and_reads_back_in_order(scale_env):
    from pycaret_server.scale.store import iter_frames, read_frame

    frame = _frame()
    ds = _write(frame)
    assert ds.rows == len(frame)
    assert len(ds.parts) >= 5 and all(p.rows <= 1000 for p in ds.parts)
    assert ds.column_names == list(frame.columns)
    back = read_frame(ds, what="test")
    assert back["id"].tolist() == frame["id"].tolist()
    assert sum(len(f) for f in iter_frames(ds)) == len(frame)


def test_cap_fails_with_a_coded_error_or_truncates(scale_env):
    frame = _frame(3000)
    with pytest.raises(ScaleError) as e:
        _write(frame, "d2", max_rows=1500, on_cap="fail")
    assert e.value.code == "scale_extract_cap_exceeded" and e.value.status == 413
    ds = _write(frame, "d3", max_rows=1500, on_cap="truncate")
    assert ds.rows == 1500 and ds.truncated is True


def test_dataset_uris_are_scoped_to_their_workspace_and_id(scale_env):
    from pycaret_server.scale.store import is_dataset_uri

    uri = _write(_frame(1200), "d1").parts[0].uri
    assert is_dataset_uri(uri, "w1", "d1")
    assert not is_dataset_uri(uri, "w2", "d1")
    assert not is_dataset_uri(uri, "w1", "d9")
    assert not is_dataset_uri("../../etc/passwd", "w1", "d1")


# ------------------------------------------------------------------ profile


def test_out_of_core_profile_matches_pandas(scale_env):
    from pycaret_server.scale.profile import class_counts, column_stats, profile

    frame = _frame()
    frame.loc[::10, "x"] = np.nan
    ds = _write(frame)
    stats = {c["name"]: c for c in profile(ds)["columns"]}
    assert stats["x"]["count"] == len(frame)
    assert stats["x"]["missing"] == int(frame["x"].isna().sum())
    assert stats["x"]["mean"] == pytest.approx(frame["x"].mean(), rel=1e-6)
    assert stats["x"]["std"] == pytest.approx(frame["x"].std(ddof=0), rel=1e-4)
    assert stats["x"]["min"] == pytest.approx(frame["x"].min())
    assert sum(stats["x"]["histogram"]["counts"]) == int(frame["x"].notna().sum())
    assert stats["cat"]["distinct"] == 3
    assert class_counts(ds, "y") == frame["y"].value_counts().to_dict()
    assert "histogram" not in column_stats(ds)["x"]


# ------------------------------------------------------------------ sampling


def test_quotas_keep_every_class_and_the_total():
    from pycaret_server.scale.sampling import quotas

    q = quotas({"a": 100_000, "b": 900, "c": 10}, 1000, 50)
    assert sum(q.values()) == 1000
    assert q["c"] == 10 and q["b"] >= 50
    assert quotas({"a": 5, "b": 3}, 100, 50) == {"a": 5, "b": 3}


def test_stratified_sample_is_seeded_and_keeps_the_rare_class(scale_env):
    from pycaret_server.scale import sampling

    ds = _write(_frame())
    plan = sampling.plan(ds, rows=500, task="classification", target="y", seed=3)
    assert plan["strategy"] == "stratified"
    assert {c["value"] for c in plan["classes"]} == {"rare", "common"}
    a = sampling.draw(ds, plan)
    b = sampling.draw(ds, sampling.plan(ds, rows=500, task="classification", target="y", seed=3))
    assert len(a) <= 500 and (a["y"] == "rare").sum() >= 1
    assert a["id"].tolist() == b["id"].tolist()


def test_time_recent_takes_the_latest_rows_and_all_returns_everything(scale_env):
    from pycaret_server.scale import sampling

    frame = _frame(3000)
    ds = _write(frame)
    p = sampling.plan(ds, rows=200, task="time_series", time_column="t")
    sample = sampling.draw(ds, p)
    assert len(sample) == 200 and sample["id"].min() >= 2800
    everything = sampling.plan(ds, rows=2000, strategy="random")
    assert sampling.public_plan(everything)["total_rows"] == 3000


def test_sampling_errors_are_coded(scale_env):
    from pycaret_server.scale import sampling

    ds = _write(_frame(2000))
    for kwargs, code in (
        ({"strategy": "nope"}, "scale_sample_strategy_unknown"),
        ({"strategy": "stratified"}, "scale_sample_needs_target"),
        ({"strategy": "time_recent"}, "scale_sample_needs_time_column"),
        ({"target": "missing"}, "scale_column_not_found"),
    ):
        with pytest.raises(ScaleError) as e:
            sampling.plan(ds, rows=100, **kwargs)
        assert e.value.code == code
    with pytest.raises(ScaleError) as e:
        sampling.plan(ds, rows=0)
    assert e.value.code == "scale_sample_rows_out_of_range"


# ------------------------------------------------------------------ push-down


def test_pushdown_builds_quoted_sql_and_rejects_unknown_columns():
    from pycaret_server.scale import extract

    spec = extract.parse_pushdown(
        {
            "columns": ["a", "b"],
            "filters": [{"column": "a", "op": "gt", "value": 3}, {"column": "b", "op": "in", "value": ["x", "y"]}],
        },
        ["a", "b", "c"],
    )
    sql = extract.build_pushdown_sql("postgres", "SELECT * FROM t", spec)
    assert '"a"' in sql and "IN ('x', 'y')" in sql and "> 3" in sql
    with pytest.raises(ScaleError) as e:
        extract.parse_pushdown({"columns": ["nope"]}, ["a"])
    assert e.value.code == "scale_column_not_found"


def test_pushdown_aggregation_needs_a_group_and_values_are_safe_literals():
    from pycaret_server.scale import extract

    spec = extract.parse_pushdown(
        {"group_by": ["a"], "aggregations": [{"fn": "sum", "column": "b", "as": "total"}]}, ["a", "b"]
    )
    sql = extract.build_pushdown_sql("mysql", "SELECT * FROM t", spec)
    assert "GROUP BY" in sql and "SUM(" in sql and "`a`" in sql
    with pytest.raises(ScaleError):
        extract.parse_pushdown({"group_by": ["a"]}, ["a"])
    with pytest.raises(ScaleError) as e:
        extract.literal("postgres", "a\\b")
    assert e.value.code == "scale_pushdown_value_unsupported"


def test_spark_dialect_rejects_reflection_and_doubled_quotes():
    from pycaret_server.datasources import sql_guard

    ok = sql_guard.validate_readonly_query("SELECT `a` FROM `t` WHERE `a` > 1", dialect="spark")
    assert "SELECT" in ok
    for bad in ("SELECT reflect('java.lang.Runtime', 'exec', 'x') FROM t", "SELECT 'it''s' FROM t"):
        with pytest.raises(Exception):  # noqa: B017,PT011 - QueryRejectedError
            sql_guard.validate_readonly_query(bad, dialect="spark")


# ------------------------------------------------------------------ memory


def test_memory_admit_refuses_with_a_coded_413(scale_env, monkeypatch):
    from pycaret_server.config import get_settings
    from pycaret_server.scale import memory

    monkeypatch.setenv("PYCARET_SCALE_MEMORY_BUDGET_BYTES", str(50 * 1024 * 1024))
    get_settings.cache_clear()
    assert memory.budget_bytes() == 50 * 1024 * 1024
    memory.admit(1000, 100.0, what="test")  # small: fine
    with pytest.raises(ScaleError) as e:
        memory.admit(50_000_000, 100.0, what="the table")
    assert e.value.code == "scale_would_exceed_memory" and e.value.status == 413
    d = memory.describe(1000, 100.0)
    assert d["fits_in_memory"] is True and d["memory_budget_bytes"] == 50 * 1024 * 1024


# ------------------------------------------------------------------ backends


def test_backends_catalogue_degrades_without_optional_packages(scale_env):
    from pycaret_server.scale import backends

    names = [b["name"] for b in backends.catalogue()]
    assert names == ["queue", "ray", "dask"]
    with pytest.raises(ScaleError) as e:
        backends.get_backend("nope")
    assert e.value.code == "scale_backend_unknown"
    ray = backends.get_backend("ray")
    with pytest.raises(ScaleError) as e:  # no address configured on a test server
        ray.check()
    assert e.value.code in ("scale_backend_not_configured", "scale_backend_unavailable")


def test_local_backend_returns_exceptions_in_place(scale_env):
    from pycaret_server.scale.backends import LocalBackend

    def fn(x):
        if x == 2:
            raise ValueError("boom")
        return x * 10

    out = LocalBackend().map(fn, [1, 2, 3])
    assert out[0] == 10 and out[2] == 30 and isinstance(out[1], ValueError)


def test_custom_backend_can_be_registered_for_the_hpo_launcher(scale_env):
    from pycaret_server.scale import backends

    class Mine:
        name = "mine"

        def check(self):
            return None

        def describe(self):
            return {"name": "mine", "available": True, "detail": ""}

        def map(self, fn, items):
            return [fn(i) for i in items]

        def map_predict(self, model_blob, inputs):
            return []

    backends.register_backend("mine", Mine())
    assert backends.get_backend("mine").map(lambda v: v + 1, [1, 2]) == [2, 3]


# ------------------------------------------------------------------ optional engine


def test_recipe_connection_answers_a_coded_501_without_duckdb(monkeypatch):
    import builtins

    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "duckdb":
            raise ImportError("no duckdb")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    from pycaret_server.scale import recipes

    with pytest.raises(ScaleError) as e:
        recipes.connect()
    assert e.value.code == "scale_backend_unavailable" and e.value.status == 501


# ------------------------------------------------------------------ migration


def test_migration_has_a_unique_revision_and_one_head():
    versions = SERVER / "migrations" / "versions"
    revs, downs, parent = {}, set(), {}
    for f in versions.glob("*.py"):
        tree = ast.parse(f.read_text())
        vals = {}
        for n in tree.body:
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
                if n.targets[0].id in ("revision", "down_revision"):
                    vals[n.targets[0].id] = ast.literal_eval(n.value)
        if "revision" in vals:
            assert vals["revision"] not in revs, f"duplicate revision in {f.name}"
            revs[vals["revision"]] = f.name
            d = vals.get("down_revision")
            parent[vals["revision"]] = d
            downs.update(d if isinstance(d, (tuple, list)) else [d])
    heads = [r for r in revs if r not in downs]
    assert len(heads) == 1, heads
    assert "9c358a07e5db" in revs and re.fullmatch(r"[0-9a-f]{12}", "9c358a07e5db")
    # On the linear chain: walking down from the single head reaches this revision.
    node, seen = heads[0], set()
    while node is not None and node != "9c358a07e5db":
        assert node not in seen
        seen.add(node)
        node = parent.get(node)
    assert node == "9c358a07e5db"


def test_migration_creates_and_drops_the_two_tables(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    root = SERVER.parent
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER / "migrations"))
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg.set_main_option("sqlalchemy.url", url)
    import os

    os.environ["PYCARET_DATABASE_URL"] = url
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    command.upgrade(cfg, "9c358a07e5db")
    tables = set(inspect(create_engine(url)).get_table_names())
    assert {"scale_datasets", "scale_tasks"} <= tables
    command.downgrade(cfg, "-1")
    tables = set(inspect(create_engine(url)).get_table_names())
    assert not ({"scale_datasets", "scale_tasks"} & tables)


# ------------------------------------------------------------------ DuckDB recipes (extra `scale`)


@pytest.fixture
def builder():
    duckdb = pytest.importorskip("duckdb")
    from pycaret_server.scale.recipes import _Builder

    con = duckdb.connect(":memory:")
    yield _Builder(con), con
    con.close()


def _rows(con, view):
    return con.execute(f'SELECT * FROM "{view}" ORDER BY 1, 2').fetchall()


def test_dedupe_is_deterministic_and_follows_a_sort_before_it(builder):
    b, con = builder
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1, 'b', 5), (1, 'a', 9), (2, 'z', 1), (1, 'c', 7)) v(k, name, score)")
    b.view("src", "SELECT * FROM t")
    # No sort: the row that sorts first (or last) by all columns wins, every time.
    b.step({"id": "first", "op": "dedupe", "source": "src", "columns": ["k"], "keep": "first"})
    b.step({"id": "last", "op": "dedupe", "source": "src", "columns": ["k"], "keep": "last"})
    assert _rows(con, "first") == [(1, "a", 9), (2, "z", 1)]
    assert _rows(con, "last") == [(1, "c", 7), (2, "z", 1)]
    # A sort just before says which row is "first".
    b.step({"id": "srt", "op": "sort", "source": "src", "by": [{"column": "score", "ascending": False}]})
    b.step({"id": "top", "op": "dedupe", "source": "srt", "columns": ["k"], "keep": "first"})
    b.step({"id": "bottom", "op": "dedupe", "source": "srt", "columns": ["k"], "keep": "last"})
    assert _rows(con, "top") == [(1, "a", 9), (2, "z", 1)]
    assert _rows(con, "bottom") == [(1, "b", 5), (2, "z", 1)]
    b.step({"id": "none", "op": "dedupe", "source": "src", "columns": ["k"], "keep": "none"})
    assert _rows(con, "none") == [(2, "z", 1)]


def _asof_setup(b, con):
    con.execute(
        "CREATE TABLE ev_t AS SELECT * FROM (VALUES "
        "(1, DATE '2024-01-10'), (1, DATE '2024-01-20'), (2, DATE '2024-03-01')) v(cid, d)"
    )
    con.execute(
        "CREATE TABLE px_t AS SELECT * FROM (VALUES "
        "(1, DATE '2024-01-08', 10), (1, DATE '2024-01-22', 20), (2, DATE '2023-01-01', 99)) v(cid, rd, price)"
    )
    b.view("ev", "SELECT * FROM ev_t")
    b.view("px", "SELECT * FROM px_t")


def _join_step(direction, tolerance=None, how="left"):
    as_of = {"left": "d", "right": "rd", "direction": direction}
    if tolerance is not None:
        as_of["tolerance_days"] = tolerance
    return {
        "id": "j", "op": "join", "source": "ev", "with": "px", "how": how, "suffix": "_r",
        "keys": [{"left": "cid", "right": "cid"}], "as_of": as_of,
    }


def test_asof_tolerance_turns_a_far_match_into_no_match(builder):
    b, con = builder
    _asof_setup(b, con)
    b.step(_join_step("backward"))
    got = {(r[0], str(r[1])): r[3] for r in con.execute('SELECT * FROM "j"').fetchall()}
    assert got[(1, "2024-01-10")] == 10 and got[(2, "2024-03-01")] == 99
    b.step({**_join_step("backward", tolerance=30), "id": "j30"})
    got = {(r[0], str(r[1])): r[3] for r in con.execute('SELECT * FROM "j30"').fetchall()}
    assert got[(1, "2024-01-10")] == 10 and got[(2, "2024-03-01")] is None
    b.step({**_join_step("backward", tolerance=30, how="inner"), "id": "ji"})
    assert len(con.execute('SELECT * FROM "ji"').fetchall()) == 2


def test_asof_nearest_takes_the_closer_side(builder):
    b, con = builder
    _asof_setup(b, con)
    b.step(_join_step("nearest"))
    got = {(r[0], str(r[1])): r[3] for r in con.execute('SELECT * FROM "j"').fetchall()}
    # 2024-01-10: 2 days after the 8th, 12 before the 22nd -> the 8th (price 10).
    # 2024-01-20: 12 after the 8th, 2 before the 22nd -> the 22nd (price 20).
    assert got[(1, "2024-01-10")] == 10 and got[(1, "2024-01-20")] == 20
    assert len(got) == 3  # one row per left row, no duplicates from the two passes
    b.step({**_join_step("nearest", tolerance=1), "id": "jt"})
    tight = {(r[0], str(r[1])): r[3] for r in con.execute('SELECT * FROM "jt"').fetchall()}
    assert all(v is None for v in tight.values())
