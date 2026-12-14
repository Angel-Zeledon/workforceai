"""Central workspace permissions: every route is classified, and no existing role lost access.

Two halves:

* **Static.** Walk ``create_app().routes``: every (method, path) of the API is
  classified by an explicit rule (exempt / override / path / tag), never by
  the runtime fallback; GET routes only ever need a read permission, except
  the admin reads listed below; the built-in roles that existed before the
  matrix keep their sets.
* **Behaviour.** Representative routes per role through the real app: the
  legacy roles keep what their handlers allowed, the new roles (analyst,
  annotator) and custom roles narrow, the workspace two-factor policy blocks a
  one-factor session, superusers bypass.
"""

from __future__ import annotations

import pytest
from _project_world import add_user, client  # noqa: F401
from fastapi.routing import APIRoute

from pycaret_server import authz

API = "/api/v1"

#: GET routes that legitimately need an admin permission (the handlers already
#: required a workspace admin before the matrix).
ADMIN_READS = {
    ("GET", f"{API}/workspaces/{{workspace_id}}/api-keys"): "apikey.manage",
    ("GET", f"{API}/workspaces/{{workspace_id}}/audit-logs"): "audit.read",
    ("GET", f"{API}/workspaces/{{workspace_id}}/audit-logs/export"): "audit.read",
    ("GET", f"{API}/workspaces/{{workspace_id}}/scim-tokens"): "member.manage",
}


def _routes():
    from pycaret_server.app import create_app

    app = create_app()
    for r in app.routes:
        if not isinstance(r, APIRoute):
            continue
        for m in sorted(r.methods or ()):
            if m == "HEAD":
                continue
            yield m, r.path, list(r.tags or [])


# ------------------------------------------------------------------ static


def test_every_route_is_classified(client):  # noqa: F811
    routes = list(_routes())
    assert len(routes) > 400
    fallback = [
        (m, p, t) for m, p, t in routes if authz.classify(m, p, t)[1] == "fallback"
    ]
    assert not fallback, f"classify these routes in authz.py: {fallback[:20]}"


def test_reads_need_read_permissions(client):  # noqa: F811
    for m, p, t in _routes():
        if m != "GET":
            continue
        perm, _src = authz.classify(m, p, t)
        if perm is None:
            continue
        if (m, p) in ADMIN_READS:
            assert perm == ADMIN_READS[(m, p)]
            continue
        assert authz.PERMISSIONS[perm] == "read", f"GET {p} needs {perm}"


def test_the_new_platform_routes_are_mounted(client):  # noqa: F811
    paths = {(m, p) for m, p, _t in _routes()}
    for want in (
        ("GET", f"{API}/auth/mfa"),
        ("POST", f"{API}/auth/login/mfa"),
        ("POST", f"{API}/admin/users/{{user_id}}/mfa/reset"),
        ("GET", f"{API}/workspaces/{{workspace_id}}/permissions"),
        ("POST", f"{API}/workspaces/{{workspace_id}}/roles"),
        ("PUT", f"{API}/workspaces/{{workspace_id}}/security-policy"),
        ("PUT", f"{API}/workspaces/{{workspace_id}}/saml"),
        ("POST", f"{API}/auth/saml/{{workspace_id}}/acs"),
        ("GET", f"{API}/scim/v2/Users"),
        ("PATCH", f"{API}/scim/v2/Groups/{{group_id}}"),
        ("POST", f"{API}/workspaces/{{workspace_id}}/scim-tokens"),
    ):
        assert want in paths, want


def test_account_protocol_and_public_routes_are_exempt():
    for m, p in (
        ("POST", f"{API}/auth/login"),
        ("POST", f"{API}/auth/login/mfa"),
        ("GET", f"{API}/auth/saml/{{workspace_id}}/metadata"),
        ("POST", f"{API}/auth/saml/{{workspace_id}}/acs"),
        ("POST", f"{API}/scim/v2/Users"),
        ("POST", f"{API}/agent/jobs/claim"),
        ("GET", f"{API}/workspaces"),
        ("POST", f"{API}/admin/users/{{user_id}}/mfa/reset"),
        ("GET", "/s/{token}"),
    ):
        assert authz.classify(m, p)[0] is None, (m, p)


def test_legacy_roles_keep_their_permissions():
    editor = authz.READ | authz.BUILD | authz.OPERATE
    # member, ml_engineer and data_scientist were the same full editor before.
    for role in ("member", "ml_engineer", "data_scientist"):
        assert authz.role_permissions(role) == editor, role
    assert authz.role_permissions("owner") == authz.ALL
    assert authz.role_permissions("admin") == authz.ALL
    assert authz.role_permissions("project_admin") == authz.ALL - {"billing.manage"}
    assert authz.role_permissions("viewer") == authz.READ
    assert authz.role_permissions("service_account") == {"workspace.read", "model.predict"}
    # Unknown (newer branch) role strings read only.
    assert authz.role_permissions("some_future_role") == {"workspace.read"}


