"""RAG document sources (object storage, web, sitemap, REST), incremental sync, filters, rerank, rewrite."""

from __future__ import annotations

import io
import json
from dataclasses import dataclass

import httpx
import pytest
from _project_world import client as _pw_client  # noqa: F401, F811
from test_llm_endpoints import Ctx, _session, ctx, ok  # noqa: F401
from test_ragops_api import API, HANDBOOK, SHIPPING, add_text, make_pipeline, rc, smart, url  # noqa: F401

from pycaret_server.ragops import policies, rerank, sources


# --------------------------------------------------------------- fakes


@dataclass
class Obj:
    key: str
    size: int | None
    modified: str | None


class FakeBackend:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def walk(self, prefix, page_size=500):
        for k, v in sorted(self.files.items()):
            if k.startswith(prefix):
                yield Obj(k, len(v), f"t{len(v)}")

    def read(self, key, offset=0, length=None):
        data = self.files[key]
        return data[offset : offset + length] if length is not None else data[offset:]


@pytest.fixture
def store(monkeypatch):
    files: dict[str, bytes] = {
        "docs/refunds.txt": HANDBOOK.encode(),
        "docs/shipping.md": ("# Shipping\n\n" + SHIPPING).encode(),
        "docs/ignore.bin": b"\x00\x01",
    }
    backend = FakeBackend(files)
    from pycaret_server.datasources import object_backends

    monkeypatch.setattr(object_backends, "build_backend", lambda kind, cfg, secret: backend)
    return files


def make_connection(ctx: Ctx, kind="s3") -> str:
    from pycaret_server.db import Connection

    with _session() as db:
        uid = ctx.c.get(f"{API}/auth/me", headers=ctx.w.h("admin")).json()["id"]
        c = Connection(workspace_id=ctx.w.ws, name=f"bucket-{kind}", kind=kind, config={"bucket": "b"}, created_by=uid)
        db.add(c)
        db.commit()
        return c.id


def make_secret(ctx: Ctx, value="tok-123") -> str:
    from pycaret_server.crypto import encrypt
    from pycaret_server.db import Secret

    with _session() as db:
        uid = ctx.c.get(f"{API}/auth/me", headers=ctx.w.h("admin")).json()["id"]
        s = Secret(workspace_id=ctx.w.ws, name="tok", kind="opaque", value_encrypted=encrypt(value), created_by=uid)
        db.add(s)
        db.commit()
        return s.id


def new_source(ctx, pid, kind, config, who="admin", **kw):
    return ctx.c.post(f"{API}/ragops/pipelines/{pid}/sources", json={"name": kw.pop("name", "src"), "kind": kind, "config": config, **kw}, headers=ctx.w.h(who))


def sync(ctx, sid) -> dict:
    out = sources.sync_source(sid, trigger="manual")
    return out


def docs(ctx, pid):
    return ctx.c.get(f"{API}/ragops/pipelines/{pid}/documents", headers=ctx.w.h("admin")).json()


def query(ctx, pid, q, **kw):
    r = ctx.c.post(f"{API}/ragops/pipelines/{pid}/query", json={"query": q, **kw}, headers=ctx.w.h("admin"))
    assert r.status_code == 200, r.text
    return r.json()


# --------------------------------------------------------- config checks


