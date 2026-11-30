"""Data import without a file: URL, sample gallery and synthetic copy (API level)."""

from __future__ import annotations

import io
import socket
from collections.abc import Generator

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from pycaret_server.datasources import url_fetch
from pycaret_server.security import egress

PUBLIC = "93.184.216.34"
CSV = b"a,b,c\n1,x,0.5\n2,y,1.5\n3,z,2.5\n4,x,3.5\n"


def R(status: int = 200, content=b"", headers=None) -> httpx.Response:
    """A response whose body is *streamed* (a bytes body is read at construction, which
    would make ``iter_raw`` raise ``StreamConsumed``; real network responses stream)."""
    h = dict(headers or {})
    if isinstance(content, bytes):
        h.setdefault("content-length", str(len(content)))
        content = iter([content]) if content else iter(())
    return httpx.Response(status, headers=h, content=content)


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.delenv("PYCARET_ALLOW_PRIVATE_EGRESS", raising=False)

    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    def fake(host, port=0, *a, **k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, port))]

    monkeypatch.setattr(egress, "_getaddrinfo", fake)


def serve(monkeypatch, handler):
    monkeypatch.setattr(
        url_fetch,
        "_make_client",
        lambda timeout: httpx.Client(
            transport=httpx.MockTransport(handler), timeout=timeout, follow_redirects=False
        ),
    )


def ok(body: bytes, ctype: str = "text/csv"):
    return lambda req: R(200, content=body, headers={"content-type": ctype})


@pytest.fixture
def env(client):
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    return client, headers, ws


def from_url(env, url="https://data.example.com/orders.csv", **body):
    client, headers, ws = env
    return client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-url",
        json={"url": url, **body},
        headers=headers,
    )


def n_sources(env) -> int:
    client, headers, ws = env
    return len(client.get(f"/api/v1/workspaces/{ws}/data-sources", headers=headers).json())


# ------------------------------------------------------------------ from URL


def test_import_csv_from_url_is_a_normal_data_source(env, monkeypatch):
    serve(monkeypatch, ok(CSV))
    r = from_url(env, "https://data.example.com/orders.csv?token=SECRET123#frag", name="orders")
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["kind"] == "csv_upload" and ds["name"] == "orders"
    cfg = ds["config"]
    assert cfg["rows"] == 4 and cfg["columns"] == ["a", "b", "c"]
    assert cfg["source"] == "url" and cfg["source_format"] == "csv"
    assert cfg["source_url"] == "https://data.example.com/orders.csv"  # no query, no secrets
    assert "SECRET123" not in r.text
    client, headers, _ = env
    prof = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers)
    assert prof.status_code == 200 and prof.json()["shape"] == {"rows": 4, "cols": 3}


def test_name_defaults_to_the_file_name_and_stays_unique(env, monkeypatch):
    serve(monkeypatch, ok(CSV))
    first = from_url(env).json()
    second = from_url(env).json()
    assert first["name"] == "orders.csv" and second["name"] == "orders.csv 2"


def test_explicit_name_that_exists_is_a_conflict(env, monkeypatch):
    serve(monkeypatch, ok(CSV))
    assert from_url(env, name="dup").status_code == 201
    r = from_url(env, name="dup")
    assert r.status_code == 409 and r.json()["code"] == "data_source_name_already_exists"


