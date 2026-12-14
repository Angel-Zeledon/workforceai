"""Sharing shares results, not datasets: the viewer's own row security applies; only readers of the data share."""

from __future__ import annotations

import pytest
from test_bi_rls import API, World
from test_bi_rls import client as _client_fixture  # noqa: F401
from test_security_datasources import _user

SPEC = {"rows": [{"column": "region"}], "measures": [{"fn": "sum", "column": "units", "as": "units"}]}


def _acc(w: World, kind: str, rid: str) -> str:
    return f"{API}/workspaces/{w.ws}/resources/{kind}/{rid}/access"


def _save_pivot(w: World, headers) -> str:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/pivots", headers=headers, json={"name": "by region", "data_source_id": w.ds, "spec": SPEC}
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _restrict(w: World, kind: str, rid: str) -> None:
    r = w.client.put(_acc(w, kind, rid) + "/visibility", headers=w.admin, json={"visibility": "restricted"})
    assert r.status_code == 200, r.text


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return World(client)


def test_a_shared_pivot_runs_with_the_viewers_row_security_not_the_sharers(w: World):
    w.policy()
    w.attrs(w.v1, region=["north"])
    pid = _save_pivot(w, w.admin)
    _restrict(w, "data_source", w.ds)
    _restrict(w, "pivot", pid)
    # the viewer cannot open the dataset nor the pivot ...
    assert w.client.get(f"{API}/data-sources/{w.ds}", headers=w.h_v1).status_code == 404
    assert w.client.post(f"{API}/workspaces/{w.ws}/pivots/{pid}/run", headers=w.h_v1).status_code == 404
    r = w.client.post(
        _acc(w, "pivot", pid) + "/grants",
        headers=w.admin,
        json={"principal_type": "user", "principal_id": w.v1, "role": "viewer"},
    )
    assert r.status_code == 201, r.text
    # ... shared, they get the results but only their rows (the admin sees every region)
    mine = w.client.post(f"{API}/workspaces/{w.ws}/pivots/{pid}/run", headers=w.h_v1)
    assert mine.status_code == 200, mine.text
    assert "north" in mine.text and "south" not in mine.text and "east" not in mine.text
    full = w.client.post(f"{API}/workspaces/{w.ws}/pivots/{pid}/run", headers=w.admin)
    assert all(x in full.text for x in ("north", "south", "east", "west"))
    # the dataset itself stays closed to them
    assert w.client.get(f"{API}/data-sources/{w.ds}", headers=w.h_v1).status_code == 404
    assert w.client.post(f"{API}/workspaces/{w.ws}/datasets/{w.ds}/pivot", headers=w.h_v1, json={"spec": SPEC}).status_code == 404


def test_only_someone_who_can_read_the_data_can_share_the_item(w: World):
    _ed2, h_ed2 = _user("ed2@example.com", w.ws, "data_scientist")
    pid = _save_pivot(w, w.h_ed)  # ed owns the pivot
    _restrict(w, "data_source", w.ds)  # ... then the dataset is closed to ed
    for body in (
        {"principal_type": "user", "principal_id": w.v1, "role": "viewer"},
    ):
        r = w.client.post(_acc(w, "pivot", pid) + "/grants", headers=w.h_ed, json=body)
        assert r.status_code == 403 and r.json()["code"] == "share_requires_source_access"
    r = w.client.put(_acc(w, "pivot", pid) + "/visibility", headers=w.h_ed, json={"visibility": "workspace"})
    assert r.status_code == 403 and r.json()["code"] == "share_requires_source_access"
    # a workspace admin (who reads the data) can
    r = w.client.post(
        _acc(w, "pivot", pid) + "/grants",
        headers=w.admin,
        json={"principal_type": "user", "principal_id": w.v1, "role": "viewer"},
    )
    assert r.status_code == 201, r.text
    assert h_ed2  # silence unused


def test_default_visibility_is_admin_only_and_new_items_start_restricted(w: World):
    url = f"{API}/workspaces/{w.ws}/access-settings"
    assert w.client.get(url, headers=w.h_ed).json() == {"default_visibility": "workspace"}
    assert w.client.put(url, headers=w.h_ed, json={"default_visibility": "restricted"}).status_code == 403
    assert w.client.put(url, headers=w.h_v1, json={"default_visibility": "restricted"}).status_code == 403
    assert w.client.put(url, headers=w.admin, json={"default_visibility": "restricted"}).status_code == 200
    pid = _save_pivot(w, w.h_ed)
    # new items are visible to their creator and admins only
    assert w.client.get(f"{API}/workspaces/{w.ws}/pivots/{pid}", headers=w.h_v1).status_code == 404
    assert w.client.get(f"{API}/workspaces/{w.ws}/pivots/{pid}", headers=w.h_ed).status_code == 200
    rep = w.client.get(_acc(w, "pivot", pid), headers=w.h_ed).json()
    assert rep["visibility"] == "restricted" and rep["owner"]["user_id"] == w.ed
    assert w.client.get(f"{API}/workspaces/{w.ws}/pivots", headers=w.h_v1).json() == []
    # back to workspace-wide: new items are open again; existing ones keep what they had
    assert w.client.put(url, headers=w.admin, json={"default_visibility": "workspace"}).status_code == 200
    assert w.client.get(f"{API}/workspaces/{w.ws}/pivots/{pid}", headers=w.h_v1).status_code == 404
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/pivots", headers=w.h_ed, json={"name": "second", "data_source_id": w.ds, "spec": SPEC}
    )
    assert w.client.get(f"{API}/workspaces/{w.ws}/pivots/{r.json()['id']}", headers=w.h_v1).status_code == 200
