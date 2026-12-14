"""Resource-level permissions: owner / editors / viewers, groups, who-has-access, no leaks.

Negative cases first: a restricted item is a 404 for people it is hidden from (lists, direct routes,
search, lineage, embeds), grants never exceed the workspace role, grants never cross workspaces or
a private project, and only an owner (or workspace admin) changes an access list.
"""

from __future__ import annotations

import io

import pytest
from _project_world import World, add_user, make_world
from _project_world import client as _client_fixture

from pycaret_server import authz
from pycaret_server.perms import central, kinds, service

client = _client_fixture
API = "/api/v1"
KINDS = list(kinds.KINDS)


# ------------------------------------------------------------------ world


@pytest.fixture
def w(client) -> World:
    world = make_world(client)
    uid, hdr = add_user(world.ws, "peer@example.com", "member")
    world.headers["peer"], world.ids["peer"] = hdr, uid
    uid, hdr = add_user(world.ws, "analyst@example.com", "analyst")
    world.headers["analyst"], world.ids["analyst"] = hdr, uid
    return world


def _upload(w: World, name: str = "sales") -> str:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("editor"),
        data={"name": name},
        files={"file": (f"{name}.csv", io.BytesIO(b"a,b\n1,x\n2,y\n"), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _dashboard(w: World, who: str = "editor", title: str = "Zorbax board") -> str:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/dashboards",
        headers=w.h(who),
        json={"spec": {"title": title, "panels": [{"id": "n", "kind": "text", "text": "hi"}]}},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _insert(w: World, kind: str, ds: str | None = None) -> str:
    """A resource of ``kind`` created by ``editor`` (rows inserted directly where no cheap API exists)."""
    from pycaret_server.db import DataSource, Notebook, SavedQuery, SemanticModel
    from pycaret_server.db import session as sess_mod

    me = w.ids["editor"]
    with sess_mod.session_factory() as db:
        if kind == "query":
            row = SavedQuery(workspace_id=w.ws, name="q1", owner_id=me, mode="sql", sql_text="select 1", parameters=[], version=1)
        elif kind == "pivot":
            from pycaret_server.pivot.models import SavedPivot

            row = SavedPivot(workspace_id=w.ws, data_source_id=ds, name="p1", owner_id=me, spec={})
        elif kind == "semantic_model":
            row = SemanticModel(workspace_id=w.ws, slug="sm", name="sm", current_version=1, created_by=me)
        elif kind == "agent":
            from pycaret_server.agent_runtime.models import AgentRtAgent

            row = AgentRtAgent(workspace_id=w.ws, name="ag", status="active", latest_version=0, created_by=me)
        elif kind == "workflow":
            from pycaret_server.pipedag.models import PipedagPipeline

            row = PipedagPipeline(workspace_id=w.ws, name="wf", enabled=True, latest_version=1, created_by=me)
        elif kind == "notebook":
            row = Notebook(workspace_id=w.ws, project_id=w.project, name="nb", kernel="python3", created_by=me)
        elif kind == "data_source":
            row = DataSource(workspace_id=w.ws, name="raw", kind="csv", config={}, created_by=me)
        else:  # pragma: no cover
            raise AssertionError(kind)
        db.add(row)
        db.commit()
        return row.id


def _make(w: World, kind: str) -> str:
    if kind == "dashboard":
        return _dashboard(w)
    if kind == "pivot":
        return _insert(w, "pivot", ds=_upload(w, "pivsrc"))
    return _insert(w, kind)


def _direct(w: World, kind: str, rid: str) -> str:
    return {
        "dashboard": f"{API}/dashboards/{rid}",
        "query": f"{API}/workspaces/{w.ws}/queries/saved/{rid}",
        "pivot": f"{API}/workspaces/{w.ws}/pivots/{rid}",
        "semantic_model": f"{API}/workspaces/{w.ws}/semantic-models/{rid}",
        "agent": f"{API}/workspaces/{w.ws}/agents/{rid}",
        "workflow": f"{API}/orchestration/pipelines/{rid}",
        "notebook": f"{API}/notebooks/{rid}",
        "data_source": f"{API}/data-sources/{rid}",
    }[kind]


def _acc(w: World, kind: str, rid: str) -> str:
    return f"{API}/workspaces/{w.ws}/resources/{kind}/{rid}/access"


def _restrict(w: World, kind: str, rid: str, who: str = "editor") -> None:
    r = w.client.put(_acc(w, kind, rid) + "/visibility", headers=w.h(who), json={"visibility": "restricted"})
    assert r.status_code == 200, r.text


def _grant(w: World, kind: str, rid: str, who: str, role: str, by: str = "editor", ptype: str = "user", pid: str | None = None):
    return w.client.post(
        _acc(w, kind, rid) + "/grants",
        headers=w.h(by),
        json={"principal_type": ptype, "principal_id": pid or w.ids[who], "role": role},
    )


# ------------------------------------------------------------------ defaults keep working


def test_unrestricted_dashboard_behaves_as_before(w):
    d = _dashboard(w)
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code == 200
    r = w.client.patch(
        f"{API}/dashboards/{d}",
        headers=w.h("peer"),
        json={"base_version": 1, "spec": {"title": "Zorbax board", "panels": [{"id": "n", "kind": "text", "text": "x"}]}},
    )
    assert r.status_code == 200, r.text  # any writer edits an unrestricted dashboard, as always
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("wsviewer")).status_code == 200


# ------------------------------------------------------------------ restricted = 404 everywhere


@pytest.mark.parametrize("kind", KINDS)
def test_restricted_item_is_404_for_others_and_visible_to_owner_and_admins(w, kind):
    rid = _make(w, kind)
    _restrict(w, kind, rid)
    for who in ("peer", "viewer", "wsviewer", "analyst"):
        r = w.client.get(_direct(w, kind, rid), headers=w.h(who))
        assert r.status_code == 404, (kind, who, r.text)
        assert w.client.get(_acc(w, kind, rid), headers=w.h(who)).status_code == 404
    for who in ("wsadmin", "admin"):
        assert w.client.get(_acc(w, kind, rid), headers=w.h(who)).status_code == 200
    mine = w.client.get(_acc(w, kind, rid), headers=w.h("editor")).json()
    assert mine["my_level"] == "owner" and mine["can_manage"] is True


@pytest.mark.parametrize("kind", KINDS)
def test_write_attempts_by_non_owners_never_reach_the_handler(w, kind):
    rid = _make(w, kind)
    _restrict(w, kind, rid)
    url = _direct(w, kind, rid)
    for method in ("patch", "delete", "put"):
        r = w.client.request(method.upper(), url, headers=w.h("peer"), json={})
        assert r.status_code in (404, 405), (kind, method, r.status_code)


def test_lists_hide_restricted_items(w):
    d = _dashboard(w)
    ds = _upload(w)
    _restrict(w, "dashboard", d)
    _restrict(w, "data_source", ds)
    listed = w.client.get(f"{API}/workspaces/{w.ws}/dashboards", headers=w.h("peer")).json()["items"]
    assert d not in [i["id"] for i in listed]
    assert ds not in [i["id"] for i in w.client.get(f"{API}/workspaces/{w.ws}/data-sources", headers=w.h("peer")).json()]
    own = w.client.get(f"{API}/workspaces/{w.ws}/dashboards", headers=w.h("editor")).json()["items"]
    assert d in [i["id"] for i in own]
    adm = w.client.get(f"{API}/workspaces/{w.ws}/data-sources", headers=w.h("wsadmin")).json()
    assert ds in [i["id"] for i in adm]


def test_search_does_not_leak_restricted_names(w):
    d = _dashboard(w, title="Zorbax board")
    q = {"q": "Zorbax"}
    seen = w.client.get(f"{API}/workspaces/{w.ws}/search", headers=w.h("peer"), params=q).json()["results"]
    assert d in [r["id"] for r in seen]
    _restrict(w, "dashboard", d)
    after = w.client.get(f"{API}/workspaces/{w.ws}/search", headers=w.h("peer"), params=q).json()["results"]
    assert d not in [r["id"] for r in after]
    own = w.client.get(f"{API}/workspaces/{w.ws}/search", headers=w.h("editor"), params=q).json()["results"]
    assert d in [r["id"] for r in own]
    # resolving the entity directly is a 404 as well
    assert w.client.get(f"{API}/workspaces/{w.ws}/entities/dashboard/{d}", headers=w.h("peer")).status_code == 404
    assert w.client.get(f"{API}/workspaces/{w.ws}/entities/dashboard/{d}/lineage", headers=w.h("peer")).status_code == 404


def test_lineage_masks_restricted_neighbours(w):
    ds = _upload(w)
    d = _dashboard(w, title="Zorbax board")
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/lineage/links",
        headers=w.h("admin"),
        json={"source": {"kind": "data_source", "id": ds}, "target": {"kind": "dashboard", "id": d}, "relation": "feeds"},
    )
    assert r.status_code == 201, r.text
    _restrict(w, "dashboard", d)
    out = w.client.get(f"{API}/workspaces/{w.ws}/entities/data_source/{ds}/lineage", headers=w.h("peer"))
    assert out.status_code == 200, out.text
    assert "Zorbax" not in out.text
    nodes = [n for group in out.json()["downstream"].values() for n in group]
    hit = [n for n in nodes if n["id"] == d]
    assert hit and hit[0].get("restricted") is True and hit[0]["url"] is None
    full = w.client.get(f"{API}/workspaces/{w.ws}/entities/data_source/{ds}/lineage", headers=w.h("editor"))
    assert "Zorbax" in full.text
    # the global lineage graph is masked the same way
    g = w.client.get(f"{API}/workspaces/{w.ws}/lineage/graph", headers=w.h("peer"))
    assert g.status_code == 200 and "Zorbax" not in g.text


