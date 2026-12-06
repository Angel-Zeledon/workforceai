"""Public read-only share links: token, revocation, expiry, allowlist, charts, limits, roles, jobs."""

from __future__ import annotations

import json
import logging
import sys
import time
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.sharing import charts, jobs, snapshot
from pycaret_server.sharing.redact import TokenRedactFilter, redact_path

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
BASE = "https://app.example.test"
SECRETS = [
    "/srv/secret/path.csv",
    "admin@example.com",
    "editor@example.com",
    "hunter2-conn-string",
    "Default",  # the workspace name
    "ProjectNameP",
    "ACME CONFIDENTIAL EXPERIMENT",
    "SENSITIVE_UPLOAD_NAME",
    "age_in_years",  # a column name (only with show_column_names)
]
SUBMITTED: list[str] = []
SEEN_FIGURES: list[object] = []


@pytest.fixture(autouse=True)
def setup_env(monkeypatch):
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_CREATE", "1000")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_CREATE_WORKSPACE_DAY", "1000")
    SUBMITTED.clear()
    SEEN_FIGURES.clear()

    def fig(*_a, **_k):
        return {
            "data": [
                {"type": "heatmap", "x": ["yes", "no"], "y": ["yes", "no"], "z": [[5, 1], [2, 7]]},
                {"type": "scatter", "name": "yes (AUC=0.95)", "x": [0.1, 0.9], "y": [0.2, 0.8]},
            ],
            "layout": {"title": {"text": "Confusion"}},
        }

    def png(figure):
        SEEN_FIGURES.append(figure)
        return PNG

    monkeypatch.setattr(charts, "compute_figure", fig)
    monkeypatch.setattr(charts, "figure_to_png", png)
    monkeypatch.setattr(jobs, "submit", lambda share_id, job_id: SUBMITTED.append(share_id))


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _prepare(w: World, *, task: str = "classification") -> None:
    from pycaret_server.db import DataSource, Experiment, PipelineSpec, Project, Run, Trial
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
                {
                    "type": "simple_imputer",
                    "enabled": True,
                    "columns": ["age_in_years"],
                    "params": {"fill": "hunter2-conn-string"},
                },
                {"type": "standard_scaler", "enabled": False},
            ],
        }
        db.get(Experiment, w.experiment).name = "ACME CONFIDENTIAL EXPERIMENT"
        t = db.get(Trial, w.trial)
        t.rank, t.is_best, t.name = 1, True, "Logistic regression"
        t.metrics = {
            "Accuracy": 0.9,
            "AUC": 0.95,
            "_internal": 3.0,
            "Recall of yes": 0.7,  # a name that carries a class label
        }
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
        db.get(Project, w.project).name = "ProjectNameP"
        assert db.get(PipelineSpec, w.spec) is not None
        db.commit()


def _create(w: World, who="editor", **body):
    return w.client.post(f"/api/v1/runs/{w.run}/shares", json=body, headers=w.h(who))


def _make(w: World, who="editor", **body) -> dict:
    """Create a link and run its render job, as the worker would."""
    r = _create(w, who, **body)
    assert r.status_code == 201, r.text
    _finish()
    return r.json()


def _finish() -> None:
    while SUBMITTED:
        charts.render_share(SUBMITTED.pop(0))


def _get(w: World, path: str, **kw):
    return w.client.get(path, **kw)  # no Authorization header


# ------------------------------------------------------------------ token


def test_token_is_long_random_and_only_its_hash_is_stored(world: World) -> None:
    import hashlib

    _prepare(world)
    r = _create(world)
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    assert len(token) >= 43  # 32 random bytes, url-safe base64
    assert r.json()["path"] == f"/s/{token}"
    assert r.json()["url"] == f"{BASE}/s/{token}"
    from pycaret_server.db import RunShare
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        share = db.query(RunShare).one()
        assert share.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in json.dumps(share.payload) + share.token_hash + share.id
    _finish()  # the worker draws the charts; the next link may then be made
    assert len({_make(world)["token"] for _ in range(3)}) == 3


def test_list_never_returns_the_token(world: World) -> None:
    _prepare(world)
    token = _make(world)["token"]
    r = world.client.get(f"/api/v1/runs/{world.run}/shares", headers=world.h("viewer"))
    assert r.status_code == 200
    assert len(r.json()["items"]) == 1 and r.json()["items"][0]["status"] == "ready"
    assert token not in r.text


# -------------------------------------------------------------- the render


def test_create_answers_at_once_and_the_page_shows_the_ranking_before_the_charts(
    world: World,
) -> None:
    _prepare(world)
    r = _create(world)
    assert r.status_code == 201 and r.json()["status"] == "rendering"
    assert len(SUBMITTED) == 1 and not SEEN_FIGURES  # queued, nothing drawn in the request
    token = r.json()["token"]
    page = _get(world, f"/s/{token}")
    assert page.status_code == 200
    assert "Logistic regression" in page.text and "being prepared" in page.text
    assert page.headers["cache-control"] == "no-store"
    _finish()
    page = _get(world, f"/s/{token}")
    assert "being prepared" not in page.text and "<img" in page.text
    assert "max-age" in page.headers["cache-control"]


