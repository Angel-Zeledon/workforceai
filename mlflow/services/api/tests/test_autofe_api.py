"""Automatic feature engineering over the API: start, follow, stop, keep, roles, caps."""

from __future__ import annotations

import io
import time

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from _timeouts import scaled


def _frame(n: int = 600, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    a, b = rng.uniform(1, 10, n), rng.uniform(1, 10, n)
    return pd.DataFrame(
        {
            "a": a,
            "b": b,
            "region": rng.choice(["n", "s", "e"], n),
            "when": (
                pd.Timestamp("2023-01-01") + pd.to_timedelta(rng.integers(0, 300, n), unit="D")
            ).astype(str),
            "y": (a / b > 1.0).astype(int),
        }
    )


def _upload(w: World, df: pd.DataFrame, name: str = "d") -> str:
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        files={"file": (f"{name}.csv", buf.getvalue(), "text/csv")},
        data={"name": name},
    )
    assert r.status_code < 300, r.text
    return r.json()["id"]


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _url(w: World, tail: str = "") -> str:
    return f"/api/v1/projects/{w.project}/autofe-jobs{tail}"


def _wait(w: World, job_id: str, who: str = "admin") -> dict:
    deadline = time.time() + scaled(180)
    while time.time() < deadline:
        job = w.client.get(f"/api/v1/autofe-jobs/{job_id}", headers=w.h(who)).json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.4)
    raise AssertionError("the search did not finish")


def _start(w: World, ds: str, who: str = "admin", **extra):
    body = {"data_source_id": ds, "target": "y", "max_candidates": 8, **extra}
    return w.client.post(_url(w), json=body, headers=w.h(who))


def test_limits_are_published(world: World) -> None:
    r = world.client.get("/api/v1/autofe/limits", headers=world.h("viewer")).json()
    assert r["limits"]["max_candidates_hard"] == 60 and r["limits"]["min_rows"] == 100
    kinds = {k["id"]: k["onnx_supported"] for k in r["kinds"]}
    assert kinds["ratio"] is True and kinds["days_since"] is False and kinds["text_length"] is False


def test_search_runs_to_a_result_and_keep_returns_valid_steps(world: World) -> None:
    ds = _upload(world, _frame())
    r = _start(world, ds, existing_steps=[])
    assert r.status_code == 202, r.text
    job = _wait(world, r.json()["id"])
    assert job["status"] == "succeeded", job
    res = job["result"]
    assert res["metric"] == "roc_auc" and res["rows_used"] == 600
    statuses = {c["candidate"]["id"]: c for c in res["candidates"]}
    ratios = [c for k, c in statuses.items() if k.startswith("ratio:")]
    assert ratios and all(c["explanation"] for c in ratios)
    # Which pair is ranked first is not fixed (a/b or b/a); the one that helps is kept.
    ratio = next((c for c in ratios if c["status"] == "helps"), ratios[0])
    assert ratio["status"] == "helps", [(c["candidate"]["id"], c["status"]) for c in ratios]
    # A viewer can read it, not keep from it.
    seen = world.client.get(f"/api/v1/autofe-jobs/{job['id']}", headers=world.h("viewer"))
    assert seen.status_code == 200
    body = {"candidate_ids": [ratio["candidate"]["id"]], "existing_steps": []}
    assert (
        world.client.post(
            f"/api/v1/autofe-jobs/{job['id']}/keep", json=body, headers=world.h("viewer")
        ).status_code
        == 403
    )
    kept = world.client.post(
        f"/api/v1/autofe-jobs/{job['id']}/keep", json=body, headers=world.h("editor")
    )
    assert kept.status_code == 200, kept.text
    steps = kept.json()["steps"]
    assert steps[0]["type"] == "numeric_combination" and kept.json()["new_columns"] == ratio["candidate"]["new_columns"]
    # The steps compile on the dataset columns, and a second keep gets fresh ids.
    from pycaret.steps.compiler import simulate_schema

    assert ratio["candidate"]["new_columns"][0] in simulate_schema(steps, res["feature_columns"])
    again = world.client.post(
        f"/api/v1/autofe-jobs/{job['id']}/keep",
        json={**body, "existing_steps": steps},
        headers=world.h("editor"),
    )
    assert again.status_code == 422  # the same new column twice is refused, not duplicated


