"""Careless requests get a coded answer: never a 500, never another tenant's data.

Cases found by ``scripts/qa/api_fuzz.py``.
"""

from __future__ import annotations

import json

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401
from test_security_deploy_authz import _deployment

from pycaret_server.request_hygiene import clean_body
from pycaret_server.safe_json import SafeJSONResponse, dumps

NAN = float("nan")


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _raw(w: World, method: str, url: str, body: str | bytes, who: str = "admin"):
    return w.client.request(
        method,
        "/api/v1" + url,
        content=body,
        headers={**w.h(who), "content-type": "application/json"},
    )


def _post(w: World, url: str, body: dict, who: str = "admin"):
    return _raw(w, "POST", url, json.dumps(body), who)


def _coded(r, status: int, code: str) -> dict:
    assert r.status_code == status, r.text
    assert r.json()["code"] == code, r.text
    return r.json()["params"]


# ---------------------------------------------------------------- text and numbers


def test_json_body_repairs():
    assert clean_body(b'{"a": 1}') == b'{"a": 1}'
    assert json.loads(clean_body(b'{"a": NaN, "b": [-Infinity, 1e999]}')) == {
        "a": None,
        "b": [None, None],
    }
    assert json.loads(clean_body(b'{"a": "cut \\ud83d"}')) == {"a": "cut �"}
    whole = '"\\ud83d\\ude00 NaN"'
    assert json.loads(clean_body(whole.encode())) == "\U0001f600 NaN"
    # An escaped backslash before u0000 is text, not a NUL.
    assert json.loads(clean_body(b'"\\\\u0000"')) == "\\u0000"
    with pytest.raises(ValueError):
        clean_body(b'{"a": "x\\u0000"}')
    assert clean_body(b"{NaN") == b"{NaN"  # not JSON: the route answers


def test_nul_is_refused_in_the_body_and_the_url(world: World):
    _coded(_post(world, f"/workspaces/{world.ws}/projects", {"name": "a\x00b"}), 422, "text_has_a_nul_character")  # fmt: skip
    r = world.client.get("/api/v1/runs/a%00b", headers=world.h("admin"))
    _coded(r, 422, "text_has_a_nul_character")
    r = world.client.get("/api/v1/admin/users?q=%00", headers=world.h("admin"))
    _coded(r, 422, "text_has_a_nul_character")


def test_half_an_emoji_is_stored_as_the_replacement_character(world: World):
    r = _raw(world, "POST", f"/workspaces/{world.ws}/projects", '{"name": "p \\ud83d"}')
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "p �"


def test_predict_accepts_python_nan(world: World, monkeypatch):
    """``data=json.dumps({"rows": df.to_dict("records")})`` with a gap."""
    from pycaret_server.serving import DeploymentRegistry

    seen: list = []

    def fake(self, slug, path, rows):  # noqa: ANN001
        seen.extend(rows)
        return [{"index": 0, "prediction": 1}], 1.0

    monkeypatch.setattr(DeploymentRegistry, "predict", fake)
    _deployment(world, "nan-dep", "workspace")
    r = _raw(world, "POST", "/deployments/nan-dep/predict", '{"rows": [{"x": NaN}]}')
    assert r.status_code == 200, r.text
    assert seen == [{"x": None}]


def test_nan_renders_as_null_and_stores_as_null():
    assert json.loads(SafeJSONResponse({"a": [NAN, 1.5]}).body) == {"a": [None, 1.5]}
    assert json.loads(SafeJSONResponse({"a": "\ud83d"}).body) is not None
    assert json.loads(dumps({"a": NAN, "b": {"c": float("inf")}})) == {"a": None, "b": {"c": None}}


# ---------------------------------------------------------------- validation errors


def test_validation_errors_are_coded(world: World):
    for body, code, params in (
        ({}, "field_required", {"field": "name"}),
        ({"name": ""}, "field_empty", {"field": "name"}),
        ({"name": "n" * 300}, "field_too_long", {"field": "name", "max_length": 128}),
        ({"name": ["x"]}, "field_invalid", {"field": "name"}),
        ({"name": 10**400}, "field_invalid", {"field": "name"}),
    ):
        r = _post(world, f"/workspaces/{world.ws}/projects", body)
        assert _coded(r, 422, code) == params
        assert isinstance(r.json()["detail"], list)  # what API clients already read


def test_unreadable_body_is_coded(world: World):
    for raw in (b"{", b"", b"[]", b'"x"', b"null", b"\xff\xfe"):
        r = _raw(world, "POST", f"/workspaces/{world.ws}/projects", raw)
        assert r.status_code in (400, 422), (raw, r.text)
        assert r.json()["code"] == "request_body_not_valid_json", (raw, r.text)


def test_email_and_option_errors_are_coded(world: World):
    r = _post(world, f"/workspaces/{world.ws}/members", {"email": "nope", "role": "viewer"})
    _coded(r, 422, "email_not_valid")
    r = _post(world, f"/workspaces/{world.ws}/members", {"email": "a@example.com", "role": "king"})
    assert _coded(r, 422, "field_not_an_option")["field"] == "role"


