"""Tracking reports: validation, versions, access, and the HTML / PDF exports."""

from __future__ import annotations

from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

API = "/api/v1"
T = f"{API}/tracking"
PW = "supersecret-pass"


def _make_client(tmp_path, monkeypatch, **env: str) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    base = {
        "PYCARET_DATABASE_URL": f"sqlite:///{db_file}",
        "PYCARET_JWT_SECRET": "test-secret-only-please",
        "PYCARET_ARTIFACT_DIR": str(tmp_path / "artifacts"),
        "PYCARET_ALLOW_PUBLIC_SIGNUP": "true",
        "PYCARET_DEMO_ENABLED": "true",
        "PYCARET_RATE_LIMIT_DEMO_IP": "0",
        "PYCARET_RATE_LIMIT_API_KEY": "0",
        "PYCARET_RATE_LIMIT_TRACKING_WRITES": "0",
        "PYCARET_RATE_LIMIT_TRACKING_RUNS": "0",
    }
    for k, v in {**base, **env}.items():
        monkeypatch.setenv(k, v)
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _record):  # noqa: ANN001
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    sess_mod.engine = engine
    sess_mod.session_factory = sessionmaker(
        bind=engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(engine)
    try:
        with TestClient(create_app()) as c:
            yield c
    finally:
        get_settings.cache_clear()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    yield from _make_client(tmp_path, monkeypatch)


@pytest.fixture
def make(tmp_path, monkeypatch) -> Callable[..., TestClient]:
    gens: list[Generator[TestClient]] = []

    def build(**env: str) -> TestClient:
        gen = _make_client(tmp_path, monkeypatch, **env)
        gens.append(gen)
        return next(gen)

    yield build
    for g in gens:
        g.close()


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _code(r) -> str:
    return r.json()["code"]


class World:
    def __init__(self, client: TestClient) -> None:
        self.c = client
        r = client.post(
            f"{API}/setup/bootstrap",
            json={"email": "admin@example.com", "password": PW, "workspace_name": "ws"},
        )
        assert r.status_code == 201, r.text
        self.admin = _h(r.json()["access_token"])
        self.ws = client.get(f"{API}/workspaces", headers=self.admin).json()[0]["id"]
        r = client.post(
            f"{API}/workspaces/{self.ws}/projects", json={"name": "proj"}, headers=self.admin
        )
        assert r.status_code == 201, r.text
        self.project = r.json()["id"]
        self.url = f"{API}/workspaces/{self.ws}/tracking/reports"

    def key(self, scopes: list[str]) -> dict[str, str]:
        r = self.c.post(
            f"{API}/auth/api-keys", json={"name": "k", "scopes": scopes}, headers=self.admin
        )
        assert r.status_code == 201, r.text
        return {"X-API-Key": r.json()["token"]}

    def run(self, h=None, steps: int = 5, **body) -> str:
        h = h or self.admin
        self.n = getattr(self, "n", 0) + 1
        exp = self.c.post(
            f"{T}/experiments", json={"project_id": self.project, "name": f"e{self.n}"}, headers=h
        )
        assert exp.status_code == 201, exp.text
        exp_id = exp.json()["id"]
        r = self.c.post(f"{T}/runs", json={"experiment_id": exp_id, **body}, headers=h)
        assert r.status_code == 201, r.text
        rid = r.json()["id"]
        metrics = [{"key": "loss", "value": 1.0 / (i + 1), "step": i} for i in range(steps)]
        r = self.c.post(f"{T}/runs/{rid}/log-batch", json={"metrics": metrics}, headers=h)
        assert r.status_code == 200, r.text
        return rid

    def user(self, email: str, role: str = "member") -> dict[str, str]:
        r = self.c.post(
            f"{API}/auth/signup", json={"email": email, "password": PW, "accept_terms": True}
        )
        assert r.status_code in (200, 201), r.text
        h = _h(r.json()["access_token"])
        uid = self.c.get(f"{API}/auth/me", headers=h).json()["id"]
        r = self.c.post(
            f"{API}/workspaces/{self.ws}/members",
            json={"user_id": uid, "email": email, "role": role},
            headers=self.admin,
        )
        assert r.status_code in (200, 201), r.text
        return h

    def create(self, title="Report", content=None, h=None):
        body: dict = {"title": title}
        if content is not None:
            body["content"] = content
        return self.c.post(self.url, json=body, headers=h or self.admin)


@pytest.fixture
def w(client) -> World:
    return World(client)


MD = {"type": "markdown", "text": "# Hello\n\nSome **bold** text"}


def _chart(rids, **kw):
    return {"type": "chart", "run_ids": rids, "metric": "loss", "x": "step", "smoothing": 0, "log_y": False, **kw}


# ------------------------------------------------------------------ lifecycle


def test_create_get_list_and_delete(w: World) -> None:
    r = w.create("First", {"blocks": [MD]})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["current_version"] == 1 and rep["version"] == 1 and rep["content"]["blocks"] == [MD]
    assert w.create("Empty").json()["content"] == {"blocks": []}
    lst = w.c.get(w.url, headers=w.admin).json()
    assert [x["title"] for x in lst] == ["Empty", "First"] or {x["title"] for x in lst} == {"Empty", "First"}
    assert "content" not in lst[0]
    got = w.c.get(f"{T}/reports/{rep['id']}", headers=w.admin).json()
    assert got["title"] == "First" and got["content"]["blocks"][0]["type"] == "markdown"
    assert w.c.delete(f"{T}/reports/{rep['id']}", headers=w.admin).status_code == 204
    assert w.c.get(f"{T}/reports/{rep['id']}", headers=w.admin).status_code == 404
    assert _code(w.c.get(f"{T}/reports/{rep['id']}", headers=w.admin)) == "tracking_report_not_found"


def test_list_filters_by_project(w: World) -> None:
    w.create("loose")
    r = w.c.post(w.url, json={"title": "scoped", "project_id": w.project}, headers=w.admin)
    assert r.status_code == 201 and r.json()["project_id"] == w.project
    only = w.c.get(w.url, params={"project_id": w.project}, headers=w.admin).json()
    assert [x["title"] for x in only] == ["scoped"]
    bad = w.c.post(w.url, json={"title": "x", "project_id": "nope"}, headers=w.admin)
    assert bad.status_code == 404


def test_save_adds_versions_and_noop_does_not(w: World) -> None:
    rep = w.create("A", {"blocks": [MD]}).json()
    url = f"{T}/reports/{rep['id']}"
    same = w.c.put(url, json={"title": "A", "content": {"blocks": [MD]}}, headers=w.admin)
    assert same.status_code == 200 and same.json()["current_version"] == 1
    new = {"blocks": [MD, {"type": "markdown", "text": "more"}]}
    r = w.c.put(url, json={"title": "A", "content": new, "note": "added text"}, headers=w.admin)
    assert r.status_code == 200 and r.json()["current_version"] == 2 and r.json()["note"] == "added text"
    r = w.c.put(url, json={"title": "B", "content": new}, headers=w.admin)
    assert r.json()["current_version"] == 3 and r.json()["title"] == "B"
    vs = w.c.get(f"{url}/versions", headers=w.admin).json()
    assert [v["version"] for v in vs] == [3, 2, 1] and vs[1]["note"] == "added text"
    assert "content" not in vs[0]
    v1 = w.c.get(f"{url}/versions/1", headers=w.admin).json()
    assert v1["title"] == "A" and v1["content"] == {"blocks": [MD]}
    assert w.c.get(f"{url}/versions/9", headers=w.admin).status_code == 404
    assert w.c.get(url, headers=w.admin).json()["current_version"] == 3


def test_versions_are_pruned_to_the_cap_keeping_the_current(make) -> None:
    c = make(PYCARET_TRACKING_MAX_REPORT_VERSIONS="3")
    w = World(c)
    rep = w.create("A").json()
    url = f"{T}/reports/{rep['id']}"
    for i in range(5):
        r = c.put(url, json={"title": f"T{i}", "content": {"blocks": []}}, headers=w.admin)
        assert r.status_code == 200
    vs = [v["version"] for v in c.get(f"{url}/versions", headers=w.admin).json()]
    assert vs == [6, 5, 4]
    assert c.get(f"{url}/versions/1", headers=w.admin).status_code == 404


def test_reports_per_workspace_cap(make) -> None:
    c = make(PYCARET_TRACKING_MAX_REPORTS_PER_WORKSPACE="2")
    w = World(c)
    assert w.create("1").status_code == 201 and w.create("2").status_code == 201
    r = w.create("3")
    assert r.status_code == 422 and _code(r) == "tracking_workspace_limit"


# ------------------------------------------------------------------ validation


@pytest.mark.parametrize(
    "block",
    [
        {"type": "video", "url": "x"},
        {"type": "markdown", "text": "x", "extra": 1},
        {"type": "markdown", "text": "x" * 20_001},
        {"type": "chart", "run_ids": ["a"] * 21, "metric": "m", "x": "step", "smoothing": 0, "log_y": False},
        _chart(["a"], smoothing=1),
        _chart(["a"], x="epoch"),
        _chart(["a"], metric="m" * 251),
        _chart(["a" * 65]),
        {"type": "table", "run_ids": ["a"], "columns": ["loss"]},
        {"type": "table", "run_ids": ["a"], "columns": ["tags.x"]},
        {"type": "table", "run_ids": ["a"], "columns": ["params.p"] * 31},
        {"type": "scatter", "run_ids": ["a"], "x": "metrics.a", "y": "bad"},
        {"type": "parallel", "run_ids": ["a"], "columns": ["metrics."]},
        {"type": "params_diff", "run_ids": ["a"], "x": 1},
    ],
)
def test_bad_blocks_are_rejected(w: World, block: dict) -> None:
    r = w.create("x", {"blocks": [block]})
    assert r.status_code == 422 and _code(r) == "tracking_report_invalid", r.text


def test_draft_blocks_with_empty_fields_are_accepted(w: World) -> None:
    blocks = [
        _chart([], metric=""),
        {"type": "table", "run_ids": [], "columns": []},
        {"type": "scatter", "run_ids": [], "x": "", "y": ""},
        {"type": "parallel", "run_ids": [], "columns": []},
        {"type": "params_diff", "run_ids": []},
    ]
    assert w.create("draft", {"blocks": blocks}).status_code == 201


def test_all_block_types_are_accepted(w: World) -> None:
    blocks = [
        MD,
        _chart(["r1"], smoothing=0.9, log_y=True, x="time"),
        {"type": "table", "run_ids": ["r1"], "columns": ["params.lr", "metrics.loss"]},
        {"type": "params_diff", "run_ids": ["r1", "r2"]},
        {"type": "scatter", "run_ids": ["r1"], "x": "params.lr", "y": "metrics.loss"},
        {"type": "parallel", "run_ids": ["r1"], "columns": ["params.lr", "metrics.loss"]},
    ]
    assert w.create("all", {"blocks": blocks}).status_code == 201


def test_limits_and_bad_titles(make) -> None:
    c = make(PYCARET_TRACKING_MAX_REPORT_BLOCKS="2", PYCARET_TRACKING_MAX_REPORT_BYTES="2048")
    w = World(c)
    r = w.create("x", {"blocks": [MD, MD, MD]})
    assert r.status_code == 422 and _code(r) == "tracking_report_too_many_blocks"
    big = {"type": "markdown", "text": "y" * 3000}
    r = w.create("x", {"blocks": [big]})
    assert r.status_code == 422 and _code(r) == "tracking_report_too_large"
    assert _code(w.create("")) == "tracking_report_invalid"
    assert _code(w.create("t" * 201)) == "tracking_report_invalid"
    assert _code(w.c.post(w.url, json={"title": "x", "content": [1]}, headers=w.admin)) == "tracking_report_invalid"


# ------------------------------------------------------------------ access


def test_other_workspace_gets_404(w: World) -> None:
    rep = w.create("secret").json()
    r = w.c.post(f"{API}/auth/signup", json={"email": "out@example.com", "password": PW, "accept_terms": True})
    stranger = _h(r.json()["access_token"])
    for method, path in (
        ("get", f"{T}/reports/{rep['id']}"),
        ("get", f"{T}/reports/{rep['id']}/versions"),
        ("get", f"{T}/reports/{rep['id']}/export"),
        ("delete", f"{T}/reports/{rep['id']}"),
    ):
        assert getattr(w.c, method)(path, headers=stranger).status_code == 404, path
    r = w.c.put(f"{T}/reports/{rep['id']}", json={"title": "x", "content": {"blocks": []}}, headers=stranger)
    assert r.status_code == 404
    assert w.c.get(w.url, headers=stranger).status_code == 403


def test_viewer_reads_but_cannot_write(w: World) -> None:
    rep = w.create("r").json()
    viewer = w.user("viewer@example.com", role="viewer")
    assert w.c.get(w.url, headers=viewer).status_code == 200
    assert w.c.get(f"{T}/reports/{rep['id']}", headers=viewer).status_code == 200
    assert w.create("nope", h=viewer).status_code == 403
    r = w.c.put(f"{T}/reports/{rep['id']}", json={"title": "x", "content": {"blocks": []}}, headers=viewer)
    assert r.status_code == 403
    assert w.c.delete(f"{T}/reports/{rep['id']}", headers=viewer).status_code == 403


def test_member_can_write(w: World) -> None:
    m = w.user("member@example.com", role="member")
    assert w.create("by member", h=m).status_code == 201


def test_demo_cannot_write(client) -> None:
    r = client.post(f"{API}/auth/demo", json={"accept_terms": True})
    assert r.status_code == 201, r.text
    h = _h(r.json()["access_token"])
    ws = client.get(f"{API}/workspaces", headers=h).json()[0]["id"]
    assert client.get(f"{API}/workspaces/{ws}/tracking/reports", headers=h).status_code == 200
    r = client.post(f"{API}/workspaces/{ws}/tracking/reports", json={"title": "x"}, headers=h)
    assert r.status_code == 403


def test_a_logging_key_cannot_edit_reports(w: World) -> None:
    rep = w.create("r").json()
    track = w.key(["track"])
    body = {"title": "x", "content": {"blocks": []}}
    assert w.c.put(f"{T}/reports/{rep['id']}", json=body, headers=track).status_code == 403
    assert w.c.delete(f"{T}/reports/{rep['id']}", headers=track).status_code == 403
    assert w.c.post(w.url, json={"title": "x"}, headers=track).status_code == 403
    assert w.c.get(f"{T}/reports/{rep['id']}", headers=track).status_code == 403
    assert w.c.get(f"{T}/reports/{rep['id']}", headers=w.key(["read"])).status_code == 200
    assert w.c.put(f"{T}/reports/{rep['id']}", json=body, headers=w.key(["write"])).status_code == 200


# ------------------------------------------------------------------ export


def _full_report(w: World, rids: list[str]) -> str:
    blocks = [
        {"type": "markdown", "text": "# Title <script>alert(1)</script>\n\n**b** *i* `c` [ok](https://example.com/a?b=1&c=2) [bad](javascript:alert(1))\n\n- one\n- two\n\n```\n<b>raw</b>\n```"},
        _chart(rids, smoothing=0.5),
        _chart(rids, log_y=True, x="time"),
        {"type": "table", "run_ids": rids, "columns": ["params.lr", "metrics.loss"]},
        {"type": "params_diff", "run_ids": rids},
        {"type": "scatter", "run_ids": rids, "x": "params.lr", "y": "metrics.loss"},
        {"type": "parallel", "run_ids": rids, "columns": ["params.lr", "metrics.loss", "params.opt"]},
    ]
    r = w.create("Export <b>me</b>", {"blocks": blocks})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_html_export(w: World) -> None:
    a = w.run(name="a", params={"lr": 0.1, "opt": "adam"})
    b = w.run(name="b", params={"lr": 0.01, "opt": "sgd"})
    rid = _full_report(w, [a, b])
    r = w.c.get(f"{T}/reports/{rid}/export", params={"format": "html"}, headers=w.admin)
    assert r.status_code == 200
    assert r.headers["content-security-policy"] == "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    assert r.headers["content-disposition"].startswith("attachment")
    body = r.text
    assert "<svg" in body and "<polyline" in body and "<circle" in body and "<table" in body
    assert "<script" not in body and "&lt;script&gt;" in body
    assert "<b>me</b>" not in body and "&lt;b&gt;me&lt;/b&gt;" in body
    assert "&lt;b&gt;raw&lt;/b&gt;" in body
    assert 'href="https://example.com/a?b=1&amp;c=2"' in body and 'rel="noopener' in body
    assert 'href="javascript' not in body
    assert "<strong>b</strong>" in body and "<em>i</em>" in body and "<code>c</code>" in body
    assert "<li>one</li>" in body and "mymlflow" in body and "Version 1" in body
    assert "http://" not in body.replace("http://www.w3.org/2000/svg", "")
    assert "td class=\"diff\"" in body  # lr and opt differ


def test_pdf_export_and_versions(w: World) -> None:
    a = w.run(name="a", params={"lr": 0.1, "opt": "adam"})
    b = w.run(name="b", params={"lr": 0.01, "opt": "sgd"})
    rid = _full_report(w, [a, b])
    r = w.c.get(f"{T}/reports/{rid}/export", params={"format": "pdf"}, headers=w.admin)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-type"] == "application/pdf" and ".pdf" in r.headers["content-disposition"]
    w.c.put(f"{T}/reports/{rid}", json={"title": "Second", "content": {"blocks": [MD]}}, headers=w.admin)
    old = w.c.get(f"{T}/reports/{rid}/export", params={"format": "html", "version": 1}, headers=w.admin)
    assert "<svg" in old.text and "Version 1" in old.text
    new = w.c.get(f"{T}/reports/{rid}/export", params={"format": "html"}, headers=w.admin)
    assert "<svg" not in new.text and "Version 2" in new.text and "<title>Second</title>" in new.text
    assert w.c.get(f"{T}/reports/{rid}/export", params={"version": 9}, headers=w.admin).status_code == 404
    assert w.c.get(f"{T}/reports/{rid}/export", params={"format": "docx"}, headers=w.admin).status_code == 422


def test_draft_blocks_export_with_placeholders(w: World) -> None:
    blocks = [_chart([], metric=""), _chart(["x"], metric=""), {"type": "table", "run_ids": [], "columns": []}]
    rid = w.create("d", {"blocks": blocks}).json()["id"]
    for fmt in ("html", "pdf"):
        r = w.c.get(f"{T}/reports/{rid}/export", params={"format": fmt}, headers=w.admin)
        assert r.status_code == 200, fmt
    html_text = w.c.get(f"{T}/reports/{rid}/export", headers=w.admin).text
    assert "No runs selected" in html_text and "Pick a metric" in html_text


def test_export_skips_runs_the_caller_cannot_read(w: World) -> None:
    mine = w.run(name="mine", params={"lr": 0.1})
    r = w.c.post(f"{API}/auth/signup", json={"email": "other@example.com", "password": PW, "accept_terms": True})
    other = _h(r.json()["access_token"])
    ws2 = w.c.post(f"{API}/workspaces", json={"name": "ws2"}, headers=other)
    assert ws2.status_code in (200, 201), ws2.text
    p2 = w.c.post(f"{API}/workspaces/{ws2.json()['id']}/projects", json={"name": "p2"}, headers=other).json()["id"]
    e2 = w.c.post(f"{T}/experiments", json={"project_id": p2, "name": "e2"}, headers=other).json()["id"]
    theirs = w.c.post(f"{T}/runs", json={"experiment_id": e2, "name": "hidden-run", "params": {"lr": 9}}, headers=other).json()["id"]
    rid = w.create("x", {"blocks": [_chart([mine, theirs]), {"type": "table", "run_ids": [mine, theirs], "columns": ["params.lr"]}]}).json()["id"]
    # A platform superuser reads every run by design, so export as an ordinary workspace member.
    member = w.user("reader@example.com")
    r = w.c.get(f"{T}/reports/{rid}/export", headers=member)
    assert r.status_code == 200, r.text
    assert "mine" in r.text and "hidden-run" not in r.text and theirs not in r.text
    assert "run(s) not available" in r.text
    pdf = w.c.get(f"{T}/reports/{rid}/export", params={"format": "pdf"}, headers=member)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_markdown_renderer_is_safe() -> None:
    from pycaret_server.tracking.reports import markdown_html

    out = markdown_html('<img src=x onerror=alert(1)> **x** [a](http://e.com/"onmouseover="y) [b](ftp://x)')
    assert "<img" not in out and "&lt;img" in out
    assert '"onmouseover' not in out
    assert 'href="ftp' not in out
    assert markdown_html("1. a\n2. b") == "<ol><li>a</li><li>b</li></ol>"
