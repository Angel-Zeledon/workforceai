"""Agency mode: clients, white label, client view links, usage export, authorization."""

from __future__ import annotations

import base64
import hashlib
import io
import os
import re
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, client, make_world  # noqa: F401

BASE = "https://app.example.test"
NIL = "00000000-0000-0000-0000-000000000000"


def _img(fmt: str = "PNG", size=(40, 20), color=(200, 30, 30)) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, fmt)
    return out.getvalue()


PNG = _img()


@pytest.fixture(autouse=True)
def setup_env(monkeypatch):
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    for k in (
        "RATE_LIMIT_SHARE_VIEW_IP",
        "RATE_LIMIT_SHARE_IMG_IP",
        "RATE_LIMIT_SHARE_MISS_IP",
        "RATE_LIMIT_SHARE_CREATE",
        "RATE_LIMIT_SHARE_CREATE_WORKSPACE_DAY",
        "RATE_LIMIT_AGENCY_MANAGE",
        "RATE_LIMIT_AGENCY_USAGE",
        "RATE_LIMIT_MODEL_REPORT",
    ):
        monkeypatch.setenv(f"PYCARET_{k}", "10000")
    from pycaret_server.sharing import jobs

    monkeypatch.setattr(jobs, "submit", lambda share_id, job_id: None)  # no chart rendering here


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture
def plan(monkeypatch):
    """Switch the workspace plan: ``plan["v"] = "free"`` removes agency mode."""
    from pycaret_server.agency import core
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits

    state = {"v": "team"}

    def limits(db, workspace_id):
        return state["v"], PlanLimits(**DEFAULT_PLAN_LIMITS[state["v"]])

    monkeypatch.setattr(core.plans, "_workspace_limits", limits)
    return state


def _api(w: World, method: str, path: str, who: str = "wsadmin", **kw):
    return w.client.request(method, f"/api/v1/workspaces/{w.ws}{path}", headers=w.h(who), **kw)


def _mk(w: World, name: str = "Acme", who: str = "wsadmin", **body):
    return _api(w, "POST", "/clients", who, json={"name": name, **body})


def _assign(w: World, project: str, client_id: str | None, who: str = "wsadmin"):
    return _api(w, "PATCH", f"/projects/{project}", who, json={"client_id": client_id})


def _second_project(w: World, name: str) -> dict:
    """A project with an experiment, a finished run and one ranked trial."""
    from pycaret_server.db import Experiment, Run, Trial
    from pycaret_server.db import session as sess_mod

    pid = _api(w, "POST", "/projects", "admin", json={"name": name}).json()["id"]
    with sess_mod.session_factory() as db:
        exp = Experiment(
            project_id=pid,
            name=f"E-{name}",
            task="classification",
            target="y",
            created_by=w.ids["admin"],
        )
        db.add(exp)
        db.flush()
        run = Run(experiment_id=exp.id, status="succeeded", created_by=w.ids["admin"])
        db.add(run)
        db.flush()
        t = Trial(
            run_id=run.id,
            experiment_id=exp.id,
            workspace_id=w.ws,
            model_id="lr",
            name=f"Model of {name}",
            status="succeeded",
            rank=1,
            is_best=True,
            metrics={"Accuracy": 0.91},
            size_bytes=1000,
            started_at=datetime.now(UTC),
            duration_ms=4000.0,
        )
        db.add(t)
        db.commit()
        return {"project": pid, "run": run.id, "trial": t.id}


def _first(w: World) -> dict:
    """The world's own project, with a ranked trial."""
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        t = db.get(Trial, w.trial)
        t.rank, t.is_best, t.name, t.metrics = 1, True, "World model", {"Accuracy": 0.8}
        db.commit()
    return {"project": w.project, "run": w.run, "trial": w.trial}


# ------------------------------------------------------------------ clients


