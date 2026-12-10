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


# ----------------------------------------------------------------------------- workspace registry

REG_BODY = {"url": "registry.example.com/team", "username": "bot", "password": "s3cret-token-wxyz"}


def _reg_url(w: World) -> str:
    return f"{API}/workspaces/{w.ws}/training-registry"


def test_registry_crud_never_returns_the_password(world: World) -> None:
    w = world
    assert w.client.get(_reg_url(w), headers=w.h("admin")).json() == {"configured": False}
    r = w.client.put(_reg_url(w), json=REG_BODY, headers=w.h("admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["configured"] is True and body["url"] == "registry.example.com/team" and body["has_password"] is True
    assert body["password_hint"] == "wxyz"
    assert "s3cret" not in r.text and "password" not in {k for k in body if k == "password"}
    got = w.client.get(_reg_url(w), headers=w.h("admin"))
    assert "s3cret" not in got.text
    # Without a password the stored one stays.
    r2 = w.client.put(_reg_url(w), json={"url": "registry.example.com/other", "username": "bot2"}, headers=w.h("admin"))
    assert r2.status_code == 200 and r2.json()["password_hint"] == "wxyz" and r2.json()["username"] == "bot2"
    assert w.client.delete(_reg_url(w), headers=w.h("admin")).status_code == 204
    assert w.client.get(_reg_url(w), headers=w.h("admin")).json() == {"configured": False}


def test_registry_validation_and_roles(world: World) -> None:
    w = world
    for url in ("https://registry.example.com", "bad host", "reg.example.com/UP", ""):
        r = w.client.put(_reg_url(w), json={**REG_BODY, "url": url}, headers=w.h("admin"))
        assert r.status_code in (422, 400), (url, r.text)
    r = w.client.put(_reg_url(w), json={"url": "r.example.com", "username": "bot"}, headers=w.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "training_registry_invalid"
    viewer = w.client.put(_reg_url(w), json=REG_BODY, headers=w.h("viewer"))
    assert viewer.status_code in (403, 404)


def test_claim_carries_registry_and_known_image(world: World) -> None:
    w = world
    w.client.put(_reg_url(w), json=REG_BODY, headers=w.h("admin"))
    env = _env(w)
    a, j, d = _running(w, env["id"])
    reg = d["environment"]["registry"]
    assert reg["url"] == "registry.example.com/team" and reg["password"] == REG_BODY["password"] and reg["known"] is None
    ref = "registry.example.com/team/mymlflow-env:0123456789abcdef0123"
    _beat(w, a, d, _image(registry_ref=ref, registry_digest=DIGEST2))
    job = _job(w, j)
    assert job["image"]["registry_digest"] == DIGEST2 and job["image"]["registry_ref"] == ref
    builds = w.client.get(f"{API}/training-environments/{env['id']}/builds", headers=w.h("admin")).json()
    assert builds[0]["registry_digest"] == DIGEST2 and builds[0]["registry_ref"] == ref
    # A second job on the same spec is told where the image already lives.
    a2 = _agent(w, name="agent-2")
    j2 = _submit(w, _bundle(w), environment_id=env["id"])
    d2 = _claim(w, a2["token"])
    assert d2 is not None and d2["environment"]["registry"]["known"] == {"ref": ref, "digest": DIGEST2}
    assert w.client.delete(_reg_url(w), headers=w.h("admin")).status_code == 204
    # Without a registry nothing is sent.
    j3 = _submit(w, _bundle(w), environment_id=env["id"])
    d3 = _claim(w, a2["token"])
    assert d3 is None or "registry" not in (d3["environment"] or {})
    assert j2 and j3


def test_garbage_registry_digest_is_dropped(world: World) -> None:
    w = world
    env = _env(w)
    a, j, d = _running(w, env["id"])
    _beat(w, a, d, _image(registry_ref="x/y:1", registry_digest="not-a-digest"))
    assert _job(w, j)["image"]["registry_digest"] is None


# ----------------------------------------------------------------------------- registry retention


def _push_rows(w: World, env: dict, n: int, base_age_days: int = 100) -> list[str]:
    """``n`` registry copies of an environment, oldest first (``last_used_at`` ``base_age_days`` ago and newer)."""
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import TrainingEnvironmentBuild

    out = []
    now = datetime.now(UTC)
    with _sess() as db:
        for i in range(n):
            dg = "sha256:" + f"{i + 1:064x}"
            out.append(dg)
            db.add(TrainingEnvironmentBuild(
                workspace_id=w.ws, environment_id=env["id"], agent_id=None, spec_hash=env["spec_hash"],
                image_ref=f"img:{i}", image_digest="sha256:" + f"{i + 500:064x}", source="built", use_count=1,
                registry_ref=f"registry.example.com/team/mymlflow-env:t{i}", registry_digest=dg,
                last_used_at=now - timedelta(days=base_age_days - i),
            ))
        db.commit()
    return out


def test_stale_digests_keep_the_newest_n(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.dltrain import builds as buildsvc

    env = _env(world)
    digests = _push_rows(world, env, 14)
    monkeypatch.setattr(get_settings(), "training_registry_keep_digests", 10)
    with _sess() as db:
        stale = buildsvc.stale_registry_digests(db, env["id"])
    assert [s["registry_digest"] for s in stale] == digests[:4]  # the four oldest, oldest first
    with _sess() as db:
        assert len(buildsvc.stale_registry_digests(db, env["id"], limit=2)) == 2


def test_digest_used_by_a_recent_job_is_never_stale(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.db import TrainingJob
    from pycaret_server.dltrain import builds as buildsvc

    env = _env(world)
    digests = _push_rows(world, env, 12)
    monkeypatch.setattr(get_settings(), "training_registry_keep_digests", 10)
    a, j, d = _running(world, env["id"])
    with _sess() as db:
        tj = db.get(TrainingJob, j["id"])
        tj.image_registry_digest = digests[0]  # job created now: inside the 30 days
        db.commit()
        stale = buildsvc.stale_registry_digests(db, env["id"])
    assert [s["registry_digest"] for s in stale] == [digests[1]]


def test_claim_lists_deletions_and_the_agent_report_marks_them(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.db import TrainingEnvironmentBuild

    monkeypatch.setattr(get_settings(), "training_registry_keep_digests", 2)
    world.client.put(_reg_url(world), json=REG_BODY, headers=world.h("admin"))
    env = _env(world)
    digests = _push_rows(world, env, 4)
    a, j, d = _running(world, env["id"])
    drop = d["environment"]["registry"]["delete"]
    assert [x["digest"] for x in drop] == digests[:2]
    assert all(x["ref"].startswith("registry.example.com/team/") for x in drop)
    body = {"registry_deleted": [digests[0]], "registry_delete_failed": [{"digest": digests[1], "reason": "delete_disabled"}]}
    r = world.client.post(f"{API}/agent/work/{d['job_id']}/heartbeat", json=body, headers=_bearer(a["token"]))
    assert r.status_code == 200
    with _sess() as db:
        rows = {b.registry_digest: b for b in db.query(TrainingEnvironmentBuild).filter_by(environment_id=env["id"])}
    assert rows[digests[0]].registry_deleted_at is not None
    assert rows[digests[1]].registry_deleted_at is None and rows[digests[1]].registry_delete_error == "delete_disabled"
    # The deleted copy is never offered again, the refused one waits a day, and pulls skip deleted copies.
    a2 = _agent(world, name="agent-2")
    _submit(world, _bundle(world), environment_id=env["id"])
    d2 = _claim(world, a2["token"])
    assert d2 is not None and d2["environment"]["registry"]["delete"] == []
    assert d2["environment"]["registry"]["known"]["digest"] != digests[0]