def test_render_fills_dataset_shape_and_charts(world: World) -> None:
    _prepare(world)
    token = _make(world)["token"]
    snap = _get(world, f"/api/v1/public/shares/{token}").json()
    assert snap["status"] == "ready" and snap["images"] == 4
    s = snap["snapshot"]
    assert s["dataset"] == {"rows": 40, "columns": 3, "target": "y", "name": None}
    assert [c["kind"] for c in s["charts"]] == [
        "confusion_matrix", "roc_curve", "feature_importance", "ranking_bars",
    ]  # fmt: skip
    assert s["charts"][-1]["model"] == -1


def test_a_render_that_does_not_finish_leaves_the_ranking(world: World, monkeypatch) -> None:
    _prepare(world)
    token = _create(world).json()["token"]
    share_id = SUBMITTED.pop()
    monkeypatch.setattr(charts, "run_isolated", lambda *_a, **_k: (False, "timeout"))
    ok, _ = jobs.execute(share_id)
    assert not ok
    snap = _get(world, f"/api/v1/public/shares/{token}").json()
    assert snap["status"] == "failed" and snap["snapshot"]["ranking"]
    assert "could not be prepared" in _get(world, f"/s/{token}").text


def test_the_render_child_process_is_killed_at_its_deadline() -> None:
    started = time.monotonic()
    ok, why = charts.run_isolated("x", 1.0, argv=[sys.executable, "-c", "import time; time.sleep(60)"])
    assert (ok, why) == (False, "timeout")
    assert time.monotonic() - started < 15
    assert charts.run_isolated("x", 20.0, argv=[sys.executable, "-c", "pass"]) == (True, "ok")
    assert charts.run_isolated("x", 20.0, argv=[sys.executable, "-c", "raise SystemExit(3)"])[0] is False


def test_the_worker_knows_the_render_job() -> None:
    from pycaret_server import worker

    assert "share_render" in worker._HANDLERS


def test_one_render_at_a_time_per_workspace(world: World) -> None:
    _prepare(world)
    assert _create(world).status_code == 201
    busy = _create(world, "owner")
    assert busy.status_code == 429 and busy.json()["code"] == "share_render_busy"
    assert busy.headers["retry-after"]
    _finish()
    assert _create(world, "owner").status_code == 201


def test_a_render_stuck_for_too_long_stops_blocking_and_is_failed_by_the_purge(
    world: World,
) -> None:
    from pycaret_server.db import RunShare
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    _create(world)
    with sess_mod.session_factory() as db:
        db.query(RunShare).update({"created_at": datetime.now(UTC) - timedelta(hours=2)})
        db.commit()
    assert _create(world, "owner").status_code == 201  # the stale one no longer counts
    out = jobs.purge()
    assert out["stuck"] == 1
    with sess_mod.session_factory() as db:
        assert sorted(s.status for s in db.query(RunShare).all()) == ["failed", "rendering"]


