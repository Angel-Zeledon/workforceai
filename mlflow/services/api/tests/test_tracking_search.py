"""Tracking search: filter parser, ordering, paging, SQL semantics and Python parity."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Base,
    Experiment,
    Project,
    Run,
    TrackingInput,
    TrackingKV,
    TrackingMetricLatest,
    TrackingRun,
    User,
    Workspace,
)
from pycaret_server.errors import ApiError
from pycaret_server.tracking.search import (
    Clause,
    Order,
    match_clauses,
    parse_filter,
    parse_order_by,
    search_runs,
)

T0 = 1_700_000_000_000


# ------------------------------------------------------------------ parser


def _fail(text: str | None = None, *, order: list[str] | None = None) -> ApiError:
    with pytest.raises(ApiError) as info:
        if order is not None:
            parse_order_by(order)
        else:
            parse_filter(text)
    err = info.value
    assert err.status_code == 422
    assert err.code == "tracking_search_invalid"
    assert isinstance(err.params["position"], int)
    assert err.params["reason"]
    return err


def test_empty_filter() -> None:
    assert parse_filter(None) == []
    assert parse_filter("   ") == []


@pytest.mark.parametrize("op", ["=", "!=", "<", "<=", ">", ">="])
def test_numeric_operators_on_metrics(op: str) -> None:
    (c,) = parse_filter(f"metrics.acc {op} 0.5")
    assert (c.kind, c.key, c.op, c.value) == ("metric", "acc", op, 0.5)


def test_operators_without_spaces_and_not_equal_alias() -> None:
    (c,) = parse_filter("metrics.acc>=0.5")
    assert (c.op, c.value) == (">=", 0.5)
    (c,) = parse_filter("metrics.acc<>1")
    assert (c.op, c.value) == ("!=", 1)


@pytest.mark.parametrize(
    ("text", "value"),
    [("5", 5), ("-5", -5), ("+3", 3), ("0.25", 0.25), (".5", 0.5), ("-1e-3", -0.001), ("2E3", 2000.0)],
)
def test_number_values(text: str, value: float) -> None:
    (c,) = parse_filter(f"metrics.x = {text}")
    assert c.value == value


@pytest.mark.parametrize(
    ("text", "op"),
    [
        ("params.a = 'x'", "="),
        ("params.a != 'x'", "!="),
        ("params.a LIKE 'x%'", "like"),
        ("params.a ilike 'x%'", "ilike"),
        ("params.a Like 'x%'", "like"),
    ],
)
def test_string_operators(text: str, op: str) -> None:
    (c,) = parse_filter(text)
    assert (c.kind, c.key, c.op, c.value) == ("param", "a", op, c.value)
    assert c.value in ("x", "x%")


def test_in_and_not_in_lists() -> None:
    (c,) = parse_filter("tags.t IN ('a', \"b\",'c')")
    assert (c.kind, c.op, c.value) == ("tag", "in", ("a", "b", "c"))
    (c,) = parse_filter("tags.t not in ('a')")
    assert (c.op, c.value) == ("not in", ("a",))


def test_is_null_tests() -> None:
    (c,) = parse_filter("tags.t IS NULL")
    assert (c.op, c.value) == ("is null", None)
    (c,) = parse_filter("metrics.m is not null")
    assert (c.op, c.value) == ("is not null", None)


def test_keys_with_dots_dashes_slashes_and_quotes() -> None:
    assert parse_filter("params.model.lr = 'x'")[0].key == "model.lr"
    assert parse_filter("metrics.system/cpu_percent < 80")[0].key == "system/cpu_percent"
    assert parse_filter("tags.my-tag = 'x'")[0].key == "my-tag"
    assert parse_filter("params.`my key` = 'x'")[0].key == "my key"
    assert parse_filter('params."my key" = "x"')[0].key == "my key"
    assert parse_filter("params.'my key' = 'x'")[0].key == "my key"


def test_string_escapes() -> None:
    assert parse_filter("params.a = 'it''s'")[0].value == "it's"
    assert parse_filter("params.a = 'it\\'s'")[0].value == "it's"
    assert parse_filter("params.a = 'a\\\\b'")[0].value == "a\\b"
    assert parse_filter("params.a = 'a\\%b'")[0].value == "a\\%b"
    assert parse_filter('params.a = "say ""hi"""')[0].value == 'say "hi"'