def test_unexpected_error_has_a_code_and_no_internals(world: World, monkeypatch):
    from fastapi.testclient import TestClient

    from pycaret_server.api import projects

    def boom(*_a, **_k):
        raise RuntimeError("secret dsn postgres://u:p@h")

    monkeypatch.setattr(projects, "_require_access", boom)
    quiet = TestClient(world.client.app, raise_server_exceptions=False)
    r = quiet.get(f"/api/v1/workspaces/{world.ws}/projects", headers=world.h("admin"))
    assert _coded(r, 500, "unexpected_server_error")["reference"]
    assert "secret" not in r.text and "RuntimeError" not in r.text


def test_database_refusals_are_coded(world: World, monkeypatch):
    from sqlalchemy.exc import DataError, IntegrityError

    from pycaret_server.api import projects

    for exc, status, code in (
        (DataError("x", None, Exception("too long")), 422, "value_cannot_be_stored"),
        (IntegrityError("x", None, Exception("dup")), 409, "conflicts_with_existing_data"),
    ):

        def boom(*_a, _exc=exc, **_k):
            raise _exc

        monkeypatch.setattr(projects, "_require_access", boom)
        r = world.client.get(f"/api/v1/workspaces/{world.ws}/projects", headers=world.h("admin"))
        _coded(r, status, code)


# ---------------------------------------------------------------- untyped bodies

BAD_VALUES = [["x"], {"a": 1}, True, "n" * 600, 10**400]
UNTYPED = [
    ("/workspaces/{ws}/registered-models", {"name": "m"}, ["name", "tags", "project_id"]),
    ("/workspaces/{ws}/secrets", {"name": "s", "value": "v"}, ["name", "kind"]),
    ("/workspaces/{ws}/connections", {"name": "c", "kind": "http"}, ["name", "kind", "secret_id"]),
    ("/workspaces/{ws}/data-sources", {"name": "d", "kind": "http"}, ["name", "kind"]),
    (
        "/workspaces/{ws}/git-repositories",
        {"provider": "github", "url": "u"},
        ["provider", "url", "path_prefix", "project_id", "default_branch"],
    ),
    ("/workspaces/{ws}/approvals", {"target_kind": "k", "action": "a"}, ["target_id", "action"]),
    ("/projects/{project}/notebooks", {"name": "n"}, ["name", "tags", "kernel"]),
    (
        "/projects/{project}/analyses",
        {"name": "a", "kind": "ols"},
        ["name", "kind", "params", "data_source_id"],
    ),
    ("/analyses/run-once", {"kind": "ols", "inline_csv": "a\n1\n"}, ["kind", "params"]),
]


def test_untyped_bodies_never_crash(world: World):
    for url, body, fields in UNTYPED:
        for field in fields:
            for bad in BAD_VALUES:
                where = url.format(ws=world.ws, project=world.project)
                r = _post(world, where, {**body, field: bad})
                assert 200 <= r.status_code < 500, (url, field, bad, r.text)
                if r.status_code >= 300:
                    assert r.json()["code"], (url, field, bad, r.text)
                elif field not in (
                    "tags",
                    "params",
                ):  # only a long text is acceptable, for some fields
                    assert not isinstance(bad, (list, dict)), (url, field, bad, r.text)


def test_alert_rules_take_careless_numbers(world: World):
    body = {"name": "r", "metric": "m", "comparator": "gt", "threshold": 1, "destination_kind": "email"}  # fmt: skip
    rule = _post(world, f"/workspaces/{world.ws}/alert-rules", body).json()["id"]
    for field in ("threshold", "window_seconds", "destination_config", "comparator"):
        for bad in (["x"], {"a": 1}, "abc", 10**400, "", None):
            r = _post(world, f"/workspaces/{world.ws}/alert-rules", {**body, field: bad})
            assert r.status_code == 201 or r.json()["code"], (field, bad, r.text)
            r = _raw(world, "PATCH", f"/alert-rules/{rule}", json.dumps({field: bad}))
            assert r.status_code == 200 or r.json()["code"], (field, bad, r.text)


def test_deployment_slug_must_be_text(world: World):
    from pycaret_server.db import Pipeline
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        p = Pipeline(
            workspace_id=world.ws, name="m", stored_path="x", tags=[], created_by=world.ids["admin"]
        )
        db.add(p)
        db.commit()
        pid = p.id
    for bad in (["x"], {"a": 1}, 1.5, True):
        r = _post(world, f"/pipelines/{pid}/deployments", {"endpoint_slug": bad})
        assert r.status_code in (400, 422) and r.json()["code"], r.text


def test_schedule_interval_has_a_ceiling(world: World):
    body = {"kind": "drift_check", "target_id": world.ws, "enabled": True}
    for seconds in (10**12, 10**400):
        r = _post(
            world, f"/workspaces/{world.ws}/schedules",
            {**body, "schedule": {"interval_seconds": seconds}},
        )  # fmt: skip
        assert r.status_code in (400, 422) and r.json()["code"], r.text


