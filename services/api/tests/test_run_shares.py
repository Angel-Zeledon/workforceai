"""Public read-only share links: token, revocation, expiry, allowlist, limits, roles."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.sharing import snapshot

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
SECRETS = [
    "/srv/secret/path.csv",
    "admin@example.com",
    "editor@example.com",
    "hunter2-conn-string",
    "Default",  # the workspace name
    "ProjectNameP",
    "SENSITIVE_UPLOAD_NAME",
    "age_in_years",  # a column name (only with show_column_names)
]


@pytest.fixture(autouse=True)
def fake_renderer(monkeypatch):
    from pycaret_server.sharing import charts

    monkeypatch.setattr(charts, "compute_figure", lambda *a, **k: {"data": []})
    monkeypatch.setattr(charts, "figure_to_png", lambda fig: PNG)


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _prepare(w: World, *, task: str = "classification") -> None:
    from pycaret_server.db import DataSource, Project, Run, Trial, Workspace
    from pycaret_server.db import session as sess_mod

    rng = np.random.RandomState(0)
    df = pd.DataFrame(
        {
            "age_in_years": rng.normal(size=40),
            "other": rng.normal(size=40),
            "y": rng.choice(["yes", "no"], size=40),
        }
    )
    with sess_mod.session_factory() as db:
        ds = DataSource(
            workspace_id=w.ws,
            name="SENSITIVE_UPLOAD_NAME",
            kind="csv_upload",
            config={"path": "/srv/secret/path.csv", "password": "hunter2-conn-string"},
            created_by=w.ids["admin"],
        )
        db.add(ds)
        db.flush()
        run = db.get(Run, w.run)
        run.snapshot = {
            "task": task,
            "target": "y",
            "data_inline": df.to_dict(orient="records"),
            "data_inline_rows": len(df),
            "data_source_id": ds.id,
            "setup_params": {"api_token": "hunter2-conn-string", "fold": 5},
            "pipeline_spec_steps": [
                {"type": "simple_imputer", "enabled": True, "columns": ["age_in_years"],
                 "params": {"fill": "hunter2-conn-string"}},
                {"type": "standard_scaler", "enabled": False},
            ],
        }
        t = db.get(Trial, w.trial)
        t.rank, t.is_best, t.name = 1, True, "Logistic regression"
        t.metrics = {"Accuracy": 0.9, "AUC": 0.95, "_internal": 3.0}
        t.stored_path = "t/x.pkl"
        db.add(
            Trial(
                run_id=w.run, experiment_id=w.experiment, workspace_id=w.ws, model_id="rf",
                status="succeeded", rank=2, metrics={"Accuracy": 0.8}, stored_path="t/y.pkl",
            )
        )
        db.add(
            Trial(
                run_id=w.run, experiment_id=w.experiment, workspace_id=w.ws, model_id="dummy",
                status="succeeded", is_baseline=True, metrics={"Accuracy": 0.5},
            )
        )
        project = db.get(Project, w.project)
        project.name = "ProjectNameP"
        db.commit()
    assert Workspace  # imported for clarity


def _create(w: World, who="editor", **body):
    return w.client.post(f"/api/v1/runs/{w.run}/shares", json=body, headers=w.h(who))


def _anon_get(w: World, path: str):
    return w.client.get(path)  # no Authorization header


# ------------------------------------------------------------------ token


def test_token_is_long_random_and_only_its_hash_is_stored(world: World) -> None:
    _prepare(world)
    r = _create(world)
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    assert len(token) >= 43  # 32 random bytes, url-safe base64
    assert r.json()["path"] == f"/s/{token}"
    from pycaret_server.db import RunShare
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        share = db.query(RunShare).one()
        assert share.token_hash == hashlib.sha256(token.encode()).hexdigest()
        stored = json.dumps(share.payload) + share.token_hash + share.id
        assert token not in stored
    tokens = {_create(world).json()["token"] for _ in range(3)}
    assert len(tokens) == 3


def test_list_never_returns_the_token(world: World) -> None:
    _prepare(world)
    token = _create(world).json()["token"]
    r = world.client.get(f"/api/v1/runs/{world.run}/shares", headers=world.h("viewer"))
    assert r.status_code == 200
    assert len(r.json()["items"]) == 1
    assert token not in r.text


# ----------------------------------------------------------------- public


def test_public_page_json_and_chart_need_no_login(world: World) -> None:
    _prepare(world)
    made = _create(world).json()
    token = made["token"]
    assert made["charts"] == 3  # confusion matrix, ROC, importance of the best model

    j = _anon_get(world, f"/api/v1/public/shares/{token}")
    assert j.status_code == 200
    snap = j.json()["snapshot"]
    assert snap["task"] == "classification"
    assert snap["dataset"] == {"rows": 40, "columns": 3, "target": "y", "name": None}
    assert snap["steps"] and "standard" not in " ".join(snap["steps"]).lower()
    assert [m["model"] for m in snap["ranking"]][0] == "Logistic regression"
    assert snap["ranking"][0]["metrics"] == {"Accuracy": 0.9, "AUC": 0.95}
    assert j.headers["x-robots-tag"].startswith("noindex")

    page = _anon_get(world, f"/s/{token}")
    assert page.status_code == 200
    html = page.text
    assert 'name="robots" content="noindex' in html
    assert 'property="og:title"' in html and 'property="og:image"' in html
    assert "Made with mlflow" in html and "/signup" in html
    assert "<script" not in html
    assert page.headers["x-robots-tag"].startswith("noindex")
    csp = page.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script-src" not in csp
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "max-age" in page.headers["cache-control"]
    es = world.client.get(f"/s/{token}", headers={"Accept-Language": "es-ES"})
    assert "Hecho con mlflow" in es.text
    assert world.client.get(f"/s/{token}?lang=en", headers={"Accept-Language": "es"}).text.count(
        "Made with mlflow"
    )

    img = _anon_get(world, f"/s/{token}/chart/0.png")
    assert img.status_code == 200 and img.content == PNG
    assert img.headers["content-type"] == "image/png"
    assert _anon_get(world, f"/s/{token}/chart/99.png").status_code == 404


def test_unknown_revoked_and_expired_look_the_same(world: World) -> None:
    _prepare(world)
    revoked = _create(world).json()
    expired = _create(world, expires_in_days=7).json()
    never = _create(world, expires_in_days=None).json()
    assert never["expires_at"] is None

    r = world.client.delete(f"/api/v1/shares/{revoked['id']}", headers=world.h("editor"))
    assert r.status_code == 204
    from pycaret_server.db import RunShare
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(RunShare, expired["id"]).expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()

    bodies = set()
    for tok in (revoked["token"], expired["token"], "x" * 43, "short"):
        for path in (f"/api/v1/public/shares/{tok}", f"/s/{tok}"):
            resp = _anon_get(world, path)
            assert resp.status_code == 404, path
            assert resp.headers["cache-control"] == "no-store"
            bodies.add((path.split(tok)[0], resp.text))
    # one JSON body and one HTML body, whatever the reason
    assert len({b for p, b in bodies if p.startswith("/api")}) == 1
    assert len({b for p, b in bodies if p.startswith("/s/")}) == 1
    assert _anon_get(world, f"/s/{revoked['token']}/chart/0.png").status_code == 404
    assert _anon_get(world, f"/s/{never['token']}").status_code == 200


def test_expiry_choices(world: World) -> None:
    _prepare(world)
    assert _create(world, expires_in_days=15).status_code == 422
    r = _create(world, expires_in_days=90)
    exp = datetime.fromisoformat(r.json()["expires_at"])
    assert timedelta(days=89) < exp - datetime.now(UTC) <= timedelta(days=90)
    assert _create(world, expires_in_days=None).json()["expires_at"] is None


# --------------------------------------------------------------- allowlist


def test_payload_has_no_forbidden_fields_or_values(world: World) -> None:
    _prepare(world)
    token = _create(world, show_column_names=False).json()["token"]
    raw = json.dumps(_anon_get(world, f"/api/v1/public/shares/{token}").json())
    html = _anon_get(world, f"/s/{token}").text
    for secret in SECRETS:
        assert secret not in raw, secret
        assert secret not in html, secret
    for key in ("created_by", "workspace_id", "run_id", "email", "token_hash", "snapshot_id",
                "setup_params", "data_source_id", "stored_path", "trial_id", "path"):
        assert f'"{key}"' not in raw, key
    for ident in (world.run, world.ws, world.project, world.experiment, world.trial):
        assert ident not in raw and ident not in html
    snap = json.loads(raw)["snapshot"]
    assert snap["dataset"]["target"] is None
    assert set(snap) <= snapshot.ALLOWED_TOP
    assert all(c["kind"] != "feature_importance" for c in snap["charts"])


def test_column_names_and_dataset_name_are_opt_in_by_option(world: World) -> None:
    _prepare(world)
    on = _create(world, show_column_names=True, show_dataset_name=True).json()["token"]
    snap = _anon_get(world, f"/api/v1/public/shares/{on}").json()["snapshot"]
    assert snap["dataset"]["target"] == "y"
    assert snap["dataset"]["name"] == "SENSITIVE_UPLOAD_NAME"
    assert any(c["kind"] == "feature_importance" for c in snap["charts"])
    default = _create(world).json()["token"]  # privacy defaults
    snap = _anon_get(world, f"/api/v1/public/shares/{default}").json()["snapshot"]
    assert snap["dataset"]["name"] is None and snap["dataset"]["target"] == "y"


def test_include_all_models_adds_charts(world: World) -> None:
    _prepare(world)
    few = _create(world).json()["charts"]
    many = _create(world, include_all_models=True).json()["charts"]
    assert many > few


def test_validator_rejects_fields_outside_the_allowlist() -> None:
    base = {
        "v": 1, "pipeline_name": "p", "task": "regression", "steps": [], "metric_names": [],
        "dataset": {"rows": 1, "columns": 1, "target": None, "name": None},
        "ranking": [], "charts": [],
    }
    snapshot.validate_payload(base)
    for bad in (
        {**base, "workspace_name": "x"},
        {**base, "dataset": {**base["dataset"], "path": "/x"}},
        {**base, "ranking": [{"model": "m", "email": "a@b"}]},
        {**base, "charts": [{"position": 0, "kind": "k", "model": 0, "title": "t"}]},
        {**base, "task": "nope"},
        {**base, "ranking": [{"model": "m", "metrics": {"AUC": "0.9"}}]},
    ):
        with pytest.raises(ValueError):
            snapshot.validate_payload(bad)


def test_step_names_are_plain_and_hide_params() -> None:
    names = snapshot.step_names(
        [
            {"type": "simple_imputer", "columns": ["secret_col"], "params": {"v": "s"}},
            {"type": "my_weird_step", "enabled": True},
            {"type": "standard_scaler", "enabled": False},
        ]
    )
    assert len(names) == 2
    assert "secret_col" not in " ".join(names)
    assert names[1] == "My weird step"


# --------------------------------------------------------- sharing switch


def test_workspace_can_turn_public_sharing_off(world: World) -> None:
    _prepare(world)
    token = _create(world).json()["token"]
    base = f"/api/v1/workspaces/{world.ws}/share-settings"
    assert world.client.get(base, headers=world.h("viewer")).json() == {
        "public_sharing_enabled": True
    }
    assert world.client.put(
        base, json={"public_sharing_enabled": False}, headers=world.h("editor")
    ).status_code == 403
    assert world.client.put(
        base, json={"public_sharing_enabled": False}, headers=world.h("wsadmin")
    ).status_code == 200

    off = _create(world)
    assert off.status_code == 403 and off.json()["code"] == "public_sharing_disabled"
    assert _anon_get(world, f"/s/{token}").status_code == 404  # old links stop answering
    assert _anon_get(world, f"/api/v1/public/shares/{token}").status_code == 404

    world.client.put(base, json={"public_sharing_enabled": True}, headers=world.h("wsadmin"))
    assert _anon_get(world, f"/s/{token}").status_code == 200


def test_demo_accounts_cannot_share() -> None:
    from pycaret_server import demo

    assert demo.route_restriction("POST", "/api/v1/runs/{run_id}/shares")


def test_cap_of_active_links_per_workspace(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    _prepare(world)
    monkeypatch.setenv("PYCARET_SHARE_MAX_ACTIVE_PER_WORKSPACE", "2")
    get_settings.cache_clear()
    a = _create(world).json()
    assert _create(world).status_code == 201
    full = _create(world)
    assert full.status_code == 409 and full.json()["code"] == "share_limit_reached"
    world.client.delete(f"/api/v1/shares/{a['id']}", headers=world.h("editor"))
    assert _create(world).status_code == 201  # a revoked link frees its place


def test_run_without_results_cannot_be_shared(world: World) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(Trial, world.trial).status = "failed"
        db.commit()
    r = _create(world)
    assert r.status_code == 409 and r.json()["code"] == "share_run_has_no_results"


# ------------------------------------------------------------------- roles


def test_who_can_create_list_and_revoke(world: World) -> None:
    _prepare(world)
    assert _create(world, "viewer").status_code == 403
    assert _create(world, "wsviewer").status_code == 403
    assert _create(world, "outsider").status_code == 404
    mine = _create(world, "editor").json()
    assert _create(world, "owner").status_code == 201

    assert world.client.get(
        f"/api/v1/runs/{world.run}/shares", headers=world.h("outsider")
    ).status_code == 404
    assert len(world.client.get(
        f"/api/v1/runs/{world.run}/shares", headers=world.h("viewer")
    ).json()["items"]) == 2

    url = f"/api/v1/shares/{mine['id']}"
    assert world.client.delete(url, headers=world.h("viewer")).status_code == 403
    assert world.client.delete(url, headers=world.h("owner")).status_code == 403  # not theirs
    assert world.client.delete(url, headers=world.h("outsider")).status_code == 403
    assert world.client.delete(url, headers=world.h("wsadmin")).status_code == 204  # admin: any
    assert world.client.delete(url, headers=world.h("wsadmin")).status_code == 204  # idempotent
    assert world.client.delete("/api/v1/shares/nope", headers=world.h("wsadmin")).status_code == 404


def test_workspace_list_is_for_admins(world: World) -> None:
    _prepare(world)
    _create(world)
    url = f"/api/v1/workspaces/{world.ws}/shares"
    assert world.client.get(url, headers=world.h("editor")).status_code == 403
    body = world.client.get(url, headers=world.h("wsadmin")).json()
    assert len(body["items"]) == 1 and body["items"][0]["run_id"] == world.run
    assert body["sharing_enabled"] is True and body["max_active"] >= 1


def test_creating_needs_a_login(world: World) -> None:
    assert world.client.post(f"/api/v1/runs/{world.run}/shares", json={}).status_code in (401, 403)


# -------------------------------------------------------------- rate limit


@pytest.fixture
def tight_limits(monkeypatch):
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_VIEW_IP", "5")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_MISS_IP", "3")


def test_public_routes_are_rate_limited_per_address(tight_limits, client) -> None:  # noqa: F811
    w = make_world(client)
    _prepare(w)
    token = _create(w).json()["token"]
    codes = [_anon_get(w, f"/s/{token}").status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and set(codes[5:]) == {429}


def test_guessing_tokens_is_stopped_early(tight_limits, client) -> None:  # noqa: F811
    w = make_world(client)
    codes = [_anon_get(w, f"/api/v1/public/shares/{'a' * 43}{i}").status_code for i in range(5)]
    assert codes[:3] == [404, 404, 404] and 429 in codes[3:]