def test_number_for_text_field_keeps_its_spelling() -> None:
    assert parse_filter("params.lr = 0.10")[0].value == "0.10"
    assert parse_filter("params.n IN (1, 2)")[0].value == ("1", "2")


def test_attributes_and_aliases() -> None:
    assert parse_filter("attributes.run_id = 'x'")[0].key == "run_id"
    assert parse_filter("attribute.run_name = 'x'")[0].key == "run_name"
    c = parse_filter("attributes.created > 5")[0]
    assert (c.kind, c.key, c.value) == ("attribute", "start_time", 5)
    for name in ("end_time", "duration"):
        assert parse_filter(f"attributes.{name} <= 10")[0].key == name
    for name in ("user_id", "parent_run_id", "experiment_id"):
        assert parse_filter(f"attributes.{name} = 'x'")[0].key == name


def test_status_values_are_mapped() -> None:
    expected = {
        "running": "running",
        "RUNNING": "running",
        "SCHEDULED": "running",
        "FINISHED": "succeeded",
        "succeeded": "succeeded",
        "FAILED": "failed",
        "KILLED": "cancelled",
        "cancelled": "cancelled",
    }
    for given, ours in expected.items():
        assert parse_filter(f"attributes.status = '{given}'")[0].value == ours
    (c,) = parse_filter("attributes.status IN ('FINISHED', 'KILLED')")
    assert c.value == ("succeeded", "cancelled")


def test_dataset_fields() -> None:
    for name in ("name", "digest", "context"):
        c = parse_filter(f"datasets.{name} = 'x'")[0]
        assert (c.kind, c.key) == ("dataset", name)


def test_and_is_case_insensitive_and_multiple_clauses() -> None:
    cs = parse_filter("metrics.a > 1 and params.b = 'x' AnD tags.c != 'y'")
    assert [c.kind for c in cs] == ["metric", "param", "tag"]


def test_or_is_refused_with_position() -> None:
    err = _fail("metrics.a > 1 OR metrics.b > 2")
    assert err.params["position"] == 14
    assert "OR" in err.params["reason"]


def test_parentheses_grouping_refused() -> None:
    _fail("(metrics.a > 1)")


def test_error_positions() -> None:
    assert _fail("foo.bar = 1").params["position"] == 0
    assert _fail("params.a = abc").params["position"] == 11
    assert _fail("params.a = 'abc").params["position"] == 11
    assert _fail("params.a > 'x'").params["position"] == 9
    assert _fail("metrics.a = 'x'").params["position"] == 12
    assert _fail("metrics.a > 1 AND").params["position"] == 17
    assert _fail("metrics.a > 1 params.b = 'x'").params["position"] == 14


@pytest.mark.parametrize(
    "text",
    [
        "metrics.a",
        "metrics. > 1",
        "metrics.a IN (1, 2)",
        "metrics.a LIKE '1'",
        "attributes.nope = 'x'",
        "attributes.start_time = 'x'",
        "attributes.status = 'weird'",
        "datasets.source = 'x'",
        "params.a IN ()",
        "params.a IN ('x'",
        "params.a IN 'x'",
        "params.a NOT LIKE 'x'",
        "params.a IS 'x'",
        "params.a IS NOT 'x'",
        "params.a ! 'x'",
        "params.a = 'x' 'y'",
        "metrics.a = 1e999",
        "metrics.a = 12abc",
        "`x` = 1",
        "5 = 5",
        "params.a = 'tab\there'",
    ],
)
def test_invalid_filters(text: str) -> None:
    _fail(text)