def test_keep_flags_what_onnx_cannot_hold(world: World) -> None:
    ds = _upload(world, _frame())
    job = _wait(world, _start(world, ds, max_candidates=20).json()["id"])
    days = next(
        (c for c in job["result"]["candidates"] if c["candidate"]["kind"] == "days_since"), None
    )
    assert days is not None
    kept = world.client.post(
        f"/api/v1/autofe-jobs/{job['id']}/keep",
        json={"candidate_ids": [days["candidate"]["id"]]},
        headers=world.h("admin"),
    ).json()
    assert kept["onnx"] and kept["onnx"][0]["id"] == days["candidate"]["id"]


def test_roles_and_demo(world: World) -> None:
    ds = _upload(world, _frame())
    for who, code in (("viewer", 403), ("wsviewer", 403), ("outsider", 404)):
        assert _start(world, ds, who).status_code == code, who
    assert world.client.get(_url(world), headers=world.h("viewer")).status_code == 200
    assert world.client.get(_url(world), headers=world.h("outsider")).status_code == 404
    other = world.client.get("/api/v1/autofe-jobs/nope", headers=world.h("admin"))
    assert other.status_code == 404 and other.json()["code"] == "autofe_job_not_found"


def test_one_search_at_a_time_per_workspace(world: World) -> None:
    from pycaret_server.autofe import service
    from pycaret_server.db import session as sess_mod

    ds = _upload(world, _frame())
    with sess_mod.session_factory() as db:
        job = service.new_job(
            db,
            {
                "project_id": world.project,
                "workspace_id": world.ws,
                "data_source_id": ds,
                "target": "y",
                "limits": {},
            },
        )
        job.status = "running"
        db.commit()
        busy = job.id
    r = _start(world, ds)
    assert r.status_code == 409 and r.json()["code"] == "autofe_already_running"
    assert r.json()["params"]["job_id"] == busy
    # Stopping it frees the slot.
    c = world.client.post(f"/api/v1/autofe-jobs/{busy}/cancel", headers=world.h("editor"))
    assert c.json()["status"] == "cancelled"
    assert _start(world, ds).status_code == 202


def test_a_cancelled_search_stops_and_keeps_its_status(world: World) -> None:
    from pycaret_server.autofe import service
    from pycaret_server.db import Job
    from pycaret_server.db import session as sess_mod

    ds = _upload(world, _frame())
    with sess_mod.session_factory() as db:
        job = service.new_job(
            db,
            {
                "project_id": world.project,
                "workspace_id": world.ws,
                "data_source_id": ds,
                "target": "y",
                "limits": service.resolve_limits({}, None),
            },
        )
        jid = job.id
    assert (
        world.client.post(f"/api/v1/autofe-jobs/{jid}/cancel", headers=world.h("admin")).status_code
        == 200
    )
    with sess_mod.session_factory() as db:
        service.handle_job(db.get(Job, jid), db)
        again = db.get(Job, jid)
        assert again.status == "cancelled" and not (again.payload or {}).get("result")


def test_data_problems_fail_the_job_with_a_code(world: World) -> None:
    ds = _upload(world, _frame(40), "tiny")
    job = _wait(world, _start(world, ds).json()["id"])
    assert job["status"] == "failed" and job["error"]["code"] == "autofe_too_few_rows"
    ds = _upload(world, _frame(), "ok")
    job = _wait(world, _start(world, ds, target="missing").json()["id"])
    assert job["error"]["code"] == "autofe_target_missing"
    # Nothing to keep from a failed search.
    r = world.client.post(
        f"/api/v1/autofe-jobs/{job['id']}/keep",
        json={"candidate_ids": ["x"]},
        headers=world.h("admin"),
    )
    assert r.status_code == 409 and r.json()["code"] == "autofe_not_finished"


