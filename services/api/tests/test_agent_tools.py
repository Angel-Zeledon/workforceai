"""``/agent-tools``: what an agent may call, described without leaking rows."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_security_deploy_authz import _deployment

URL = "/api/v1/agent-tools"
ROWS = [
    {
        "id": f"cust-{i}",
        "age": 20 + i,
        "plan": "gold" if i % 2 else "basic",
        "score": i / 10,
        "active": bool(i % 2),
        "y": i % 2,
    }
    for i in range(20)
]


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _key(w: World, who: str, scopes: list[str], workspace_id: str | None = None) -> dict[str, str]:
    r = w.client.post(
        "/api/v1/auth/api-keys",
        json={"name": "agent", "scopes": scopes, "workspace_id": workspace_id},
        headers=w.h(who),
    )
    assert r.status_code == 201, r.text
    return {"X-API-Key": r.json()["token"]}


def _trained_deployment(w: World, slug: str) -> str:
    """A deployment whose model was trained on :data:`ROWS`."""
    from pycaret_server.db import Deployment, Pipeline, Run

    dep_id = _deployment(w, slug, "api-key")
    with _session() as db:
        d = db.get(Deployment, dep_id)
        pipe = db.get(Pipeline, d.pipeline_id)
        pipe.origin_run_id, pipe.description, pipe.version = w.run, "Who will leave", 3
        run = db.get(Run, w.run)
        run.snapshot = {"data_inline": ROWS, "target": "y"}
        db.commit()
    return dep_id


@pytest.fixture
def model_columns(monkeypatch):
    from pycaret_server import serving

    monkeypatch.setattr(
        serving.DeploymentRegistry,
        "input_columns",
        lambda self, slug, path: ["age", "plan", "score", "active"],
    )


def test_predict_key_lists_and_describes(world: World, model_columns) -> None:
    _trained_deployment(world, "churn-v1")
    key = _key(world, "editor", ["predict"])
    listed = world.client.get(URL, headers=key)
    assert listed.status_code == 200, listed.text
    (tool,) = listed.json()
    assert tool["slug"] == "churn-v1" and tool["version"] == 3
    assert tool["task"] == "classification" and tool["target"] == "y"
    assert tool["description"] == "Who will leave" and tool["max_rows"] == 1000
    assert "columns" not in tool

    detail = world.client.get(f"{URL}/churn-v1", headers=key)
    assert detail.status_code == 200, detail.text
    cols = {c["name"]: c for c in detail.json()["columns"]}
    assert "y" not in cols
    assert cols["age"] == {"name": "age", "type": "integer", "required": True, "values": None}
    assert cols["score"]["type"] == "number" and cols["active"]["type"] == "boolean"
    assert sorted(cols["plan"]["values"]) == ["basic", "gold"]
    # Dropped by the model: listed, not required, not in the example.
    assert cols["id"]["required"] is False and cols["id"]["values"] is None
    (row,) = detail.json()["example_request"]["rows"]
    assert set(row) == {"age", "plan", "score", "active"}
    assert row["age"] == 29 and row["plan"] in ("basic", "gold")
    # No identifier of the training data travels.
    assert "cust-" not in detail.text

    # The predict-only key still reads nothing else.
    assert world.client.get("/api/v1/workspaces", headers=key).status_code == 403


def test_only_the_callers_active_deployments(world: World, model_columns) -> None:
    from pycaret_server.db import Deployment

    paused = _deployment(world, "paused-dep", "workspace")
    _deployment(world, "open-dep", "public")
    with _session() as db:
        db.get(Deployment, paused).status = "paused"
        db.commit()
    c = world.client
    mine = c.get(URL, headers=world.h("editor")).json()
    assert [t["slug"] for t in mine] == ["open-dep"]
    assert c.get(f"{URL}/paused-dep", headers=world.h("editor")).status_code == 404
    # Outsiders see nothing, not even public ones (they were never told of them).
    assert c.get(URL, headers=world.h("outsider")).json() == []
    assert c.get(f"{URL}/open-dep", headers=world.h("outsider")).status_code == 404
    scoped = c.get(URL, params={"workspace_id": world.ws}, headers=world.h("outsider"))
    assert scoped.status_code == 403
    assert c.get(URL).status_code == 401


def test_bound_key_sees_its_workspace_only(world: World, model_columns) -> None:
    _deployment(world, "first-dep", "workspace")
    r = world.client.post("/api/v1/workspaces", json={"name": "Other"}, headers=world.h("editor"))
    other = r.json()["id"]
    bound = _key(world, "editor", ["predict"], other)
    assert world.client.get(URL, headers=bound).json() == []
    assert world.client.get(f"{URL}/first-dep", headers=bound).status_code == 404
    right = _key(world, "editor", ["predict"], world.ws)
    assert [t["slug"] for t in world.client.get(URL, headers=right).json()] == ["first-dep"]


def test_unknown_columns_are_null_not_invented(world: World) -> None:
    _deployment(world, "bare-dep", "workspace")
    body = world.client.get(f"{URL}/bare-dep", headers=world.h("editor")).json()
    assert body["columns"] is None and body["example_request"] is None