def test_too_many_clauses() -> None:
    ok = " AND ".join(["metrics.a > 1"] * 20)
    assert len(parse_filter(ok)) == 20
    err = _fail(" AND ".join(["metrics.a > 1"] * 21))
    assert err.params["position"] == 360


def test_list_item_limit() -> None:
    ok = "(" + ",".join(["'x'"] * 100) + ")"
    assert len(parse_filter(f"params.a IN {ok}")[0].value) == 100
    too_many = "(" + ",".join(["'x'"] * 101) + ")"
    _fail(f"params.a IN {too_many}")


def test_filter_length_limit() -> None:
    _fail("params.a = '" + "x" * 4000 + "'")


def test_order_by_default_and_items() -> None:
    assert parse_order_by(None) == [Order("attribute", "start_time", True)]
    assert parse_order_by([]) == [Order("attribute", "start_time", True)]
    got = parse_order_by(
        ["metrics.acc DESC", "params.lr", "tags.t asc", "attributes.run_name ASC", "duration desc"]
    )
    assert got == [
        Order("metric", "acc", True),
        Order("param", "lr", False),
        Order("tag", "t", False),
        Order("attribute", "run_name", False),
        Order("attribute", "duration", True),
    ]
    assert parse_order_by(["attributes.created"]) == [Order("attribute", "start_time", False)]
    assert parse_order_by(["metrics.`a b` DESC"]) == [Order("metric", "a b", True)]


def test_order_by_errors() -> None:
    _fail(order=["metrics.a SIDEWAYS"])
    _fail(order=["metrics.a DESC extra"])
    _fail(order=["datasets.name"])
    _fail(order=["attributes.user_id"])
    _fail(order=["nonsense"])
    _fail(order=[""])
    _fail(order=["metrics.a"] * 6)


# ---------------------------------------------------------------- database


@dataclass
class World:
    db: Session
    user_id: str
    workspace_id: str
    exp_id: str
    other_exp_id: str
    facts: dict[str, dict[str, Any]] = field(default_factory=dict)  # run id -> python view
    ids: dict[str, str] = field(default_factory=dict)  # name -> run id

    def names(self, run_ids: list[str]) -> list[str]:
        back = {v: k for k, v in self.ids.items()}
        return [back[i] for i in run_ids]

    def search(self, filter_string: str | None = None, **kw: Any) -> list[str]:
        kw.setdefault("experiment_ids", [self.exp_id])
        kw.setdefault("order_by", ["attributes.start_time ASC"])
        kw.setdefault("max_results", 100)
        kw.setdefault("page_token", None)
        res = search_runs(self.db, filter_string=filter_string, **kw)
        return self.names(res.run_ids)


def _dt(ms: int) -> datetime:
    return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=ms)


def _add_run(
    w: World,
    name: str,
    *,
    status: str,
    start: int,
    end: int | None = None,
    params: dict[str, str] | None = None,
    tags: dict[str, str] | None = None,
    metrics: dict[str, float] | None = None,
    inputs: list[tuple[str, str, str]] | None = None,
    parent: str | None = None,
    deleted: bool = False,
    exp_id: str | None = None,
) -> str:
    db = w.db
    exp_id = exp_id or w.exp_id
    run = Run(
        experiment_id=exp_id,
        status=status,
        started_at=_dt(start),
        finished_at=_dt(end) if end is not None else None,
        duration_ms=float(end - start) if end is not None else None,
        created_by=w.user_id,
        source="code",
    )
    db.add(run)
    db.flush()
    parent_id = w.ids[parent] if parent else None
    db.add(
        TrackingRun(
            run_id=run.id,
            workspace_id=w.workspace_id,
            name=name,
            parent_run_id=parent_id,
            deleted_at=datetime.now(UTC) if deleted else None,
        )
    )
    for k, v in (params or {}).items():
        db.add(TrackingKV(run_id=run.id, kind="param", key=k, value=v))
    for k, v in (tags or {}).items():
        db.add(TrackingKV(run_id=run.id, kind="tag", key=k, value=v))
    for k, mv in (metrics or {}).items():
        db.add(TrackingMetricLatest(run_id=run.id, key=k, value=mv, step=0, ts_ms=start, point_id=1))
    datasets = []
    for ds_name, digest, ctx in inputs or []:
        db.add(TrackingInput(run_id=run.id, name=ds_name, digest=digest, context=ctx))
        datasets.append({"name": ds_name, "digest": digest, "context": ctx})
    db.commit()
    w.ids[name] = run.id
    if not deleted:
        w.facts[name] = {
            "metrics": dict(metrics or {}),
            "params": dict(params or {}),
            "tags": dict(tags or {}),
            "datasets": datasets,
            "attributes": {
                "run_id": run.id,
                "run_name": name,
                "status": status,
                "start_time": start,
                "end_time": end,
                "duration": float(end - start) if end is not None else None,
                "user_id": w.user_id,
                "parent_run_id": parent_id,
                "experiment_id": exp_id,
            },
        }
    return run.id