def test_tsv_json_parquet_and_excel_links(env, monkeypatch):
    serve(monkeypatch, ok(b"a\tb\n1\t2\n3\t4\n"))
    r = from_url(env, "https://data.example.com/x.tsv")
    assert r.json()["config"]["columns"] == ["a", "b"] and r.json()["config"]["rows"] == 2

    serve(monkeypatch, ok(b'[{"a": 1, "b": "u"}, {"a": 2, "b": "v"}]', "application/json"))
    r = from_url(env, "https://api.example.com/records")
    assert r.status_code == 201, r.text
    assert r.json()["config"]["source_format"] == "json" and r.json()["config"]["rows"] == 2

    pytest.importorskip("pyarrow")
    buf = io.BytesIO()
    pd.DataFrame({"a": [1, 2, 3], "b": list("xyz")}).to_parquet(buf)
    serve(monkeypatch, ok(buf.getvalue(), "application/octet-stream"))
    r = from_url(env, "https://data.example.com/t.parquet")
    assert r.status_code == 201, r.text
    assert r.json()["config"]["source_format"] == "parquet" and r.json()["config"]["rows"] == 3

    pytest.importorskip("openpyxl")
    buf = io.BytesIO()
    pd.DataFrame({"c": [9, 8]}).to_excel(buf, index=False)
    serve(monkeypatch, ok(buf.getvalue(), "application/octet-stream"))
    r = from_url(env, "https://data.example.com/book.xlsx")
    assert r.status_code == 201, r.text
    assert r.json()["config"]["source_format"] == "excel" and r.json()["config"]["columns"] == ["c"]


def test_github_blob_and_google_sheet_links_fetch_the_file_link(env, monkeypatch):
    urls: list[str] = []

    def handler(req):
        urls.append(str(req.url))
        return R(200, content=CSV, headers={"content-type": "text/plain"})

    serve(monkeypatch, handler)
    assert from_url(env, "https://github.com/o/r/blob/main/d/x.csv").status_code == 201
    assert from_url(
        env, "https://docs.google.com/spreadsheets/d/e/2PACX-k/pubhtml?gid=0&single=true"
    ).status_code == 201
    assert urls[0] == "https://raw.githubusercontent.com/o/r/main/d/x.csv"
    assert urls[1].startswith("https://docs.google.com/spreadsheets/d/e/2PACX-k/pub?")
    assert "output=csv" in urls[1]


@pytest.mark.parametrize(
    "url,code,http",
    [
        ("http://127.0.0.1/a.csv", "url_unreachable", 422),
        ("http://169.254.169.254/latest/meta-data/", "url_unreachable", 422),
        ("http://10.0.0.8:80/a.csv", "url_unreachable", 422),
        ("http://localhost/a.csv", "url_unreachable", 422),
        ("http://user:pw@data.example.com/a.csv", "url_has_credentials", 422),
        ("https://data.example.com:8443/a.csv", "url_port_not_allowed", 422),
        ("ftp://data.example.com/a.csv", "url_invalid", 422),
        ("file:///etc/passwd", "url_invalid", 422),
    ],
)
def test_blocked_urls_are_coded_and_create_nothing(env, monkeypatch, url, code, http):
    called = []
    serve(monkeypatch, lambda req: called.append(req) or R(200, content=CSV))
    r = from_url(env, url)
    assert r.status_code == http and r.json()["code"] == code, r.text
    assert r.json()["detail"]
    assert called == [] and n_sources(env) == 0


def test_redirect_to_the_metadata_service_is_blocked(env, monkeypatch):
    serve(
        monkeypatch,
        lambda req: httpx.Response(302, headers={"location": "http://169.254.169.254/latest/"}),
    )
    r = from_url(env)
    assert r.status_code == 422 and r.json()["code"] == "url_unreachable"
    assert n_sources(env) == 0


def test_too_big_wrong_type_and_http_errors(env, monkeypatch):
    monkeypatch.setenv("PYCARET_URL_IMPORT_MAX_BYTES", "2048")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    serve(monkeypatch, ok(b"a,b\n" + b"1,2\n" * 5000))
    r = from_url(env)
    assert r.status_code == 413 and r.json()["code"] == "url_too_large"
    assert r.json()["params"] == {"cap_mb": 1} or "cap_mb" in r.json()["params"]

    serve(monkeypatch, ok(b"<html><body>log in</body></html>", "text/html"))
    r = from_url(env)
    assert r.status_code == 422 and r.json()["code"] == "url_not_data"

    serve(monkeypatch, lambda req: httpx.Response(404, content=b"no"))
    r = from_url(env)
    assert r.status_code == 422 and r.json()["code"] == "url_http_status"
    assert r.json()["params"] == {"http_status": 404}
    assert n_sources(env) == 0


