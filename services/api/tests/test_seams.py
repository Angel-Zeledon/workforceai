"""INT21b seams: pipedag <- dataval / dltrain, hpo <- dltrain, finetune <- dltrain.

These are unit tests over the translation layer in ``pycaret_server.seams``: the dltrain,
dataval and finetune services are replaced by fakes, so what is checked is the contract
between the features (bodies sent, states mapped, caps treated as "wait").
"""

from __future__ import annotations

import json
import shlex
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from pycaret_server import seams
from pycaret_server.errors import ApiError


class FakeDb:
    def __init__(self, objects=None, rows=None, scalar=None):
        self.objects = objects or {}
        self.rows = rows or []
        self._scalar = scalar
        self.flushed = 0

    def get(self, model, key):
        return self.objects.get((model.__name__, key))

    def scalar(self, *_a, **_k):
        return self._scalar

    def scalars(self, *_a, **_k):
        return []

    def execute(self, *_a, **_k):
        return SimpleNamespace(all=lambda: list(self.rows))

    def expire_all(self):
        return None

    def flush(self):
        self.flushed += 1


def _user(uid="u1"):
    return SimpleNamespace(id=uid, is_active=True)


# ------------------------------------------------------------------ install


def test_install_is_idempotent_and_never_replaces_an_explicit_choice(monkeypatch):
    from pycaret.core.hpo.interface import LAUNCHERS

    from pycaret_server.dltrain import jobs
    from pycaret_server.finetune import submit
    from pycaret_server.pipedag import interfaces

    explicit = object()
    monkeypatch.setattr(interfaces, "_explicit", set())
    monkeypatch.setattr(interfaces, "_custom_jobs", interfaces._NoCustomJobs())
    monkeypatch.setattr(interfaces, "_validation", interfaces._NoSuites())
    interfaces.set_custom_job_backend(explicit)  # type: ignore[arg-type]
    monkeypatch.setattr(submit, "_explicit", False)
    monkeypatch.setattr(jobs, "_LOG_LISTENERS", [])
    monkeypatch.setattr(jobs, "_FINISH_LISTENERS", [])
    seams.reset_for_tests()
    seams.install()
    seams.install()
    assert interfaces._custom_jobs is explicit
    assert isinstance(interfaces._validation, seams.DatavalSuiteBackend)
    assert isinstance(submit._submitter, seams.DltrainFinetuneSubmitter)
    assert LAUNCHERS["training_job"] == seams.DltrainTrialLauncher.factory
    assert jobs._LOG_LISTENERS == [seams.finetune_log_listener]
    assert jobs._FINISH_LISTENERS == [seams.finetune_finish_listener]
    seams.reset_for_tests()


def test_entrypoint_command_for_scripts_and_functions():
    assert shlex.split(seams._entrypoint_command("train/fit.py")) == ["python", "train/fit.py"]
    argv = shlex.split(seams._entrypoint_command("pkg.mod:run"))
    assert argv[:2] == ["python", "-c"]
    assert "import_module('pkg.mod')" in argv[2] and "'run'" in argv[2]
    assert "MLFLOW_HYPERPARAMETERS" in argv[2]


def test_hyperparameters_keep_scalars_and_encode_the_rest():
    out = seams._hyperparameters({"lr": 0.1, "layers": [64, 32], "name": "x", "9bad key": True, "none": None})
    assert out["lr"] == 0.1 and out["name"] == "x" and out["none"] is None
    assert json.loads(out["layers"]) == [64, 32]
    assert out["p_9bad_key"] is True


# ------------------------------------------------------------ pipedag <- dataval


def test_dataval_backend_runs_the_suite_and_maps_the_result(monkeypatch):
    from pycaret_server.dataval import service as dv

    suite = SimpleNamespace(id="s1", workspace_id="w1", name="Orders checks")
    ds = SimpleNamespace(id="d1", workspace_id="w1")
    db = FakeDb({("DataSuite", "s1"): suite, ("DataSource", "d1"): ds})
    calls = {}
    monkeypatch.setattr(dv, "check_daily_runs", lambda _db, ws: calls.setdefault("cap", ws))

    def fake_eval(_db, s, d, **kw):
        calls["kw"] = kw
        return SimpleNamespace(
            id="run1", status="warn", passed=3, warned=1, failed=0, error=None,
            results=[
                {"type": "not_null", "rule_id": "r1", "status": "pass", "message": "ok"},
                {"type": "range", "rule_id": "r2", "status": "warn", "message": "2 rows out of range"},
            ],
        )

    monkeypatch.setattr(dv, "evaluate_suite", fake_eval)
    res = seams.DatavalSuiteBackend().run_suite(db, "w1", "s1", "d1")
    assert calls["cap"] == "w1" and calls["kw"]["stage"] == "manual" and calls["kw"]["notify"] is False
    assert res["passed"] is True and res["report_id"] == "run1"
    assert "Orders checks: warn" in res["summary"]
    assert [c["passed"] for c in res["checks"]] == [True, True]