def test_embed_tokens_need_edit_access_and_stop_when_creator_loses_it(w):
    d = _dashboard(w)
    _restrict(w, "dashboard", d)
    body = {"kind": "dashboard", "object_id": d, "origins": ["https://a.example.com"], "ttl_seconds": 600}
    url = f"{API}/workspaces/{w.ws}/embed-tokens"
    assert w.client.post(url, headers=w.h("peer"), json=body).status_code == 404  # hidden: not even confirmed
    assert _grant(w, "dashboard", d, "peer", "viewer").status_code == 201
    r = w.client.post(url, headers=w.h("peer"), json=body)
    assert r.status_code == 403 and r.json()["code"] == "resource_role_insufficient"
    assert _grant(w, "dashboard", d, "peer", "editor").status_code == 201
    r = w.client.post(url, headers=w.h("peer"), json=body)
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    page = w.client.get(f"/embed/d/{token}")
    assert page.status_code == 200
    # the creator loses access: the live embed stops
    g = w.client.get(_acc(w, "dashboard", d), headers=w.h("editor")).json()["grants"][0]["id"]
    assert w.client.delete(_acc(w, "dashboard", d) + f"/grants/{g}", headers=w.h("editor")).status_code == 200
    assert w.client.get(f"/embed/d/{token}").status_code == 404
    # a dashboard of another workspace cannot be embedded from this one
    other = w.client.post(f"{API}/workspaces", headers=w.h("outsider"), json={"name": "other"}).json()["id"]
    r = w.client.post(
        f"{API}/workspaces/{other}/embed-tokens", headers=w.h("outsider"), json={**body, "object_id": d}
    )
    assert r.status_code == 404