@pytest.fixture
def w(tmp_path) -> World:
    engine = create_engine(f"sqlite:///{tmp_path / 'search.db'}", future=True)
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    user = User(email="u@example.com")
    db.add(user)
    db.flush()
    ws = Workspace(name="ws", created_by=user.id)
    db.add(ws)
    db.flush()
    proj = Project(workspace_id=ws.id, name="p", created_by=user.id)
    db.add(proj)
    db.flush()
    exp = Experiment(project_id=proj.id, name="e1", task="tracking", created_by=user.id)
    other = Experiment(project_id=proj.id, name="e2", task="tracking", created_by=user.id)
    db.add_all([exp, other])
    db.commit()
    world = World(db, user.id, ws.id, exp.id, other.id)
    _add_run(
        world,
        "alpha",
        status="succeeded",
        start=T0,
        end=T0 + 60_000,
        params={"lr": "0.1", "model": "xgb"},
        tags={"team": "ml"},
        metrics={"acc": 0.9, "loss": 0.1},
        inputs=[("iris", "d1", "train")],
    )
    _add_run(
        world,
        "beta",
        status="failed",
        start=T0 + 1000,
        end=T0 + 2000,
        params={"lr": "0.01", "model": "rf"},
        tags={"team": "ml-ops"},
        metrics={"acc": 0.8},
        inputs=[("iris", "d1", "eval")],
    )
    _add_run(world, "gamma", status="running", start=T0 + 2000, params={"model": "xgb"})
    _add_run(
        world,
        "delta",
        status="cancelled",
        start=T0 + 3000,
        end=T0 + 4000,
        params={"lr": "1e-3"},
        metrics={"acc": 0.95},
        parent="alpha",
    )
    _add_run(
        world,
        "eps",
        status="succeeded",
        start=T0 + 4000,
        end=T0 + 5000,
        metrics={"acc": 0.99},
        deleted=True,
    )
    _add_run(world, "elsewhere", status="succeeded", start=T0 + 5000, exp_id=world.other_exp_id)
    yield world
    db.close()
    engine.dispose()


def test_no_filter_lists_active_runs_of_the_experiment(w: World) -> None:
    assert w.search() == ["alpha", "beta", "gamma", "delta"]


def test_views(w: World) -> None:
    assert w.search(view="deleted") == ["eps"]
    assert w.search(view="all") == ["alpha", "beta", "gamma", "delta", "eps"]
    assert w.search(view="active") == ["alpha", "beta", "gamma", "delta"]
    with pytest.raises(ApiError):
        w.search(view="nope")


def test_experiment_scoping(w: World) -> None:
    assert w.search(experiment_ids=[w.other_exp_id]) == ["elsewhere"]
    assert w.search(experiment_ids=[w.exp_id, w.other_exp_id])[-1] == "elsewhere"
    assert w.search(experiment_ids=[]) == []