def test_new_roles_are_narrow():
    assert authz.role_permissions("analyst") == authz.READ | {"analysis.write", "llm.use", "report.share"}
    assert authz.role_permissions("annotator") == {"workspace.read", "comment.write", "label.write"}


@pytest.mark.parametrize(
    ("method", "path", "perm"),
    [
        # Read-only computations every member could run before.
        ("POST", f"{API}/data-sources/{{data_source_id}}/customers/analyze", "workspace.read"),
        ("POST", f"{API}/data-sources/{{data_source_id}}/customers/export", "workspace.read"),
        ("POST", f"{API}/analyses/run-once", "workspace.read"),
        ("POST", f"{API}/data-sources/{{data_source_id}}/ask/run", "workspace.read"),
        ("DELETE", f"{API}/data-sources/{{data_source_id}}/ask/turns", "workspace.read"),
        ("DELETE", f"{API}/data-sources/{{data_source_id}}/ask/turns/{{turn_id}}", "workspace.read"),
        ("POST", f"{API}/data-sources/{{data_source_id}}/drivers/analyze", "workspace.read"),
        ("POST", f"{API}/workspaces/{{workspace_id}}/data-prep/preview", "workspace.read"),
        ("POST", f"{API}/pipeline-specs/{{spec_id}}/preview-step", "workspace.read"),
        ("POST", f"{API}/pipeline-specs/{{spec_id}}/llm-vs/preview", "workspace.read"),
        ("POST", f"{API}/llm/workspaces/{{workspace_id}}/knowledge/ask", "workspace.read"),
        ("POST", f"{API}/runs/{{run_id}}/trials/{{trial_id}}/predict", "model.predict"),
        ("POST", "/llm/v1/chat/completions", "model.predict"),
        ("POST", "/llm/v1/embeddings", "model.predict"),
        ("POST", f"{API}/data-sources/{{data_source_id}}/synthetic", "data.write"),
        ("DELETE", f"{API}/data-sources/{{data_source_id}}/doctor/dismissals", "data.write"),
        ("POST", f"{API}/llm/extract-jobs/{{job_id}}/cancel", "workspace.read"),
        ("DELETE", f"{API}/extract-jobs/{{job_id}}", "workspace.read"),
        # Seams with parallel branches.
        ("POST", f"{API}/labeling/projects/{{project_id}}/items/{{item_id}}/answer", "workspace.read"),
        ("POST", f"{API}/labeling/projects/{{project_id}}/items/{{item_id}}/adjudicate", "workspace.read"),
        ("POST", f"{API}/validations/{{validation_id}}/findings", "workspace.read"),
        ("POST", f"{API}/validations/{{validation_id}}/decision", "workspace.read"),
        ("POST", f"{API}/validation-findings/{{finding_id}}/recheck", "workspace.read"),
        ("POST", f"{API}/validation-findings/{{finding_id}}/respond", "workspace.read"),
        ("PUT", f"{API}/workspaces/{{workspace_id}}/validation-settings", "settings.manage"),
        # Evidence: membership; the handler's EVIDENCE_ROLES (admins + validator) is the gate.
        ("GET", f"{API}/deployments/{{deployment_id}}/evidence-packs", "workspace.read"),
        ("POST", f"{API}/workspaces/{{workspace_id}}/audit-chain/verify", "workspace.read"),
        # Platform administration.
        ("PUT", f"{API}/workspaces/{{workspace_id}}/saml", "settings.manage"),
        ("POST", f"{API}/workspaces/{{workspace_id}}/scim-tokens", "member.manage"),
        ("POST", f"{API}/workspaces/{{workspace_id}}/roles", "member.manage"),
        ("PUT", f"{API}/workspaces/{{workspace_id}}/security-policy", "settings.manage"),
    ],
)
def test_classification_pins(method, path, perm):
    assert authz.classify(method, path)[0] == perm


def test_labeling_tag_rules():
    assert authz.classify("GET", f"{API}/labeling/projects/{{project_id}}", ["labeling"])[0] == "workspace.read"
    assert authz.classify("POST", f"{API}/labeling/projects", ["labeling"])[0] == "label.write"


def test_custom_role_only_narrows():
    # A custom role cannot grant what its base lacks.
    perms = authz.custom_permissions("viewer", ["workspace.read", "deployment.manage", "bogus"])
    assert perms == {"workspace.read"}


