"""Image digest per training run: heartbeat / finish reports, builds list, retention, tagging."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_dltrain import API, _agent, _bearer, _bundle, _claim, _sess, _submit

DIGEST = "sha256:" + "ab" * 32
DIGEST2 = "sha256:" + "cd" * 32


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _env(w: World, **extra) -> dict:
    body = {"name": "torch", "kind": "pip", "spec": "numpy\n", "python_version": "3.12", **extra}
    r = w.client.post(f"{API}/workspaces/{w.ws}/training-environments", json=body, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    return r.json()


def _running(w: World, env_id: str | None = None):
    a = _agent(w)
    extra = {"environment_id": env_id} if env_id else {}
    j = _submit(w, _bundle(w), **extra)
    d = _claim(w, a["token"])
    assert d is not None
    return a, j, d


def _image(**over) -> dict:
    return {"ref": "mymlflow-env:0123456789abcdef0123", "digest": DIGEST, "source": "built",
            "base_image": "python:3.12-slim", "build_seconds": 41.5, "size_bytes": 123456, **over}


def _beat(w: World, a: dict, d: dict, image) -> None:
    r = w.client.post(f"{API}/agent/work/{d['job_id']}/heartbeat", json={"image": image}, headers=_bearer(a["token"]))
    assert r.status_code == 200, r.text


def _job(w: World, j: dict) -> dict:
    return w.client.get(f"{API}/training-jobs/{j['id']}", headers=w.h("admin")).json()


def test_heartbeat_records_the_image_and_is_idempotent(world: World) -> None:
    env = _env(world)
    a, j, d = _running(world, env["id"])
    assert _job(world, j)["image"] is None
    _beat(world, a, d, _image())
    _beat(world, a, d, _image())
    job = _job(world, j)
    assert job["image"] == {"digest": DIGEST, "ref": "mymlflow-env:0123456789abcdef0123", "source": "built"}
    builds = world.client.get(f"{API}/training-environments/{env['id']}/builds", headers=world.h("admin")).json()
    assert len(builds) == 1 and builds[0]["image_digest"] == DIGEST and builds[0]["use_count"] == 1
    assert builds[0]["base_image"] == "python:3.12-slim" and builds[0]["size_bytes"] == 123456
    detail = world.client.get(f"{API}/training-environments/{env['id']}", headers=world.h("admin")).json()
    assert detail["latest_build"]["image_digest"] == DIGEST
    run = world.client.get(f"{API}/tracking/runs/{j['tracking_run_id']}", headers=world.h("admin")).json()
    assert DIGEST in str(run) and "mymlflow.image_digest" in str(run)


def test_finish_carries_the_image_and_a_second_job_bumps_the_use_count(world: World) -> None:
    env = _env(world)
    a, j, d = _running(world, env["id"])
    r = world.client.post(f"{API}/agent/work/{d['job_id']}/finish", headers=_bearer(a["token"]),
                          json={"status": "succeeded", "exit_code": 0, "image": _image(source="local")})
    assert r.status_code == 200, r.text
    assert _job(world, j)["image"]["digest"] == DIGEST
    j2 = _submit(world, _bundle(world), environment_id=env["id"])
    d2 = _claim(world, a["token"])
    assert d2 is not None
    _beat(world, a, d2, _image(source="local"))
    builds = world.client.get(f"{API}/training-environments/{env['id']}/builds", headers=world.h("admin")).json()
    assert len(builds) == 1 and builds[0]["use_count"] == 2
    assert _job(world, j2)["image"]["digest"] == DIGEST


def test_invalid_reports_are_ignored_without_failing_the_heartbeat(world: World) -> None:
    env = _env(world)
    a, j, d = _running(world, env["id"])
    for bad in ({"ref": "x", "digest": "nope"}, {"ref": "bad ref!", "digest": DIGEST},
                {"ref": "-rm", "digest": DIGEST}, {"digest": DIGEST}, {"ref": "a" * 300, "digest": DIGEST}):
        _beat(world, a, d, bad)
    assert _job(world, j)["image"] is None
    # A bare 64-hex digest is accepted and normalised; odd numbers and sources are dropped, not stored.
    _beat(world, a, d, _image(digest="CD" * 32, source="weird", build_seconds=-4, size_bytes="big"))
    job = _job(world, j)
    assert job["image"]["digest"] == DIGEST2 and job["image"]["source"] == "local"
    b = world.client.get(f"{API}/training-environments/{env['id']}/builds", headers=world.h("admin")).json()[0]
    assert b["build_seconds"] is None and b["size_bytes"] is None


def test_job_without_environment_still_records_the_digest(world: World) -> None:
    a, j, d = _running(world)
    _beat(world, a, d, _image())
    assert _job(world, j)["image"]["digest"] == DIGEST


def test_builds_route_is_for_workspace_members_only(world: World) -> None:
    env = _env(world)
    url = f"{API}/training-environments/{env['id']}/builds"
    assert world.client.get(url, headers=world.h("admin")).json() == []
    assert world.client.get(url, headers=world.h("wsviewer")).status_code == 200
    assert world.client.get(url, headers=world.h("outsider")).status_code in (403, 404)
    assert world.client.get(f"{API}/training-environments/missing/builds",
                            headers=world.h("admin")).status_code == 404


def test_builds_are_pruned_to_the_newest_fifty(world: World) -> None:
    from pycaret_server.db import TrainingEnvironmentBuild
    from pycaret_server.dltrain import builds as buildsvc

    env = _env(world)
    a, j, d = _running(world, env["id"])
    with _sess() as db:
        for i in range(buildsvc.KEEP_BUILDS + 5):
            db.add(TrainingEnvironmentBuild(
                workspace_id=world.ws, environment_id=env["id"], agent_id=None, spec_hash=env["spec_hash"],
                image_ref=f"img:{i}", image_digest="sha256:" + f"{i:064x}", source="built", use_count=1,
            ))
        db.commit()
    _beat(world, a, d, _image())
    with _sess() as db:
        n = db.query(TrainingEnvironmentBuild).filter_by(environment_id=env["id"]).count()
    assert n == buildsvc.KEEP_BUILDS
    got = world.client.get(f"{API}/training-environments/{env['id']}/builds", headers=world.h("admin")).json()
    assert len(got) == buildsvc.KEEP_BUILDS and got[0]["image_digest"] == DIGEST


def test_clean_image_unit() -> None:
    from pycaret_server.dltrain.builds import clean_image

    assert clean_image(None) is None and clean_image("x") is None
    ok = clean_image({"ref": "python:3.12-slim", "digest": "ab" * 32})
    assert ok and ok["digest"] == DIGEST and ok["source"] == "local"