def test_timeout_and_unreachable_status_codes(env, monkeypatch):
    def slow(req):
        raise httpx.ReadTimeout("t", request=req)

    serve(monkeypatch, slow)
    r = from_url(env)
    assert r.status_code == 504 and r.json()["code"] == "url_timeout"

    def down(req):
        raise httpx.ConnectError("x", request=req)

    serve(monkeypatch, down)
    r = from_url(env)
    assert r.status_code == 422 and r.json()["code"] == "url_unreachable"


def test_the_upload_limits_apply_to_urls_too(env, monkeypatch):
    monkeypatch.setenv("PYCARET_UPLOAD_MAX_ROWS", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    serve(monkeypatch, ok(CSV))
    r = from_url(env)
    assert r.status_code == 413 and n_sources(env) == 0


def test_a_broken_csv_is_a_coded_422_like_an_upload(env, monkeypatch):
    serve(monkeypatch, ok(b"a,b\n1,2\n3,4,5,6\n"))
    r = from_url(env)
    assert r.status_code == 422 and r.json()["code"].startswith(("csv_", "file_"))
    assert n_sources(env) == 0


def test_rate_limits_per_user_and_per_workspace(env, monkeypatch):
    monkeypatch.setenv("PYCARET_RATE_LIMIT_URL_IMPORT_USER", "3")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    serve(monkeypatch, ok(CSV))
    codes = [from_url(env, name=f"n{i}").status_code for i in range(5)]
    assert codes == [201, 201, 201, 429, 429]
    r = from_url(env)
    assert r.json()["code"] == "too_many_requests_try_again_later"
    assert "retry-after" in {k.lower() for k in r.headers}


def test_workspace_rate_limit(env, monkeypatch):
    monkeypatch.setenv("PYCARET_RATE_LIMIT_URL_IMPORT_WORKSPACE", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    serve(monkeypatch, ok(CSV))
    assert [from_url(env, name=f"w{i}").status_code for i in range(3)] == [201, 201, 429]


def test_failed_attempts_count_against_the_limit(env, monkeypatch):
    monkeypatch.setenv("PYCARET_RATE_LIMIT_URL_IMPORT_USER", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    serve(monkeypatch, ok(CSV))
    assert from_url(env, "http://127.0.0.1/x").status_code == 422
    assert from_url(env, "http://127.0.0.1/y").status_code == 422
    assert from_url(env, "http://127.0.0.1/z").status_code == 429


def test_disabled_by_the_operator(env, monkeypatch):
    monkeypatch.setenv("PYCARET_URL_IMPORT_ENABLED", "false")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    serve(monkeypatch, ok(CSV))
    r = from_url(env)
    assert r.status_code == 403 and r.json()["code"] == "url_import_disabled"


def test_needs_sign_in(env):
    client, _, ws = env
    r = client.post(f"/api/v1/workspaces/{ws}/data-sources/from-url", json={"url": "https://x.io/a.csv"})
    assert r.status_code == 401


def test_demo_accounts_are_blocked_from_url_import():
    from pycaret_server import demo

    assert demo.route_restriction("POST", "/api/v1/workspaces/{workspace_id}/data-sources/from-url")
    assert not demo.route_restriction(
        "POST", "/api/v1/workspaces/{workspace_id}/data-sources/from-gallery"
    )


# ------------------------------------------------------------------- gallery


def test_gallery_lists_the_curated_datasets(env):
    client, headers, _ = env
    assert client.get("/api/v1/dataset-gallery").status_code == 401
    body = client.get("/api/v1/dataset-gallery", headers=headers).json()
    items = body["datasets"]
    assert len(items) >= 20
    assert {i["task"] for i in items} == {
        "classification",
        "regression",
        "time_series",
        "anomaly",
        "clustering",
        "text",
    }
    first = items[0]
    for key in ("id", "title", "description", "rows", "columns", "target", "licence", "source"):
        assert key in first
    assert set(first["title"]) == {"en", "es"}


def test_create_from_gallery_gives_a_data_source_and_suggestions(env):
    client, headers, ws = env
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-gallery",
        json={"sample_id": "churn_sim"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["kind"] == "csv_upload" and ds["name"] == "Customer churn (simulated)"
    assert ds["suggested_task"] == "classification" and ds["suggested_target"] == "churned"
    cfg = ds["config"]
    assert cfg["rows"] == 1500 and "churned" in cfg["columns"]
    assert cfg["source"] == "gallery" and cfg["licence"] == "CC0-1.0"
    prof = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers)
    assert prof.status_code == 200 and prof.json()["shape"]["rows"] == 1500
    # Same sample twice: the second gets a free name instead of a conflict.
    again = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-gallery",
        json={"sample_id": "churn_sim"},
        headers=headers,
    )
    assert again.status_code == 201 and again.json()["name"] == "Customer churn (simulated) 2"


def test_gallery_clustering_has_no_target_and_time_series_has_dates(env):
    client, headers, ws = env
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-gallery",
        json={"sample_id": "customer_segments_sim", "name": "segments"},
        headers=headers,
    )
    assert r.status_code == 201 and r.json()["suggested_target"] is None
    r2 = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-gallery",
        json={"sample_id": "sunspots"},
        headers=headers,
    )
    assert r2.status_code == 201 and r2.json()["config"]["columns"] == ["date", "sunspots"]