# ---------------------------------------------------------------- saved analyses


def test_saved_analysis_runs_and_keeps_its_results(world: World):
    """It used to fail for everyone: results were written to columns Run lost."""
    a = _post(
        world, f"/projects/{world.project}/analyses",
        {"name": "t", "kind": "ttest", "params": {"measure_column": "v", "grouping_column": "g"}},
    ).json()  # fmt: skip
    csv = "g,v\n" + "\n".join(f"{'a' if i % 2 else 'b'},{i}" for i in range(20))
    r = _post(world, f"/analyses/{a['id']}/run", {"inline_csv": csv})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["result"]["p_value"] is not None
    past = world.client.get(f"/api/v1/analyses/{a['id']}/results", headers=world.h("viewer"))
    assert [x["run_id"] for x in past.json()] == [body["run_id"]]
    assert past.json()[0]["metrics"]["p_value"] == body["result"]["p_value"]
    assert past.json()[0]["status"] == "succeeded"
    r = world.client.delete(f"/api/v1/analyses/{a['id']}", headers=world.h("admin"))
    assert r.status_code == 204


def test_analysis_with_unreadable_data_or_wrong_columns_is_the_callers_to_fix(world: World):
    r = _post(world, "/analyses/run-once", {"kind": "ttest", "inline_csv": "  "})
    _coded(r, 422, "analysis_data_is_not_a_readable_csv")
    body = {"kind": "ttest", "inline_csv": "a\n1\n", "params": {"measure_column": "zz"}}
    assert _coded(_post(world, "/analyses/run-once", body), 422, "field_required") == {
        "field": "grouping_column"
    }
    body["params"]["grouping_column"] = "a"
    r = _post(world, "/analyses/run-once", body)
    assert r.status_code in (400, 422) and r.json()["code"], r.text


# ---------------------------------------------------------------- tenants and roles


@pytest.fixture
def foreign(world: World) -> dict[str, str]:
    """Another workspace with a data source and a project, owned by ``mallory``."""
    from pycaret_server.db import DataSource, Project, Workspace
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        ws = Workspace(name="other", created_by=world.ids["admin"])
        db.add(ws)
        db.flush()
        p = Project(workspace_id=ws.id, name="p", created_by=world.ids["admin"])
        d = DataSource(workspace_id=ws.id, name="d", kind="http", config={}, created_by=world.ids["admin"])  # fmt: skip
        db.add_all([p, d])
        db.commit()
        return {"ws": ws.id, "project": p.id, "data_source": d.id}


def test_body_ids_of_another_workspace_are_refused(world: World, foreign):
    who = "editor"
    r = _post(world, f"/projects/{world.project}/experiments", {"name": "x", "task": "regression", "target": "y", "data_source_id": foreign["data_source"]}, who)  # fmt: skip
    _coded(r, 404, "data_source_not_found")
    r = _post(world, f"/projects/{world.project}/analyses", {"name": "x", "kind": "ols", "data_source_id": foreign["data_source"]}, who)  # fmt: skip
    _coded(r, 404, "data_source_not_found")
    r = _post(world, f"/workspaces/{world.ws}/registered-models", {"name": "x", "project_id": foreign["project"]}, who)  # fmt: skip
    _coded(r, 404, "project_not_found")
    uid, _ = add_user(foreign["ws"], "mallory@example.com", "owner")
    r = _post(world, f"/workspaces/{world.ws}/registered-models", {"name": "x", "owner_user_id": uid}, who)  # fmt: skip
    _coded(r, 404, "user_not_found")


def test_alert_rule_cannot_watch_another_workspaces_deployment(world: World, foreign):
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    dep = _deployment(world, "mine-dep", "workspace")
    with sess_mod.session_factory() as db:
        db.get(Deployment, dep).workspace_id = foreign["ws"]
        db.commit()
    body = {"name": "r", "metric": "latency_p95_ms", "comparator": "gt", "threshold": 1, "destination_kind": "email", "deployment_id": dep}  # fmt: skip
    r = _post(world, f"/workspaces/{world.ws}/alert-rules", body, "editor")
    _coded(r, 404, "deployment_not_found")


def test_read_only_roles_cannot_write_metrics_or_drift_reports(world: World):
    dep = _deployment(world, "ro-dep", "workspace")
    r = _post(world, f"/deployments/{dep}/metrics", {"metric": "m", "value": 1}, "wsviewer")
    _coded(r, 403, "your_workspace_role_is_read_only")
    report = {"window_start": "2026-01-01T00:00:00Z", "window_end": "2026-01-02T00:00:00Z", "drift_score": 0.9}  # fmt: skip
    r = _post(world, f"/deployments/{dep}/drift-reports", report, "wsviewer")
    _coded(r, 403, "your_workspace_role_is_read_only")
    r = _post(world, f"/deployments/{dep}/drift-reports", {**report, "baseline_artifact_id": "nope"}, "editor")  # fmt: skip
    _coded(r, 404, "artifact_not_found")
    assert _post(world, f"/deployments/{dep}/drift-reports", report, "editor").status_code == 201