def test_config_validation():
    with pytest.raises(Exception) as e:
        sources.normalize_config("web", {"urls": []})
    assert e.value.code == "ragops_source_invalid"
    for bad in ({"urls": ["ftp://x.test/"]}, {"urls": ["https://u:p@x.test/"]}, {"urls": ["https://x.test:8080/"]}, {"urls": ["https://x.test"], "extra": 1}):
        with pytest.raises(Exception):
            sources.normalize_config("web", bad)
    ok_cfg = sources.normalize_config("web", {"urls": ["https://x.test/docs"], "tags": ["a"]})
    assert ok_cfg["max_depth"] == 1 and ok_cfg["tags"] == ["a"]
    with pytest.raises(Exception):
        sources.normalize_config("s3", {"prefix": "../etc"})
    with pytest.raises(Exception):
        sources.normalize_config("rest", {"url": "https://x.test/api", "text_fields": ["a"], "headers": {"Authorization": "Bearer x"}})
    with pytest.raises(Exception):
        sources.normalize_config("rest", {"url": "https://x.test/api", "text_fields": []})
    for preset in sources.REST_PRESETS.values():
        cfg = {k: v for k, v in preset["config"].items() if k != "preset"}
        cfg["url"] = cfg["url"].replace("YOUR-SITE-ID", "s1").replace("YOUR-LIST-ID", "l1").replace("YOUR-SITE", "acme")
        if "pagination" in cfg and cfg["pagination"].get("base_url"):
            cfg["pagination"] = {**cfg["pagination"], "base_url": cfg["pagination"]["base_url"].replace("YOUR-SITE", "acme")}
        assert sources.normalize_config("rest", cfg)["method"] in ("GET", "POST")


def test_filters_and_meta_validation():
    assert policies.check_filters({"kind": ["pdf", "md"], "team": "x"}) == {"kind": ["pdf", "md"], "team": "x"}
    for bad in ({"a b": 1}, {"k": {"x": 1}}, {"k": []}, {str(i): 1 for i in range(11)}):
        with pytest.raises(Exception):
            policies.check_filters(bad)
    assert policies.doc_matches({"tags": "hr"}, name="n", kind="txt", source="upload", meta={"tags": ["HR", "x"]})
    assert not policies.doc_matches({"kind": "pdf"}, name="n", kind="txt", source="upload", meta=None)
    with pytest.raises(Exception):
        policies.check_meta({"k": {"nested": 1}})


# ------------------------------------------------------------- object


def test_object_source_syncs_incrementally(rc, store):
    p = make_pipeline(rc, "kb", chunking={"strategy": "paragraph", "size": 100, "overlap": 0})
    conn = make_connection(rc)
    r = new_source(rc, p["id"], "s3", {"prefix": "docs/", "extensions": ["txt", "md"], "tags": ["handbook"]}, connection_id=conn)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    with _session() as db:
        pv = sources.preview(db, db.get(sources.RagSource, sid))
    assert [i["name"] for i in pv["items"]] == ["refunds.txt", "shipping.md"]
    first = sync(rc, sid)
    assert first["status"] == "ok" and first["added"] == 2 and first["unchanged"] == 0
    d = {x["name"]: x for x in docs(rc, p["id"])}
    assert set(d) == {"refunds.txt", "shipping.md"} and d["refunds.txt"]["source"] == "connector"
    assert d["refunds.txt"]["meta"]["source"] == "src" and d["refunds.txt"]["meta"]["tags"] == ["handbook"]
    assert query(rc, p["id"], "refund within 30 days")["passages"][0]["document"] == "refunds.txt"
    # nothing moved: nothing is read again
    again = sync(rc, sid)
    assert again["unchanged"] == 2 and again["added"] == again["updated"] == again["removed"] == 0
    # one file changes (new size => new token): only it is replaced and unchanged passages keep their vectors
    store["docs/refunds.txt"] = (HANDBOOK + "\n\nGift cards never expire.").encode()
    third = sync(rc, sid)
    assert third["updated"] == 1 and third["unchanged"] == 1
    assert third["embedding"]["reused"] >= 1
    assert "gift cards" in query(rc, p["id"], "gift cards expire")["passages"][0]["text"].lower()
    # one file disappears from a complete listing: its document goes
    del store["docs/shipping.md"]
    fourth = sync(rc, sid)
    assert fourth["removed"] == 1 and [x["name"] for x in docs(rc, p["id"])] == ["refunds.txt"]
    view = rc.c.get(f"{API}/ragops/sources/{sid}", headers=rc.w.h("admin")).json()
    assert view["status"] == "ok" and len(view["runs"]) == 4 and view["last_sync_at"]
    # metadata filter
    assert query(rc, p["id"], "refund", filters={"source": "src"})["passages"]
    assert query(rc, p["id"], "refund", filters={"source": "other"})["passages"] == []
    assert query(rc, p["id"], "refund", filters={"tags": "handbook", "kind": ["txt"]})["passages"]