def test_admin_manages_clients(world: World) -> None:
    r = _mk(world, "Acme", contact_name="Ana", contact_email="ana@acme.test", brand_color="#AA00BB")
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["brand_color"] == "#aa00bb" and c["has_logo"] is False and c["project_count"] == 0
    assert _mk(world, "Acme").json()["code"] == "client_name_exists"
    upd = _api(world, "PATCH", f"/clients/{c['id']}", json={"name": "Acme SL", "brand_color": None})
    assert upd.status_code == 200 and upd.json()["name"] == "Acme SL"
    assert upd.json()["brand_color"] is None
    listing = _api(world, "GET", "/clients", "viewer").json()
    assert [x["name"] for x in listing["clients"]] == ["Acme SL"] and listing["enabled"] is True
    assert _api(world, "DELETE", f"/clients/{c['id']}").status_code == 204
    assert _api(world, "GET", f"/clients/{c['id']}").json()["code"] == "client_not_found"


@pytest.mark.parametrize(
    "body,code",
    [
        ({"brand_color": "red"}, "client_color_invalid"),
        ({"brand_color": "#12345"}, "client_color_invalid"),
        ({"contact_email": "not an email"}, "client_email_invalid"),
    ],
)
def test_client_fields_are_validated(world: World, body, code) -> None:
    r = _mk(world, "X", **body)
    assert r.status_code == 422 and r.json()["code"] == code


def test_only_workspace_admins_write(world: World) -> None:
    for who in ("editor", "viewer", "wsviewer", "owner"):
        assert _mk(world, f"N-{who}", who).status_code == 403, who
    assert _mk(world, "N", "outsider").status_code == 403
    cid = _mk(world).json()["id"]
    for who in ("editor", "viewer"):
        assert _api(world, "PATCH", f"/clients/{cid}", who, json={"name": "Z"}).status_code == 403
        assert _api(world, "DELETE", f"/clients/{cid}", who).status_code == 403
        assert _api(world, "GET", "/clients/usage", who).status_code == 403
        assert _api(world, "POST", f"/clients/{cid}/links", who, json={}).status_code == 403
        assert _api(world, "GET", f"/clients/{cid}/links", who).status_code == 403
    assert _api(world, "GET", "/clients", "outsider").status_code == 403


def test_team_plan_gates_writes(world: World, plan) -> None:
    cid = _mk(world).json()["id"]
    other = _mk(world, "Second").json()["id"]
    assert _assign(world, world.project, cid).status_code == 200
    plan["v"] = "free"
    r = _mk(world, "Other")
    assert r.status_code == 402 and r.json()["code"] == "agency_requires_team"
    assert _api(world, "PATCH", f"/clients/{cid}", json={"name": "Q"}).status_code == 402
    assert _api(world, "POST", f"/clients/{cid}/links", json={}).status_code == 402
    assert _api(world, "PUT", "/agency", json={"name": "A"}).status_code == 402
    assert _assign(world, world.project, other).status_code == 402
    assert _assign(world, world.project, None).status_code == 200  # removing is always allowed
    assert _api(world, "GET", "/clients").json()["enabled"] is False
    plan["v"] = "team"
    assert _mk(world, "Other").status_code == 201


