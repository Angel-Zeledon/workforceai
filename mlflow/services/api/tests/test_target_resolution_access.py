"""``resolve_target`` only looks at experiments in projects the caller can see."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, client, make_world  # noqa: F401


@pytest.fixture
def world(client, monkeypatch) -> World:  # noqa: F811
    from pycaret_server.config import get_settings
    from pycaret_server.db import DataSource, Experiment
    from pycaret_server.db import session as sess_mod

    w = make_world(client)
    monkeypatch.setenv("PYCARET_PROJECT_DEFAULT_ROLE", "none")
    get_settings.cache_clear()
    q = client.post(
        f"/api/v1/workspaces/{w.ws}/projects", json={"name": "Q"}, headers=w.h("admin")
    ).json()["id"]
    with sess_mod.session_factory() as db:
        ds = DataSource(
            workspace_id=w.ws, name="d", kind="csv_upload", config={}, created_by=w.ids["admin"]
        )
        db.add(ds)
        db.flush()
        e = db.get(Experiment, w.experiment)
        e.data_source_id, e.target = ds.id, "y"
        hidden = Experiment(
            project_id=q,
            name="Hidden",
            task="classification",
            target="z",
            data_source_id=ds.id,
            created_by=w.ids["admin"],
            updated_at=datetime.now(UTC) + timedelta(hours=1),
        )
        db.add(hidden)
        db.commit()
        w.ids["ds"] = ds.id
    yield w
    get_settings.cache_clear()


def _resolve(w: World, who: str):
    from pycaret_server.api.recommendations import resolve_target
    from pycaret_server.db import User
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        return resolve_target(db, db.get(User, w.ids[who]), w.ids["ds"])


def test_member_without_a_grant_sees_nothing(world: World) -> None:
    assert _resolve(world, "editor") is None


def test_hidden_project_neither_wins_nor_is_listed(world: World) -> None:
    got = _resolve(world, "viewer")  # granted on P only
    assert got["column"] == "y" and got["source"] == "experiment"
    assert got["experiment_name"] == "E" and got["candidates"] == ["y"]


def test_admin_sees_every_project(world: World) -> None:
    got = _resolve(world, "wsadmin")
    assert got["column"] == "z" and got["source"] == "experiment_latest"
    assert got["candidates"] == ["z", "y"]