def test_create_limits_per_user_and_per_workspace(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    _prepare(world)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_CREATE", "2")
    get_settings.cache_clear()
    assert _make(world, "editor").get("id") and _make(world, "editor").get("id")
    limited = _create(world, "editor")
    assert limited.status_code == 429
    assert _create(world, "owner").status_code == 201  # per user: another person is not limited


def test_the_workspace_has_a_daily_create_limit(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    _prepare(world)
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_CREATE_WORKSPACE_DAY", "2")
    get_settings.cache_clear()
    _make(world, "editor")
    _make(world, "owner")
    assert _create(world, "wsadmin").status_code == 429


# ----------------------------------------------------------------- public


def test_public_page_json_and_chart_need_no_login(world: World) -> None:
    _prepare(world)
    token = _make(world)["token"]
    j = _get(world, f"/api/v1/public/shares/{token}")
    assert j.status_code == 200
    snap = j.json()["snapshot"]
    assert snap["task"] == "classification"
    assert snap["steps"] and "standard" not in " ".join(snap["steps"]).lower()
    assert snap["ranking"][0]["model"] == "Logistic regression"
    assert snap["ranking"][0]["metrics"] == {"Accuracy": 0.9, "AUC": 0.95}
    assert j.headers["x-robots-tag"].startswith("noindex")

    page = _get(world, f"/s/{token}")
    assert page.status_code == 200
    html = page.text
    assert 'name="robots" content="noindex' in html
    assert 'property="og:title"' in html and 'property="og:image"' in html
    assert f'content="{BASE}/s/{token}/chart/0.png"' in html
    assert "Made with mymlflow" in html and f"{BASE}/signup" in html
    assert "<script" not in html
    assert page.headers["x-robots-tag"].startswith("noindex")
    csp = page.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script-src" not in csp
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "geolocation=()" in page.headers["permissions-policy"]
    assert "Hecho con mymlflow" in _get(world, f"/s/{token}", headers={"Accept-Language": "es-ES"}).text
    assert "Made with mymlflow" in _get(
        world, f"/s/{token}?lang=en", headers={"Accept-Language": "es"}
    ).text

    img = _get(world, f"/s/{token}/chart/0.png")
    assert img.status_code == 200 and img.content == PNG
    assert img.headers["content-type"] == "image/png"
    assert _get(world, f"/s/{token}/chart/99.png").status_code == 404


def test_viewing_a_link_never_loads_the_chart_blobs(world: World) -> None:
    from sqlalchemy import event

    from pycaret_server.db import session as sess_mod

    _prepare(world)
    token = _make(world)["token"]
    seen: list[str] = []

    def spy(_conn, _cur, statement, *_a):
        seen.append(statement)

    event.listen(sess_mod.engine, "before_cursor_execute", spy)
    try:
        assert _get(world, f"/s/{token}").status_code == 200
        assert _get(world, f"/api/v1/public/shares/{token}").status_code == 200
    finally:
        event.remove(sess_mod.engine, "before_cursor_execute", spy)
    assert not [s for s in seen if "run_share_images" in s]


def test_unknown_revoked_and_expired_look_the_same(world: World) -> None:
    _prepare(world)
    revoked = _make(world)
    expired = _make(world, expires_in_days=7)
    never = _make(world, expires_in_days=None)
    assert never["expires_at"] is None

    assert world.client.delete(f"/api/v1/shares/{revoked['id']}", headers=world.h("editor")).status_code == 204
    from pycaret_server.db import RunShare
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(RunShare, expired["id"]).expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()

    bodies = set()
    for tok in (revoked["token"], expired["token"], "x" * 43, "short"):
        for path in (f"/api/v1/public/shares/{tok}", f"/s/{tok}"):
            resp = _get(world, path)
            assert resp.status_code == 404, path
            assert resp.headers["cache-control"] == "no-store"
            bodies.add((path.split(tok)[0], resp.text))
    assert len({b for p, b in bodies if p.startswith("/api")}) == 1
    assert len({b for p, b in bodies if p.startswith("/s/")}) == 1
    assert _get(world, f"/s/{revoked['token']}/chart/0.png").status_code == 404
    assert _get(world, f"/s/{never['token']}").status_code == 200


def test_expiry_choices(world: World) -> None:
    _prepare(world)
    assert _create(world, expires_in_days=15).status_code == 422
    r = _make(world, expires_in_days=90)
    exp = datetime.fromisoformat(r["expires_at"])
    assert timedelta(days=89) < exp - datetime.now(UTC) <= timedelta(days=90)
    assert _make(world, expires_in_days=None)["expires_at"] is None


# ---------------------------------------------- allowlist (nothing private)


def test_payload_has_no_forbidden_fields_or_values(world: World) -> None:
    _prepare(world)
    token = _make(world, show_column_names=False)["token"]
    raw = json.dumps(_get(world, f"/api/v1/public/shares/{token}").json())
    html = _get(world, f"/s/{token}").text
    for secret in SECRETS:
        assert secret not in raw, secret
        assert secret not in html, secret
    for key in ("created_by", "workspace_id", "run_id", "email", "token_hash", "snapshot_id",
                "setup_params", "data_source_id", "stored_path", "trial_id", "path"):
        assert f'"{key}"' not in raw, key
    for ident in (world.run, world.ws, world.project, world.experiment, world.trial):
        assert ident not in raw and ident not in html
    snap = json.loads(raw)["snapshot"]
    assert snap["pipeline_name"] == "Pipeline"  # never the experiment's name
    assert snap["dataset"]["target"] is None
    assert set(snap) <= snapshot.ALLOWED_TOP
    assert all(c["kind"] != "feature_importance" for c in snap["charts"])


def test_metric_names_are_a_fixed_vocabulary(world: World) -> None:
    _prepare(world)
    token = _make(world)["token"]
    s = _get(world, f"/api/v1/public/shares/{token}").json()["snapshot"]
    assert s["metric_names"] == ["Accuracy", "AUC"]
    assert "Recall of yes" not in json.dumps(s) and "_internal" not in json.dumps(s)


def test_column_names_and_dataset_name_follow_the_options(world: World) -> None:
    _prepare(world)
    on = _make(world, show_column_names=True, show_dataset_name=True)["token"]
    snap = _get(world, f"/api/v1/public/shares/{on}").json()["snapshot"]
    assert snap["dataset"]["target"] == "y"
    assert snap["dataset"]["name"] == "SENSITIVE_UPLOAD_NAME"
    assert any(c["kind"] == "feature_importance" for c in snap["charts"])
    default = _make(world)["token"]  # privacy defaults
    snap = _get(world, f"/api/v1/public/shares/{default}").json()["snapshot"]
    assert snap["dataset"]["name"] is None and snap["dataset"]["target"] == "y"


def test_include_all_models_adds_charts(world: World) -> None:
    _prepare(world)
    few = _get(world, f"/api/v1/public/shares/{_make(world)['token']}").json()["images"]
    many = _get(
        world, f"/api/v1/public/shares/{_make(world, include_all_models=True)['token']}"
    ).json()["images"]
    assert many > few


def test_text_is_stripped_of_bidi_zero_width_and_control_characters(world: World) -> None:
    from pycaret_server.db import PipelineSpec, Run, Trial
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    evil = "Pay‮pal​ login\x85 now"
    with sess_mod.session_factory() as db:
        db.get(PipelineSpec, world.spec).name = evil
        db.get(Run, world.run).pipeline_spec_id = world.spec
        db.get(Trial, world.trial).name = evil
        db.commit()
    token = _make(world)["token"]
    body = _get(world, f"/api/v1/public/shares/{token}").text + _get(world, f"/s/{token}").text
    for ch in ("‮", "​", "\x85"):
        assert ch not in body and f"\\u{ord(ch):04x}" not in body
    assert "Paypal login now" in body
    assert snapshot.clean_text("a⁦b⁩﻿c\x1fd", 50) == "abc d"


# ------------------------------------------- aggregate charts only (M3)


FORBIDDEN_KINDS = {
    "residuals", "residuals_distribution", "prediction_error", "embedding_2d",
    "score_distribution", "anomaly_map", "forecast", "silhouette_plot", "decomposition",
    "acf", "pacf", "residual_diagnostics", "threshold_curve", "lift_curve", "gain_curve",
    "class_distribution", "permutation_importance", "elbow_curve", "silhouette_curve",
}  # fmt: skip


@pytest.mark.parametrize("task", sorted(snapshot.TASKS))
@pytest.mark.parametrize("names", [True, False])
@pytest.mark.parametrize("all_models", [True, False])
def test_only_aggregate_charts_are_ever_planned(task, names, all_models) -> None:
    ranking = [
        {"is_best": True, "is_baseline": False, "model": "a"},
        {"is_best": False, "is_baseline": False, "model": "b"},
        {"is_best": False, "is_baseline": True, "model": "dummy"},
    ]
    plan = snapshot.chart_plan(task, ranking, show_column_names=names, include_all_models=all_models)
    kinds = {k for _i, k in plan}
    assert kinds <= snapshot.AGGREGATE_KINDS
    assert not kinds & FORBIDDEN_KINDS
    assert snapshot.RANKING_BARS in kinds
    if not names:
        assert "feature_importance" not in kinds
    assert all(ranking[i]["is_baseline"] is False for i, k in plan if i >= 0)


def test_the_payload_validator_refuses_a_row_level_chart() -> None:
    base = {
        "v": 2, "pipeline_name": "p", "task": "regression", "steps": [], "metric_names": [],
        "dataset": {"rows": 1, "columns": 1, "target": None, "name": None}, "ranking": [],
        "charts": [{"position": 0, "kind": "prediction_error", "model": 0}],
    }  # fmt: skip
    with pytest.raises(ValueError):
        snapshot.validate_payload(base)
    base["charts"][0]["kind"] = "ranking_bars"
    snapshot.validate_payload(base)


def test_class_labels_are_hidden_unless_asked_for(world: World) -> None:
    _prepare(world)
    _make(world)  # default: labels off
    text = json.dumps(SEEN_FIGURES[0])
    assert '"yes"' not in text and '"no"' not in text
    assert "Class" in text and "(AUC=0.95)" in text  # numbers inside other text survive
    SEEN_FIGURES.clear()
    _make(world, show_class_labels=True)
    assert '"yes"' in json.dumps(SEEN_FIGURES[0])


def test_anonymize_labels_keeps_numbers() -> None:
    fig = {"x": ["0", "1"], "name": "ROC for setosa 0.95", "z": [[1, 2]], "t": "1.0 (0)"}
    out = charts.anonymize_labels(fig, ["0", "1", "setosa"])
    assert out["x"] == ["Class 1", "Class 2"]
    assert out["name"] == "ROC for Class 3 0.95"
    assert out["t"] == "1.0 (0)" and out["z"] == [[1, 2]]


def test_preview_lists_what_would_be_public_and_creates_nothing(world: World) -> None:
    from pycaret_server.db import RunShare
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    url = f"/api/v1/runs/{world.run}/shares/preview"
    r = world.client.post(url, json={"show_column_names": False}, headers=world.h("editor"))
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["column_names"] is False and p["class_labels"] is False
    assert p["models"] == ["Logistic regression", "rf", "dummy"] or "Logistic regression" in p["models"]
    assert p["metrics"] == ["Accuracy", "AUC"] and p["steps"]
    assert [c["kind"] for c in p["charts"]] == ["confusion_matrix", "roc_curve", "ranking_bars"]
    assert p["dataset"]["target"] is False and p["dataset"]["name"] is None
    assert world.client.post(url, json={}, headers=world.h("viewer")).status_code == 403
    with sess_mod.session_factory() as db:
        assert db.query(RunShare).count() == 0
    assert not SUBMITTED


# --------------------------------------------------------- sharing switch


def test_turning_sharing_off_revokes_every_link_for_good(world: World) -> None:
    from pycaret_server.db import RunShare, RunShareImage
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    token = _make(world)["token"]
    base = f"/api/v1/workspaces/{world.ws}/share-settings"
    assert world.client.get(base, headers=world.h("viewer")).json() == {"public_sharing_enabled": True}
    assert world.client.put(base, json={"public_sharing_enabled": False}, headers=world.h("editor")).status_code == 403
    assert world.client.put(base, json={"public_sharing_enabled": False}, headers=world.h("wsadmin")).status_code == 200

    off = _create(world)
    assert off.status_code == 403 and off.json()["code"] == "public_sharing_disabled"
    assert _get(world, f"/s/{token}").status_code == 404
    with sess_mod.session_factory() as db:
        assert db.query(RunShareImage).count() == 0  # images are deleted, not parked
        assert db.query(RunShare).one().revoked_at is not None

    world.client.put(base, json={"public_sharing_enabled": True}, headers=world.h("wsadmin"))
    assert _get(world, f"/s/{token}").status_code == 404  # not revived
    assert _make(world)["token"] != token


def test_a_link_dies_with_its_creators_place_in_the_workspace(world: World) -> None:
    from pycaret_server.db import RunShare, User, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    left = _make(world, "editor")["token"]
    deactivated = _make(world, "owner")["token"]
    orphan = _make(world, "wsadmin")["token"]
    for t in (left, deactivated, orphan):
        assert _get(world, f"/s/{t}").status_code == 200
    with sess_mod.session_factory() as db:
        db.query(WorkspaceMember).filter(WorkspaceMember.user_id == world.ids["editor"]).delete()
        db.get(User, world.ids["owner"]).is_active = False
        share = db.query(RunShare).filter(RunShare.created_by == world.ids["wsadmin"]).one()
        share.created_by = None
        db.commit()
    for t in (left, deactivated, orphan):
        assert _get(world, f"/s/{t}").status_code == 404


def test_demo_accounts_cannot_share() -> None:
    from pycaret_server import demo

    assert demo.route_restriction("POST", "/api/v1/runs/{run_id}/shares")


def test_api_keys_cannot_create_links(world: World) -> None:
    _prepare(world)
    k = world.client.post(
        "/api/v1/auth/api-keys",
        headers=world.h("editor"),
        json={"name": "k", "scopes": ["read", "write"]},
    )
    assert k.status_code == 201, k.text
    key = {"X-API-Key": k.json()["token"]}
    r = world.client.post(f"/api/v1/runs/{world.run}/shares", json={}, headers=key)
    assert r.status_code == 403
    assert world.client.post(f"/api/v1/runs/{world.run}/shares/preview", json={}, headers=key).status_code == 403
    assert world.client.get(f"/api/v1/runs/{world.run}/shares", headers=key).status_code == 200


def test_cap_of_active_links_per_workspace(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    _prepare(world)
    monkeypatch.setenv("PYCARET_SHARE_MAX_ACTIVE_PER_WORKSPACE", "2")
    get_settings.cache_clear()
    a = _make(world)
    _make(world)
    full = _create(world)
    assert full.status_code == 409 and full.json()["code"] == "share_limit_reached"
    world.client.delete(f"/api/v1/shares/{a['id']}", headers=world.h("editor"))
    assert _create(world).status_code == 201  # a revoked link frees its place


def test_chart_bytes_cap_per_workspace(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    _prepare(world)
    _make(world)
    monkeypatch.setenv("PYCARET_SHARE_MAX_BYTES_PER_WORKSPACE", "100")
    get_settings.cache_clear()
    full = _create(world)
    assert full.status_code == 409 and full.json()["code"] == "share_storage_full"


def test_run_without_results_cannot_be_shared(world: World) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(Trial, world.trial).status = "failed"
        db.commit()
    r = _create(world)
    assert r.status_code == 409 and r.json()["code"] == "share_run_has_no_results"


def test_sharing_needs_a_configured_public_address(monkeypatch, client) -> None:  # noqa: F811
    from pycaret_server.config import get_settings

    w = make_world(client)
    _prepare(w)
    token = _make(w)["token"]
    monkeypatch.delenv("PYCARET_PUBLIC_BASE_URL")
    get_settings.cache_clear()
    r = _create(w)
    assert r.status_code == 503 and r.json()["code"] == "public_sharing_unavailable"
    assert _get(w, f"/s/{token}").status_code == 404  # fails closed, no Host-derived links


# ------------------------------------------------------------------- roles


def test_who_can_create_list_and_revoke(world: World) -> None:
    _prepare(world)
    assert _create(world, "viewer").status_code == 403
    assert _create(world, "wsviewer").status_code == 403
    assert _create(world, "outsider").status_code == 404
    mine = _make(world, "editor")
    assert _make(world, "owner")

    assert world.client.get(f"/api/v1/runs/{world.run}/shares", headers=world.h("outsider")).status_code == 404
    assert len(world.client.get(f"/api/v1/runs/{world.run}/shares", headers=world.h("viewer")).json()["items"]) == 2

    url = f"/api/v1/shares/{mine['id']}"
    assert world.client.delete(url, headers=world.h("viewer")).status_code == 403
    assert world.client.delete(url, headers=world.h("owner")).status_code == 403  # not theirs
    assert world.client.delete(url, headers=world.h("outsider")).status_code == 403
    assert world.client.delete(url, headers=world.h("wsadmin")).status_code == 204  # admin: any
    assert world.client.delete(url, headers=world.h("wsadmin")).status_code == 204  # idempotent
    assert world.client.delete("/api/v1/shares/nope", headers=world.h("wsadmin")).status_code == 404


def test_revoking_deletes_the_images(world: World) -> None:
    from pycaret_server.db import RunShareImage
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    made = _make(world)
    with sess_mod.session_factory() as db:
        assert db.query(RunShareImage).count() == 4
    world.client.delete(f"/api/v1/shares/{made['id']}", headers=world.h("editor"))
    with sess_mod.session_factory() as db:
        assert db.query(RunShareImage).count() == 0


def test_workspace_list_is_for_admins(world: World) -> None:
    _prepare(world)
    _make(world)
    url = f"/api/v1/workspaces/{world.ws}/shares"
    assert world.client.get(url, headers=world.h("editor")).status_code == 403
    body = world.client.get(url, headers=world.h("wsadmin")).json()
    assert len(body["items"]) == 1 and body["items"][0]["run_id"] == world.run
    assert body["sharing_enabled"] is True and body["max_active"] >= 1


def test_creating_needs_a_login(world: World) -> None:
    assert world.client.post(f"/api/v1/runs/{world.run}/shares", json={}).status_code in (401, 403)


# ---------------------------------------------------------------- clean-up


def test_purge_drops_images_of_expired_links_and_old_dead_rows(world: World) -> None:
    from pycaret_server.db import RunShare, RunShareImage
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    expired = _make(world)
    old_revoked = _make(world)
    world.client.delete(f"/api/v1/shares/{old_revoked['id']}", headers=world.h("editor"))
    keep = _make(world)
    with sess_mod.session_factory() as db:
        db.get(RunShare, expired["id"]).expires_at = datetime.now(UTC) - timedelta(hours=1)
        db.get(RunShare, old_revoked["id"]).revoked_at = datetime.now(UTC) - timedelta(days=30)
        db.commit()
    out = jobs.purge()
    assert out["rows"] == 1
    with sess_mod.session_factory() as db:
        ids = {s.id for s in db.query(RunShare).all()}
        assert ids == {expired["id"], keep["id"]}
        assert db.query(RunShareImage).filter_by(share_id=expired["id"]).count() == 0
        assert db.query(RunShareImage).filter_by(share_id=keep["id"]).count() == 4
        assert db.get(RunShare, expired["id"]).image_count == 0


# ------------------------------------------------------------- rate limits


@pytest.fixture
def tight_limits(monkeypatch):
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_VIEW_IP", "20")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_MISS_IP", "2")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_IMG_IP", "50")


def test_a_page_costs_one_view_and_its_charts_have_their_own_limit(
    tight_limits, client, monkeypatch  # noqa: F811
) -> None:
    from pycaret_server.config import get_settings

    w = make_world(client)
    _prepare(w)
    token = _make(w)["token"]
    monkeypatch.setenv("PYCARET_RATE_LIMIT_SHARE_VIEW_IP", "3")
    get_settings.cache_clear()
    assert [_get(w, f"/s/{token}").status_code for _ in range(4)] == [200, 200, 200, 429]
    assert all(_get(w, f"/s/{token}/chart/{i}.png").status_code == 200 for i in range(4))


def test_only_addresses_that_keep_guessing_are_blocked(tight_limits, client) -> None:  # noqa: F811
    w = make_world(client)
    _prepare(w)
    token = _make(w)["token"]
    codes = [_get(w, f"/api/v1/public/shares/{'a' * 43}{i}").status_code for i in range(3)]
    assert codes[:2] == [404, 404] and codes[2] == 429
    assert _get(w, f"/s/{token}").status_code == 200  # a real link still opens from that address


# -------------------------------------------------------- tokens in logs


def test_tokens_are_redacted_in_log_text() -> None:
    tok = "A" * 43
    assert redact_path(f"GET /s/{tok} HTTP/1.1") == "GET /s/<redacted> HTTP/1.1"
    assert redact_path(f"/s/{tok}/chart/0.png") == "/s/<redacted>/chart/0.png"
    assert redact_path(f"/api/v1/public/shares/{tok}?x=1") == "/api/v1/public/shares/<redacted>?x=1"
    assert redact_path("/api/v1/runs/abc") == "/api/v1/runs/abc"


def test_uvicorn_access_records_are_redacted(client) -> None:  # noqa: F811
    tok = "B" * 43
    rec = logging.LogRecord(
        "uvicorn.access", logging.INFO, "x", 1, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", f"/s/{tok}/chart/0.png", "1.1", 200), None,
    )  # fmt: skip
    assert TokenRedactFilter().filter(rec)
    assert tok not in rec.getMessage() and "<redacted>" in rec.getMessage()
    # the app installs it on the access logger
    assert any(isinstance(f, TokenRedactFilter) for f in logging.getLogger("uvicorn.access").filters)
    assert any(isinstance(f, TokenRedactFilter) for f in logging.getLogger("pycaret_server.errors").filters)


# ====================================================== fix round 2 (re-review)

HIDE = ["HR", "NY", "A", "7"]


def _fig_with(labels: list[str]) -> dict:
    return {
        "data": [
            {"type": "heatmap", "x": list(labels), "y": list(labels), "z": [[1] * len(labels)]},
            *[
                {"type": "scatter", "name": f"{lab} (AUC = 0.93)", "x": [0.1], "y": [0.9]}
                for lab in labels
            ],
            {"type": "scatter", "name": f"{labels[0]} (AP = 0.5)"},
        ],
        "layout": {
            "title": {"text": "Precision and recall"},
            "xaxis": {"ticktext": list(labels), "tickvals": [0, 1]},
            "annotations": [{"text": labels[0]}],
        },
    }


def test_short_and_numeric_labels_are_hidden_in_legends_and_ticks() -> None:
    fig = _fig_with(HIDE)
    assert charts.leaks_labels(fig, HIDE)
    out = charts.anonymize_labels(fig, HIDE)
    assert not charts.leaks_labels(out, HIDE)
    text = json.dumps(out)
    for lab in ("HR", "NY"):
        assert lab not in text
    assert '"A' not in text and '"7' not in text
    assert "Class 1 (AUC = 0.93)" in text and "Class 4 (AUC = 0.93)" in text
    assert out["layout"]["title"]["text"] == "Precision and recall"  # other texts survive


def test_integer_ticks_of_a_confusion_matrix_are_rewritten() -> None:
    fig = {"data": [{"type": "heatmap", "x": [0, 1, 2], "y": [0, 1, 2], "z": [[1]]}], "layout": {}}
    out = charts.anonymize_labels(fig, ["0", "1", "2"])
    assert out["data"][0]["x"] == ["Class 1", "Class 2", "Class 3"]
    assert out["data"][0]["y"] == ["Class 1", "Class 2", "Class 3"]


def test_two_hundred_and_fifty_classes_are_all_hidden_or_the_charts_refused() -> None:
    labels = [f"cls{i:03d}" for i in range(250)]
    out = charts.anonymize_labels(_fig_with(labels), labels)
    assert not charts.leaks_labels(out, labels)  # no cap on how many labels are replaced
    frame = pd.DataFrame({"y": labels * 2})
    assert len(charts.target_labels(frame, "y") or []) == 250
    plan = [(0, "confusion_matrix"), (0, "roc_curve"), (0, "feature_importance"), (-1, "ranking_bars")]
    kept = charts.label_safe_plan(plan, 250, show_class_labels=False)
    assert [k for _i, k in kept] == ["feature_importance", "ranking_bars"]
    assert charts.label_safe_plan(plan, 50, show_class_labels=False) == plan
    assert charts.label_safe_plan(plan, 250, show_class_labels=True) == plan
    assert [k for _i, k in charts.label_safe_plan(plan, None, show_class_labels=False)] == [
        "feature_importance", "ranking_bars",
    ]  # fmt: skip


def test_a_chart_that_still_shows_a_label_is_not_published(world: World, monkeypatch) -> None:
    _prepare(world)
    monkeypatch.setattr(charts, "anonymize_labels", lambda fig, _labels: fig)  # a broken hider
    _make(world)
    from pycaret_server.db import RunShare
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        share = db.query(RunShare).one()
        kinds = [c["kind"] for c in share.payload["charts"]]
    assert kinds == ["ranking_bars"]  # the three charts built from the figures were refused


def test_too_many_classes_leave_only_the_charts_without_class_names(world: World) -> None:
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    rows = [{"age_in_years": float(i), "other": 1.0, "y": f"k{i % 60}"} for i in range(120)]
    with sess_mod.session_factory() as db:
        run = db.get(Run, world.run)
        run.snapshot = {**run.snapshot, "data_inline": rows, "data_inline_rows": len(rows)}
        db.commit()
    token = _make(world)["token"]
    snap = _get(world, f"/api/v1/public/shares/{token}").json()["snapshot"]
    assert [c["kind"] for c in snap["charts"]] == ["feature_importance", "ranking_bars"]
    assert snap["dataset"]["rows"] == 120


def test_no_database_session_is_open_while_the_charts_are_drawn(world: World, monkeypatch) -> None:
    import pycaret_server.db as dbpkg

    _prepare(world)
    opened: list[object] = []
    real = dbpkg.get_session

    def tracked():
        s = real()
        original_close = s.close
        s._closed_by_test = False  # type: ignore[attr-defined]

        def close():
            s._closed_by_test = True  # type: ignore[attr-defined]
            original_close()

        s.close = close  # type: ignore[method-assign]
        opened.append(s)
        return s

    open_while_drawing: list[bool] = []
    original_fig = charts.compute_figure

    def spy(*a, **k):
        open_while_drawing.append(any(not s._closed_by_test for s in opened))
        return original_fig(*a, **k)

    monkeypatch.setattr(dbpkg, "get_session", tracked)
    monkeypatch.setattr(charts, "compute_figure", spy)
    _make(world)
    assert open_while_drawing and not any(open_while_drawing)


# ---------------------------------------------------- review step, nginx


def test_nginx_does_not_log_tokens_anywhere() -> None:
    import re
    from pathlib import Path

    conf = (Path(__file__).resolve().parents[3] / "infra" / "docker" / "nginx.ui.conf").read_text(
        encoding="utf8"
    )
    blocks = {
        m.group(1).strip(): m.group(2)
        for m in re.finditer(r"location\s+([^{]+)\{(.*?)\n  \}", conf, re.S)
    }
    for loc in ("/s/", "/f/", "~ ^/api/v1/public/(shares|forms)/"):
        body = blocks[loc]
        assert "access_log off;" in body, loc
        assert "error_log /dev/null emerg;" in body, loc
        assert 'proxy_set_header Cookie "";' in body


# ------------------------------------------------- the render child process

LINUX = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="process groups and rlimits")


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat", encoding="utf8") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


@LINUX
def test_the_whole_process_group_is_killed_even_when_the_child_exits_by_itself(tmp_path) -> None:
    pidfile, tmpfile = tmp_path / "pid", tmp_path / "tmp"
    code = (
        "import subprocess, tempfile; "
        "p = subprocess.Popen(['sleep', '120']); "
        f"open({str(pidfile)!r}, 'w').write(str(p.pid)); "
        f"open({str(tmpfile)!r}, 'w').write(tempfile.gettempdir())"
    )
    ok, _why = charts.run_isolated("x", 30.0, argv=[sys.executable, "-c", code])
    assert ok  # the child finished, leaving a grandchild behind
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 5
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(pid)
    from pathlib import Path

    assert not Path(tmpfile.read_text()).exists()  # its private temp directory is gone


@LINUX
def test_the_render_child_has_a_memory_limit() -> None:
    hog = "x = bytearray(700 * 1024 * 1024); print(len(x))"
    assert charts.run_isolated("x", 60.0, argv=[sys.executable, "-c", hog], memory_mb=0)[0] is True
    ok, why = charts.run_isolated("x", 60.0, argv=[sys.executable, "-c", hog], memory_mb=300)
    assert not ok and why.startswith("exit")


# ------------------------------------------------ queue, admission, orphans


def test_render_jobs_have_their_own_queue(world: World) -> None:
    from pycaret_server.db import Job
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    _create(world)
    with sess_mod.session_factory() as db:
        job = db.query(Job).filter_by(kind="share_render").one()
        assert job.queue == "share" and job.queue != "default"


def test_admission_takes_a_database_lock_on_postgres() -> None:
    class Dialect:
        name = "postgresql"

    class Bind:
        dialect = Dialect()

    class FakeDb:
        def __init__(self, name: str) -> None:
            self.name, self.sql = name, []

        def get_bind(self):
            Dialect.name = self.name
            return Bind()

        def execute(self, stmt, params=None):
            self.sql.append((str(stmt), params))

    pg = FakeDb("postgresql")
    jobs.lock_admission(pg)
    assert pg.sql and "pg_advisory_xact_lock" in pg.sql[0][0]
    lite = FakeDb("sqlite")
    jobs.lock_admission(lite)
    assert not lite.sql


def test_links_of_a_creator_who_left_lose_their_images_and_stop_counting(
    world: World, monkeypatch
) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.db import RunShare, RunShareImage, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    _prepare(world)
    monkeypatch.setenv("PYCARET_SHARE_MAX_ACTIVE_PER_WORKSPACE", "1")
    get_settings.cache_clear()
    gone = _make(world, "editor")
    assert _create(world, "owner").status_code == 409  # the cap is full
    with sess_mod.session_factory() as db:
        db.query(WorkspaceMember).filter(WorkspaceMember.user_id == world.ids["editor"]).delete()
        db.commit()
    assert _create(world, "owner").status_code == 201  # the dead link freed its place
    with sess_mod.session_factory() as db:
        assert db.get(RunShare, gone["id"]).revoked_at is not None
        assert db.query(RunShareImage).filter_by(share_id=gone["id"]).count() == 0
    assert jobs.purge()["orphans"] == 0