def test_metric_comparisons(w: World) -> None:
    assert w.search("metrics.acc > 0.85") == ["alpha", "delta"]
    assert w.search("metrics.acc >= 0.9 AND metrics.loss < 0.2") == ["alpha"]
    assert w.search("metrics.acc = 0.8") == ["beta"]
    assert w.search("metrics.acc != 0.8") == ["alpha", "delta"]
    assert w.search("metrics.acc <= 0.8") == ["beta"]
    assert w.search("metrics.acc < 0.8") == []


def test_missing_key_is_null_not_a_match(w: World) -> None:
    assert w.search("metrics.acc IS NULL") == ["gamma"]
    assert w.search("metrics.loss IS NOT NULL") == ["alpha"]
    assert w.search("params.lr != '0.1'") == ["beta", "delta"]
    assert w.search("params.lr IS NULL") == ["gamma"]


def test_param_and_tag_text_operators(w: World) -> None:
    assert w.search("params.model = 'xgb'") == ["alpha", "gamma"]
    assert w.search("params.model IN ('rf', 'lgbm')") == ["beta"]
    assert w.search("params.model NOT IN ('rf')") == ["alpha", "gamma"]
    assert w.search("tags.team IN ('ml', 'ml-ops')") == ["alpha", "beta"]
    assert w.search("tags.team IS NULL") == ["gamma", "delta"]
    assert w.search("params.lr = 0.1") == ["alpha"]


def test_like_and_ilike(w: World) -> None:
    assert w.search("params.model LIKE 'x%'") == ["alpha", "gamma"]
    assert w.search("params.model LIKE 'XG%'") == []
    assert w.search("params.model ILIKE 'XG%'") == ["alpha", "gamma"]
    assert w.search("params.model LIKE '_f'") == ["beta"]
    assert w.search("tags.team LIKE 'ml%'") == ["alpha", "beta"]
    assert w.search("tags.team LIKE 'ml'") == ["alpha"]
    assert w.search("params.lr LIKE '0.0_'") == ["beta"]
    assert w.search("params.lr LIKE '1e-3'") == ["delta"]


def test_like_escapes(w: World) -> None:
    _add_run(w, "pct", status="succeeded", start=T0 + 6000, params={"note": "100%", "path": "a_b"})
    assert w.search("params.note LIKE '100\\%'") == ["pct"]
    assert w.search("params.note LIKE '10%'") == ["pct"]
    assert w.search("params.path LIKE 'a\\_b'") == ["pct"]
    assert w.search("params.path LIKE 'axb'") == []


def test_attribute_string_clauses(w: World) -> None:
    assert w.search("attributes.run_name = 'beta'") == ["beta"]
    assert w.search("attributes.run_name LIKE '%a'") == ["alpha", "beta", "gamma", "delta"]
    assert w.search(f"attributes.run_id = '{w.ids['gamma']}'") == ["gamma"]
    assert w.search(f"attributes.parent_run_id = '{w.ids['alpha']}'") == ["delta"]
    assert w.search("attributes.parent_run_id IS NULL") == ["alpha", "beta", "gamma"]
    assert w.search(f"attributes.user_id = '{w.user_id}'")[0] == "alpha"
    assert w.search(f"attributes.experiment_id = '{w.exp_id}'") == [
        "alpha",
        "beta",
        "gamma",
        "delta",
    ]


def test_status_names(w: World) -> None:
    assert w.search("attributes.status = 'FINISHED'") == ["alpha"]
    assert w.search("attributes.status = 'succeeded'") == ["alpha"]
    assert w.search("attributes.status = 'KILLED'") == ["delta"]
    assert w.search("attributes.status = 'SCHEDULED'") == ["gamma"]
    assert w.search("attributes.status IN ('SCHEDULED', 'failed')") == ["beta", "gamma"]
    assert w.search("attributes.status != 'running'") == ["alpha", "beta", "delta"]
    assert w.search("attributes.status NOT IN ('FINISHED', 'FAILED')") == ["gamma", "delta"]