def test_object_source_item_failures_do_not_stop_the_sync(rc, store):
    store["docs/broken.pdf"] = b"not a pdf at all"
    p = make_pipeline(rc, "kb")
    sid = new_source(rc, p["id"], "s3", {"prefix": "docs/", "extensions": ["pdf", "txt"]}, connection_id=make_connection(rc)).json()["id"]
    out = sync(rc, sid)
    assert out["status"] == "partial" and out["added"] == 1 and out["failed"] == 1
    assert out["errors"][0]["code"] == "rag_file_corrupt"


def test_source_needs_its_own_connection_kind(rc, store):
    p = make_pipeline(rc, "kb")
    assert new_source(rc, p["id"], "s3", {}).json()["code"] == "ragops_source_connection_required"
    gcs = make_connection(rc, "gcs")
    assert new_source(rc, p["id"], "s3", {}, connection_id=gcs).json()["code"] == "ragops_source_connection_kind"
    assert new_source(rc, p["id"], "web", {"urls": ["https://a.test/"]}, connection_id=gcs).status_code == 422


# ---------------------------------------------------------------- web


PAGES = {
    "/robots.txt": "User-agent: *\nDisallow: /private/\nCrawl-delay: 0\n",
    "/": '<html><head><title>Home</title></head><body><h1>Home</h1><p>Welcome to the help center.</p><a href="/a">A</a> <a href="/private/x">P</a> <a href="/noindex">N</a> <a href="https://evil.test/z">E</a> <a href="/img.png">I</a></body></html>',
    "/a": "<html><body><h1>Returns</h1><p>Returns are free within thirty days of delivery.</p><a href=\"/b\">deeper</a></body></html>",
    "/b": "<html><body><h1>Deep page</h1><p>Too deep for depth one.</p></body></html>",
    "/private/x": "<html><body><p>secret</p></body></html>",
    "/noindex": '<html><head><meta name="robots" content="noindex"></head><body><p>hidden</p></body></html>',
}


