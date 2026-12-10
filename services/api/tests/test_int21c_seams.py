"""Seams wired at integration INT21c (written for the final test campaign).

* tracking API -> repro: a run created with a ``repro`` payload gets its provenance record;
  a refused payload never fails the run.
* repro <-> dataval: dataset-version lookup over immutable dataset versions.
* notebooks <-> costs: budget gate before a notebook starts, idle stop of notebook servers,
  dedicated scheduler job.
* hpo <-> scale: launcher kind ``scale_backend`` runs each trial on an execution backend.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from test_tracking import API, T, World, _make_client  # noqa: F401 - shared fixtures

COMMIT = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def client(tmp_path, monkeypatch):
    yield from _make_client(tmp_path, monkeypatch)


@pytest.fixture
def w(client) -> World:
    return World(client)


@pytest.fixture
def settings_env(monkeypatch):
    """Set PYCARET_* settings for one test and rebuild the cached Settings."""
    from pycaret_server.config import get_settings

    def set_(**env: str) -> None:
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield set_
    get_settings.cache_clear()


# ---------------------------------------------------------------- tracking -> repro


def test_run_created_with_provenance_gets_its_record(w: World) -> None:
    run = w.run(
        name="code",
        repro={
            "git_commit": COMMIT,
            "git_dirty": True,
            "python_version": "3.13.1",
            "packages": ["numpy==2.1.0", "scikit-learn==1.7.0"],
            "data_hash": "A" * 64,
            "seeds": {"seed": 7},
        },
    )
    assert run["repro"] == {"recorded": True, "error": None}
    body = w.c.get(f"{API}/runs/{run['id']}/repro", headers=w.admin).json()
    assert body["recorded"] is True
    rec = body["run"]
    assert rec["git_commit"] == COMMIT and rec["git_dirty"] is True
    assert rec["data_hash"] == "a" * 64  # stored lower case, like POST /runs/{id}/repro
    assert rec["seeds"] == {"seed": 7}
    # Written once: the explicit route now answers 409.
    again = w.c.post(f"{API}/runs/{run['id']}/repro", json={"git_commit": COMMIT}, headers=w.admin)
    assert again.status_code == 409


def test_refused_provenance_never_fails_the_run(w: World) -> None:
    run = w.run(name="bad", repro={"git_commit": "not-a-commit"})
    assert run["status"] == "running"
    assert run["repro"] == {"recorded": False, "error": "repro_git_commit_invalid"}
    body = w.c.get(f"{API}/runs/{run['id']}/repro", headers=w.admin).json()
    assert body["recorded"] is False
    # The client can still log it afterwards.
    ok = w.c.post(f"{API}/runs/{run['id']}/repro", json={"git_commit": COMMIT}, headers=w.admin)
    assert ok.status_code == 201, ok.text


def test_run_without_provenance_has_no_repro_key(w: World) -> None:
    run = w.run(name="plain")
    assert "repro" not in run


def test_track_key_can_send_provenance_with_the_run(w: World) -> None:
    key = w.key(["track"])
    run = w.run(key, name="k", repro={"git_commit": COMMIT})
    assert run["repro"]["recorded"] is True


# ---------------------------------------------------------------- repro <-> dataval


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)

    def __iter__(self):
        return iter(self._rows)


class _FakeDb:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []

    def scalars(self, stmt):
        self.statements.append(stmt)
        return _Rows(self.rows)


def test_dataval_resolver_prefers_served_versions_and_strips_the_prefix() -> None:
    from pycaret_server.seams import dataval_dataset_version

    held = SimpleNamespace(id="d3", version=3, status="held")
    active = SimpleNamespace(id="d2", version=2, status="active")
    db = _FakeDb([held, active])
    assert dataval_dataset_version(db, "src", "sha256:" + "B" * 64) == {"dataset_id": "d2", "data_version": 2}
    compiled = str(db.statements[0].compile(compile_kwargs={"literal_binds": True}))
    assert "b" * 64 in compiled and "sha256:" + "b" * 64 in compiled


def test_dataval_resolver_falls_back_to_a_held_version_and_to_nothing() -> None:
    from pycaret_server.seams import dataval_dataset_version

    held = SimpleNamespace(id="d3", version=3, status="held")
    assert dataval_dataset_version(_FakeDb([held]), "src", "c" * 64) == {"dataset_id": "d3", "data_version": 3}
    assert dataval_dataset_version(_FakeDb([]), "src", "c" * 64) == {}
    assert dataval_dataset_version(_FakeDb([held]), "", "c" * 64) == {}
    assert dataval_dataset_version(_FakeDb([held]), "src", "") == {}


def test_install_registers_the_dataval_resolver_with_repro() -> None:
    from pycaret_server import seams
    from pycaret_server.repro import service as repro_service

    seams.install()
    assert seams.dataval_dataset_version in repro_service._RESOLVERS


# ---------------------------------------------------------------- notebooks <-> costs


def test_install_registers_the_notebook_server_idle_stopper() -> None:
    from pycaret_server import seams
    from pycaret_server.costs import notebook_hook
    from pycaret_server.notebooks import servers

    seams.install()
    assert notebook_hook._server_stopper is servers.stop_idle_notebooks


def test_idle_stop_also_stops_notebook_servers(monkeypatch) -> None:
    from pycaret_server.costs import notebook_hook as hook

    calls = []

    def fake_server_stopper(db, older_than, *, workspace_id=None, now=None):
        calls.append((older_than, workspace_id))
        return ["srv1"]

    previous = hook._server_stopper
    hook.set_server_idle_stopper(fake_server_stopper)
    try:
        db = _FakeDb([])
        now = datetime.now(UTC)
        out = hook.stop_idle_sessions(db, hours=3, workspace_id="w1", now=now)
        assert out == [{"server_id": "srv1", "workspace_id": "w1"}]
        assert calls == [(timedelta(hours=3), "w1")]
        assert hook.stop_idle_sessions(db, hours=0) == []  # 0 = off: servers untouched too
        assert len(calls) == 1
    finally:
        hook.set_server_idle_stopper(previous)


def test_a_failing_server_stopper_does_not_break_the_session_stop() -> None:
    from pycaret_server.costs import notebook_hook as hook

    class _Db(_FakeDb):
        rolled_back = False

        def rollback(self):
            self.rolled_back = True

    def boom(db, older_than, *, workspace_id=None, now=None):
        raise RuntimeError("agent queue down")

    previous = hook._server_stopper
    hook.set_server_idle_stopper(boom)
    try:
        db = _Db([])
        assert hook.stop_idle_sessions(db, hours=1) == []
        assert db.rolled_back is True
    finally:
        hook.set_server_idle_stopper(previous)


def test_notebook_server_start_is_refused_while_a_budget_blocks(tmp_path, monkeypatch) -> None:
    from fastapi import status

    from pycaret_server.costs import notebook_hook
    from pycaret_server.errors import ApiError

    gen = _make_client(tmp_path, monkeypatch, PYCARET_NOTEBOOK_SERVERS_ENABLED="true")
    c = next(gen)
    try:
        w = World(c)
        seen = []

        def blocked(db, workspace_id, user_id):
            seen.append((workspace_id, user_id))
            raise ApiError(status.HTTP_402_PAYMENT_REQUIRED, "cost_budget_blocks_new_jobs", "budget used up")

        monkeypatch.setattr(notebook_hook, "check_notebook_start", blocked)
        r = c.post(f"{API}/workspaces/{w.ws}/notebook-servers", json={}, headers=w.admin)
        assert r.status_code == 402 and r.json()["code"] == "cost_budget_blocks_new_jobs"
        assert seen and seen[0][0] == w.ws
    finally:
        gen.close()


def test_notebook_session_start_checks_the_budget_gate(w: World, monkeypatch) -> None:
    from fastapi import status

    from pycaret_server.costs import notebook_hook
    from pycaret_server.errors import ApiError

    r = w.c.post(f"{API}/projects/{w.project}/notebooks", json={"name": "nb"}, headers=w.admin)
    if r.status_code not in (200, 201):
        pytest.skip(f"notebooks are not available in this configuration: {r.status_code}")
    nb = r.json()["id"]

    def blocked(db, workspace_id, user_id):
        raise ApiError(status.HTTP_402_PAYMENT_REQUIRED, "cost_budget_blocks_new_jobs", "budget used up")

    monkeypatch.setattr(notebook_hook, "check_notebook_start", blocked)
    r = w.c.post(f"{API}/notebooks/{nb}/sessions", json={}, headers=w.admin)
    if r.status_code == 404 and r.json().get("code") != "cost_budget_blocks_new_jobs":
        pytest.skip("notebook sessions are off in this configuration (lite mode)")
    assert r.status_code == 402, r.text


def test_idle_stop_job_is_only_scheduled_when_configured(settings_env, monkeypatch) -> None:
    from pycaret_server import scheduler

    added = []
    monkeypatch.setattr(
        scheduler, "get_scheduler", lambda: SimpleNamespace(add_job=lambda fn, trig, **kw: added.append(kw["id"]))
    )
    settings_env(PYCARET_COST_NOTEBOOK_IDLE_STOP_HOURS="0")
    assert scheduler.schedule_notebook_idle_stop() is False and added == []
    assert scheduler.run_notebook_idle_stop() == []
    settings_env(PYCARET_COST_NOTEBOOK_IDLE_STOP_HOURS="2")
    assert scheduler.schedule_notebook_idle_stop() is True
    assert added == [scheduler.NOTEBOOK_IDLE_STOP_JOB_ID]


def test_cost_accrual_no_longer_stops_notebooks(monkeypatch) -> None:
    import inspect

    from pycaret_server import scheduler

    assert "stop_idle_sessions" not in inspect.getsource(scheduler.run_cost_accrual)
    assert "stop_idle_sessions" in inspect.getsource(scheduler.run_notebook_idle_stop)


# ---------------------------------------------------------------- hpo <-> scale


def square(params):
    """Trial function used through ``test_int21c_seams:square``."""
    return float(params["x"]) ** 2


def with_metrics(params):
    return {"values": [params["x"], -params["x"]], "metrics": {"fit_s": 0.5}, "intermediate": {"1": 2.0}}


def broken(params):
    raise ValueError("bad trial")


def _run(launcher, params, n_values=1):
    from pycaret.core.hpo.interface import run_launched_trial

    return run_launched_trial(launcher, params, lambda s, v: False, poll_interval=0.01, timeout=10, n_values=n_values)


def test_scale_launcher_is_registered() -> None:
    from pycaret.core.hpo.interface import LAUNCHERS

    from pycaret_server import seams

    seams.install()
    assert LAUNCHERS["scale_backend"] == seams.ScaleBackendTrialLauncher.factory


def test_scale_launcher_runs_allowed_functions_on_the_local_backend(settings_env) -> None:
    from pycaret_server.seams import ScaleBackendTrialLauncher

    settings_env(PYCARET_HPO_SCALE_FUNCTIONS="test_int21c_seams:square, other:fn")
    launcher = ScaleBackendTrialLauncher("w1", {}, {"backend": "local", "function": "test_int21c_seams:square"})
    ev = _run(launcher, {"x": 3})
    assert ev.values == [9.0]


def test_scale_launcher_module_wildcard_and_dict_results(settings_env) -> None:
    from pycaret_server.seams import ScaleBackendTrialLauncher

    settings_env(PYCARET_HPO_SCALE_FUNCTIONS="test_int21c_seams.*")
    launcher = ScaleBackendTrialLauncher("w1", {}, {"backend": "queue", "function": "test_int21c_seams:with_metrics"})
    ev = _run(launcher, {"x": 2}, n_values=2)
    assert ev.values == [2.0, -2.0] and ev.metrics == {"fit_s": 0.5} and ev.reported == {1: 2.0}


def test_scale_launcher_refuses_functions_that_are_not_allowed(settings_env) -> None:
    from pycaret_server.seams import ScaleBackendTrialLauncher

    settings_env(PYCARET_HPO_SCALE_FUNCTIONS="")
    launcher = ScaleBackendTrialLauncher("w1", {}, {"backend": "local", "function": "os:system"})
    with pytest.raises(RuntimeError, match="hpo_scale_function_not_allowed"):
        _run(launcher, {"x": 1})


def test_scale_launcher_reports_a_failing_trial(settings_env) -> None:
    from pycaret_server.seams import ScaleBackendTrialLauncher

    settings_env(PYCARET_HPO_SCALE_FUNCTIONS="test_int21c_seams:broken")
    launcher = ScaleBackendTrialLauncher("w1", {}, {"backend": "local", "function": "test_int21c_seams:broken"})
    with pytest.raises(RuntimeError, match="bad trial"):
        _run(launcher, {"x": 1})


def test_scale_launcher_uses_a_registered_backend(settings_env) -> None:
    from pycaret_server.scale import backends
    from pycaret_server.seams import ScaleBackendTrialLauncher

    calls = []

    class Recording(backends.LocalBackend):
        name = "recording"

        def map(self, fn, items):
            items = list(items)
            calls.append(items)
            return super().map(fn, items)

    settings_env(PYCARET_HPO_SCALE_FUNCTIONS="test_int21c_seams:square")
    backends.register_backend("recording", Recording())
    try:
        launcher = ScaleBackendTrialLauncher("w1", {}, {"backend": "recording", "function": "test_int21c_seams:square"})
        assert _run(launcher, {"x": 4}).values == [16.0]
        assert calls == [[{"x": 4}]]
    finally:
        backends._BACKENDS.pop("recording", None)


def test_scale_launcher_fails_cleanly_when_the_backend_is_missing(settings_env) -> None:
    from pycaret_server.seams import ScaleBackendTrialLauncher

    settings_env(PYCARET_HPO_SCALE_FUNCTIONS="test_int21c_seams:square", PYCARET_SCALE_RAY_ADDRESS="")
    launcher = ScaleBackendTrialLauncher("w1", {}, {"backend": "ray", "function": "test_int21c_seams:square"})
    with pytest.raises(RuntimeError, match="scale_"):
        _run(launcher, {"x": 1})


def test_study_creation_checks_the_scale_launcher_config(settings_env) -> None:
    from pycaret_server.errors import ApiError
    from pycaret_server.seams import check_scale_launcher_config

    settings_env(PYCARET_HPO_SCALE_FUNCTIONS="test_int21c_seams:square")
    check_scale_launcher_config({"backend": "local", "function": "test_int21c_seams:square"})
    with pytest.raises(ApiError) as exc:
        check_scale_launcher_config({"backend": "local", "function": "os:system"})
    assert exc.value.code == "hpo_scale_function_not_allowed"
    with pytest.raises(ApiError) as exc:
        check_scale_launcher_config({"backend": "nope", "function": "test_int21c_seams:square"})
    assert exc.value.code == "hpo_scale_backend_unknown"


# ---------------------------------------------------------------- pipedag notebook step -> notebooks


class _StepDb:
    def __init__(self, objects):
        self.objects = objects  # {(ModelName, id): obj}
        self.rolled_back = False

    def get(self, model, id_):
        return self.objects.get((model.__name__, id_))

    def refresh(self, obj):
        return None

    def rollback(self):
        self.rolled_back = True

    def commit(self):
        return None


def _ctx(db, **params):
    import threading

    from pycaret_server.pipedag.steps import StepContext

    return StepContext(
        db=db, run_id="pr1", workspace_id="w1", pipeline_id="pp1", user_id=params.pop("user_id", "u1"),
        step_id="nb", key="nb", type="notebook", attempt=1, params=params, run_params={}, upstream={},
        cancel_event=threading.Event(),
    )


def test_notebook_step_type_is_in_the_catalog() -> None:
    from pycaret_server.pipedag.catalog import STEP_TYPES
    from pycaret_server.pipedag.steps import HANDLERS

    info = STEP_TYPES["notebook"]
    assert info["waits"] is True and info["cacheable"] is True
    names = {p["name"]: p for p in info["params"]}
    assert names["notebook_id"]["required"] is True and names["parameters"]["type"] == "object"
    assert "notebook" in HANDLERS and HANDLERS["notebook"].cancel is not None


def test_notebook_step_submits_follows_and_returns_the_run(monkeypatch) -> None:
    from pycaret_server.notebooks import jobs as nb_jobs
    from pycaret_server.pipedag.steps import Waiting, notebook_step

    nb = SimpleNamespace(id="n1", workspace_id="w1", name="report")
    run = SimpleNamespace(
        id="nr1", notebook_id="n1", version=2, status="queued", error=None, error_cells=0,
        parameters={"alpha": 0.5}, duration_ms=None, output_uri=None,
    )
    db = _StepDb({("Notebook", "n1"): nb, ("NotebookRun", "nr1"): run})
    calls = []

    def submit(db_, **kw):
        calls.append(kw)
        return run

    monkeypatch.setattr(nb_jobs, "submit_run", submit)
    ctx = _ctx(db, notebook_id="n1", parameters={"alpha": 0.5}, version=2)
    assert isinstance(notebook_step(ctx), Waiting)
    assert ctx.state["notebook_run_id"] == "nr1"
    (kw,) = calls
    assert kw["nb"] is nb and kw["user_id"] == "u1" and kw["parameters"] == {"alpha": 0.5}
    assert kw["version"] == 2 and kw["trigger"] == "pipeline" and kw["agent_id"] is None
    assert ctx.artifacts == [{"kind": "notebook_run", "id": "nr1", "label": "report"}]

    run.status = "running"
    assert isinstance(notebook_step(ctx), Waiting)
    run.status, run.duration_ms, run.output_uri = "succeeded", 1200.0, "s3://x/out.ipynb"
    out = notebook_step(ctx)
    assert out == {
        "notebook_run_id": "nr1", "notebook_id": "n1", "version": 2, "status": "succeeded",
        "parameters": {"alpha": 0.5}, "duration_ms": 1200.0, "has_output": True,
    }
    assert len(calls) == 1  # never submitted twice


def test_notebook_step_failure_and_wrong_workspace(monkeypatch) -> None:
    from pycaret_server.notebooks import jobs as nb_jobs
    from pycaret_server.pipedag.steps import StepError, notebook_step

    other = SimpleNamespace(id="n2", workspace_id="w2", name="x")
    run = SimpleNamespace(id="nr1", notebook_id="n1", version=1, status="failed", error="boom", error_cells=2,
                          parameters=None, duration_ms=None, output_uri=None)
    db = _StepDb({("Notebook", "n2"): other, ("NotebookRun", "nr1"): run})
    with pytest.raises(StepError) as exc:
        notebook_step(_ctx(db, notebook_id="n2"))
    assert exc.value.code == "pipeline_resource_not_found"

    ctx = _ctx(db, notebook_id="n1")
    ctx.state["notebook_run_id"] = "nr1"
    with pytest.raises(StepError) as exc:
        notebook_step(ctx)
    assert exc.value.code == "pipeline_step_failed" and "2 cell(s) failed" in exc.value.params["detail"]
    assert exc.value.retryable is True
    monkeypatch.setattr(nb_jobs, "submit_run", lambda *a, **k: pytest.fail("must not submit"))


def test_notebook_step_maps_api_errors(monkeypatch) -> None:
    from fastapi import status

    from pycaret_server.errors import ApiError
    from pycaret_server.notebooks import jobs as nb_jobs
    from pycaret_server.pipedag.steps import StepError, notebook_step

    nb = SimpleNamespace(id="n1", workspace_id="w1", name="report")
    db = _StepDb({("Notebook", "n1"): nb})

    def disabled(*a, **k):
        raise ApiError(status.HTTP_404_NOT_FOUND, "notebook_servers_disabled", "notebook servers are not enabled")

    monkeypatch.setattr(nb_jobs, "submit_run", disabled)
    with pytest.raises(StepError) as exc:
        notebook_step(_ctx(db, notebook_id="n1"))
    assert exc.value.code == "pipeline_notebooks_unavailable" and exc.value.retryable is False
    assert db.rolled_back

    def unsaved(*a, **k):
        raise ApiError(status.HTTP_409_CONFLICT, "notebook_not_saved", "save the notebook once")

    monkeypatch.setattr(nb_jobs, "submit_run", unsaved)
    with pytest.raises(StepError) as exc:
        notebook_step(_ctx(db, notebook_id="n1"))
    assert exc.value.code == "pipeline_step_failed" and "notebook_not_saved" in exc.value.params["detail"]

    with pytest.raises(StepError) as exc:
        notebook_step(_ctx(db, notebook_id="n1", parameters=["not", "an", "object"]))
    assert exc.value.retryable is False


def test_notebook_step_files_scheduled_runs_under_the_pipeline_owner(monkeypatch) -> None:
    from pycaret_server.notebooks import jobs as nb_jobs
    from pycaret_server.pipedag.steps import notebook_step

    nb = SimpleNamespace(id="n1", workspace_id="w1", name="report")
    pipe = SimpleNamespace(id="pp1", created_by="owner1")
    db = _StepDb({("Notebook", "n1"): nb, ("PipedagPipeline", "pp1"): pipe})
    seen = []
    monkeypatch.setattr(
        nb_jobs, "submit_run", lambda db_, **kw: seen.append(kw["user_id"]) or SimpleNamespace(id="r", version=1)
    )
    notebook_step(_ctx(db, notebook_id="n1", user_id=None))
    assert seen == ["owner1"]


# ---------------------------------------------------------------- automlplus challenger -> validator gate


def test_automl_challenger_goes_through_the_gated_paths(monkeypatch) -> None:
    """The AutoML 'add as challenger' path registers via promote_trial and adds via add_challenger,
    the two functions that hold the independent-validation gate; an owner override reaches it."""
    from pycaret_server.api import automl as automl_api
    from pycaret_server.api import challengers as ch_api
    from pycaret_server.api import runs as runs_api

    trial = SimpleNamespace(fitted_pipeline_id=None)
    run = SimpleNamespace(id="r1")
    calls: list[tuple[str, Any]] = []

    class _Db:
        def refresh(self, obj):
            obj.fitted_pipeline_id = "p1"

    monkeypatch.setattr(automl_api, "_trial_access", lambda *a, **k: (run, trial))
    monkeypatch.setattr(runs_api, "promote_trial", lambda rid, tid, body, user, db: calls.append(("promote", body)))
    monkeypatch.setattr(ch_api, "add_challenger", lambda dep, body, user, db: calls.append(("add", body)) or {"id": "c1"})
    out = automl_api.trial_challenger(
        "r1", "t1",
        {"deployment_id": "d1", "mode": "split", "split_percent": 10, "name": "m",
         "emergency_override": {"reason": "incident 42"}},
        SimpleNamespace(id="u1"), _Db(),
    )
    assert out == {"challenger": {"id": "c1"}, "pipeline_id": "p1", "promoted": True}
    assert calls[0] == ("promote", {"name": "m"})
    kind, body = calls[1]
    assert kind == "add" and body["mode"] == "split" and body["pipeline_id"] == "p1"
    assert body["emergency_override"] == {"reason": "incident 42"}


def test_promote_trial_and_add_challenger_hold_the_gate() -> None:
    import inspect

    from pycaret_server.api import challengers as ch_api
    from pycaret_server.api import runs as runs_api

    assert "validation.may_become_current(" in inspect.getsource(runs_api.promote_trial)
    assert "validation.require_validated(" in inspect.getsource(ch_api.add_challenger)


# ---------------------------------------------------------------- serving decisions 2026-12-09


def test_boot_starts_only_runtimes_of_active_dedicated_deployments(monkeypatch) -> None:
    from pycaret_server.serving_ops import launcher

    monkeypatch.setattr(launcher, "launcher_kind", lambda: "external")
    assert launcher.start_active_runtimes(object()) == []

    started: list[str] = []

    class _L:
        def ensure(self, rid, *, name, max_models):
            if rid == "bad":
                raise RuntimeError("no port")
            started.append(rid)
            return "http://127.0.0.1:1"

    class _Db:
        def scalars(self, stmt):
            sql = str(stmt)
            assert "deployment_serving" in sql and "deployments" in sql
            return SimpleNamespace(all=lambda: [
                SimpleNamespace(id="bad", name="b", max_models=1),
                SimpleNamespace(id="rt1", name="a", max_models=5),
            ])

    monkeypatch.setattr(launcher, "launcher_kind", lambda: "process")
    monkeypatch.setattr(launcher, "get_launcher", lambda: _L())
    assert launcher.start_active_runtimes(_Db()) == ["rt1"]  # one failure never blocks the others
    assert started == ["rt1"]


# ---------------------------------------------------------------- evaluation caps: API <-> web type


def test_every_readable_cap_is_in_the_web_type() -> None:
    """INT21c: every PlanLimitsRead field is declared on the web ``PlanLimits`` type too."""
    import re
    from pathlib import Path

    from pycaret_server.api.billing import PlanLimitsRead, UsageItem
    from pycaret_server.config import PlanLimits

    types_ts = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "api" / "types.ts"
    src = types_ts.read_text(encoding="utf8")
    block = re.search(r"export interface PlanLimits \{(.*?)\n\}", src, re.S).group(1)
    declared = set(re.findall(r"^\s+(\w+)\??:", block, re.M))
    assert not set(PlanLimits.model_fields) - set(PlanLimitsRead.model_fields)
    missing = sorted(set(PlanLimitsRead.model_fields) - declared)
    assert not missing, missing
    usage = re.search(r"export interface UsageItem \{\s*key:(.*?);", src, re.S).group(1)
    ts_keys = set(re.findall(r"'(\w+)'", usage))
    api_keys = set(UsageItem.model_fields["key"].annotation.__args__)
    assert api_keys == ts_keys, sorted(api_keys ^ ts_keys)