def test_dataval_backend_fails_on_fail_and_refuses_other_workspaces(monkeypatch):
    from pycaret_server.dataval import service as dv

    suite = SimpleNamespace(id="s1", workspace_id="w1", name="S")
    ds = SimpleNamespace(id="d1", workspace_id="w1")
    db = FakeDb({("DataSuite", "s1"): suite, ("DataSource", "d1"): ds})
    monkeypatch.setattr(dv, "check_daily_runs", lambda *_a: None)
    monkeypatch.setattr(
        dv, "evaluate_suite",
        lambda *_a, **_k: SimpleNamespace(
            id="r", status="fail", passed=0, warned=0, failed=1, error=None,
            results=[{"type": "schema", "rule_id": None, "status": "fail", "message": "missing column"}],
        ),
    )
    res = seams.DatavalSuiteBackend().run_suite(db, "w1", "s1", "d1")
    assert res["passed"] is False and res["checks"][0] == {"name": "schema", "passed": False, "detail": "missing column"}
    with pytest.raises(ApiError) as exc:
        seams.DatavalSuiteBackend().run_suite(db, "other", "s1", "d1")
    assert exc.value.code == "validation_suite_not_found"


# --------------------------------------------------------- pipedag <- dltrain


def test_custom_job_backend_submits_a_dltrain_job(monkeypatch):
    from pycaret_server.dltrain import jobs

    sent = {}
    db = FakeDb({("User", "u1"): _user()}, scalar="p-oldest")

    def fake_submit(_db, user, ws, body):
        sent.update(user=user.id, ws=ws, body=body)
        return SimpleNamespace(id="tj1")

    monkeypatch.setattr(jobs, "submit", fake_submit)
    ext = seams.DltrainCustomJobBackend().submit(db, "w1", {
        "kind": "train", "repo_id": "g1", "ref": "main", "entrypoint": "fit.py", "args": {"epochs": 3},
        "agent_id": "a1", "pipeline_run_id": "run-12345678", "user_id": "u1", "project_id": None,
        "register_name": "churn",
    })
    b = sent["body"]
    assert ext == "tj1" and sent["user"] == "u1" and sent["ws"] == "w1"
    assert b["project_id"] == "p-oldest" and b["source"] == {"kind": "git", "repository_id": "g1", "ref": "main"}
    assert b["command"] == "python fit.py" and b["hyperparameters"] == {"epochs": 3}
    assert b["agent_ids"] == ["a1"] and b["register"] == {"name": "churn"} and b["max_retries"] == 0
    assert b["name"].startswith("pipeline-train-")


def test_custom_job_backend_needs_an_active_user():
    with pytest.raises(ApiError):
        seams.DltrainCustomJobBackend().submit(FakeDb(), "w1", {"repo_id": "g", "entrypoint": "a.py"})


@pytest.mark.parametrize(
    ("status", "state"),
    [("queued", "queued"), ("running", "running"), ("succeeded", "succeeded"), ("failed", "failed"), ("cancelled", "failed")],
)
def test_custom_job_backend_maps_job_states(monkeypatch, status, state):
    job = SimpleNamespace(id="tj1", status=status, error="boom" if status == "failed" else None, error_code=None,
                          package_id=None, tracking_run_id=None)
    db = FakeDb({("TrainingJob", "tj1"): job})
    res = seams.DltrainCustomJobBackend().poll(db, "tj1")
    assert res["state"] == state
    if state == "succeeded":
        assert res["output"]["training_job_id"] == "tj1"
    if status == "failed":
        assert res["error"] == "boom"
    if status == "cancelled":
        assert "cancelled" in res["error"]


def test_custom_job_backend_cancel_only_active_jobs(monkeypatch):
    from pycaret_server.dltrain import jobs

    cancelled = []
    monkeypatch.setattr(jobs, "cancel", lambda _db, job, _uid: cancelled.append(job.id))
    db = FakeDb({("TrainingJob", "a"): SimpleNamespace(id="a", status="running"),
                 ("TrainingJob", "b"): SimpleNamespace(id="b", status="succeeded")})
    backend = seams.DltrainCustomJobBackend()
    backend.cancel(db, "a")
    backend.cancel(db, "b")
    backend.cancel(db, "missing")
    assert cancelled == ["a"]


# ---------------------------------------------------------------- hpo <- dltrain