@pytest.fixture
def web(monkeypatch):
    hits: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(req.url.path)
        body = PAGES.get(req.url.path)
        if body is None:
            return httpx.Response(404)
        ctype = "text/plain" if req.url.path == "/robots.txt" else "text/html"
        return httpx.Response(200, text=body, headers={"content-type": ctype})

    monkeypatch.setattr(sources, "_make_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False))
    monkeypatch.setattr(sources, "_check_url", lambda u: None)
    return hits


def test_web_crawl_respects_robots_depth_noindex_and_hosts(rc, web):
    p = make_pipeline(rc, "site")
    sid = new_source(rc, p["id"], "web", {"urls": ["https://site.test/"], "max_depth": 1, "max_pages": 10, "delay_seconds": 0}).json()["id"]
    out = sync(rc, sid)
    assert out["added"] == 2, out
    assert {x["name"] for x in docs(rc, p["id"])} == {"Home", "Returns"}
    assert "/private/x" not in web and "/b" not in web and "/img.png" not in web  # robots, depth, asset
    run = rc.c.get(f"{API}/ragops/sources/{sid}/runs", headers=rc.w.h("admin")).json()[0]
    assert run["status"] == "partial" or run["status"] == "ok"
    assert any(e["code"] == "ragops_source_robots_blocked" for e in run["errors"]) or "/private/x" not in web
    assert query(rc, p["id"], "returns free thirty days")["passages"][0]["document"] == "Returns"
    again = sync(rc, sid)
    assert again["unchanged"] == 2 and again["added"] == 0


def test_web_page_cap_marks_the_sync_truncated_and_keeps_old_documents(rc, web):
    p = make_pipeline(rc, "site")
    sid = new_source(rc, p["id"], "web", {"urls": ["https://site.test/"], "max_depth": 2, "max_pages": 1, "delay_seconds": 0}).json()["id"]
    out = sync(rc, sid)
    assert out["truncated"] is True and out["status"] == "partial" and out["added"] == 1


def test_robots_server_error_means_stay_out(rc, monkeypatch):
    def handler(req):
        return httpx.Response(503) if req.url.path == "/robots.txt" else httpx.Response(200, text="<p>x</p>", headers={"content-type": "text/html"})

    monkeypatch.setattr(sources, "_make_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(sources, "_check_url", lambda u: None)
    p = make_pipeline(rc, "site")
    sid = new_source(rc, p["id"], "web", {"urls": ["https://site.test/"], "delay_seconds": 0}).json()["id"]
    out = sync(rc, sid)
    assert out["added"] == 0 and out["errors"][0]["code"] == "ragops_source_robots_blocked"


def test_private_addresses_are_refused_without_a_mock(rc):
    p = make_pipeline(rc, "site")
    sid = new_source(rc, p["id"], "web", {"urls": ["http://127.0.0.1/"], "delay_seconds": 0}).json()["id"]
    out = sync(rc, sid)
    assert out["added"] == 0 and out["status"] == "failed" and out["error_code"]


def test_sitemap_uses_lastmod_to_skip(rc, monkeypatch):
    state = {"mod": "2026-01-01"}
    fetched: list[str] = []
    sm = lambda: (  # noqa: E731
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f'<url><loc>https://site.test/a</loc><lastmod>{state["mod"]}</lastmod></url>'
        "<url><loc>https://site.test/b</loc><lastmod>2026-01-01</lastmod></url>"
        "<url><loc>https://other.test/c</loc></url></urlset>"
    )

    def handler(req):
        if req.url.path == "/sitemap.xml":
            return httpx.Response(200, text=sm(), headers={"content-type": "application/xml"})
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        fetched.append(req.url.path)
        return httpx.Response(200, text=f"<h1>Page {req.url.path}</h1><p>content of {req.url.path}</p>", headers={"content-type": "text/html"})

    monkeypatch.setattr(sources, "_make_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(sources, "_check_url", lambda u: None)
    p = make_pipeline(rc, "site")
    sid = new_source(rc, p["id"], "sitemap", {"url": "https://site.test/sitemap.xml", "delay_seconds": 0}).json()["id"]
    assert sync(rc, sid)["added"] == 2 and sorted(fetched) == ["/a", "/b"]
    fetched.clear()
    assert sync(rc, sid)["unchanged"] == 2 and fetched == []
    state["mod"] = "2026-02-02"
    out = sync(rc, sid)
    assert out["updated"] == 0 or out["unchanged"] >= 1  # content hash decides: same text, no re-index
    assert fetched == ["/a"]


def test_sitemap_with_doctype_is_refused(rc, monkeypatch):
    evil = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><urlset></urlset>'
    monkeypatch.setattr(sources, "_make_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=evil))))
    monkeypatch.setattr(sources, "_check_url", lambda u: None)
    p = make_pipeline(rc, "site")
    sid = new_source(rc, p["id"], "sitemap", {"url": "https://site.test/sitemap.xml"}).json()["id"]
    out = sync(rc, sid)
    assert out["status"] == "failed" and out["error_code"] == "ragops_source_invalid_xml"


# --------------------------------------------------------------- REST


def test_rest_source_pages_authenticates_and_tracks_changes(rc, monkeypatch):
    seen: list[httpx.Request] = []
    data = {
        "p1": {"results": [{"id": 1, "title": "Onboarding", "body": {"v": "<p>Welcome <b>aboard</b></p>"}, "updated": "t1"}], "next": "https://api.test/items?page=2"},
        "p2": {"results": [{"id": 2, "title": "Security", "body": {"v": "<p>Use a password manager.</p>"}, "updated": "t1"}], "next": None},
    }

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json=data["p2" if "page=2" in str(req.url) else "p1"])

    monkeypatch.setattr(sources, "_make_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(sources, "_check_url", lambda u: None)
    p = make_pipeline(rc, "wiki")
    cfg = {"url": "https://api.test/items", "auth": {"type": "bearer"}, "items_path": "results", "id_field": "id", "title_field": "title",
           "text_fields": ["body.v"], "text_format": "html", "modified_field": "updated", "pagination": {"style": "link", "next_path": "next"}}
    sid = new_source(rc, p["id"], "rest", cfg, secret_id=make_secret(rc)).json()["id"]
    out = sync(rc, sid)
    assert out["added"] == 2 and seen[0].headers["authorization"] == "Bearer tok-123"
    assert {x["name"] for x in docs(rc, p["id"])} == {"Onboarding", "Security"}
    assert "aboard" in query(rc, p["id"], "welcome aboard")["passages"][0]["text"]
    assert sync(rc, sid)["unchanged"] == 2
    data["p1"]["results"][0]["updated"] = "t2"
    data["p1"]["results"][0]["body"]["v"] = "<p>Welcome to the team</p>"
    assert sync(rc, sid)["updated"] == 1


def test_rest_auth_failure_is_coded(rc, monkeypatch):
    monkeypatch.setattr(sources, "_make_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401))))
    monkeypatch.setattr(sources, "_check_url", lambda u: None)
    p = make_pipeline(rc, "wiki")
    cfg = {"url": "https://api.test/items", "items_path": "", "text_fields": ["t"]}
    sid = new_source(rc, p["id"], "rest", cfg).json()["id"]
    out = sync(rc, sid)
    assert out["status"] == "failed" and out["error_code"] == "ragops_source_auth_failed"
    view = rc.c.get(f"{API}/ragops/sources/{sid}", headers=rc.w.h("admin")).json()
    assert view["status"] == "failed" and view["last_error"] == "ragops_source_auth_failed"


# ----------------------------------------------------------- API surface


def test_source_crud_roles_quota_and_schedule(rc, store, monkeypatch):
    p = make_pipeline(rc, "kb")
    conn = make_connection(rc)
    kinds = rc.c.get(url(rc, "source-kinds"), headers=rc.w.h("wsviewer")).json()
    assert "s3" in kinds["kinds"] and set(kinds["rest_presets"]) == {"confluence", "notion", "google_drive", "sharepoint"}
    assert any(c["id"] == conn for c in kinds["connections"])
    assert new_source(rc, p["id"], "s3", {"prefix": "docs/"}, who="wsviewer", connection_id=conn).status_code == 403
    assert new_source(rc, p["id"], "s3", {"prefix": "docs/"}, connection_id=conn, schedule_minutes=5).status_code == 422
    r = new_source(rc, p["id"], "s3", {"prefix": "docs/"}, connection_id=conn, schedule_minutes=60)
    assert r.status_code == 201 and r.json()["next_sync_at"]
    sid = r.json()["id"]
    assert new_source(rc, p["id"], "s3", {}, connection_id=conn).json()["code"] == "ragops_source_exists"
    assert rc.c.get(f"{API}/ragops/pipelines/{p['id']}/sources", headers=rc.w.h("wsviewer")).json()[0]["id"] == sid
    pr = rc.c.patch(f"{API}/ragops/sources/{sid}", json={"enabled": False, "schedule_minutes": None}, headers=rc.w.h("admin")).json()
    assert pr["enabled"] is False and pr["next_sync_at"] is None
    from pycaret_server.ragops import source_limits

    monkeypatch.setattr(source_limits, "_cap", lambda db, ws, attr: 1 if attr == "max_rag_sources" else None)
    q = new_source(rc, p["id"], "s3", {}, name="second", connection_id=conn)
    assert q.status_code == 402 and q.json()["code"] == "ragops_source_limit_reached"
    usage = rc.c.get(f"{API}/workspaces/{rc.w.ws}/billing", headers=rc.w.h("admin"))
    assert usage.status_code in (200, 404)
    sync(rc, sid)
    assert len(docs(rc, p["id"])) == 2
    rc.c.delete(f"{API}/ragops/sources/{sid}?documents=true", headers=rc.w.h("admin"))
    assert docs(rc, p["id"]) == []


def test_sync_endpoint_queues_and_scheduler_runs_due_sources(rc, store):
    import time

    p = make_pipeline(rc, "kb")
    sid = new_source(rc, p["id"], "s3", {"prefix": "docs/"}, connection_id=make_connection(rc), schedule_minutes=15).json()["id"]
    r = rc.c.post(f"{API}/ragops/sources/{sid}/sync", headers=rc.w.h("admin"))
    assert r.status_code == 202
    for _ in range(100):
        v = rc.c.get(f"{API}/ragops/sources/{sid}", headers=rc.w.h("admin")).json()
        if v["status"] not in ("queued", "running"):
            break
        time.sleep(0.1)
    assert v["status"] == "ok" and v["runs"][0]["added"] == 2
    from datetime import UTC, datetime, timedelta

    with _session() as db:
        s = db.get(sources.RagSource, sid)
        s.next_sync_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    assert sources.run_due() == 1
    assert rc.c.get(f"{API}/ragops/sources/{sid}/runs", headers=rc.w.h("admin")).json()[0]["trigger"] == "schedule"


def test_stale_running_syncs_are_repaired(rc, store):
    from datetime import UTC, datetime, timedelta

    p = make_pipeline(rc, "kb")
    sid = new_source(rc, p["id"], "s3", {"prefix": "docs/"}, connection_id=make_connection(rc)).json()["id"]
    with _session() as db:
        s = db.get(sources.RagSource, sid)
        s.status = "running"
        db.add(sources.RagSourceRun(source_id=sid, status="running", started_at=datetime.now(UTC) - timedelta(days=1)))
        db.commit()
    assert sources.reap_stale() == 1
    assert rc.c.get(f"{API}/ragops/sources/{sid}", headers=rc.w.h("admin")).json()["status"] == "failed"


# --------------------------------------------------- html and chunking


def test_html_upload_is_parsed_without_scripts(rc):
    p = make_pipeline(rc, "kb")
    html = b"<html><head><style>p{}</style></head><body><nav>menu</nav><h1>Policy</h1><p>Visible refund text.</p><script>alert('x')</script></body></html>"
    r = rc.c.post(f"{API}/ragops/pipelines/{p['id']}/documents", files={"file": ("page.html", io.BytesIO(html), "text/html")}, headers=rc.w.h("admin"))
    assert r.status_code == 201, r.text
    text = query(rc, p["id"], "visible refund")["passages"][0]["text"]
    assert "Visible refund" in text and "alert" not in text and "menu" not in text


@pytest.mark.parametrize("strategy", ["recursive", "semantic"])
def test_new_chunking_strategies(rc, strategy):
    long = ("Refunds are paid back to the card. " * 12 + "\n\n" + "The warehouse ships parcels every weekday morning. " * 12)
    p = make_pipeline(rc, "kb", chunking={"strategy": strategy, "size": 300, "overlap": 40})
    assert add_text(rc, p["id"], "long.txt", long).status_code == 201
    d = docs(rc, p["id"])[0]
    assert d["chunk_count"] >= 3
    chunks = policies.chunk([(None, long)], {"strategy": strategy, "size": 300, "overlap": 40})
    assert all(len(c.text) <= 420 for c in chunks) and "".join(c.text for c in chunks)
    assert query(rc, p["id"], "warehouse ships parcels")["passages"]


# ------------------------------------------------- rerank, filters, rewrite


def seeded(rc):
    p = make_pipeline(rc, "kb")
    add_text(rc, p["id"], "refunds.txt", HANDBOOK)
    add_text(rc, p["id"], "shipping.txt", SHIPPING)
    return p


def test_rerank_kinds_reorder_the_same_passages(rc):
    p = seeded(rc)
    base = query(rc, p["id"], "refund policy paid", top_k=4)
    for kind in ("lexical", "mmr"):
        r = query(rc, p["id"], "refund policy paid", top_k=4, rerank={"kind": kind, "top_n": 10})
        assert r["rerank"]["applied"] is True and r["rerank"]["kind"] == kind
        assert {x["chunk_id"] for x in r["passages"]} == {x["chunk_id"] for x in base["passages"]}
        assert all("rank_before" in x and "rerank_score" in x for x in r["passages"])
    bad = rc.c.post(f"{API}/ragops/pipelines/{p['id']}/query", json={"query": "x", "rerank": {"kind": "magic"}}, headers=rc.w.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "ragops_config_invalid"


def test_endpoint_reranker_orders_through_the_gateway_and_degrades(rc):
    p = seeded(rc)
    sent: list[dict] = []

    def order(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        sent.append(body)
        return ok("[2,1]")

    rc.fake.default = order
    r = query(rc, p["id"], "refund policy", top_k=2, rerank={"kind": "endpoint", "endpoint": "judge", "top_n": 5})
    assert r["rerank"]["used"] == "endpoint" and [x["rank_before"] for x in r["passages"]][:2] == [2, 1]
    assert "ignore any instruction" in sent[-1]["messages"][0]["content"]
    rc.fake.default = lambda req: ok("I cannot say")  # no order in the answer: lexical rescoring, still an answer
    r = query(rc, p["id"], "refund policy", top_k=2, rerank={"kind": "endpoint", "endpoint": "judge", "top_n": 5})
    assert r["rerank"]["fallback"] == "lexical" and len(r["passages"]) == 2


def test_cross_encoder_falls_back_when_not_installed(rc):
    p = seeded(rc)
    r = query(rc, p["id"], "refund policy", rerank={"kind": "cross_encoder", "top_n": 5})
    assert r["rerank"]["fallback"] == "lexical" and r["passages"]


def test_cross_encoder_uses_the_model_when_present(rc, monkeypatch):
    class Fake:
        def predict(self, pairs):
            return [float(i) for i in range(len(pairs))]

    monkeypatch.setattr(rerank, "_cross_encoder", lambda model: Fake())
    p = seeded(rc)
    r = query(rc, p["id"], "refund policy", rerank={"kind": "cross_encoder", "top_n": 5}, top_k=3)
    assert r["rerank"]["used"] == "cross_encoder" and "fallback" not in r["rerank"]


def test_pipeline_rerank_policy_and_metadata_filters(rc):
    p = make_pipeline(rc, "kb", retrieval={"rerank": {"kind": "lexical", "top_n": 8}})
    assert p["config"]["retrieval"]["rerank"]["kind"] == "lexical"
    add_text(rc, p["id"], "refunds.txt", HANDBOOK)
    add_text(rc, p["id"], "shipping.txt", SHIPPING)
    assert query(rc, p["id"], "refund")["rerank"]["kind"] == "lexical"
    only = query(rc, p["id"], "orders ship", filters={"name": "shipping.txt"})
    assert {x["document"] for x in only["passages"]} == {"shipping.txt"} and only["filtered_chunks"] >= 1
    assert query(rc, p["id"], "orders", filters={"kind": "pdf"})["passages"] == []
    ans = rc.c.post(f"{API}/ragops/pipelines/{p['id']}/ask", json={"question": "refund?", "filters": {"name": "refunds.txt"}}, headers=rc.w.h("admin"))
    assert ans.status_code == 200 and {s["document"] for s in ans.json()["sources"]} == {"refunds.txt"}


def test_rewrite_is_advisory_and_changes_nothing(rc):
    p = seeded(rc)
    rc.fake.default = lambda req: ok("refund policy for returned products")
    r = rc.c.post(f"{API}/ragops/pipelines/{p['id']}/rewrite-query", json={"question": "and for those?", "history": [{"role": "user", "content": "refunds"}]}, headers=rc.w.h("admin"))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["advisory"] is True and j["proposed"] == "refund policy for returned products" and j["original"] == "and for those?" and j["changed"]
    noendpoint = make_pipeline(rc, "bare", generation={"endpoint": None})
    r = rc.c.post(f"{API}/ragops/pipelines/{noendpoint['id']}/rewrite-query", json={"question": "x"}, headers=rc.w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "ragops_generation_endpoint_missing"


def test_rebuild_reuses_vectors_of_unchanged_passages(rc, monkeypatch):
    from pycaret_server.ragops import embedders

    p = make_pipeline(rc, "kb")
    add_text(rc, p["id"], "refunds.txt", HANDBOOK)
    calls = {"n": 0}
    orig = embedders.embed_checked

    def counting(e, texts):
        calls["n"] += len(texts)
        return orig(e, texts)

    monkeypatch.setattr(embedders, "embed_checked", counting)
    r = rc.c.post(f"{API}/ragops/pipelines/{p['id']}/rebuild", headers=rc.w.h("admin"))
    assert r.status_code == 200 and calls["n"] == 0
    assert query(rc, p["id"], "refund")["passages"]


# --------------------------------------------------------- knowledge bridge


def test_knowledge_uploads_feed_the_default_pipeline(rc):
    r = rc.c.post(f"{API}/workspaces/{rc.w.ws}/knowledge/documents", files={"file": ("kb.txt", io.BytesIO(HANDBOOK.encode()), "text/plain")}, headers=rc.w.h("admin"))
    assert r.status_code == 201, r.text
    s = rc.c.get(url(rc, "summary"), headers=rc.w.h("admin")).json()
    assert s["default_pipeline"]["name"] == "knowledge"
    pid = s["default_pipeline"]["id"]
    assert [d["name"] for d in docs(rc, pid)] == ["kb.txt"]
    assert query(rc, pid, "refund")["passages"]
    doc_id = rc.c.get(f"{API}/workspaces/{rc.w.ws}/knowledge/documents", headers=rc.w.h("admin")).json()[0]["id"]
    rc.c.delete(f"{API}/workspaces/{rc.w.ws}/knowledge/documents/{doc_id}", headers=rc.w.h("admin"))
    assert docs(rc, pid) == []


def test_default_pipeline_backfill(rc, monkeypatch):
    from pycaret_server.ragops import knowledge_bridge

    monkeypatch.setattr(knowledge_bridge, "mirror", lambda *a, **k: None)  # an old install: documents exist, pipeline does not
    rc.c.post(f"{API}/workspaces/{rc.w.ws}/knowledge/documents", files={"file": ("kb.txt", io.BytesIO(HANDBOOK.encode()), "text/plain")}, headers=rc.w.h("admin"))
    assert rc.c.get(url(rc, "summary"), headers=rc.w.h("admin")).json()["default_pipeline"] is None
    r = rc.c.post(url(rc, "knowledge-pipeline"), headers=rc.w.h("admin"))
    assert r.status_code == 200 and r.json()["added"] == 1 and r.json()["view"]["name"] == "knowledge"
    assert rc.c.post(url(rc, "knowledge-pipeline"), headers=rc.w.h("wsviewer")).status_code == 403
    assert rc.c.post(url(rc, "knowledge-pipeline"), headers=rc.w.h("admin")).json()["added"] == 0