def test_task_and_unknown_candidate_are_refused(world: World) -> None:
    ds = _upload(world, _frame())
    r = _start(world, ds, task="time_series")
    assert r.status_code == 422 and r.json()["code"] == "autofe_task_unsupported"
    job = _wait(world, _start(world, ds, max_candidates=2).json()["id"])
    r = world.client.post(
        f"/api/v1/autofe-jobs/{job['id']}/keep",
        json={"candidate_ids": ["nope"]},
        headers=world.h("admin"),
    )
    assert r.status_code == 404 and r.json()["code"] == "autofe_unknown_candidate"


def test_a_dataset_of_another_workspace_is_not_reachable(world: World) -> None:
    r = _start(world, "00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404 and r.json()["code"] == "data_source_not_found"


def test_requests_are_clamped_to_the_caps_and_the_plan() -> None:
    from pycaret_server.autofe import service
    from pycaret_server.config import get_settings

    s = get_settings()
    big = service.resolve_limits(
        {"sample_rows": 10**9, "max_candidates": 500, "time_budget_seconds": 10**6}, None
    )
    assert big["sample_rows"] == s.autofe_max_sample_rows
    assert big["max_candidates"] <= 60
    assert big["time_budget_seconds"] == s.autofe_max_time_seconds
    planned = service.resolve_limits({"time_budget_seconds": 500}, 90)
    assert planned["time_budget_seconds"] == 90.0
    small = service.resolve_limits({"sample_rows": 100, "time_budget_seconds": 5}, None)
    assert small["sample_rows"] == 100 and small["time_budget_seconds"] == 5.0


def test_starting_is_rate_limited(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_RATE_LIMIT_AUTOFE", "1")
    get_settings.cache_clear()
    ds = _upload(world, _frame())
    first = _start(world, ds, max_candidates=1)
    assert first.status_code == 202
    second = _start(world, ds)
    assert second.status_code == 429
    _wait(world, first.json()["id"])


def test_limits_list_the_newer_kinds(world: World) -> None:
    r = world.client.get("/api/v1/autofe/limits", headers=world.h("viewer")).json()
    kinds = {k["id"]: k["onnx_supported"] for k in r["kinds"]}
    for k in ("product", "log_scale", "binning", "target_encoding"):
        assert kinds[k] is True, k


def test_reservoir_sample_is_uniform_sized_and_deterministic() -> None:
    from pycaret_server.autofe.service import reservoir_sample

    df = pd.DataFrame({"i": range(1000)})
    chunks = [df.iloc[i : i + 130] for i in range(0, 1000, 130)]
    one, total = reservoir_sample(iter(chunks), 200, seed=3)
    two, _ = reservoir_sample(iter(chunks), 200, seed=3)
    assert total == 1000 and len(one) == 200 and one["i"].is_unique
    assert one["i"].tolist() == two["i"].tolist()
    # Rows come from the whole table, not only its head.
    assert one["i"].max() > 800 and one["i"].min() < 200
    small, total = reservoir_sample(iter(chunks[:1]), 500, seed=3)
    assert total == 130 and len(small) == 130


def test_a_big_csv_is_sampled_without_reading_it_whole(world: World, monkeypatch) -> None:
    from pycaret_server.datasources.csv_driver import CsvUploadDriver

    def boom(*a, **k):
        raise AssertionError("the whole table must not be loaded")

    monkeypatch.setattr(CsvUploadDriver, "read_full", boom)
    ds = _upload(world, _frame(1500), "bigish")
    job = _wait(world, _start(world, ds, sample_rows=400, max_candidates=2).json()["id"])
    assert job["status"] == "succeeded", job
    res = job["result"]
    assert res["rows_total"] == 1500 and res["rows_used"] <= 400
    assert any(n["code"] == "sampled" for n in res["notes"])