def test_time_and_duration_comparisons(w: World) -> None:
    assert w.search(f"attributes.start_time >= {T0 + 2000}") == ["gamma", "delta"]
    assert w.search(f"attributes.created < {T0 + 1000}") == ["alpha"]
    assert w.search(f"attributes.start_time = {T0 + 1000}") == ["beta"]
    assert w.search(f"attributes.end_time > {T0 + 3500}") == ["alpha", "delta"]
    assert w.search(f"attributes.end_time > {T0 + 10_000}") == ["alpha"]
    assert w.search("attributes.end_time IS NULL") == ["gamma"]
    assert w.search("attributes.duration >= 1000") == ["alpha", "beta", "delta"]
    assert w.search("attributes.duration > 1000") == ["alpha"]
    assert w.search(f"attributes.start_time > {T0} AND attributes.start_time < {T0 + 3000}") == [
        "beta",
        "gamma",
    ]


def test_dataset_clauses(w: World) -> None:
    assert w.search("datasets.name = 'iris'") == ["alpha", "beta"]
    assert w.search("datasets.context = 'eval'") == ["beta"]
    assert w.search("datasets.digest IN ('d1', 'd2')") == ["alpha", "beta"]
    assert w.search("datasets.name LIKE 'ir%' AND datasets.context = 'train'") == ["alpha"]
    assert w.search("datasets.name IS NULL") == ["gamma", "delta"]
    assert w.search("datasets.name IS NOT NULL") == ["alpha", "beta"]
    assert w.search("datasets.name != 'iris'") == []


def test_combined_clauses(w: World) -> None:
    got = w.search("params.model = 'xgb' AND metrics.acc > 0.5 AND tags.team = 'ml'")
    assert got == ["alpha"]


def test_order_by_metric_missing_last_both_directions(w: World) -> None:
    assert w.search(order_by=["metrics.acc DESC"]) == ["delta", "alpha", "beta", "gamma"]
    assert w.search(order_by=["metrics.acc ASC"]) == ["beta", "alpha", "delta", "gamma"]
    assert w.search(order_by=["metrics.acc"]) == ["beta", "alpha", "delta", "gamma"]


def test_order_by_param_tag_attribute(w: World) -> None:
    assert w.search(order_by=["params.lr ASC"]) == ["beta", "alpha", "delta", "gamma"]
    assert w.search(order_by=["params.lr DESC"]) == ["delta", "alpha", "beta", "gamma"]
    # runs without the tag come last, newest first among themselves
    assert w.search(order_by=["tags.team DESC"]) == ["beta", "alpha", "delta", "gamma"]
    assert w.search(order_by=["attributes.run_name DESC"]) == ["gamma", "delta", "beta", "alpha"]
    assert w.search(order_by=["attributes.duration DESC"]) == ["alpha", "delta", "beta", "gamma"]
    assert w.search(order_by=["end_time ASC"]) == ["beta", "delta", "alpha", "gamma"]


def test_order_by_default_is_newest_first(w: World) -> None:
    assert w.search(order_by=None) == ["delta", "gamma", "beta", "alpha"]


def test_order_by_multiple_keys_and_tie_break(w: World) -> None:
    got = w.search(order_by=["params.model ASC", "metrics.acc DESC"])
    assert got == ["beta", "alpha", "gamma", "delta"]
    # equal key: newest start first, then id
    _add_run(w, "alpha2", status="succeeded", start=T0 + 7000, params={"model": "xgb"})
    got = w.search(order_by=["params.model ASC"])
    assert got[:4] == ["beta", "alpha2", "gamma", "alpha"]


def test_total_and_pagination(w: World) -> None:
    kw = {"experiment_ids": [w.exp_id], "filter_string": None, "order_by": ["metrics.acc DESC"]}
    seen: list[str] = []
    token = None
    pages = 0
    while True:
        res = search_runs(w.db, max_results=3, page_token=token, **kw)
        assert res.total == 4
        seen += w.names(res.run_ids)
        pages += 1
        token = res.next_page_token
        if token is None:
            break
    assert pages == 2
    assert seen == ["delta", "alpha", "beta", "gamma"]