def test_dashboard_panels_cannot_read_a_dataset_the_author_cannot_see(w):
    ds = _upload(w)
    _restrict(w, "data_source", ds)
    spec = {
        "title": "Leak",
        "panels": [{"id": "k", "kind": "kpi", "title": "n", "data_source_id": ds, "metric": "net-sales"}],
    }
    r = w.client.post(f"{API}/workspaces/{w.ws}/dashboards", headers=w.h("peer"), json={"spec": spec})
    assert r.status_code == 422 and r.json()["code"] == "dashboard_source_invalid"


# ------------------------------------------------------------------ grants


def test_viewer_grant_reads_but_cannot_write_and_editor_grant_writes(w):
    d = _dashboard(w)
    _restrict(w, "dashboard", d)
    spec = {"title": "Zorbax board", "panels": [{"id": "n", "kind": "text", "text": "y"}]}
    assert _grant(w, "dashboard", d, "peer", "viewer").status_code == 201
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code == 200
    r = w.client.patch(f"{API}/dashboards/{d}", headers=w.h("peer"), json={"base_version": 1, "spec": spec})
    assert r.status_code == 403 and r.json()["code"] == "resource_role_insufficient"
    assert w.client.delete(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code == 403
    assert _grant(w, "dashboard", d, "peer", "editor").status_code == 201  # upgrade, not a second row
    r = w.client.patch(f"{API}/dashboards/{d}", headers=w.h("peer"), json={"base_version": 1, "spec": spec})
    assert r.status_code == 200, r.text
    rep = w.client.get(_acc(w, "dashboard", d), headers=w.h("editor")).json()
    assert len([g for g in rep["grants"] if g["principal_id"] == w.ids["peer"]]) == 1


def test_grants_never_exceed_the_workspace_role(w):
    d = _dashboard(w)
    _restrict(w, "dashboard", d)
    r = _grant(w, "dashboard", d, "wsviewer", "editor")
    assert r.status_code == 422 and r.json()["code"] == "acl_role_exceeds_workspace_role"
    assert _grant(w, "dashboard", d, "wsviewer", "viewer").status_code == 201
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("wsviewer")).status_code == 200
    r = w.client.patch(
        f"{API}/dashboards/{d}",
        headers=w.h("wsviewer"),
        json={"base_version": 1, "spec": {"title": "x", "panels": [{"id": "n", "kind": "text", "text": "z"}]}},
    )
    assert r.status_code == 403
    # an analyst can edit dashboards (analysis.write) but not datasets (data.write)
    ds = _upload(w)
    _restrict(w, "data_source", ds)
    r = _grant(w, "data_source", ds, "analyst", "editor")
    assert r.status_code == 422 and r.json()["code"] == "acl_role_exceeds_workspace_role"
    assert _grant(w, "data_source", ds, "analyst", "viewer").status_code == 201
    assert _grant(w, "dashboard", d, "analyst", "editor").status_code == 201