def test_text_samples_suggest_a_classification_pipeline(env):
    r = _gallery(env, "support_tickets_sim")
    assert r["suggested_task"] == "classification" and r["suggested_target"] == "category"
    assert r["config"]["columns"] == ["text", "category"]


def test_gallery_errors_are_coded(env):
    client, headers, ws = env
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-gallery",
        json={"sample_id": "nope"},
        headers=headers,
    )
    assert r.status_code == 404 and r.json()["code"] == "gallery_dataset_not_found"
    ok_ = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-gallery",
        json={"sample_id": "two_moons", "name": "moons"},
        headers=headers,
    )
    assert ok_.status_code == 201
    dup = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-gallery",
        json={"sample_id": "two_moons", "name": "moons"},
        headers=headers,
    )
    assert dup.status_code == 409


# ----------------------------------------------------------------- synthetic


def _gallery(env, sample_id="churn_sim", name=None):
    client, headers, ws = env
    body = {"sample_id": sample_id, **({"name": name} if name else {})}
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-gallery", json=body, headers=headers
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_synthetic_copy_is_labelled_and_linked(env):
    client, headers, _ = env
    src = _gallery(env)
    r = client.post(
        f"/api/v1/data-sources/{src['id']}/synthetic",
        json={"rows": 400, "seed": 3},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["name"] == "Customer churn (simulated) (synthetic)"
    cfg = ds["config"]
    assert cfg["rows"] == 400 and cfg["columns"] == src["config"]["columns"]
    assert cfg["source"] == "synthetic" and cfg["synthetic"]["source_data_source_id"] == src["id"]
    assert cfg["synthetic"]["seed"] == 3 and cfg["synthetic"]["columns"]["churned"] == "category"
    assert "synthetic" in ds["description"].lower()
    prof = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers)
    assert prof.status_code == 200 and prof.json()["shape"] == {"rows": 400, "cols": 6}


def test_synthetic_default_rows_and_custom_name_is_still_labelled(env):
    client, headers, _ = env
    src = _gallery(env, "two_moons")
    r = client.post(
        f"/api/v1/data-sources/{src['id']}/synthetic", json={"name": "playground"}, headers=headers
    )
    assert r.status_code == 201
    assert r.json()["name"] == "playground (synthetic)" and r.json()["config"]["rows"] == 1000
    again = client.post(f"/api/v1/data-sources/{src['id']}/synthetic", json={}, headers=headers)
    assert again.json()["name"].endswith("(synthetic)")
    third = client.post(f"/api/v1/data-sources/{src['id']}/synthetic", json={}, headers=headers)
    assert third.json()["name"].endswith("(synthetic) 2") or third.status_code == 201


