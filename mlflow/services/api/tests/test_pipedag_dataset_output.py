"""DE-8: a python step keeps a file of its job as a dataset version."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pandas as pd
import pytest
from _project_world import client  # noqa: F401

from pycaret_server.pipedag import dataset_output, interfaces
from pycaret_server.pipedag.steps import HANDLERS, StepContext, StepError

API = "/api/v1"


@pytest.fixture
def env(client):  # noqa: F811
    r = client.post(
        f"{API}/setup/bootstrap",
        json={"email": "admin@example.com", "password": "supersecret", "display_name": "Admin", "workspace_name": "Default"},
    )
    assert r.status_code == 201, r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=h).json()[0]["id"]
    me = client.get(f"{API}/auth/me", headers=h).json()["id"]
    return client, h, ws, me


def _ctx(db, ws, me, **params):
    return StepContext(
        db=db, run_id="r1", workspace_id=ws, pipeline_id="p1", user_id=me, step_id="py", key="py", type="python",
        attempt=1, params={"repo_id": "r", "entrypoint": "x.py", **params}, run_params={}, upstream={},
        cancel_event=threading.Event(),
    )


class _Backend:
    def __init__(self, out):
        self.out = out

    def submit(self, db, workspace_id, spec):
        return "job1"

    def poll(self, db, external_id):
        return {"state": "succeeded", "output": self.out}

    def cancel(self, db, external_id):
        return None


def _frame(n=3):
    return pd.DataFrame({"id": range(n), "v": [float(i) for i in range(n)]})


def _session():
    from pycaret_server.db import get_session

    return get_session()


def _run(ctx, monkeypatch, frame, tracking="tr1"):
    monkeypatch.setattr(interfaces, "_custom_jobs", _Backend({"tracking_run_id": tracking}))
    monkeypatch.setattr(interfaces, "_explicit", {"custom_jobs"})
    monkeypatch.setattr(dataset_output, "_read_frame", lambda db, run, f: frame)
    first = HANDLERS["python"].run(ctx)  # submit
    assert not isinstance(first, dict)
    return HANDLERS["python"].run(ctx)


def test_python_step_declares_the_output_param():
    from pycaret_server.pipedag.catalog import STEP_TYPES

    assert any(p["name"] == "output_dataset" for p in STEP_TYPES["python"]["params"])


def test_output_becomes_a_new_dataset_then_versions(env, monkeypatch):
    _c, _h, ws, me = env
    with _session() as s:
        ctx = _ctx(s, ws, me, output_dataset={"file": "out/clean.csv", "name": "Clean"})
        out = _run(ctx, monkeypatch, _frame(3))
        d = out["dataset"]
        assert d["status"] == "updated" and d["version"] == 1 and d["rows"] == 3
        ds_id = d["data_source_id"]
    with _session() as s:
        ctx = _ctx(s, ws, me, output_dataset={"file": "out/clean.csv", "data_source_id": ds_id})
        same = _run(ctx, monkeypatch, _frame(3))["dataset"]
        assert same["status"] == "unchanged" and same["version"] == 1
    with _session() as s:
        ctx = _ctx(s, ws, me, output_dataset={"file": "out/clean.csv", "data_source_id": ds_id})
        more = _run(ctx, monkeypatch, _frame(5))["dataset"]
        assert more["status"] == "updated" and more["version"] == 2 and more["data_source_id"] == ds_id


def test_bad_output_is_a_coded_error(env, monkeypatch):
    _c, _h, ws, me = env
    with _session() as s:
        ctx = _ctx(s, ws, me, output_dataset={"file": "a.csv"})
        monkeypatch.setattr(interfaces, "_custom_jobs", _Backend({"tracking_run_id": "tr1"}))
        monkeypatch.setattr(interfaces, "_explicit", {"custom_jobs"})
        monkeypatch.setattr(dataset_output, "_read_frame", lambda db, run, f: pd.DataFrame([[1, 2]], columns=["a", "a"]))
        HANDLERS["python"].run(ctx)
        with pytest.raises(StepError) as ei:
            HANDLERS["python"].run(ctx)
        assert ei.value.code == "pipeline_output_columns_invalid"
        with pytest.raises(StepError) as ei2:
            dataset_output.register(ctx, None, dataset_output.spec_of(ctx.params))
        assert ei2.value.code == "pipeline_output_file_missing"


def test_format_and_missing_file(env, monkeypatch):
    from pycaret_server.errors import ApiError
    from pycaret_server.tracking import service as tsvc

    _c, _h, ws, me = env
    with _session() as s:
        def _missing(db, run, path):
            raise ApiError(404, "tracking_file_not_found", "file not found")

        monkeypatch.setattr(tsvc, "run_file", _missing)
        with pytest.raises(StepError) as e1:
            dataset_output._read_frame(s, "tr1", "x.csv")
        assert e1.value.code == "pipeline_output_file_missing"
        monkeypatch.setattr(tsvc, "run_file", lambda db, run, path: SimpleNamespace(size_bytes=1, uri="u"))
        with pytest.raises(StepError) as e2:
            dataset_output._read_frame(s, "tr1", "x.xlsx")
        assert e2.value.code == "pipeline_output_format_unsupported"
        monkeypatch.setattr(tsvc, "run_file", lambda db, run, path: SimpleNamespace(size_bytes=10**10, uri="u"))
        with pytest.raises(StepError) as e3:
            dataset_output._read_frame(s, "tr1", "x.csv")
        assert e3.value.code == "pipeline_output_over_limit"


def test_spec_requires_a_file():
    with pytest.raises(StepError):
        dataset_output.spec_of({"output_dataset": {"name": "x"}})
    assert dataset_output.spec_of({}) is None