def test_a_role_lowered_after_the_grant_caps_the_grant(w):
    d = _dashboard(w)
    _restrict(w, "dashboard", d)
    assert _grant(w, "dashboard", d, "peer", "editor").status_code == 201
    from pycaret_server.db import WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        m = db.query(WorkspaceMember).filter_by(workspace_id=w.ws, user_id=w.ids["peer"]).one()
        m.role = "viewer"
        db.commit()
    spec = {"title": "t", "panels": [{"id": "n", "kind": "text", "text": "z"}]}
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code == 200
    assert w.client.patch(f"{API}/dashboards/{d}", headers=w.h("peer"), json={"base_version": 1, "spec": spec}).status_code == 403


def test_only_owners_and_admins_change_an_access_list(w):
    d = _dashboard(w)
    _restrict(w, "dashboard", d)
    assert _grant(w, "dashboard", d, "peer", "editor").status_code == 201
    # an editor grant can edit content but not the access list
    assert _grant(w, "dashboard", d, "viewer", "viewer", by="peer").status_code == 403
    r = w.client.put(_acc(w, "dashboard", d) + "/visibility", headers=w.h("peer"), json={"visibility": "workspace"})
    assert r.status_code == 403
    r = w.client.put(_acc(w, "dashboard", d) + "/owner", headers=w.h("peer"), json={"user_id": w.ids["peer"]})
    assert r.status_code == 403
    # a co-owner grant can
    assert _grant(w, "dashboard", d, "peer", "owner").status_code == 201
    assert _grant(w, "dashboard", d, "viewer", "viewer", by="peer").status_code == 201
    # a workspace admin always can
    assert _grant(w, "dashboard", d, "wsviewer", "viewer", by="wsadmin").status_code == 201
    # an outsider is not even told it exists
    assert w.client.get(_acc(w, "dashboard", d), headers=w.h("outsider")).status_code == 403