def test_total_counts_the_filter_not_the_page(w: World) -> None:
    res = search_runs(
        w.db,
        experiment_ids=[w.exp_id],
        filter_string="metrics.acc > 0.5",
        order_by=None,
        max_results=1,
        page_token=None,
    )
    assert res.total == 3
    assert len(res.run_ids) == 1
    assert res.next_page_token is not None


def test_exact_last_page_has_no_token(w: World) -> None:
    res = search_runs(
        w.db,
        experiment_ids=[w.exp_id],
        filter_string=None,
        order_by=None,
        max_results=4,
        page_token=None,
    )
    assert len(res.run_ids) == 4
    assert res.next_page_token is None


def test_max_results_is_clamped(w: World) -> None:
    for given in (0, -5):
        res = search_runs(
            w.db,
            experiment_ids=[w.exp_id],
            filter_string=None,
            order_by=None,
            max_results=given,
            page_token=None,
        )
        assert len(res.run_ids) == 1
        assert res.total == 4
    res = search_runs(
        w.db,
        experiment_ids=[w.exp_id],
        filter_string=None,
        order_by=None,
        max_results=10**9,
        page_token=None,
    )
    assert len(res.run_ids) == 4


def _first_token(w: World, **kw: Any) -> str:
    args: dict[str, Any] = {
        "experiment_ids": [w.exp_id],
        "filter_string": None,
        "order_by": None,
        "max_results": 1,
        "page_token": None,
    }
    args.update(kw)
    token = search_runs(w.db, **args).next_page_token
    assert token
    return token


def test_page_token_must_match_the_query(w: World) -> None:
    token = _first_token(w)
    base: dict[str, Any] = {
        "experiment_ids": [w.exp_id],
        "filter_string": None,
        "order_by": None,
        "max_results": 1,
        "page_token": token,
    }
    assert search_runs(w.db, **base).run_ids  # same query: accepted
    for change in (
        {"filter_string": "metrics.acc > 0"},
        {"order_by": ["metrics.acc"]},
        {"view": "all"},
        {"experiment_ids": [w.exp_id, w.other_exp_id]},
    ):
        with pytest.raises(ApiError) as info:
            search_runs(w.db, **{**base, **change})
        assert info.value.code == "tracking_page_token_invalid"
        assert info.value.status_code == 422


def test_experiment_id_order_does_not_change_the_fingerprint(w: World) -> None:
    token = _first_token(w, experiment_ids=[w.exp_id, w.other_exp_id])
    res = search_runs(
        w.db,
        experiment_ids=[w.other_exp_id, w.exp_id],
        filter_string=None,
        order_by=None,
        max_results=1,
        page_token=token,
    )
    assert res.run_ids


@pytest.mark.parametrize("bad", ["not-a-token", "%%%", "e30", "eyJvIjogLTEsICJmIjogIngifQ"])
def test_malformed_page_token(w: World, bad: str) -> None:
    with pytest.raises(ApiError) as info:
        search_runs(
            w.db,
            experiment_ids=[w.exp_id],
            filter_string=None,
            order_by=None,
            max_results=10,
            page_token=bad,
        )
    assert info.value.code == "tracking_page_token_invalid"


def test_invalid_filter_surfaces_from_search(w: World) -> None:
    with pytest.raises(ApiError) as info:
        w.search("metrics.acc > 1 OR metrics.acc < 0")
    assert info.value.code == "tracking_search_invalid"
    assert info.value.params["position"] == 16


def test_only_code_runs_are_searched(w: World) -> None:
    automl = Run(
        experiment_id=w.exp_id,
        status="succeeded",
        started_at=_dt(T0),
        created_by=w.user_id,
        source=None,
    )
    w.db.add(automl)
    w.db.commit()
    assert automl.id not in [
        i
        for i in search_runs(
            w.db,
            experiment_ids=[w.exp_id],
            filter_string=None,
            order_by=None,
            max_results=100,
            page_token=None,
        ).run_ids
    ]


