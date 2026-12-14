"""Model library ``enabled`` toggles keep disabled models out of compare/search candidates."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _disable(w: World, task: str, model_id: str) -> None:
    from pycaret_server.db import ModelLibrary

    with _session() as db:
        db.add(
            ModelLibrary(
                workspace_id=w.ws,
                task_type=task,
                model_id=model_id,
                name=model_id,
                enabled=False,
            )
        )
        db.commit()


def test_disabled_models_helper(world: World) -> None:
    from pycaret_server.runs.dispatch import disabled_models

    _disable(world, "classification", "rf")
    with _session() as db:
        assert disabled_models(db, world.ws, "classification") == {"rf"}
        assert disabled_models(db, world.ws, "regression") == frozenset()
        assert disabled_models(db, None, "classification") == frozenset()


def test_compare_run_skips_disabled_models(world: World, monkeypatch) -> None:
    from pycaret_server.api.schemas import RunCreate
    from pycaret_server.db import Experiment
    from pycaret_server.runs import dispatch
    from pycaret_server.runs.decompose import model_ids_for_compare

    captured: dict = {}

    def fake_spawn(db, run, experiment, model_ids, snapshot, **kw):  # noqa: ARG001
        captured["ids"] = list(model_ids)

    monkeypatch.setattr(dispatch, "_spawn_trials", fake_spawn)
    default_ids = model_ids_for_compare("classification")
    off = default_ids[0]
    _disable(world, "classification", off)
    with _session() as db:
        exp = db.get(Experiment, world.experiment)
        dispatch.dispatch_run(
            db,
            exp,
            RunCreate(plan="compare", sklearn_dataset="iris"),
            user_id=world.ids["admin"],
        )
    assert off not in captured["ids"]
    assert captured["ids"] == default_ids[1:]


def test_demand_ignores_disabled_models(world: World) -> None:
    from pycaret_server.api.schemas import RunCreate
    from pycaret_server.db import Experiment
    from pycaret_server.runs.decompose import model_ids_for_compare
    from pycaret_server.runs.dispatch import _trial_demand

    ids = model_ids_for_compare("classification")
    with _session() as db:
        exp = db.get(Experiment, world.experiment)
    payload = RunCreate(plan="compare", sklearn_dataset="iris")
    full, _ = _trial_demand(exp, payload)
    fewer, _ = _trial_demand(exp, payload, disabled=frozenset(ids[:2]))
    assert fewer == full - 2