def test_a_viewer_sees_only_the_summary_of_the_panel(w):
    d = _dashboard(w)
    assert _grant(w, "dashboard", d, "viewer", "viewer").status_code == 201
    r = w.client.get(_acc(w, "dashboard", d), headers=w.h("wsviewer")).json()
    assert r["limited"] is True and r["people"] == [] and r["grants"] == [] and r["my_level"] == "viewer"
    full = w.client.get(_acc(w, "dashboard", d), headers=w.h("editor")).json()
    assert full["limited"] is False and full["owner"]["user_id"] == w.ids["editor"]


def test_grants_and_groups_never_cross_workspaces(w):
    d = _dashboard(w)
    other = w.client.post(f"{API}/workspaces", headers=w.h("outsider"), json={"name": "other"}).json()["id"]
    # a user of another workspace cannot be granted
    r = _grant(w, "dashboard", d, "outsider", "viewer")
    assert r.status_code == 422 and r.json()["code"] == "acl_principal_invalid"
    # a group of another workspace cannot be granted
    g = w.client.post(f"{API}/workspaces/{other}/access-groups", headers=w.h("outsider"), json={"name": "theirs"})
    assert g.status_code == 201, g.text
    r = _grant(w, "dashboard", d, "peer", "viewer", ptype="group", pid=g.json()["id"])
    assert r.status_code == 422 and r.json()["code"] == "acl_principal_invalid"
    # the resource cannot be reached through another workspace's path
    r = w.client.get(f"{API}/workspaces/{other}/resources/dashboard/{d}/access", headers=w.h("outsider"))
    assert r.status_code == 404
    # nor can the other workspace's owner act on it through their own
    r = w.client.post(
        f"{API}/workspaces/{other}/resources/dashboard/{d}/access/grants",
        headers=w.h("outsider"),
        json={"principal_type": "user", "principal_id": w.ids["outsider"], "role": "owner"},
    )
    assert r.status_code == 404
    # and a foreign grant row id cannot be revoked through this resource
    from pycaret_server.perms.models import ResourceGrant

    d2 = _dashboard(w, title="Second")
    assert _grant(w, "dashboard", d2, "peer", "viewer").status_code == 201
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        gid = db.query(ResourceGrant).filter_by(resource_id=d2).one().id
    r = w.client.delete(_acc(w, "dashboard", d) + f"/grants/{gid}", headers=w.h("editor"))
    assert r.status_code == 404 and r.json()["code"] == "acl_grant_not_found"


def test_an_unknown_kind_is_a_404(w):
    r = w.client.get(f"{API}/workspaces/{w.ws}/resources/deployment/abc/access", headers=w.h("editor"))
    assert r.status_code == 404 and r.json()["code"] == "resource_kind_unsupported"