# ------------------------------------------------------------ python parity

PARITY_FILTERS = [
    "metrics.acc > 0.85",
    "metrics.acc >= 0.9 AND metrics.loss < 0.2",
    "metrics.acc != 0.8",
    "metrics.acc IS NULL",
    "metrics.loss IS NOT NULL",
    "params.model = 'xgb'",
    "params.model IN ('rf', 'lgbm')",
    "params.model NOT IN ('rf')",
    "params.lr != '0.1'",
    "params.lr IS NULL",
    "params.model LIKE 'x%'",
    "params.model LIKE 'XG%'",
    "params.model ILIKE 'XG%'",
    "params.model LIKE '_f'",
    "params.lr LIKE '0.0_'",
    "tags.team LIKE 'ml%'",
    "tags.team IS NULL",
    "tags.team IN ('ml', 'ml-ops')",
    "attributes.run_name = 'beta'",
    "attributes.parent_run_id IS NULL",
    "attributes.status = 'FINISHED'",
    "attributes.status = 'KILLED'",
    "attributes.status IN ('SCHEDULED', 'failed')",
    "attributes.status != 'running'",
    "attributes.status NOT IN ('FINISHED', 'FAILED')",
    f"attributes.start_time >= {T0 + 2000}",
    f"attributes.created < {T0 + 1000}",
    f"attributes.end_time > {T0 + 3500}",
    "attributes.end_time IS NULL",
    "attributes.duration >= 1000",
    "attributes.duration > 1000",
    "datasets.name = 'iris'",
    "datasets.context = 'eval'",
    "datasets.digest IN ('d1', 'd2')",
    "datasets.name IS NULL",
    "datasets.name IS NOT NULL",
    "datasets.name != 'iris'",
    "params.model = 'xgb' AND metrics.acc > 0.5 AND tags.team = 'ml'",
]


@pytest.mark.parametrize("text", PARITY_FILTERS)
def test_match_clauses_agrees_with_sql(w: World, text: str) -> None:
    clauses = parse_filter(text)
    in_sql = set(w.search(text))
    in_python = {
        name
        for name, f in w.facts.items()
        if f["attributes"]["experiment_id"] == w.exp_id and match_clauses(clauses, **f)
    }
    assert in_python == in_sql


def test_match_clauses_direct() -> None:
    clauses = parse_filter("metrics.m > 1 AND params.p = 'x' AND tags.t IS NULL")
    ok = {"metrics": {"m": 2}, "params": {"p": "x"}, "tags": {}, "attributes": {}}
    assert match_clauses(clauses, **ok)
    assert not match_clauses(clauses, **{**ok, "metrics": {"m": 1}})
    assert not match_clauses(clauses, **{**ok, "params": {}})
    assert not match_clauses(clauses, **{**ok, "tags": {"t": "v"}})
    assert match_clauses([], metrics={}, params={}, tags={}, attributes={})


def test_match_clauses_status_accepts_protocol_names_on_the_value_side() -> None:
    clauses = parse_filter("attributes.status = 'FINISHED'")
    base = {"metrics": {}, "params": {}, "tags": {}}
    assert match_clauses(clauses, attributes={"status": "succeeded"}, **base)
    assert match_clauses(clauses, attributes={"status": "FINISHED"}, **base)
    assert not match_clauses(clauses, attributes={"status": "failed"}, **base)


def test_match_clauses_datasets_argument() -> None:
    clauses = parse_filter("datasets.name = 'iris'")
    base = {"metrics": {}, "params": {}, "tags": {}, "attributes": {}}
    assert not match_clauses(clauses, **base)
    assert match_clauses(clauses, datasets=[{"name": "iris"}], **base)


def test_clause_is_a_plain_value_object() -> None:
    assert parse_filter("metrics.a > 1")[0] == Clause("metric", "a", ">", 1, 0)