@pytest.fixture
def hpo_world(monkeypatch):
    from pycaret_server.db import session as sess_mod
    from pycaret_server.dltrain import jobs

    state = {"db": FakeDb({("User", "u1"): _user()}), "submits": [], "fail_with": []}

    @contextmanager
    def fake_session():
        yield state["db"]

    def fake_submit(_db, _user, ws, body):
        if state["fail_with"]:
            code = state["fail_with"].pop(0)
            raise ApiError(402, code, "cap")
        state["submits"].append(body)
        return SimpleNamespace(id=f"tj{len(state['submits'])}")

    monkeypatch.setattr(sess_mod, "get_session", fake_session)
    monkeypatch.setattr(jobs, "submit", fake_submit)
    return state


def _launcher():
    return seams.DltrainTrialLauncher.factory(
        "w1",
        {"objectives": [{"metric": "val_auc", "direction": "maximize"}]},
        {"source": {"kind": "git", "repository_id": "g1"}, "command": "python train.py",
         "_study_id": "study-123456789", "_project_id": "p1", "_user_id": "u1"},
    )


def test_trial_launcher_submits_one_job_per_trial_with_the_params(hpo_world):
    la = _launcher()
    h = la.launch({"lr": 0.01, "depth": 4})
    body = hpo_world["submits"][0]
    assert h["job_id"] == "tj1" and body["project_id"] == "p1" and body["max_retries"] == 0
    assert body["hyperparameters"] == {"lr": 0.01, "depth": 4} and body["command"] == "python train.py"
    assert body["name"].startswith("hpo-study-12")
    assert "_study_id" not in la.config


def test_trial_launcher_waits_at_the_concurrent_job_cap(hpo_world):
    hpo_world["fail_with"] = ["training_job_limit"]
    la = _launcher()
    h = la.launch({"lr": 0.1})
    assert h["job_id"] is None and h["waiting"] == "training_job_limit"
    hpo_world["db"].objects[("TrainingJob", "tj1")] = SimpleNamespace(
        id="tj1", status="queued", tracking_run_id=None, error=None, error_code=None, gpu_seconds=0
    )
    assert la.poll(h)["state"] == "running" and h["job_id"] == "tj1"


def test_trial_launcher_fails_on_other_submit_errors(hpo_world):
    hpo_world["fail_with"] = ["git_repository_not_found"]
    la = _launcher()
    st = la.poll(la.launch({}))
    assert st["state"] == "failed" and "git_repository_not_found" in st["error"]


def test_trial_launcher_reports_steps_and_the_final_value(hpo_world):
    la = _launcher()
    h = la.launch({"lr": 0.1})
    job = SimpleNamespace(id="tj1", status="running", tracking_run_id="r1", error=None, error_code=None, gpu_seconds=12.0)
    hpo_world["db"].objects[("TrainingJob", "tj1")] = job
    hpo_world["db"].rows = [("val_auc", 0, 0.70), ("val_auc", 1, 0.75)]
    st = la.poll(h)
    assert st["state"] == "running" and st["intermediate"] == {0: 0.70, 1: 0.75}
    job.status = "succeeded"
    hpo_world["db"].rows.append(("val_auc", 2, 0.8))
    done = la.poll(h)
    assert done["state"] == "complete" and done["values"] == [0.8]
    assert done["metrics"]["training_job_id"] == "tj1"


def test_trial_launcher_fails_a_job_that_never_logged_the_objective(hpo_world):
    la = _launcher()
    h = la.launch({})
    hpo_world["db"].objects[("TrainingJob", "tj1")] = SimpleNamespace(
        id="tj1", status="succeeded", tracking_run_id="r1", error=None, error_code=None, gpu_seconds=0
    )
    st = la.poll(h)
    assert st["state"] == "failed" and "val_auc" in st["error"]


def test_trial_launcher_drives_run_launched_trial(hpo_world):
    from pycaret.core.hpo.interface import run_launched_trial

    la = _launcher()
    hpo_world["db"].objects[("TrainingJob", "tj1")] = SimpleNamespace(
        id="tj1", status="succeeded", tracking_run_id="r1", error=None, error_code=None, gpu_seconds=0
    )
    hpo_world["db"].rows = [("val_auc", 0, 0.6), ("val_auc", 1, 0.9)]
    seen = []
    ev = run_launched_trial(la, {"lr": 0.1}, lambda s, v: seen.append((s, v)) and False, sleep=lambda _s: None)
    assert ev.values == [0.9] and seen == [(0, 0.6), (1, 0.9)]


# -------------------------------------------------------- finetune <- dltrain


