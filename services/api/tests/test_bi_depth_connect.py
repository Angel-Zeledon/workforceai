"""bi-depth: ask a semantic model in words, the Google Sheets source, freshness SLA alerts."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from test_ask_data_api import _enable_llm, _say, scripted  # noqa: F401
from test_dashboards import _world_with_metrics
from test_dashboards import client as _client_fixture
from test_dashboards_depth import _semantic_model
from test_security_datasources import _user

client = _client_fixture
API = "/api/v1"


# ------------------------------------------------------------------ ask a semantic model


def test_ask_schema_and_question_flow(client, scripted):
    h, ws, ds = _world_with_metrics(client)
    mid = _semantic_model(client, h, ws, ds)
    schema = client.get(f"{API}/workspaces/{ws}/semantic-models/{mid}/ask/schema", headers=h).json()
    assert schema["llm_available"] is False
    assert [m["key"] for m in schema["measures"]] == ["revenue"] and schema["entities"][0]["key"] == "orders"
    url = f"{API}/llm/workspaces/{ws}/semantic-models/{mid}/ask"
    assert client.post(url, headers=h, json={"question": "revenue by region"}).json()["code"] == "ask_llm_unavailable"
    _enable_llm(client, h, ws)
    p = scripted(
        [
            _say({"measures": ["revenue"], "dimensions": [{"entity": "orders", "column": "region"}]}),
            _say(None, "South leads with 666.5."),
        ]
    )
    r = client.post(url, headers=h, json={"question": "revenue by region"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["request"]["measures"] == ["revenue"] and body["summary"] == "South leads with 666.5."
    assert {row[0] for row in body["result"]["rows"]} == {"north", "south"} and body["error_code"] is None
    # the model saw names, never rows
    assert "revenue" in p.calls[0][1] and "423.5" not in p.calls[0][1] and "north" not in p.calls[0][1]
    assert client.get(f"{API}/workspaces/{ws}/semantic-models/{mid}/ask/schema", headers=h).json()["llm_available"] is True


def test_ask_retries_once_with_the_refusal_and_reports_unanswerable(client, scripted):
    h, ws, ds = _world_with_metrics(client)
    mid = _semantic_model(client, h, ws, ds)
    _enable_llm(client, h, ws)
    url = f"{API}/llm/workspaces/{ws}/semantic-models/{mid}/ask"
    p = scripted([_say({"measures": ["nope"]}), _say({"measures": ["revenue"]}), _say(None, "Total revenue is 1089.")])
    ok = client.post(url, headers=h, json={"question": "total"})
    assert ok.status_code == 200 and ok.json()["result"]["rows"][0][-1] == pytest.approx(1089.0)
    assert "rejected" in p.calls[1][1]
    scripted([_say({"measures": ["nope"]}), _say({"measures": ["nope"]})])
    bad = client.post(url, headers=h, json={"question": "total"})
    assert bad.status_code == 422 and bad.json()["code"] == "ask_llm_unusable"
    scripted([_say(None, "There is no weather in this model.")])
    un = client.post(url, headers=h, json={"question": "weather?"}).json()
    assert un["error_code"] == "ask_unanswerable" and un["request"] is None and "weather" in un["summary"]


def test_ask_is_for_writers_and_the_data_source_lists_its_models(client, scripted):
    h, ws, ds = _world_with_metrics(client)
    mid = _semantic_model(client, h, ws, ds)
    _enable_llm(client, h, ws)
    _vid, viewer = _user("viewer-ask@example.com", ws, role="viewer")
    url = f"{API}/llm/workspaces/{ws}/semantic-models/{mid}/ask"
    assert client.post(url, headers=viewer, json={"question": "x"}).status_code == 403
    assert client.get(f"{API}/workspaces/{ws}/semantic-models/{mid}/ask/schema", headers=viewer).status_code == 200
    schema = client.get(f"{API}/data-sources/{ds}/ask/schema", headers=h).json()
    assert schema["semantic_models"] == [{"id": mid, "name": "Shop"}]


# ------------------------------------------------------------------ Google Sheets


SID = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"


def _fake(monkeypatch, handler):
    from pycaret_server.datasources import gsheets_driver as g

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(g, "_client_factory", lambda: httpx.Client(transport=transport, follow_redirects=False))
    return g


def test_link_mode_reads_the_csv_export(monkeypatch):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        assert req.url.host == "docs.google.com" and req.url.path == f"/spreadsheets/d/{SID}/gviz/tq"
        assert req.url.params["tqx"] == "out:csv" and req.url.params["sheet"] == "Sales" and req.url.params["range"] == "A1:C9"
        return httpx.Response(200, text="region,amount,when\nnorth,10,2026-01-01\nsouth,20,2026-01-02\n")

    g = _fake(monkeypatch, handler)
    cfg = {"spreadsheet": f"https://docs.google.com/spreadsheets/d/{SID}/edit#gid=0", "sheet": "Sales", "range": "A1:C9"}
    d = g.GoogleSheetsDriver()
    df = d.read_full(config=cfg, secret_value=None)
    assert list(df.columns) == ["region", "amount", "when"] and df["amount"].sum() == 30
    sch = d.introspect(config=cfg, secret_value=None)
    assert sch.row_count == 2 and sch.columns[1]["name"] == "amount" and sch.sample_rows[0]["region"] == "north"
    assert d.test_connection(config=cfg, secret_value=None) == (True, None)
    assert d.list_tables(config=cfg, secret_value=None) == ["Sales"]


def test_link_mode_unshared_sheet_and_bad_input(monkeypatch):
    def login(req):
        return httpx.Response(302, headers={"location": "https://accounts.google.com/ServiceLogin?x=1"})

    g = _fake(monkeypatch, login)
    d = g.GoogleSheetsDriver()
    ok, err = d.test_connection(config={"spreadsheet": SID}, secret_value=None)
    assert ok is False and "not shared" in err
    for bad in (
        {"spreadsheet": "https://evil.example/spreadsheets/d/" + SID},
        {"spreadsheet": "short"},
        {"spreadsheet": SID, "range": "A1;DROP"},
        {"spreadsheet": SID, "auth": "oauth"},
        {"spreadsheet": SID, "sheet": "x" * 101},
    ):
        with pytest.raises(Exception) as e:
            d.read_full(config=bad, secret_value=None)
        assert "evil" not in str(e.value)
    # an HTML page instead of a CSV is also "not shared"
    g = _fake(monkeypatch, lambda req: httpx.Response(200, text="<!DOCTYPE html><html>sign in</html>"))
    with pytest.raises(Exception, match="not shared"):
        g.GoogleSheetsDriver().read_full(config={"spreadsheet": SID}, secret_value=None)
    # a redirect to some other site is not followed
    g = _fake(monkeypatch, lambda req: httpx.Response(302, headers={"location": "https://169.254.169.254/latest/meta-data"}))
    with pytest.raises(Exception, match="unexpected"):
        g.GoogleSheetsDriver().read_full(config={"spreadsheet": SID}, secret_value=None)
    g = _fake(monkeypatch, lambda req: httpx.Response(404))
    with pytest.raises(Exception, match="not found"):
        g.GoogleSheetsDriver().read_full(config={"spreadsheet": SID}, secret_value=None)


def test_api_key_mode_reads_values_and_lists_tabs(monkeypatch):
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "sheets.googleapis.com" and req.url.params["key"] == "K"
        if req.url.path.endswith("/values/Q1"):
            return httpx.Response(200, json={"values": [["name", "qty", ""], ["a", 1], ["b", 2, "x"]]})
        if req.url.path == f"/v4/spreadsheets/{SID}":
            return httpx.Response(200, json={"sheets": [{"properties": {"title": "Q1"}}, {"properties": {"title": "Q2"}}]})
        return httpx.Response(404)

    g = _fake(monkeypatch, handler)
    d = g.GoogleSheetsDriver()
    cfg = {"spreadsheet": SID, "auth": "api_key"}
    assert d.list_tables(config=cfg, secret_value="K") == ["Q1", "Q2"]
    df = d.read_full(config=cfg, secret_value="K")  # no tab: the first one
    assert list(df.columns) == ["name", "qty", "column_3"] and len(df) == 2 and df["qty"].sum() == 3
    with pytest.raises(Exception, match="API key"):
        d.read_full(config=cfg, secret_value=None)


def test_service_account_mode_signs_and_exchanges_a_token(monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    sa = {"client_email": "reader@proj.iam.gserviceaccount.com", "private_key": pem, "token_uri": "https://oauth2.googleapis.com/token"}
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.host)
        if req.url.host == "oauth2.googleapis.com":
            body = req.content.decode()
            assert "jwt-bearer" in body and "assertion=" in body
            return httpx.Response(200, json={"access_token": "tok"})
        assert req.headers["authorization"] == "Bearer tok"
        return httpx.Response(200, json={"values": [["a", "b"], [1, 2]]})

    g = _fake(monkeypatch, handler)
    d = g.GoogleSheetsDriver()
    df = d.read_full(config={"spreadsheet": SID, "auth": "service_account", "sheet": "S", "range": "A1:B2"}, secret_value=json.dumps(sa))
    assert df.to_dict("records") == [{"a": 1, "b": 2}] and calls[0] == "oauth2.googleapis.com"
    for bad in ("not json", json.dumps({"client_email": "x"}), json.dumps({**sa, "token_uri": "https://evil.example/token"}), None):
        with pytest.raises(Exception) as e:
            d.read_full(config={"spreadsheet": SID, "auth": "service_account"}, secret_value=bad)
        assert "BEGIN" not in str(e.value)


def test_kind_is_registered_and_listed(client):
    from pycaret_server.datasources import factory

    assert "google_sheets" in factory.list_kinds() and factory.category("google_sheets") == "http"


# ------------------------------------------------------------------ freshness SLA alerts and refresh failure notices


def test_freshness_alert_once_per_outage_and_in_the_inbox(client):
    h, ws, ds = _world_with_metrics(client)
    r = client.put(f"{API}/data-sources/{ds}/auto-refresh", headers=h, json={"frequency": "off", "freshness_sla_hours": 6})
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["freshness_sla_hours"] == 6
    from sqlalchemy import select

    from pycaret_server import data_refresh
    from pycaret_server.db import DataSource, session_factory

    now = datetime.now(UTC)
    with session_factory() as db:
        row = db.scalar(select(DataSource).where(DataSource.id == ds))
        row.last_refresh_at = now - timedelta(hours=3)
        db.commit()
        assert data_refresh.check_freshness(db, now=now) == []  # inside the limit
        row.last_refresh_at = now - timedelta(hours=9)
        db.commit()
        first = data_refresh.check_freshness(db, now=now)
        assert len(first) == 1 and first[0]["data_source_id"] == ds and first[0]["limit_hours"] == 6
        assert data_refresh.check_freshness(db, now=now + timedelta(hours=1)) == []  # not again for the same outage
        row = db.scalar(select(DataSource).where(DataSource.id == ds))
        row.last_refresh_at = now  # refreshed: the memory clears on the next check
        db.commit()
        assert data_refresh.check_freshness(db, now=now + timedelta(hours=1)) == []
        row = db.scalar(select(DataSource).where(DataSource.id == ds))
        assert "stale_alerted_for" not in (row.config or {})
        row.last_refresh_at = now - timedelta(hours=1)
        db.commit()
        again = data_refresh.check_freshness(db, now=now + timedelta(hours=8))
        assert len(again) == 1  # a new outage alerts again
    feed = client.get(f"{API}/workspaces/{ws}/activity", headers=h)
    if feed.status_code == 200:
        verbs = [e["verb"] for e in feed.json().get("items", [])]
        assert "data_source.stale" in verbs
    off = client.put(f"{API}/data-sources/{ds}/auto-refresh", headers=h, json={"frequency": "off", "freshness_sla_hours": None})
    assert off.json()["settings"]["freshness_sla_hours"] is None
    with session_factory() as db:
        assert data_refresh.check_freshness(db, now=now + timedelta(days=30)) == []
    for bad in (0, 9000, "x"):
        assert client.put(f"{API}/data-sources/{ds}/auto-refresh", headers=h, json={"frequency": "off", "freshness_sla_hours": bad}).status_code == 422
    _vid, viewer = _user("viewer-fresh@example.com", ws, role="viewer")
    assert client.put(f"{API}/data-sources/{ds}/auto-refresh", headers=viewer, json={"frequency": "off", "freshness_sla_hours": 3}).status_code == 403


def test_failed_refresh_notifies_the_inbox(client, monkeypatch):
    h, ws, ds = _world_with_metrics(client)
    from sqlalchemy import select

    from pycaret_server import data_refresh
    from pycaret_server.db import DataSource, session_factory

    emitted = []
    import pycaret_server.activity as activity

    monkeypatch.setattr(activity, "emit", lambda verb, **kw: emitted.append((verb, kw)))
    with session_factory() as db:
        row = db.scalar(select(DataSource).where(DataSource.id == ds))
        data_refresh.notify_event(db, row, "refresh_failed", {"code": "connection_failed"}, row.created_by)
    assert emitted and emitted[0][0] == "data_source.refresh_failed"
    assert emitted[0][1]["entity_kind"] == "data_source" and emitted[0][1]["notify"]