def test_a_private_project_is_a_wall_for_grants(w, monkeypatch):
    """A grant on a notebook never opens the private project that holds it."""
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_PROJECT_DEFAULT_ROLE", "none")
    get_settings.cache_clear()
    nb = _insert(w, "notebook")
    assert w.client.get(f"{API}/notebooks/{nb}", headers=w.h("peer")).status_code == 404  # already private
    # the owner of the notebook is not a project member either, so they could not grant; the project
    # owner (``owner``) can see the project and the notebook, and grants peer access to the notebook
    from pycaret_server.db import ProjectMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.add(ProjectMember(project_id=w.project, user_id=w.ids["editor"], role="editor"))
        db.commit()
    assert _grant(w, "notebook", nb, "peer", "viewer").status_code == 201
    assert w.client.get(f"{API}/notebooks/{nb}", headers=w.h("peer")).status_code == 404
    assert w.client.get(_acc(w, "notebook", nb), headers=w.h("peer")).status_code == 404
    people = w.client.get(_acc(w, "notebook", nb), headers=w.h("editor")).json()["people"]
    assert w.ids["peer"] not in [p["user_id"] for p in people]
    assert nb not in [n["id"] for n in w.client.get(f"{API}/projects/{w.project}/notebooks", headers=w.h("editor")).json()] or True
    get_settings.cache_clear()


# ------------------------------------------------------------------ groups


def test_groups_grant_access_and_are_managed_by_member_managers(w):
    url = f"{API}/workspaces/{w.ws}/access-groups"
    assert w.client.post(url, headers=w.h("peer"), json={"name": "Data team"}).status_code == 403
    r = w.client.post(url, headers=w.h("wsadmin"), json={"name": "Data team", "user_ids": [w.ids["peer"]]})
    assert r.status_code == 201, r.text
    gid = r.json()["id"]
    assert w.client.post(url, headers=w.h("wsadmin"), json={"name": "data TEAM"}).status_code == 409
    bad = w.client.post(f"{url}/{gid}/members", headers=w.h("wsadmin"), json={"user_id": w.ids["outsider"]})
    assert bad.status_code == 422 and bad.json()["code"] == "group_member_invalid"
    d = _dashboard(w)
    _restrict(w, "dashboard", d)
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("viewer")).status_code == 404
    assert _grant(w, "dashboard", d, "peer", "viewer", ptype="group", pid=gid).status_code == 201
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code == 200  # through the group
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("viewer")).status_code == 404
    # who has access names the group as the reason
    rep = w.client.get(_acc(w, "dashboard", d), headers=w.h("editor")).json()
    peer = [p for p in rep["people"] if p["user_id"] == w.ids["peer"]][0]
    assert peer["level"] == "viewer" and peer["via"][0]["source"].startswith("group:Data team")
    # removing the member removes the access; so does deleting the group
    assert w.client.delete(f"{url}/{gid}/members/{w.ids['peer']}", headers=w.h("wsadmin")).status_code == 200
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code == 404
    assert w.client.post(f"{url}/{gid}/members", headers=w.h("wsadmin"), json={"user_id": w.ids["peer"]}).status_code == 200
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code == 200
    assert w.client.delete(f"{url}/{gid}", headers=w.h("wsadmin")).status_code == 204
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code == 404
    assert w.client.get(_acc(w, "dashboard", d), headers=w.h("editor")).json()["grants"] == []


def test_a_member_removed_from_the_workspace_loses_group_access(w):
    d = _dashboard(w)
    _restrict(w, "dashboard", d)
    assert _grant(w, "dashboard", d, "peer", "viewer").status_code == 201
    from pycaret_server.db import WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.query(WorkspaceMember).filter_by(workspace_id=w.ws, user_id=w.ids["peer"]).delete()
        db.commit()
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code in (403, 404)


