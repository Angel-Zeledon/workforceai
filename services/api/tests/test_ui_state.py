"""Per-user shell state (nav-personas): persona preset, recents, pins, nav groups."""

from __future__ import annotations

from _project_world import add_user, client  # noqa: F401
from pycaret_server import authz

API = "/api/v1/auth/me/ui-state"


def _bootstrap(client) -> dict[str, str]:  # noqa: F811
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code in (200, 201), r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_persona_round_trip_dedupes_and_is_private(client) -> None:  # noqa: F811
    admin = _bootstrap(client)
    assert client.get(f"{API}/ui.persona", headers=admin).json()["value"] is None
    r = client.put(
        f"{API}/ui.persona", json={"value": {"personas": ["da", "ds", "da"]}}, headers=admin
    )
    assert r.status_code == 200, r.text
    assert r.json()["value"] == {"personas": ["da", "ds"], "dismissed": False}
    # Another person sees nothing of it.
    _uid, other = add_user(None, "other@example.com", None)
    assert client.get(f"{API}/ui.persona", headers=other).json()["value"] is None
    listed = client.get(API, headers=admin).json()["items"]
    assert [i["key"] for i in listed] == ["ui.persona"]
    # Replace, then delete (idempotent).
    assert (
        client.put(
            f"{API}/ui.persona", json={"value": {"dismissed": True}}, headers=admin
        ).status_code
        == 200
    )
    assert client.get(f"{API}/ui.persona", headers=admin).json()["value"] == {
        "personas": [],
        "dismissed": True,
    }
    for _ in range(2):
        assert client.delete(f"{API}/ui.persona", headers=admin).status_code == 204
    assert client.get(f"{API}/ui.persona", headers=admin).json()["value"] is None


def test_values_are_validated_per_key(client) -> None:  # noqa: F811
    admin = _bootstrap(client)
    bad = client.put(f"{API}/ui.persona", json={"value": {"personas": ["ceo"]}}, headers=admin)
    assert bad.status_code == 422 and bad.json()["code"] == "ui_state_invalid"
    extra = client.put(f"{API}/ui.persona", json={"value": {"personas": [], "x": 1}}, headers=admin)
    assert extra.status_code == 422 and extra.json()["code"] == "ui_state_invalid"
    item = {"path": "/workspaces/w/datasets/d", "label": "Sales", "kind": "dataset", "ws_id": "w"}
    ok = client.put(f"{API}/ui.recents", json={"value": {"items": [item] * 3}}, headers=admin)
    assert ok.status_code == 200, ok.text
    too_many = client.put(
        f"{API}/ui.recents", json={"value": {"items": [item] * 21}}, headers=admin
    )
    assert too_many.status_code == 422
    not_a_path = client.put(
        f"{API}/ui.pins",
        json={"value": {"items": [{**item, "path": "https://evil"}]}},
        headers=admin,
    )
    assert not_a_path.status_code == 422
    groups = client.put(
        f"{API}/ui.navGroups", json={"value": {"open": {"ai": True, "data": False}}}, headers=admin
    )
    assert groups.status_code == 200, groups.text
    bad_group = client.put(
        f"{API}/ui.navGroups", json={"value": {"open": {"nope": True}}}, headers=admin
    )
    assert bad_group.status_code == 422
    sounds = {"enabled": True, "volume": 0.5, "cues": {"click": False}, "quiet": {"enabled": True, "start": "22:00", "end": "07:30"}}
    assert client.put(f"{API}/ui.sounds", json={"value": sounds}, headers=admin).status_code == 200
    assert client.put(f"{API}/ui.sounds", json={"value": {"volume": 3}}, headers=admin).status_code == 422
    assert client.put(f"{API}/ui.sounds", json={"value": {"cues": {"boom": True}}}, headers=admin).status_code == 422


def test_unknown_keys_and_large_values_are_refused(client) -> None:  # noqa: F811
    admin = _bootstrap(client)
    assert client.put(f"{API}/anything", json={"value": {}}, headers=admin).status_code == 422
    huge = {"items": [{"path": "/" + "a" * 290, "label": "x" * 160, "kind": "dataset"}] * 40}
    big = client.put(f"{API}/ui.pins", json={"value": huge}, headers=admin)
    assert big.status_code == 413 and big.json()["code"] == "ui_state_too_large"


def test_needs_a_signed_in_user(client) -> None:  # noqa: F811
    assert client.get(API).status_code == 401


def test_routes_are_account_routes_in_the_rbac_matrix() -> None:
    for method in ("GET", "PUT", "DELETE"):
        perm, source = authz.classify(method, f"{API}/{{key}}", ["ui-state"])
        assert (perm, source) == (None, "exempt")