def test_best_role_ranking():
    assert authz.best_role(["viewer", "ml_engineer", "analyst"]) == "ml_engineer"
    assert authz.best_role([]) is None


# --------------------------------------------------------------- behaviour


def _bootstrap(c):
    r = c.post(
        f"{API}/setup/bootstrap",
        json={
            "email": "root@example.com",
            "password": "supersecret",
            "display_name": "Root",
            "workspace_name": "Acme",
        },
    )
    assert r.status_code in (200, 201), r.text
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = c.get(f"{API}/workspaces", headers=admin).json()[0]["id"]
    return admin, ws


def _secret(c, h, ws, name="s"):
    return c.post(f"{API}/workspaces/{ws}/secrets", headers=h, json={"name": name, "value": "v"})


@pytest.mark.parametrize("role", ["viewer", "service_account", "analyst", "annotator", "member", "data_scientist", "ml_engineer"])
def test_every_role_can_read_its_workspace(client, role):  # noqa: F811
    _admin, ws = _bootstrap(client)
    _uid, h = add_user(ws, f"{role}@example.com", role)
    assert client.get(f"{API}/workspaces/{ws}", headers=h).status_code == 200
    mine = client.get(f"{API}/workspaces/{ws}/my-permissions", headers=h).json()
    assert set(mine["permissions"]) == set(authz.role_permissions(role))


@pytest.mark.parametrize("role", ["member", "data_scientist", "ml_engineer"])
def test_editors_still_manage_connections(client, role):  # noqa: F811
    """data_scientist kept ``connection.manage`` (it was a full editor before roles)."""
    _admin, ws = _bootstrap(client)
    _uid, h = add_user(ws, f"{role}@example.com", role)
    r = _secret(client, h, ws, name=f"k-{role}")
    assert r.status_code == 201, r.text


@pytest.mark.parametrize("role", ["analyst", "annotator", "viewer"])
def test_narrow_roles_cannot_manage_connections(client, role):  # noqa: F811
    _admin, ws = _bootstrap(client)
    _uid, h = add_user(ws, f"{role}@example.com", role)
    r = _secret(client, h, ws)
    assert r.status_code == 403
    if role == "analyst":
        assert r.json()["code"] == "role_lacks_permission"
        assert r.json()["params"]["permission"] == "connection.manage"
    if role == "annotator":
        # INT22: the labeling wall (inside authz.prepare_request) answers first:
        # an annotator reaches only labeling routes (tests/test_labeling.py).
        assert r.json()["code"] == "annotator_access_only"