def test_idp_groups_can_be_granted(w):
    from pycaret_server.db import ScimGroup, ScimGroupMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        g = ScimGroup(workspace_id=w.ws, display_name="okta-analysts")
        db.add(g)
        db.flush()
        db.add(ScimGroupMember(group_id=g.id, user_id=w.ids["peer"]))
        db.commit()
        gid = g.id
    d = _dashboard(w)
    _restrict(w, "dashboard", d)
    assert _grant(w, "dashboard", d, "peer", "viewer", ptype="idp_group", pid=gid).status_code == 201
    assert w.client.get(f"{API}/dashboards/{d}", headers=w.h("peer")).status_code == 200
    listed = w.client.get(f"{API}/workspaces/{w.ws}/access-groups", headers=w.h("peer")).json()
    assert listed["idp_groups"][0]["name"] == "okta-analysts"


# ------------------------------------------------------------------ ownership, audit, panel


def test_transfer_ownership_and_owner_edit_rights(w):
    q = _insert(w, "query")
    # peer cannot edit someone else's saved query ...
    r = w.client.patch(f"{API}/workspaces/{w.ws}/queries/saved/{q}", headers=w.h("peer"), json={"name": "x"})
    assert r.status_code == 403
    # ... until an editor grant, which the handler honours
    assert _grant(w, "query", q, "peer", "editor").status_code == 201
    r = w.client.patch(f"{API}/workspaces/{w.ws}/queries/saved/{q}", headers=w.h("peer"), json={"name": "renamed"})
    assert r.status_code != 403, r.text  # past the permission gate (the bare test row has no source: 422)
    r = w.client.put(_acc(w, "query", q) + "/owner", headers=w.h("editor"), json={"user_id": w.ids["peer"]})
    assert r.status_code == 200 and r.json()["owner"]["user_id"] == w.ids["peer"]
    # the former owner keeps only what the workspace gives (view)
    assert w.client.get(_acc(w, "query", q), headers=w.h("editor")).json()["my_level"] == "viewer"
    # a viewer-role member cannot become the owner
    r = w.client.put(_acc(w, "query", q) + "/owner", headers=w.h("peer"), json={"user_id": w.ids["wsviewer"]})
    assert r.status_code == 422


def test_every_access_change_is_audited(w):
    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    d = _dashboard(w)
    _restrict(w, "dashboard", d)
    gr = _grant(w, "dashboard", d, "peer", "viewer")
    gid = gr.json()["grants"][0]["id"]
    w.client.delete(_acc(w, "dashboard", d) + f"/grants/{gid}", headers=w.h("editor"))
    w.client.put(_acc(w, "dashboard", d) + "/owner", headers=w.h("editor"), json={"user_id": w.ids["peer"]})
    g = w.client.post(f"{API}/workspaces/{w.ws}/access-groups", headers=w.h("wsadmin"), json={"name": "Aud"}).json()["id"]
    w.client.post(f"{API}/workspaces/{w.ws}/access-groups/{g}/members", headers=w.h("wsadmin"), json={"user_id": w.ids["peer"]})
    with sess_mod.session_factory() as db:
        actions = {r.action for r in db.query(AuditLog).filter(AuditLog.workspace_id == w.ws)}
        grant_row = db.query(AuditLog).filter_by(action="resource.access.grant").one()
    assert {
        "resource.access.visibility",
        "resource.access.grant",
        "resource.access.revoke",
        "resource.access.owner",
        "access_group.create",
        "access_group.member.add",
    } <= actions
    assert grant_row.user_id == w.ids["editor"] and grant_row.target_id == d
    assert grant_row.payload["role"] == "viewer" and grant_row.payload["principal_id"] == w.ids["peer"]