def test_synthetic_rows_cap_and_errors(env, monkeypatch):
    client, headers, ws = env
    src = _gallery(env, "two_moons")
    monkeypatch.setenv("PYCARET_SYNTHETIC_MAX_ROWS", "100")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.post(
        f"/api/v1/data-sources/{src['id']}/synthetic", json={"rows": 101}, headers=headers
    )
    assert r.status_code == 422 and r.json()["code"] == "synthetic_rows_over_cap"
    assert r.json()["params"] == {"cap": 100}
    assert (
        client.post(
            f"/api/v1/data-sources/{src['id']}/synthetic", json={"rows": 0}, headers=headers
        ).status_code
        == 422
    )
    assert (
        client.post("/api/v1/data-sources/nope/synthetic", json={}, headers=headers).status_code
        == 404
    )
    # default rows follow the cap
    d = client.post(f"/api/v1/data-sources/{src['id']}/synthetic", json={}, headers=headers)
    assert d.status_code == 201 and d.json()["config"]["rows"] == 100


def test_synthetic_needs_enough_source_rows(env):
    client, headers, ws = env
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        headers=headers,
        files={"file": ("tiny.csv", b"a,b\n1,2\n3,4\n", "text/csv")},
        data={"name": "tiny"},
    )
    assert r.status_code == 201, r.text
    s = client.post(f"/api/v1/data-sources/{r.json()['id']}/synthetic", json={}, headers=headers)
    assert s.status_code == 422 and s.json()["code"] == "synthetic_source_too_small"
    assert s.json()["params"] == {"min_rows": 10}


def test_synthetic_copy_hides_the_real_values(env):
    """The stored copy of an upload with identifiers contains none of them."""
    client, headers, ws = env
    rows = "\n".join(f"CUST-{1000 + i},user{i}@secretcorp.com,{20 + i % 40},{i * 1.5}" for i in range(60))
    csv = "customer_id,email,age,spend\n" + rows + "\n"
    up = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        headers=headers,
        files={"file": ("c.csv", csv.encode(), "text/csv")},
        data={"name": "customers"},
    )
    assert up.status_code == 201, up.text
    r = client.post(
        f"/api/v1/data-sources/{up.json()['id']}/synthetic", json={"rows": 80}, headers=headers
    )
    assert r.status_code == 201, r.text
    from pycaret_server.datasources.uploads import read_upload_bytes
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        blob = read_upload_bytes(r.json()["config"], workspace_id=ws, db=db)
    text = blob.decode()
    assert "secretcorp" not in text and "CUST-" not in text
    out = pd.read_csv(io.BytesIO(blob))
    assert out.shape == (80, 4) and list(out.columns) == ["customer_id", "email", "age", "spend"]


def test_new_routes_are_in_the_openapi_with_descriptions(env):
    client, _, _ = env
    spec = client.get("/openapi.json").json()["paths"]
    for path, method in (
        ("/api/v1/workspaces/{workspace_id}/data-sources/from-url", "post"),
        ("/api/v1/workspaces/{workspace_id}/data-sources/from-gallery", "post"),
        ("/api/v1/dataset-gallery", "get"),
        ("/api/v1/data-sources/{data_source_id}/synthetic", "post"),
    ):
        assert spec[path][method].get("description"), path


def test_no_data_source_rows_are_left_behind_by_failures(env, monkeypatch):
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    serve(monkeypatch, ok(b"<html>x</html>", "text/html"))
    from_url(env)
    with sess_mod.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(DataSource)) == 0


# ------------------------------------------------------------ review round


def test_the_plan_size_cap_stops_the_download(env, monkeypatch):
    from pycaret_server.api import data_import

    monkeypatch.setattr(data_import, "download_byte_cap", lambda db, ws: 2048)
    seen = {}

    def handler(req):
        seen["asked"] = True
        return R(200, content=b"a,b\n" + b"1,2\n" * 5000)

    serve(monkeypatch, handler)
    r = from_url(env)
    assert r.status_code == 413 and r.json()["code"] == "url_too_large"
    assert n_sources(env) == 0