def test_client_limit(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_AGENCY_MAX_CLIENTS", "2")
    get_settings.cache_clear()
    assert _mk(world, "A").status_code == 201 and _mk(world, "B").status_code == 201
    r = _mk(world, "C")
    assert r.status_code == 409 and r.json()["code"] == "client_limit_reached"


# ------------------------------------------------------------------- logos


def _put_logo(w: World, cid: str, data: bytes, ctype: str, who: str = "wsadmin"):
    return w.client.put(
        f"/api/v1/workspaces/{w.ws}/clients/{cid}/logo",
        content=data,
        headers={**w.h(who), "Content-Type": ctype},
    )


def test_logo_is_sniffed_capped_and_redrawn(world: World) -> None:
    from PIL import Image

    cid = _mk(world).json()["id"]
    r = _put_logo(world, cid, _img("PNG", (900, 300)), "image/png")
    assert r.status_code == 200 and r.json()["has_logo"] is True
    got = _api(world, "GET", f"/clients/{cid}/logo", "viewer")
    out = Image.open(io.BytesIO(got.content))
    assert out.format == "PNG" and max(out.size) <= 400
    again = world.client.get(
        f"/api/v1/workspaces/{world.ws}/clients/{cid}/logo",
        headers={**world.h("viewer"), "If-None-Match": got.headers["etag"]},
    )
    assert again.status_code == 304
    assert _put_logo(world, cid, _img("JPEG"), "image/jpeg").status_code == 200
    assert _put_logo(world, cid, _img("WEBP"), "image/webp").status_code == 200


@pytest.mark.parametrize(
    "data,ctype",
    [
        (b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>", "image/svg+xml"),
        (b"GIF89a" + b"0" * 40, "image/gif"),
        (b"not an image at all, just text bytes", "image/png"),
        (PNG, "image/jpeg"),  # the declared type must match the bytes
    ],
)
def test_logo_rejects_wrong_types(world: World, data, ctype) -> None:
    cid = _mk(world).json()["id"]
    r = _put_logo(world, cid, data, ctype)
    assert r.status_code == 415 and r.json()["code"] == "form_logo_type"


def test_logo_size_and_pixel_caps(world: World, monkeypatch) -> None:
    from PIL import Image

    from pycaret_server.config import get_settings

    cid = _mk(world).json()["id"]
    monkeypatch.setenv("PYCARET_FORM_LOGO_MAX_BYTES", "2000")
    monkeypatch.setenv("PYCARET_FORM_LOGO_MAX_PIXELS", "5000")
    get_settings.cache_clear()
    noisy = io.BytesIO()
    Image.frombytes("RGB", (60, 60), os.urandom(60 * 60 * 3)).save(noisy, "PNG")
    r = _put_logo(world, cid, noisy.getvalue(), "image/png")
    assert r.status_code == 413 and r.json()["code"] == "form_logo_too_large"
    r = _put_logo(world, cid, _img("PNG", (100, 100)), "image/png")
    assert r.status_code == 413 and r.json()["code"] == "form_logo_dimensions"


def test_logo_needs_admin_and_can_be_removed(world: World) -> None:
    cid = _mk(world).json()["id"]
    assert _put_logo(world, cid, PNG, "image/png", "editor").status_code == 403
    assert _put_logo(world, cid, PNG, "image/png").status_code == 200
    assert _api(world, "DELETE", f"/clients/{cid}/logo").status_code == 204
    assert _api(world, "GET", f"/clients/{cid}/logo", "viewer").status_code == 404
    assert _api(world, "GET", f"/clients/{cid}").json()["has_logo"] is False


def test_agency_profile_and_logo(world: World) -> None:
    assert _api(world, "GET", "/agency", "viewer").json()["name"] is None
    r = _api(world, "PUT", "/agency", json={"name": "Studio Sur", "show_prepared_by": True})
    assert r.status_code == 200 and r.json()["show_prepared_by"] is True
    up = world.client.put(
        f"/api/v1/workspaces/{world.ws}/agency/logo",
        content=PNG,
        headers={**world.h("wsadmin"), "Content-Type": "image/png"},
    )
    assert up.status_code == 200 and up.json()["has_logo"] is True
    assert _api(world, "PUT", "/agency", "editor", json={"name": "x"}).status_code == 403
    assert _api(world, "GET", "/agency/logo", "viewer").status_code == 200


# ----------------------------------------------------------------- projects


def test_projects_carry_and_filter_by_client(world: World) -> None:
    a = _mk(world, "A").json()["id"]
    b = _mk(world, "B").json()["id"]
    p2 = _second_project(world, "Second")["project"]
    assert _assign(world, world.project, a).json()["client_id"] == a
    assert _assign(world, p2, b).status_code == 200

    def ids(q: str) -> list[str]:
        return [p["id"] for p in _api(world, "GET", f"/projects{q}", "viewer").json()]

    assert ids(f"?client_id={a}") == [world.project] and ids(f"?client_id={b}") == [p2]
    p3 = _api(world, "POST", "/projects", "admin", json={"name": "Third", "client_id": a}).json()
    assert p3["client_id"] == a
    assert ids("?client_id=none") == []
    counts = {c["name"]: c["project_count"] for c in _api(world, "GET", "/clients").json()["clients"]}
    assert counts == {"A": 2, "B": 1}
    # deleting the client keeps the project and clears its label
    assert _api(world, "DELETE", f"/clients/{a}").status_code == 204
    assert ids("?client_id=none").count(world.project) == 1


def test_a_project_cannot_take_a_client_of_another_workspace(world: World) -> None:
    other = world.client.post(
        "/api/v1/workspaces", json={"name": "Other ws"}, headers=world.h("admin")
    ).json()["id"]
    foreign = world.client.post(
        f"/api/v1/workspaces/{other}/clients", json={"name": "Foreign"}, headers=world.h("admin")
    ).json()["id"]
    r = _assign(world, world.project, foreign)
    assert r.status_code == 404 and r.json()["code"] == "client_not_found"
    assert _api(world, "GET", f"/clients/{foreign}").status_code == 404


def test_only_project_owners_change_the_client(world: World) -> None:
    cid = _mk(world).json()["id"]
    assert _assign(world, world.project, cid, "editor").status_code == 403
    assert _assign(world, world.project, cid, "owner").status_code == 200


# -------------------------------------------------------------------- links


def _link(w: World, cid: str, who: str = "wsadmin", **body):
    return _api(w, "POST", f"/clients/{cid}/links", who, json=body)


def _setup_two_clients(w: World):
    first = _first(w)
    second = _second_project(w, "Beta")
    a = _mk(w, "Acme", brand_color="#aa00bb").json()["id"]
    b = _mk(w, "Bravo").json()["id"]
    assert _assign(w, first["project"], a).status_code == 200
    assert _assign(w, second["project"], b).status_code == 200
    return a, b, first, second


def test_link_lifecycle(world: World) -> None:
    a, _b, first, _s = _setup_two_clients(world)
    r = _link(world, a, label="CFO", expires_in_days=7)
    assert r.status_code == 201, r.text
    link = r.json()
    token = link["token"]
    assert link["url"] == f"{BASE}/c/{token}" and link["active"] is True
    assert token not in str(_api(world, "GET", f"/clients/{a}/links").json())
    pub = world.client.get(f"/api/v1/public/clients/{token}")
    assert pub.status_code == 200
    body = pub.json()
    assert body["client"]["name"] == "Acme" and body["client"]["color"] == "#aa00bb"
    assert [p["name"] for p in body["projects"]] == ["P"]
    assert body["projects"][0]["runs"][0]["run_id"] == first["run"]
    assert pub.headers["cache-control"] == "no-store" and "noindex" in pub.headers["x-robots-tag"]
    lst = _api(world, "GET", f"/clients/{a}/links").json()["links"][0]
    assert lst["view_count"] == 1 and lst["last_viewed_at"]
    assert _api(world, "DELETE", f"/clients/{a}/links/{link['id']}").status_code == 204
    assert world.client.get(f"/api/v1/public/clients/{token}").status_code == 404
    assert world.client.get(f"/c/{token}").status_code == 404
    gone = _api(world, "DELETE", f"/clients/{a}/links/nope")
    assert gone.json()["code"] == "client_link_not_found"


def test_expired_link_stops_working(world: World) -> None:
    from pycaret_server.db import ClientLink
    from pycaret_server.db import session as sess_mod

    a, *_ = _setup_two_clients(world)
    token = _link(world, a).json()["token"]
    with sess_mod.session_factory() as db:
        for row in db.query(ClientLink).all():
            row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    assert world.client.get(f"/api/v1/public/clients/{token}").status_code == 404
    assert world.client.get(f"/c/{token}").status_code == 404


def test_link_defaults_and_caps(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    a, *_ = _setup_two_clients(world)
    exp = datetime.fromisoformat(_link(world, a).json()["expires_at"])
    assert timedelta(days=29) < exp - datetime.now(UTC) <= timedelta(days=30, minutes=1)
    assert _link(world, a, expires_in_days=0).status_code == 422
    assert _link(world, a, expires_in_days=999).status_code == 422
    monkeypatch.setenv("PYCARET_AGENCY_MAX_LINKS_PER_CLIENT", "2")
    get_settings.cache_clear()
    assert _link(world, a).status_code == 201
    over = _link(world, a)
    assert over.status_code == 409 and over.json()["code"] == "client_link_limit_reached"


def test_link_dies_with_plan_sharing_switch_and_creator(world: World, plan) -> None:
    from pycaret_server.db import Workspace, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    a, *_ = _setup_two_clients(world)
    token = _link(world, a).json()["token"]
    url = f"/api/v1/public/clients/{token}"
    assert world.client.get(url).status_code == 200
    plan["v"] = "free"  # no agency mode
    assert world.client.get(url).status_code == 404
    plan["v"] = "team"
    assert world.client.get(url).status_code == 200
    with sess_mod.session_factory() as db:  # public sharing switched off
        db.get(Workspace, world.ws).config = {"public_sharing_enabled": False}
        db.commit()
    assert world.client.get(url).status_code == 404
    with sess_mod.session_factory() as db:
        db.get(Workspace, world.ws).config = {}
        db.commit()
    assert world.client.get(url).status_code == 200
    with sess_mod.session_factory() as db:  # the creator leaves the workspace
        db.delete(db.query(WorkspaceMember).filter_by(user_id=world.ids["wsadmin"]).one())
        db.commit()
    assert world.client.get(url).status_code == 404


def test_deleting_the_client_kills_its_links(world: World) -> None:
    a, *_ = _setup_two_clients(world)
    token = _link(world, a).json()["token"]
    assert _api(world, "DELETE", f"/clients/{a}").status_code == 204
    assert world.client.get(f"/api/v1/public/clients/{token}").status_code == 404


def test_link_needs_public_address(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    a, *_ = _setup_two_clients(world)
    monkeypatch.delenv("PYCARET_PUBLIC_BASE_URL")
    get_settings.cache_clear()
    r = _link(world, a)
    assert r.status_code == 503 and r.json()["code"] == "public_sharing_unavailable"


def test_bad_tokens_are_the_same_404(world: World) -> None:
    for t in ("short", "x" * 43, "a" * 300):
        assert world.client.get(f"/c/{t}").status_code == 404
        assert world.client.get(f"/api/v1/public/clients/{t}").status_code == 404


# ------------------------------------------------- authorization of the view


def test_a_link_only_shows_its_own_clients_projects(world: World) -> None:
    a, b, first, second = _setup_two_clients(world)
    unassigned = _second_project(world, "Gamma")
    token_a = _link(world, a).json()["token"]
    token_b = _link(world, b).json()["token"]
    ja = world.client.get(f"/api/v1/public/clients/{token_a}").json()
    jb = world.client.get(f"/api/v1/public/clients/{token_b}").json()
    assert [p["name"] for p in ja["projects"]] == ["P"]
    assert [p["name"] for p in jb["projects"]] == ["Beta"]
    page_a = world.client.get(f"/c/{token_a}").text
    assert "Acme" in page_a and "Beta" not in page_a and "Gamma" not in page_a
    assert "Bravo" not in page_a and "Model of Beta" not in page_a

    def run_url(tok, run):
        return f"/api/v1/public/clients/{tok}/runs/{run}"

    assert world.client.get(run_url(token_a, first["run"])).status_code == 200
    for foreign in (second["run"], unassigned["run"], NIL):
        assert world.client.get(run_url(token_a, foreign)).status_code == 404, foreign
        assert world.client.get(f"/c/{token_a}/runs/{foreign}").status_code == 404
    pdf = f"/c/{token_a}/runs/{second['run']}/trials/{second['trial']}/report.pdf"
    assert world.client.get(pdf).status_code == 404
    mismatch = f"/c/{token_a}/runs/{first['run']}/trials/{second['trial']}/report.pdf"
    assert world.client.get(mismatch).status_code == 404


def test_moving_a_project_to_another_client_moves_the_access(world: World) -> None:
    a, b, first, _s = _setup_two_clients(world)
    token_a = _link(world, a).json()["token"]
    token_b = _link(world, b).json()["token"]
    assert world.client.get(f"/c/{token_a}/runs/{first['run']}").status_code == 200
    assert _assign(world, first["project"], b).status_code == 200
    assert world.client.get(f"/c/{token_a}/runs/{first['run']}").status_code == 404
    assert world.client.get(f"/c/{token_b}/runs/{first['run']}").status_code == 200
    assert _assign(world, first["project"], None).status_code == 200
    assert world.client.get(f"/c/{token_b}/runs/{first['run']}").status_code == 404


def test_a_link_of_another_workspace_never_leaks(world: World) -> None:
    _a, _b, first, _s = _setup_two_clients(world)
    other = world.client.post(
        "/api/v1/workspaces", json={"name": "Other"}, headers=world.h("admin")
    ).json()["id"]
    oc = world.client.post(
        f"/api/v1/workspaces/{other}/clients", json={"name": "Acme"}, headers=world.h("admin")
    ).json()["id"]
    tok = world.client.post(
        f"/api/v1/workspaces/{other}/clients/{oc}/links", json={}, headers=world.h("admin")
    ).json()["token"]
    assert world.client.get(f"/api/v1/public/clients/{tok}").json()["projects"] == []
    assert world.client.get(f"/c/{tok}/runs/{first['run']}").status_code == 404


def test_client_pages_have_no_scripts_and_a_strict_policy(world: World) -> None:
    a, *_ = _setup_two_clients(world)
    token = _link(world, a).json()["token"]
    r = world.client.get(f"/c/{token}")
    assert "<script" not in r.text.lower() and "onclick" not in r.text.lower()
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script-src" not in csp and "unsafe-inline" not in csp
    assert r.headers["x-frame-options"] == "DENY" and "no-store" in r.headers["cache-control"]
    page = world.client.get(f"/c/{token}/runs/{_first(world)['run']}")
    assert page.status_code == 200 and "World model" in page.text
    assert "<script" not in page.text.lower() and "Made with" not in page.text


def test_client_page_escapes_names(world: World) -> None:
    from pycaret_server.db import Project
    from pycaret_server.db import session as sess_mod

    a, *_ = _setup_two_clients(world)
    _api(world, "PATCH", f"/clients/{a}", json={"name": "<img src=x onerror=1>"})
    with sess_mod.session_factory() as db:
        db.get(Project, world.project).name = "<b>bold</b>"
        db.commit()
    token = _link(world, a).json()["token"]
    html = world.client.get(f"/c/{token}").text
    assert "<img src=x" not in html and "<b>bold</b>" not in html
    assert "&lt;b&gt;bold&lt;/b&gt;" in html


def test_report_pdf_is_branded_for_the_client(world: World, monkeypatch) -> None:
    from pycaret_server.model_report import facts as report_facts
    from pycaret_server.model_report import text as report_text

    a, _b, first, _s = _setup_two_clients(world)
    _put_logo(world, a, PNG, "image/png")
    _api(world, "PUT", "/agency", json={"name": "Studio Sur", "show_prepared_by": True})
    seen = {}

    class Stub:
        def render(self) -> bytes:
            return b"%PDF-stub"

    monkeypatch.setattr(report_facts, "gather", lambda *a, **k: {})

    def fake_build(facts, lang, app, white_label=None):
        seen["wl"] = white_label
        return Stub()

    monkeypatch.setattr(report_text, "build", fake_build)
    token = _link(world, a).json()["token"]
    r = world.client.get(f"/c/{token}/runs/{first['run']}/trials/{first['trial']}/report.pdf")
    assert r.status_code == 200 and r.content == b"%PDF-stub"
    assert r.headers["content-type"] == "application/pdf"
    wl = seen["wl"]
    assert wl["client_name"] == "Acme" and wl["color"] == "#aa00bb"
    assert wl["agency_name"] == "Studio Sur" and wl["logo"] is not None


# ------------------------------------------------------------- white label


def _share(w: World) -> str:
    r = w.client.post(f"/api/v1/runs/{w.run}/shares", json={}, headers=w.h("editor"))
    assert r.status_code == 201, r.text
    return r.json()["token"]


def test_share_page_is_white_labelled(world: World) -> None:
    _first(world)
    a = _mk(world, "Acme", brand_color="#aa00bb").json()["id"]
    _put_logo(world, a, PNG, "image/png")
    _api(world, "PUT", "/agency", json={"name": "Studio Sur", "show_prepared_by": True})
    token = _share(world)
    plain = world.client.get(f"/s/{token}")
    assert "Made with mymlflow" in plain.text and "Acme" not in plain.text
    assert _assign(world, world.project, a).status_code == 200
    r = world.client.get(f"/s/{token}")
    assert r.status_code == 200
    assert "Acme" in r.text and "#aa00bb" in r.text and "Prepared by Studio Sur" in r.text
    assert "Made with mymlflow" not in r.text
    assert f"/s/{token}/brand/logo?v=" in r.text
    # the policy carries the hash of the stylesheet that is actually served
    css = re.search(r"<style>(.*?)</style>", r.text, re.S).group(1)
    digest = "sha256-" + base64.b64encode(hashlib.sha256(css.encode()).digest()).decode()
    assert f"'{digest}'" in r.headers["content-security-policy"]
    logo = world.client.get(f"/s/{token}/brand/logo")
    assert logo.status_code == 200 and logo.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert world.client.get(f"/s/{token}/brand/agency-logo").status_code == 404  # none uploaded
    js = world.client.get(f"/api/v1/public/shares/{token}").json()
    assert js["brand"]["client_name"] == "Acme" and js["brand"]["prepared_by"] == "Studio Sur"
    assert world.client.get("/s/" + "a" * 43 + "/brand/logo").status_code == 404


def test_share_branding_follows_plan(world: World, plan) -> None:
    _first(world)
    a = _mk(world, "Acme").json()["id"]
    _assign(world, world.project, a)
    token = _share(world)
    assert "Acme" in world.client.get(f"/s/{token}").text
    plan["v"] = "free"
    after = world.client.get(f"/s/{token}")
    assert "Acme" not in after.text and "Made with mymlflow" in after.text
    assert "brand" not in world.client.get(f"/api/v1/public/shares/{token}").json()


def test_hostile_color_never_reaches_the_page() -> None:
    from pycaret_server.agency import html as brand_html

    css = brand_html.css_extra("#12345g;}body{display:none")
    assert "display:none" not in css and "#1d4ed8" in css


def test_form_page_takes_the_client_look() -> None:
    from pycaret_server.agency.core import Brand
    from pycaret_server.pubform import page

    brand = Brand("c1", "Acme", "#aa00bb", "abc123", "Studio", None, True)
    form = {"title": "Quote", "description": "", "has_logo": False, "fields": [], "meta": {}}
    html = page.render_page(form, lang="en", token="t" * 43, base_url=BASE, brand=brand)
    assert "#aa00bb" in html and "/brand/logo?v=abc123" in html
    assert "Prepared by Studio" in html and "Made with" not in html
    own = dict(form, has_logo=True, logo_version="own1")
    html2 = page.render_page(own, lang="en", token="t" * 43, base_url=BASE, brand=brand)
    assert "/logo?v=own1" in html2 and "/brand/logo" not in html2  # the form's own logo wins
    plain = page.render_page(form, lang="en", token="t" * 43, base_url=BASE)
    assert "Made with mymlflow" in plain and "#aa00bb" not in plain


def test_pdf_with_logo_and_colour() -> None:
    from pycaret_server.model_report.pdfdoc import Document, _Logo

    logo = _Logo.from_png(_img("PNG", (300, 100)))
    assert logo is not None and max(logo.width, logo.height) <= 240
    doc = Document(
        title="T",
        brand="Acme",
        footer_note="Prepared by Studio",
        page_label="Page",
        accent="#aa00bb",
        logo=logo,
        white_label=True,
    )
    doc.title_block("Title", "Sub")
    doc.heading("Section")
    doc.paragraph("text")
    pdf = doc.render()
    assert pdf.startswith(b"%PDF-1.4") and b"/Subtype /Image" in pdf and b"/SMask" in pdf
    assert b"/Im1 Do" in pdf and pdf.rstrip().endswith(b"%%EOF")
    plain = Document(title="T", brand="x", footer_note="f", page_label="P")
    plain.title_block("Title", "Sub")
    assert b"/Subtype /Image" not in plain.render()
    assert _Logo.from_png(b"junk") is None


# -------------------------------------------------------------------- usage


def test_usage_summary_and_csv(world: World) -> None:
    from pycaret_server.db import Deployment, Pipeline, PredictionLog
    from pycaret_server.db import session as sess_mod

    _a, _b, _first_p, second = _setup_two_clients(world)
    _second_project(world, "=cmd|' /C calc'!A0")  # unassigned, and a formula-looking name
    now = datetime.now(UTC)
    with sess_mod.session_factory() as db:
        pipe = Pipeline(
            workspace_id=world.ws,
            name="m",
            model_id="lr",
            origin_run_id=second["run"],
            stored_path="x",
            sha256="a" * 64,
            tags=[],
            created_by=world.ids["admin"],
        )
        db.add(pipe)
        db.flush()
        dep = Deployment(
            workspace_id=world.ws,
            pipeline_id=pipe.id,
            endpoint_slug="beta-v1",
            status="active",
            auth_mode="workspace",
            created_by=world.ids["admin"],
        )
        db.add(dep)
        db.flush()
        rows = ((10, "ok", now), (5, "ok", now), (99, "ok", now - timedelta(days=90)))
        for n, st, when in (*rows, (500, "error", now)):
            db.add(
                PredictionLog(
                    deployment_id=dep.id,
                    workspace_id=world.ws,
                    request_id=f"r{n}",
                    n_rows=n,
                    status=st,
                    created_at=when,
                )
            )
        db.commit()
    data = _api(world, "GET", "/clients/usage").json()
    by_client = {g["client"]: g for g in data["clients"]}
    assert data["month"] == now.strftime("%Y-%m")
    bravo = by_client["Bravo"]["totals"]
    assert bravo["runs"] == 1 and bravo["trials"] == 1 and bravo["compute_seconds"] == 4.0
    assert bravo["predictions"] == 15 and bravo["storage_bytes"] == 1000
    assert by_client["Acme"]["totals"]["predictions"] == 0
    assert by_client[""]["projects"][0]["runs"] == 1  # unassigned projects stay visible
    old_month = (now - timedelta(days=90)).strftime("%Y-%m")
    old = _api(world, "GET", f"/clients/usage?month={old_month}").json()
    assert {g["client"]: g for g in old["clients"]}["Bravo"]["totals"]["predictions"] == 99
    csv_r = _api(world, "GET", "/clients/usage.csv")
    assert csv_r.status_code == 200 and csv_r.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_r.headers["content-disposition"]
    lines = csv_r.text.strip().split("\n")
    assert lines[0] == "month,client,project,runs,trials,compute_seconds,predictions,storage_bytes"
    assert any(",Bravo,(total),1,1,4.0,15,1000" in ln for ln in lines)
    assert "'=cmd" in csv_r.text and ",=cmd" not in csv_r.text  # no formula injection
    assert _api(world, "GET", "/clients/usage?month=2026-13").json()["code"] == "usage_month_invalid"
    assert _api(world, "GET", "/clients/usage.csv?month=abc").status_code == 422
    assert _api(world, "GET", "/clients/usage.csv", "editor").status_code == 403


# ---------------------------------------------------------------- plumbing


def test_migration_chain_and_round_trip(tmp_path, monkeypatch) -> None:
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, inspect

    import pycaret_server
    from pycaret_server.db.bootstrap import _run_alembic

    root = Path(pycaret_server.__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "pycaret_server" / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert script.get_revision("e4b7a2c9d1f6").down_revision == "c5a1d7e3b902"
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    _run_alembic("upgrade", "head", url=url)
    eng = create_engine(url, future=True)
    insp = inspect(eng)
    assert {"clients", "agency_profiles", "client_links"} <= set(insp.get_table_names())
    assert "client_id" in {c["name"] for c in insp.get_columns("projects")}
    eng.dispose()
    _run_alembic("downgrade", "c5f1a8d3e7b9", url=url)
    eng = create_engine(url, future=True)
    insp = inspect(eng)
    assert "clients" not in insp.get_table_names()
    assert "client_id" not in {c["name"] for c in insp.get_columns("projects")}
    eng.dispose()


def test_tokens_are_redacted_from_logs() -> None:
    from pycaret_server.sharing.redact import redact_path

    tok = "A" * 43
    assert tok not in redact_path(f"GET /c/{tok}/runs/1 and /api/v1/public/clients/{tok}")


def test_openapi_documents_the_agency_routes(world: World) -> None:
    spec = world.client.app.openapi()
    paths = spec["paths"]
    assert "/api/v1/workspaces/{workspace_id}/clients" in paths
    assert "/api/v1/workspaces/{workspace_id}/clients/usage.csv" in paths
    assert "/api/v1/public/clients/{token}" in paths
    assert "agency" in {t["name"] for t in spec["tags"]}
    op = paths["/api/v1/workspaces/{workspace_id}/clients/{client_id}/links"]["post"]
    assert op["summary"] and "402" in op["responses"]


def test_demo_accounts_are_blocked_from_agency_writes() -> None:
    from pycaret_server.demo import RESTRICTED_ROUTES

    assert ("POST", "/workspaces/{workspace_id}/clients") in RESTRICTED_ROUTES
    assert ("POST", "/workspaces/{workspace_id}/clients/{client_id}/links") in RESTRICTED_ROUTES