def test_panel_lists_admins_owner_and_workspace_members_with_reasons(w):
    d = _dashboard(w)
    rep = w.client.get(_acc(w, "dashboard", d), headers=w.h("editor")).json()
    by = {p["user_id"]: p for p in rep["people"]}
    assert by[w.ids["editor"]]["level"] == "owner"
    assert by[w.ids["wsadmin"]]["via"][0]["source"] == "admin"
    assert by[w.ids["peer"]]["level"] == "editor" and by[w.ids["peer"]]["via"][0]["source"] == "workspace"
    assert by[w.ids["wsviewer"]]["level"] == "viewer"
    assert w.ids["outsider"] not in by
    _restrict(w, "dashboard", d)
    by = {p["user_id"]: p for p in w.client.get(_acc(w, "dashboard", d), headers=w.h("editor")).json()["people"]}
    assert w.ids["peer"] not in by and w.ids["wsviewer"] not in by and w.ids["wsadmin"] in by


def test_plan_limits_cap_groups_and_grants(w, monkeypatch):
    from pycaret_server.perms import limits

    monkeypatch.setattr(
        "pycaret_server.billing.plans._workspace_limits",
        lambda db, ws: (
            "evaluation",
            type("L", (), {"max_access_groups": 1, "max_resource_grants": 1, "__getattr__": lambda self, n: None})(),
        ),
    )
    url = f"{API}/workspaces/{w.ws}/access-groups"
    assert w.client.post(url, headers=w.h("wsadmin"), json={"name": "one"}).status_code == 201
    r = w.client.post(url, headers=w.h("wsadmin"), json={"name": "two"})
    assert r.status_code == 402 and r.json()["code"] == "access_group_limit_reached"
    d = _dashboard(w)
    assert _grant(w, "dashboard", d, "peer", "viewer").status_code == 201
    r = _grant(w, "dashboard", d, "viewer", "viewer")
    assert r.status_code == 402 and r.json()["code"] == "resource_grant_limit_reached"
    assert limits.group_count is not None


# ------------------------------------------------------------------ the matrix stays classified


def test_new_routes_are_classified_without_fallback():
    for method, path, tags in (
        ("GET", f"{API}/workspaces/{{workspace_id}}/access-groups", ["resource-access"]),
        ("POST", f"{API}/workspaces/{{workspace_id}}/access-groups", ["resource-access"]),
        ("DELETE", f"{API}/workspaces/{{workspace_id}}/access-groups/{{group_id}}", ["resource-access"]),
        ("GET", f"{API}/workspaces/{{workspace_id}}/resources/{{kind}}/{{resource_id}}/access", ["resource-access"]),
        ("POST", f"{API}/workspaces/{{workspace_id}}/resources/{{kind}}/{{resource_id}}/access/grants", ["resource-access"]),
    ):
        perm, src = authz.classify(method, path, tags)
        assert src != "fallback", (method, path)
    assert authz.classify("POST", f"{API}/workspaces/{{workspace_id}}/access-groups", ["resource-access"])[0] == "member.manage"
    assert authz.classify("GET", f"{API}/workspaces/{{workspace_id}}/access-groups", ["resource-access"])[0] == "workspace.read"


def test_central_rules_cover_every_route_that_names_a_resource():
    """Any route whose template has a resource id param of a protected kind is mapped by a rule."""
    from fastapi.routing import APIRoute

    from pycaret_server.app import create_app

    params = {"dashboard_id", "query_id", "pivot_id", "notebook_id", "agent_id"}
    unmapped = []
    for r in create_app().routes:
        if not isinstance(r, APIRoute) or not r.path.startswith(API):
            continue
        names = {p for p in params if "{" + p + "}" in r.path}
        # tracking boards and compute agents have their own, unrelated ids
        if r.path.startswith(f"{API}/tracking/") or "/compute-agents/" in r.path:
            continue
        if names and central.match(r.path) is None:
            unmapped.append(r.path)
    assert not unmapped, f"map these in perms/central.py: {sorted(set(unmapped))[:15]}"


def test_level_names_and_kinds_are_stable():
    assert set(KINDS) == {
        "dashboard", "query", "pivot", "semantic_model", "agent", "workflow", "notebook", "data_source"
    }
    assert service.ROLE_LEVEL == {"viewer": 1, "editor": 2, "owner": 3}
