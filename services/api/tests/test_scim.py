"""SCIM 2.0 provisioning: tokens, Users and Groups as Okta / Entra send them, scope and safety rules."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from _project_world import add_user, client  # noqa: F401

API = "/api/v1"
SCIM = f"{API}/scim/v2"
BASE = "https://app.test"


@pytest.fixture
def world(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PYCARET_SSO_ALLOWED_DOMAINS", "acme.io")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.post(
        f"{API}/setup/bootstrap",
        json={"email": "root@example.com", "password": "supersecret", "display_name": "Root", "workspace_name": "Acme"},
    )
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=admin).json()[0]["id"]
    owner_id, _ = add_user(ws, "owner@acme.io", "owner")
    _, wsadmin = add_user(ws, "boss@acme.io", "admin")
    _, member = add_user(ws, "plain@acme.io", "member")
    # The workspace signs in through SAML for acme.io (SCIM creates accounts for it).
    from test_saml import IDP, IDP_CERT, SSO_URL

    r = client.put(
        f"{API}/workspaces/{ws}/saml",
        headers=wsadmin,
        json={"idp_entity_id": IDP, "idp_sso_url": SSO_URL, "idp_certs": [IDP_CERT], "allowed_domains": ["acme.io"], "default_role": "viewer"},
    )
    assert r.status_code == 200, r.text
    r = client.post(f"{API}/workspaces/{ws}/scim-tokens", headers=wsadmin, json={"name": "Okta"})
    assert r.status_code == 201, r.text
    tok = r.json()["token"]
    assert tok.startswith("scim_")
    return SimpleNamespace(
        c=client, ws=ws, admin=admin, wsadmin=wsadmin, member=member, owner_id=owner_id,
        h={"Authorization": f"Bearer {tok}", "Content-Type": "application/scim+json"},
        token_id=r.json()["id"],
    )  # fmt: skip


def new_user(w, email="ada@acme.io", **extra):
    body = {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
        "userName": email,
        "name": {"givenName": "Ada", "familyName": "Lovelace"},
        "emails": [{"value": email, "primary": True, "type": "work"}],
        "externalId": "00u1",
        "active": True,
        **extra,
    }
    return w.c.post(f"{SCIM}/Users", headers=w.h, json=body)


def role_of(user_id, ws):
    from sqlalchemy import select

    from pycaret_server.db import WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        return db.scalar(
            select(WorkspaceMember.role).where(WorkspaceMember.user_id == user_id, WorkspaceMember.workspace_id == ws)
        )


def test_auth_is_required(world):
    assert world.c.get(f"{SCIM}/Users").status_code == 401
    r = world.c.get(f"{SCIM}/Users", headers={"Authorization": "Bearer scim_wrong"})
    assert r.status_code == 401 and r.json()["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]
    # A user session is not a SCIM credential.
    assert world.c.get(f"{SCIM}/Users", headers=world.wsadmin).status_code == 401


def test_discovery(world):
    spc = world.c.get(f"{SCIM}/ServiceProviderConfig", headers=world.h).json()
    assert spc["patch"]["supported"] and not spc["bulk"]["supported"]
    assert world.c.get(f"{SCIM}/ResourceTypes", headers=world.h).json()["totalResults"] == 2
    assert world.c.get(f"{SCIM}/Schemas", headers=world.h).json()["totalResults"] == 2


def test_tokens_admin(world):
    r = world.c.get(f"{API}/workspaces/{world.ws}/scim-tokens", headers=world.wsadmin)
    assert r.status_code == 200 and r.json()["base_url"] == f"{BASE}/api/v1/scim/v2"
    assert "token" not in r.json()["tokens"][0]
    assert world.c.post(f"{API}/workspaces/{world.ws}/scim-tokens", headers=world.member, json={"name": "x"}).status_code == 403
    r = world.c.delete(f"{API}/workspaces/{world.ws}/scim-tokens/{world.token_id}", headers=world.wsadmin)
    assert r.status_code == 204
    assert world.c.get(f"{SCIM}/Users", headers=world.h).status_code == 401
    r = world.c.delete(f"{API}/workspaces/{world.ws}/scim-tokens/nope", headers=world.wsadmin)
    assert r.json()["code"] == "scim_token_not_found"


def test_create_get_filter_user(world):
    r = new_user(world)
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["userName"] == "ada@acme.io" and u["active"] is True and u["externalId"] == "00u1"
    assert r.headers["location"].endswith(f"/scim/v2/Users/{u['id']}")
    assert role_of(u["id"], world.ws) == "viewer"  # the SAML default role
    assert world.c.get(f"{SCIM}/Users/{u['id']}", headers=world.h).json()["id"] == u["id"]
    for flt in ('userName eq "ADA@acme.io"', 'externalId eq "00u1"', 'emails.value eq "ada@acme.io"'):
        res = world.c.get(f"{SCIM}/Users", headers=world.h, params={"filter": flt}).json()
        assert res["totalResults"] == 1 and res["Resources"][0]["id"] == u["id"], flt
    assert world.c.get(f"{SCIM}/Users", headers=world.h, params={"filter": 'title co "x"'}).status_code == 400
    # Duplicate userName.
    r = new_user(world)
    assert r.status_code == 409 and r.json()["scimType"] == "uniqueness"


def test_paging(world):
    for i in range(3):
        assert new_user(world, email=f"u{i}@acme.io", externalId=f"x{i}").status_code == 201
    res = world.c.get(f"{SCIM}/Users", headers=world.h, params={"startIndex": 2, "count": 2}).json()
    assert res["startIndex"] == 2 and res["itemsPerPage"] == 2 and res["totalResults"] >= 6


def test_create_needs_a_signed_in_domain(world):
    r = new_user(world, email="ada@other.io")
    assert r.status_code == 400 and r.json()["scimType"] == "invalidValue"


def test_existing_member_is_found_not_recreated(world):
    res = world.c.get(f"{SCIM}/Users", headers=world.h, params={"filter": 'userName eq "plain@acme.io"'}).json()
    assert res["totalResults"] == 1
    assert new_user(world, email="plain@acme.io").status_code == 409


def test_patch_deactivate_and_reactivate_okta_and_entra(world):
    uid = new_user(world).json()["id"]
    # Okta: replace with a path.
    r = world.c.patch(
        f"{SCIM}/Users/{uid}",
        headers=world.h,
        json={"schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"], "Operations": [{"op": "replace", "value": {"active": False}}]},
    )
    assert r.status_code == 200 and r.json()["active"] is False
    assert role_of(uid, world.ws) is None
    # Still visible to SCIM after deactivation.
    assert world.c.get(f"{SCIM}/Users/{uid}", headers=world.h).status_code == 200
    # Entra: capitalised op, string boolean.
    r = world.c.patch(
        f"{SCIM}/Users/{uid}",
        headers=world.h,
        json={"Operations": [{"op": "Replace", "path": "active", "value": "True"}]},
    )
    assert r.status_code == 200 and r.json()["active"] is True
    assert role_of(uid, world.ws) == "viewer"


def test_patch_name_and_email_of_an_owned_account(world):
    uid = new_user(world).json()["id"]
    r = world.c.patch(
        f"{SCIM}/Users/{uid}",
        headers=world.h,
        json={"Operations": [
            {"op": "replace", "path": "name.givenName", "value": "Augusta"},
            {"op": "replace", "path": "name.familyName", "value": "King"},
            {"op": "replace", "path": 'emails[type eq "work"].value', "value": "augusta@acme.io"},
        ]},
    )  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["userName"] == "augusta@acme.io" and r.json()["displayName"] == "Augusta King"


def test_email_of_a_foreign_account_is_not_changed(world):
    res = world.c.get(f"{SCIM}/Users", headers=world.h, params={"filter": 'userName eq "plain@acme.io"'}).json()
    uid = res["Resources"][0]["id"]
    r = world.c.patch(
        f"{SCIM}/Users/{uid}",
        headers=world.h,
        json={"Operations": [{"op": "replace", "path": "userName", "value": "evil@acme.io"}]},
    )
    assert r.status_code == 400 and r.json()["scimType"] == "mutability"


def test_owner_cannot_be_deactivated(world):
    r = world.c.patch(
        f"{SCIM}/Users/{world.owner_id}",
        headers=world.h,
        json={"Operations": [{"op": "replace", "path": "active", "value": False}]},
    )
    assert r.status_code == 400
    assert role_of(world.owner_id, world.ws) == "owner"


def test_deactivation_revokes_sessions(world):
    res = world.c.get(f"{SCIM}/Users", headers=world.h, params={"filter": 'userName eq "plain@acme.io"'}).json()
    uid = res["Resources"][0]["id"]
    assert world.c.get(f"{API}/auth/me", headers=world.member).status_code == 200
    assert world.c.delete(f"{SCIM}/Users/{uid}", headers=world.h).status_code == 204
    assert world.c.get(f"{API}/auth/me", headers=world.member).status_code == 401
    # Not provisioned by SCIM and no longer a member: out of scope now.
    assert world.c.get(f"{SCIM}/Users/{uid}", headers=world.h).status_code == 404


def test_other_workspace_users_are_invisible(world):
    _uid, _h = add_user(None, "stranger@acme.io", None)
    res = world.c.get(f"{SCIM}/Users", headers=world.h, params={"filter": 'userName eq "stranger@acme.io"'}).json()
    assert res["totalResults"] == 0


def test_groups_and_role_sync(world):
    a = new_user(world).json()["id"]
    b = new_user(world, email="bob@acme.io", externalId="00u2").json()["id"]
    world.c.put(
        f"{API}/workspaces/{world.ws}/group-mappings",
        headers=world.wsadmin,
        json={"mappings": [{"group_name": "ML Engineers", "role": "ml_engineer"}]},
    )
    from pycaret_server.db import WorkspaceSecurityPolicy
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.add(WorkspaceSecurityPolicy(workspace_id=world.ws, group_role_sync=True))
        db.commit()
    r = world.c.post(f"{SCIM}/Groups", headers=world.h, json={"displayName": "ML Engineers", "members": [{"value": a}]})
    assert r.status_code == 201, r.text
    gid = r.json()["id"]
    assert role_of(a, world.ws) == "ml_engineer" and role_of(b, world.ws) == "viewer"
    # Okta: add with a path; Entra: remove with a filter.
    world.c.patch(f"{SCIM}/Groups/{gid}", headers=world.h, json={"Operations": [{"op": "add", "path": "members", "value": [{"value": b}]}]})
    assert role_of(b, world.ws) == "ml_engineer"
    world.c.patch(
        f"{SCIM}/Groups/{gid}",
        headers=world.h,
        json={"Operations": [{"op": "Remove", "path": f'members[value eq "{a}"]'}]},
    )
    assert role_of(a, world.ws) == "viewer"
    res = world.c.get(f"{SCIM}/Groups", headers=world.h, params={"filter": 'displayName eq "ML Engineers"', "excludedAttributes": "members"}).json()
    assert res["totalResults"] == 1 and "members" not in res["Resources"][0]
    full = world.c.get(f"{SCIM}/Groups/{gid}", headers=world.h).json()
    assert [m["value"] for m in full["members"]] == [b]
    assert world.c.post(f"{SCIM}/Groups", headers=world.h, json={"displayName": "ml engineers"}).status_code == 409
    assert world.c.delete(f"{SCIM}/Groups/{gid}", headers=world.h).status_code == 204
    assert role_of(b, world.ws) == "viewer"


def test_unknown_member_ids_are_ignored(world):
    r = world.c.post(f"{SCIM}/Groups", headers=world.h, json={"displayName": "G", "members": [{"value": "nope"}]})
    assert r.status_code == 201 and r.json()["members"] == []


def test_scim_link_survives_first_sso_sign_in(world):
    """An account SCIM created signs in through SAML and gets linked (not 'account exists')."""
    from test_saml import acs, error_of, response_xml, start

    new_user(world)
    w = SimpleNamespace(c=world.c, ws=world.ws)
    rid, relay, cookie = start(w)
    r = acs(w, response_xml(world.ws, in_response_to=rid), relay=relay, cookie=cookie)
    assert "#rt=" in r.headers["location"], error_of(r)