def test_download_byte_cap_is_the_smaller_of_dataset_and_storage_limits(monkeypatch):
    from pycaret_server.billing import plans

    class Limits:
        max_dataset_bytes = 5_000_000
        max_storage_bytes = 8_000_000

    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("free", Limits()))
    monkeypatch.setattr(plans, "_stored_bytes", lambda db, ws: 6_000_000)
    assert plans.download_byte_cap(None, "w") == 2_000_000
    monkeypatch.setattr(plans, "_stored_bytes", lambda db, ws: 0)
    assert plans.download_byte_cap(None, "w") == 5_000_000
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("self_hosted", None))
    assert plans.download_byte_cap(None, "w") is None


def test_per_ip_limit_on_url_imports(env, monkeypatch):
    monkeypatch.setenv("PYCARET_RATE_LIMIT_URL_IMPORT_IP", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    serve(monkeypatch, ok(CSV))
    assert [from_url(env, name=f"ip{i}").status_code for i in range(3)] == [201, 201, 429]


def test_json_links_have_a_lower_size_cap(env, monkeypatch):
    monkeypatch.setenv("PYCARET_URL_IMPORT_MAX_JSON_BYTES", "1024")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    body = b"[" + b",".join(b'{"a": %d, "b": "xxxxxxxx"}' % i for i in range(200)) + b"]"
    assert len(body) > 1024
    serve(monkeypatch, ok(body, "application/json"))
    r = from_url(env)
    assert r.status_code == 413 and r.json()["code"] == "url_too_large"


def test_workbooks_and_parquet_use_the_lower_decoded_cap(env, monkeypatch):
    pytest.importorskip("openpyxl")
    monkeypatch.setenv("PYCARET_URL_IMPORT_MAX_DECOMPRESSED_BYTES", "2048")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    buf = io.BytesIO()
    pd.DataFrame({"a": range(2000), "b": ["row %d" % i for i in range(2000)]}).to_excel(buf, index=False)
    serve(monkeypatch, ok(buf.getvalue(), "application/octet-stream"))
    r = from_url(env)
    assert r.status_code == 413, r.text
    assert n_sources(env) == 0


def test_unreadable_file_message_is_generic_and_logs_the_detail(env, monkeypatch, caplog):
    from pycaret_server.api import data_sources

    def boom(path):
        raise RuntimeError("secret detail /tmp/pycaret-upload-xyz/leak.csv line 3: 'ssn=123'")

    monkeypatch.setattr(data_sources, "_csv_summary", boom)
    serve(monkeypatch, ok(CSV))
    with caplog.at_level("WARNING"):
        r = from_url(env)
    assert r.status_code == 422 and r.json()["code"] == "file_unreadable"
    assert "secret" not in r.text and "/tmp" not in r.text and "ssn" not in r.text
    assert "secret detail" in caplog.text


def test_synthetic_column_and_cell_caps(env, monkeypatch):
    client, headers, _ = env
    src = _gallery(env)  # 6 columns, 1500 rows
    monkeypatch.setenv("PYCARET_SYNTHETIC_MAX_COLUMNS", "3")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.post(f"/api/v1/data-sources/{src['id']}/synthetic", json={}, headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "synthetic_too_many_columns"
    assert r.json()["params"] == {"columns": 6, "cap": 3}
    monkeypatch.setenv("PYCARET_SYNTHETIC_MAX_COLUMNS", "500")
    monkeypatch.setenv("PYCARET_SYNTHETIC_MAX_CELLS", "1000")
    get_settings.cache_clear()
    r = client.post(
        f"/api/v1/data-sources/{src['id']}/synthetic", json={"rows": 400}, headers=headers
    )
    assert r.status_code == 422 and r.json()["code"] == "synthetic_too_many_cells"
    assert r.json()["params"] == {"cells": 2400, "cap": 1000}


def test_synthetic_time_budget(env, monkeypatch):
    client, headers, _ = env
    src = _gallery(env)
    monkeypatch.setenv("PYCARET_SYNTHETIC_TIME_BUDGET_SECONDS", "0.000001")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.post(
        f"/api/v1/data-sources/{src['id']}/synthetic", json={"rows": 100}, headers=headers
    )
    assert r.status_code == 422 and r.json()["code"] == "synthetic_time_exceeded"