def _upload(c, h, ws):
    r = c.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers=h,
        files={"file": ("d.csv", b"a,b\n1,2\n3,4\n5,6\n", "text/csv")},
        data={"name": "d"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.parametrize("role", ["viewer", "analyst", "annotator"])
def test_read_only_roles_cannot_copy_data_or_restore_findings(client, role):  # noqa: F811
    """Owner decision 2026-12-09: these write, so they need data.write."""
    admin, ws = _bootstrap(client)
    ds = _upload(client, admin, ws)
    _uid, h = add_user(ws, f"{role}@example.com", role)
    r = client.post(f"{API}/data-sources/{ds}/synthetic", headers=h, json={"rows": 10})
    assert r.status_code == 403, r.text
    r = client.delete(f"{API}/data-sources/{ds}/doctor/dismissals", headers=h)
    assert r.status_code == 403, r.text


@pytest.mark.parametrize("role", ["member", "data_scientist", "ml_engineer"])
def test_editors_still_restore_findings(client, role):  # noqa: F811
    admin, ws = _bootstrap(client)
    ds = _upload(client, admin, ws)
    _uid, h = add_user(ws, f"{role}@example.com", role)
    r = client.delete(f"{API}/data-sources/{ds}/doctor/dismissals", headers=h)
    assert r.status_code == 204, r.text


def test_member_still_refused_by_admin_handlers(client):  # noqa: F811
    _admin, ws = _bootstrap(client)
    _uid, h = add_user(ws, "m@example.com", "member")
    r = client.patch(f"{API}/workspaces/{ws}", headers=h, json={"name": "x"})
    assert r.status_code == 403


def test_superuser_bypasses_the_matrix(client):  # noqa: F811
    admin, ws = _bootstrap(client)
    assert _secret(client, admin, ws).status_code == 201
    assert client.get(f"{API}/workspaces/{ws}/my-permissions", headers=admin).json()["permissions"]


def test_custom_role_narrows_a_member(client):  # noqa: F811
    admin, ws = _bootstrap(client)
    uid, h = add_user(ws, "ds@example.com", "member")
    r = client.post(
        f"{API}/workspaces/{ws}/roles",
        headers=admin,
        json={
            "name": "Builder no secrets",
            "base_role": "member",
            "permissions": sorted(authz.READ | authz.BUILD),
        },
    )
    assert r.status_code == 201, r.text
    role_id = r.json()["id"]
    r = client.patch(f"{API}/workspaces/{ws}/members/{uid}", headers=admin, json={"custom_role_id": role_id})
    assert r.status_code == 200, r.text
    r = _secret(client, h, ws)
    assert r.status_code == 403 and r.json()["code"] == "role_lacks_permission"
    # Reads still work.
    assert client.get(f"{API}/workspaces/{ws}", headers=h).status_code == 200
    # A role in use cannot be deleted.
    r = client.delete(f"{API}/workspaces/{ws}/roles/{role_id}", headers=admin)
    assert r.status_code == 409 and r.json()["code"] == "custom_role_in_use"


def test_custom_role_cannot_exceed_its_base(client):  # noqa: F811
    admin, ws = _bootstrap(client)
    r = client.post(
        f"{API}/workspaces/{ws}/roles",
        headers=admin,
        json={"name": "Sneaky", "base_role": "viewer", "permissions": ["deployment.manage"]},
    )
    assert r.status_code == 422
    assert r.json()["code"] == "custom_role_permission_outside_base"


def test_only_admins_manage_custom_roles(client):  # noqa: F811
    _admin, ws = _bootstrap(client)
    _uid, h = add_user(ws, "m@example.com", "member")
    r = client.post(
        f"{API}/workspaces/{ws}/roles", headers=h, json={"name": "x", "base_role": "viewer", "permissions": []}
    )
    assert r.status_code == 403


def _token(uid, email, *, mfa=False, auth_method=None):
    from pycaret_server.auth import create_access_token

    tok = create_access_token(user_id=uid, email=email, is_superuser=False, mfa=mfa, auth_method=auth_method)
    return {"Authorization": f"Bearer {tok}"}


def _require_mfa(ws, *, sso_satisfies=True):
    from pycaret_server.db import WorkspaceSecurityPolicy
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.add(WorkspaceSecurityPolicy(workspace_id=ws, require_mfa=True, sso_satisfies_mfa=sso_satisfies))
        db.commit()


def test_workspace_mfa_policy(client):  # noqa: F811
    _admin, ws = _bootstrap(client)
    uid, h = add_user(ws, "m@example.com", "member")
    _require_mfa(ws, sso_satisfies=False)
    r = client.get(f"{API}/workspaces/{ws}", headers=h)
    assert r.status_code == 403 and r.json()["code"] == "workspace_requires_mfa"
    assert r.json()["params"]["enrolled"] is False
    # Account routes stay open so the person can enrol.
    assert client.get(f"{API}/auth/mfa", headers=h).status_code == 200
    # A second-factor session passes; an SSO one does not when the IdP is not trusted for MFA.
    assert client.get(f"{API}/workspaces/{ws}", headers=_token(uid, "m@example.com", mfa=True)).status_code == 200
    r = client.get(f"{API}/workspaces/{ws}", headers=_token(uid, "m@example.com", auth_method="sso"))
    assert r.status_code == 403


def test_workspace_mfa_policy_trusts_sso_by_default(client):  # noqa: F811
    _admin, ws = _bootstrap(client)
    uid, _h = add_user(ws, "m@example.com", "member")
    _require_mfa(ws)
    r = client.get(f"{API}/workspaces/{ws}", headers=_token(uid, "m@example.com", auth_method="sso"))
    assert r.status_code == 200


def test_enabling_the_policy_needs_your_own_mfa(client):  # noqa: F811
    _admin, ws = _bootstrap(client)
    uid, h = add_user(ws, "boss@example.com", "admin")
    r = client.put(f"{API}/workspaces/{ws}/security-policy", headers=h, json={"require_mfa": True})
    assert r.status_code == 409 and r.json()["code"] == "mfa_policy_needs_your_mfa"
    r = client.put(
        f"{API}/workspaces/{ws}/security-policy",
        headers=_token(uid, "boss@example.com", mfa=True),
        json={"require_mfa": True},
    )
    assert r.status_code == 200, r.text


def test_installation_mfa_required(client, monkeypatch):  # noqa: F811
    _admin, ws = _bootstrap(client)
    uid, h = add_user(ws, "m@example.com", "member")
    monkeypatch.setenv("PYCARET_MFA_REQUIRED", "true")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.get(f"{API}/workspaces/{ws}", headers=h)
    assert r.status_code == 403 and r.json()["code"] == "installation_requires_mfa"
    assert client.get(f"{API}/auth/mfa", headers=h).status_code == 200
    assert client.get(f"{API}/workspaces/{ws}", headers=_token(uid, "m@example.com", mfa=True)).status_code == 200
