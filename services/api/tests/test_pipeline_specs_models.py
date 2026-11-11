"""Per-algorithm hyperparameters in ``PipelineSpec.model_selection.models``."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    app = create_app()
    with TestClient(app) as c:
        yield c
    reset_orchestrator()


def _bootstrap_and_project(client: TestClient) -> tuple[dict, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    r = client.post(f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P1"}, headers=headers)
    return headers, r.json()["id"]


_counter = [0]


def _create(client, headers, project_id, selection, task="classification"):
    _counter[0] += 1
    return client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": f"S{_counter[0]}",
            "task": task,
            "target_column": "target",
            "steps": [],
            "model_selection": selection,
        },
        headers=headers,
    )


def _manual(model_id: str, params: dict) -> dict:
    return {"models": [{"id": model_id, "mode": "manual", "params": params}]}


@pytest.mark.parametrize(
    "selection",
    [
        {"mode": "single", "model_id": "lr"},
        {"mode": "compare", "include": ["lr", "rf"], "n_select": 2},
        {"mode": "compare", "models": []},
    ],
)
def test_old_shapes_still_accepted(client, selection):
    headers, pid = _bootstrap_and_project(client)
    r = _create(client, headers, pid, selection)
    assert r.status_code == 201, r.text
    assert r.json()["model_selection"] == selection


def test_valid_manual_params_accepted(client):
    headers, pid = _bootstrap_and_project(client)
    selection = {
        "models": [
            {"id": "rf", "mode": "manual", "params": {"n_estimators": 50, "criterion": "entropy"}},
            {"id": "lr", "mode": "auto", "params": {}},
        ]
    }
    r = _create(client, headers, pid, selection)
    assert r.status_code == 201, r.text
    # Ranges are search-space hints, not limits.
    assert _create(client, headers, pid, _manual("rf", {"n_estimators": 100000})).status_code == 201
    # None is legal where the default is None; bool is legal for bool kinds.
    ok = _manual("rf", {"max_depth": None, "bootstrap": False, "min_impurity_decrease": 1})
    assert _create(client, headers, pid, ok).status_code == 201


@pytest.mark.parametrize(
    ("selection", "needles"),
    [
        (_manual("not_a_model", {}), ["not_a_model"]),
        (_manual("rf", {"bogus": 1}), ["rf", "bogus"]),
        (_manual("rf", {"criterion": "nope"}), ["rf", "criterion"]),
        (_manual("rf", {"n_estimators": 2.5}), ["rf", "n_estimators"]),
        (_manual("rf", {"n_estimators": True}), ["rf", "n_estimators"]),
        (_manual("rf", {"n_estimators": "50"}), ["rf", "n_estimators"]),
        (_manual("rf", {"min_impurity_decrease": "x"}), ["rf", "min_impurity_decrease"]),
        (_manual("rf", {"bootstrap": "yes"}), ["rf", "bootstrap"]),
        (_manual("rf", {"bootstrap": 1}), ["rf", "bootstrap"]),
        ({"models": [{"id": "rf", "mode": "weird"}]}, ["rf", "mode"]),
        ({"models": "rf"}, ["models"]),
        ({"models": [{"id": "not_a_model", "mode": "auto"}]}, ["not_a_model"]),
        (
            {"models": [{"id": "rf", "mode": "auto"}, {"id": "rf", "mode": "manual"}]},
            ["rf", "more than once"],
        ),
        (_manual("rf", {"bootstrap": 1}), ["bootstrap"]),
        (_manual("rf", {"criterion": True}), ["criterion"]),
        ({"models": [{"id": "rf", "mode": "manual", "params": []}]}, ["params"]),
        ({"models": [{"id": "rf", "mode": "manual", "params": 0}]}, ["params"]),
        ({"models": [{"id": "rf", "mode": "manual", "params": ""}]}, ["params"]),
    ],
)
def test_invalid_manual_params_rejected_on_create(client, selection, needles):
    headers, pid = _bootstrap_and_project(client)
    r = _create(client, headers, pid, selection)
    assert r.status_code == 422, r.text
    detail = str(r.json())
    for needle in needles:
        assert needle in detail


def test_mistyped_card_and_default_shortcut(client):
    headers, pid = _bootstrap_and_project(client)
    for value in ("sqrt", "log2", 0.5, None):
        r = _create(client, headers, pid, _manual("rf", {"max_features": value}))
        assert r.status_code == 201, (value, r.text)


def test_default_equality_shortcut_and_enum_typing():
    from fastapi import HTTPException
    from pycaret.api.cards import ParameterCard, ParameterKind
    from pycaret_server.api.model_selection import _check_value

    def card(kind, default, choices=None):
        return ParameterCard(
            name="p", kind=kind, default=default, description="", choices=choices,
            minimum=None, maximum=None, required=False, group="Other parameters",
        )  # fmt: skip

    # The default itself is legal even where the declared kind would refuse it...
    _check_value("m", card(ParameterKind.INT, "auto"), "auto")
    # ...but other values of the wrong type are not.
    with pytest.raises(HTTPException):
        _check_value("m", card(ParameterKind.INT, "auto"), "other")
    # Enum membership is type-aware: True is not 1, 1.0 is 1.
    enum = card(ParameterKind.ENUM, 1, [1, 2])
    _check_value("m", enum, 1.0)
    with pytest.raises(HTTPException):
        _check_value("m", enum, True)


def test_run_plan_ignores_stale_legacy_include_keys():
    from pycaret_server.api.model_selection import run_plan_from_selection

    plan, model_id, params = run_plan_from_selection(
        {
            "mode": "compare",
            "include": ["svm"],
            "include_models": ["svm"],
            "exclude": ["lr"],
            "n_select": 2,
            "models": [
                {"id": "rf", "mode": "manual", "params": {"n_estimators": 5}},
                {"id": "lr", "mode": "auto", "params": {}},
            ],
        }
    )
    assert (plan, model_id) == ("compare", None)
    assert params == {
        "include": ["rf", "lr"],
        "n_select": 2,
        "model_params": {"rf": {"n_estimators": 5}},
    }


def test_invalid_params_rejected_on_update(client):
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "single", "model_id": "lr"}).json()["id"]
    r = client.patch(
        f"/api/v1/pipeline-specs/{spec_id}",
        json={"model_selection": _manual("rf", {"n_estimators": "many"})},
        headers=headers,
    )
    assert r.status_code == 422, r.text
    assert "n_estimators" in str(r.json())
    ok = client.patch(
        f"/api/v1/pipeline-specs/{spec_id}",
        json={"model_selection": _manual("rf", {"n_estimators": 20})},
        headers=headers,
    )
    assert ok.status_code == 201, ok.text


def test_invalid_params_rejected_on_execute(client):
    """A spec stored before validation existed must still fail cleanly at execute."""
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "single", "model_id": "lr"}).json()["id"]

    from pycaret_server.db import PipelineSpec
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        spec = db.get(PipelineSpec, spec_id)
        spec.model_selection_json = _manual("rf", {"n_estimators": "many"})
        db.commit()
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 422, r.text
    assert "n_estimators" in str(r.json())


def test_execute_gives_each_trial_only_its_own_params(client):
    headers, pid = _bootstrap_and_project(client)
    selection = {
        "mode": "single",
        "models": [
            {"id": "rf", "mode": "manual", "params": {"n_estimators": 50}},
            {"id": "lr", "mode": "auto", "params": {}},
        ],
    }
    spec_id = _create(client, headers, pid, selection).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]

    from pycaret_server.db import Job, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=60)

    with sess_mod.session_factory() as db:
        jobs = db.scalars(select(Job).where(Job.run_id == run_id, Job.kind == "trial")).all()
        by_model = {
            j.payload["model_id"]: j.payload["plan_params"]
            for j in jobs
            if not j.payload.get("is_baseline")
        }
        trials = {
            t.model_id: t
            for t in db.scalars(select(Trial).where(Trial.run_id == run_id))
            if not t.is_baseline
        }

    assert set(by_model) == {"rf", "lr"}
    assert by_model["rf"]["n_estimators"] == 50
    assert "n_estimators" not in by_model["lr"]
    assert all("model_params" not in p and "include" not in p for p in by_model.values())

    assert client.get(f"/api/v1/runs/{run_id}", headers=headers).json()["status"] == "succeeded"
    assert trials["rf"].params["n_estimators"] == 50
    assert trials["lr"].params.get("n_estimators") is None