def test_finetune_submitter_sends_the_script_as_a_training_job(monkeypatch):
    from pycaret_server.dltrain import jobs
    from pycaret_server.finetune import spec

    sent = {}
    tj = SimpleNamespace(id="tj9", spec={"source": {}})

    def fake_submit(_db, user, ws, body):
        sent.update(user=user.id, body=body)
        return tj

    monkeypatch.setattr(jobs, "submit", fake_submit)
    monkeypatch.setattr(seams, "_runner_bundle", lambda *_a: "bundle1")
    agent_job = spec.build_agent_job("ft1", "classification", "org/model", {"epochs": 1}, vram_gb=8,
                                     data_source_id="ds1")
    db = FakeDb({("FinetuneJob", "ft1"): SimpleNamespace(created_by="u1"), ("User", "u1"): _user()}, scalar="p1")
    out = seams.DltrainFinetuneSubmitter().submit(
        db, workspace_id="w1", agent_id="gpu1", job=agent_job, kind="finetune", correlation_id="ft1"
    )
    b = sent["body"]
    argv = shlex.split(b["command"])
    payload = json.loads(argv[argv.index("--spec") + 1])
    assert out == "tj9" and tj.spec["origin"] == {"kind": "finetune", "id": "ft1"}
    assert argv[:4] == ["python", "-I", "-m", "pycaret_server.finetune.train_script"]
    assert payload["data_file"] == "../inputs/train.csv" and payload["output_dir"] == "../output"
    assert b["inputs"] == [{"name": "train", "kind": "data_source", "id": "ds1"}]
    assert b["source"] == {"kind": "upload", "bundle_id": "bundle1"} and b["agent_ids"] == ["gpu1"]
    assert b["resources"] == {"gpu_count": 1} and b["env"]["FT_JOB_ID"] == "ft1"
    assert b["timeout_minutes"] == 360


def test_finetune_submitter_keeps_serve_requests_as_job_rows(monkeypatch):
    from pycaret_server.finetune.submit import DbJobSubmitter

    monkeypatch.setattr(DbJobSubmitter, "submit", lambda self, db, **kw: f"row-{kw['kind']}")
    job = SimpleNamespace(command=["python"], env={}, inputs={}, resources={})
    out = seams.DltrainFinetuneSubmitter().submit(
        FakeDb(), workspace_id="w1", agent_id="a", job=job, kind="serve", correlation_id="x"
    )
    assert out == "row-serve"


def test_finetune_log_and_finish_listeners(monkeypatch):
    from pycaret_server.finetune import service

    calls = []
    monkeypatch.setattr(service, "record_progress", lambda _db, ft, pts: calls.append(("progress", ft, pts)))
    monkeypatch.setattr(service, "record_result", lambda _db, ft, res: calls.append(("result", ft, res)))
    monkeypatch.setattr(service, "record_failure", lambda _db, ft, code, msg="": calls.append(("failure", ft, code)))
    job = SimpleNamespace(spec={"origin": {"kind": "finetune", "id": "ft1"}}, status="running", error=None)
    seams.finetune_log_listener(None, job, [
        "loading model", '@@FT {"step": 1, "loss": 0.5}', "@@FT not json",
        '@@FT {"result": {"tuned_metrics": {"accuracy": 0.9}}}',
    ])
    assert calls == [
        ("progress", "ft1", [{"step": 1, "loss": 0.5}]),
        ("result", "ft1", {"tuned_metrics": {"accuracy": 0.9}}),
    ]
    calls.clear()
    job.status = "failed"
    job.error = "node lost"
    seams.finetune_finish_listener(None, job)
    assert calls == [("failure", "ft1", "finetune_training_failed")]
    calls.clear()
    other = SimpleNamespace(spec={}, status="failed", error=None)
    seams.finetune_log_listener(None, other, ['@@FT {"step": 1}'])
    seams.finetune_finish_listener(None, other)
    assert calls == []


def test_train_script_prints_its_result_line(tmp_path, capsys):
    from pycaret_server.finetune import train_script

    train_script.write_result(str(tmp_path), {"tuned_metrics": {"accuracy": 1.0}, "samples": [{"input": "x" * 999}] * 9})
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert line.startswith("@@FT ") and len(line) < 4000
    res = json.loads(line[5:])["result"]
    assert res["tuned_metrics"] == {"accuracy": 1.0} and len(res["samples"]) == 5
    assert (tmp_path / "result.json").exists()


def test_dltrain_listeners_never_break_the_job(monkeypatch):
    from pycaret_server.dltrain import jobs

    seen = []

    def bad(*_a):
        raise RuntimeError("listener bug")

    monkeypatch.setattr(jobs, "_LOG_LISTENERS", [bad, lambda _db, _job, texts: seen.extend(texts)])
    jobs._notify(jobs._LOG_LISTENERS, None, None, ["a", "b"])
    assert seen == ["a", "b"]
