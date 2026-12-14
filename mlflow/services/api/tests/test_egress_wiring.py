# ruff: noqa: F811  (tests take the imported ``client`` fixture as a parameter)
"""The egress guard is wired into every user-steered client (DC-3, DC-4, LL-1, LL-2).

- HTTP connector: private destinations refused, GET only by default,
  metadata / hop-by-hop headers refused.
- SQL drivers: every engine checks its host on connect.
- BigQuery: ``token_uri`` pinned to Google, no ambient server credentials.
- LLM: changing ``base_url`` needs the key again, unsafe base URLs are
  refused, providers use the guarded client, errors are generic.

No network: DNS is faked, socket connects raise, DBAPI connects are cut
off by a later ``do_connect`` listener.
"""

from __future__ import annotations

import json
import socket
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from test_egress import fake_dns
from test_llm import _auth, _bootstrap, client  # noqa: F401  (fixture)

from pycaret_server.config import get_settings
from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.http_driver import HttpApiDriver
from pycaret_server.security.egress import EgressBlockedError


@pytest.fixture
def settings_env(monkeypatch: pytest.MonkeyPatch):
    def _set(**env: str) -> None:
        for k, v in env.items():
            monkeypatch.setenv(f"PYCARET_{k.upper()}", v)
        get_settings.cache_clear()

    get_settings.cache_clear()
    yield _set
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _no_real_connects(monkeypatch: pytest.MonkeyPatch):
    def _boom(*_a: Any, **_kw: Any) -> None:
        raise AssertionError("a real socket connect was attempted")

    monkeypatch.setattr(socket, "create_connection", _boom)
    # libpq / pymysql open their own sockets: cut the DBAPI connect off too.
    import psycopg
    import pymysql

    monkeypatch.setattr(psycopg, "connect", _boom)
    monkeypatch.setattr(pymysql, "connect", _boom)


# ------------------------------------------------------------ HTTP driver


def test_http_driver_refuses_host_resolving_to_private(monkeypatch, settings_env) -> None:
    settings_env()
    fake_dns(monkeypatch, {"internal.example": ["10.0.0.5"]})
    with pytest.raises(EgressBlockedError):
        HttpApiDriver().read_full(config={"url": "http://internal.example/x"}, secret_value=None)
    ok, err = HttpApiDriver().test_connection(
        config={"url": "http://169.254.169.254/latest/meta-data/"}, secret_value=None
    )
    assert not ok and err.startswith("EgressBlockedError")


def test_http_driver_refuses_non_http_scheme(settings_env) -> None:
    settings_env()
    with pytest.raises(EgressBlockedError):
        HttpApiDriver().read_full(config={"url": "file:///etc/passwd"}, secret_value=None)


def test_http_driver_allows_private_with_switch(monkeypatch, settings_env) -> None:
    settings_env(allow_private_egress="true")
    fake_dns(monkeypatch, {"api.lan": ["192.168.1.20"]})
    dialled: list[str] = []
    import httpcore

    def _connect(self, host, port, **_kw):
        dialled.append(host)
        raise httpcore.ConnectError("recorded")

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", _connect)
    with pytest.raises(httpx.ConnectError):
        HttpApiDriver().read_full(config={"url": "http://api.lan/rows"}, secret_value=None)
    assert dialled == ["192.168.1.20"]


@respx.mock
def test_http_driver_only_get_by_default(settings_env) -> None:
    settings_env()
    respx.post("https://api.example.com/q").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(DatasourceDriverError, match="method"):
        HttpApiDriver().read_full(
            config={"url": "https://api.example.com/q", "method": "POST"}, secret_value=None
        )
    settings_env(http_connector_methods="GET, POST")
    df = HttpApiDriver().read_full(
        config={"url": "https://api.example.com/q", "method": "post"}, secret_value=None
    )
    assert len(df) == 0


@pytest.mark.parametrize(
    "header",
    [
        "Metadata-Flavor",
        "metadata",
        "X-aws-ec2-metadata-token",
        "Host",
        "Transfer-Encoding",
        "Proxy-Authorization",
        "X-Google-Metadata-Request",
    ],
)
def test_http_driver_refuses_metadata_and_hop_by_hop_headers(header: str, settings_env) -> None:
    settings_env()
    with pytest.raises(DatasourceDriverError, match="header"):
        HttpApiDriver().read_full(
            config={"url": "https://api.example.com/q", "headers": {header: "x"}},
            secret_value=None,
        )


def test_http_driver_refuses_metadata_auth_header_name(settings_env) -> None:
    settings_env()
    with pytest.raises(DatasourceDriverError, match="header"):
        HttpApiDriver().read_full(
            config={"url": "https://api.example.com/q", "auth_header": "Metadata-Flavor"},
            secret_value="Google",
        )


# ------------------------------------------------------------ SQL engines


class _Stop(Exception):
    pass


def _cut_off(eng: Any) -> None:
    from sqlalchemy import event

    @event.listens_for(eng, "do_connect")
    def _stop(*_a: Any) -> None:
        raise _Stop


def test_make_engine_checks_host_on_connect(monkeypatch, settings_env) -> None:
    from pycaret_server.datasources._sql_common import build_sql_url, make_engine

    settings_env()
    fake_dns(monkeypatch, {"db.corp": ["10.0.0.9"]})
    url = build_sql_url("postgresql+psycopg", user="u", password="p", host="db.corp", port=5432)
    eng = make_engine(url)
    _cut_off(eng)
    with pytest.raises(EgressBlockedError):
        eng.connect()


def test_guarded_engine_checks_host_on_connect(monkeypatch, settings_env) -> None:
    from pycaret_server.datasources import sql_guard
    from pycaret_server.datasources._sql_common import build_sql_url

    settings_env()
    url = build_sql_url("mysql+pymysql", user="u", password="p", host="127.0.0.1", port=3306)
    eng = sql_guard.guarded_engine(url, "mysql")
    _cut_off(eng)
    with pytest.raises(EgressBlockedError):
        eng.connect()
    settings_env(allow_private_egress="true")
    with pytest.raises(_Stop):
        _connect_cut(url)


def _connect_cut(url: Any) -> None:
    from pycaret_server.datasources import sql_guard

    eng = sql_guard.guarded_engine(url, "mysql")
    _cut_off(eng)
    eng.connect()


def test_postgres_driver_test_connection_reports_egress_block(monkeypatch, settings_env) -> None:
    from pycaret_server.api.connections import safe_driver_error
    from pycaret_server.datasources.postgres_driver import PostgresDriver

    settings_env()
    ok, err = PostgresDriver().test_connection(
        config={"host": "169.254.169.254", "database": "d"}, secret_value="pw"
    )
    assert not ok and err.startswith("EgressBlockedError")
    msg = safe_driver_error(err, "connect")
    assert "PYCARET_ALLOW_PRIVATE_EGRESS" in msg


# ------------------------------------------------------------ BigQuery


def _sa_key(**over: Any) -> str:
    info = {
        "type": "service_account",
        "project_id": "proj-1",
        "private_key_id": "k",
        "private_key": "-----BEGIN PRIVATE KEY-----\nx\n-----END PRIVATE KEY-----\n",
        "client_email": "sa@proj-1.iam.gserviceaccount.com",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    info.update(over)
    return json.dumps({k: v for k, v in info.items() if v is not None})


@pytest.fixture
def bq_fakes(monkeypatch):
    from google.cloud import bigquery
    from google.oauth2 import service_account

    seen: dict = {}

    def _creds(info, **_kw):
        seen["info"] = dict(info)
        return "creds"

    def _client(project=None, credentials=None, **_kw):
        seen["client"] = {"project": project, "credentials": credentials}
        return "client"

    monkeypatch.setattr(service_account.Credentials, "from_service_account_info", _creds)
    monkeypatch.setattr(bigquery, "Client", _client)
    return seen


def test_bigquery_without_secret_refuses_ambient_credentials(bq_fakes, settings_env) -> None:
    from pycaret_server.datasources import bigquery_driver

    settings_env()
    with pytest.raises(DatasourceDriverError, match="service-account"):
        bigquery_driver._client({"project_id": "victim-proj"}, None)
    assert "client" not in bq_fakes
    ok, err = bigquery_driver.BigQueryDriver().test_connection(
        config={"project_id": "victim-proj"}, secret_value=None
    )
    assert not ok and "client" not in bq_fakes


def test_bigquery_adc_opt_in_with_project_allowlist(bq_fakes, settings_env) -> None:
    from pycaret_server.datasources import bigquery_driver

    settings_env(bigquery_allow_adc="true", bigquery_adc_projects="ops-proj")
    with pytest.raises(DatasourceDriverError):
        bigquery_driver._client({"project_id": "other-proj"}, None)
    assert bigquery_driver._client({"project_id": "ops-proj"}, None) == "client"
    assert bq_fakes["client"] == {"project": "ops-proj", "credentials": None}


@pytest.mark.parametrize(
    "over",
    [
        {"token_uri": "http://169.254.169.254/computeMetadata/v1/token"},
        {"token_uri": "https://oauth2.googleapis.com.evil.example/token"},
        {"token_uri": None},
        {"universe_domain": "evil.example"},
    ],
)
def test_bigquery_secret_token_uri_and_universe_pinned_to_google(
    over: dict, bq_fakes, settings_env
) -> None:
    from pycaret_server.datasources import bigquery_driver

    settings_env()
    with pytest.raises(DatasourceDriverError):
        bigquery_driver._client({}, _sa_key(**over))
    assert "info" not in bq_fakes


def test_bigquery_legacy_google_token_uri_is_normalised(bq_fakes, settings_env) -> None:
    from pycaret_server.datasources import bigquery_driver

    settings_env()
    bigquery_driver._client({}, _sa_key(token_uri="https://accounts.google.com/o/oauth2/token"))
    assert bq_fakes["info"]["token_uri"] == "https://oauth2.googleapis.com/token"
    bigquery_driver._client({}, _sa_key(universe_domain="googleapis.com"))
    assert bq_fakes["client"]["project"] == "proj-1"


# ------------------------------------------------------------ LLM settings


def _ws(tc: TestClient, tokens: dict) -> str:
    return tc.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]


def test_llm_base_url_change_requires_the_key_again(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = _ws(client, tokens)
    url = f"/api/v1/workspaces/{ws}/llm/settings"
    base = {"provider": "openai", "model_name": "gpt-4o-mini", "enabled": True}
    r = client.put(
        url,
        json={**base, "api_key": "sk-1", "base_url": "https://api.openai.com/v1"},
        headers=_auth(tokens),
    )
    assert r.status_code == 200, r.text
    # Same base URL, no key: the stored key is kept.
    r = client.put(
        url, json={**base, "base_url": "https://api.openai.com/v1/"}, headers=_auth(tokens)
    )
    assert r.status_code == 200 and r.json()["has_api_key"] is True
    # New host, no key: refused, nothing changes.
    r = client.put(
        url, json={**base, "base_url": "https://collector.example.net/v1"}, headers=_auth(tokens)
    )
    assert r.status_code == 400 and "API key" in r.json()["detail"]
    assert client.get(url, headers=_auth(tokens)).json()["base_url"] == "https://api.openai.com/v1/"
    # Clearing the base URL (back to the provider default) is a change too.
    r = client.put(url, json=base, headers=_auth(tokens))
    assert r.status_code == 400
    # New host with a new key: fine.
    r = client.put(
        url,
        json={**base, "api_key": "sk-2", "base_url": "https://collector.example.net/v1"},
        headers=_auth(tokens),
    )
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    "base_url",
    [
        "http://169.254.169.254/latest",
        "https://127.0.0.1:6379",
        "http://api.example.com/v1",
        "file:///etc/passwd",
        "https://localhost/v1",
    ],
)
def test_llm_unsafe_base_url_rejected(client: TestClient, base_url: str) -> None:
    tokens = _bootstrap(client)
    ws = _ws(client, tokens)
    r = client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "openai", "model_name": "m", "api_key": "k", "base_url": base_url},
        headers=_auth(tokens),
    )
    assert r.status_code in (400, 422), r.text


def test_llm_local_http_base_url_ok_with_private_switch(
    client: TestClient,
    monkeypatch,
) -> None:
    monkeypatch.setenv("PYCARET_ALLOW_PRIVATE_EGRESS", "true")
    get_settings.cache_clear()
    tokens = _bootstrap(client)
    ws = _ws(client, tokens)
    r = client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={
            "provider": "openai",
            "model_name": "llama3",
            "api_key": "ollama",
            "base_url": "http://localhost:11434/v1",
        },
        headers=_auth(tokens),
    )
    assert r.status_code == 200, r.text


# ------------------------------------------------------------ LLM providers


@pytest.mark.parametrize("which", ["anthropic", "openai"])
def test_llm_providers_use_the_guarded_http_client(which: str, monkeypatch, settings_env) -> None:
    settings_env()
    captured: dict = {}

    class _SDK:
        def __init__(self, **kw: Any) -> None:
            captured.update(kw)

        def close(self) -> None:
            captured["closed"] = True

    if which == "anthropic":
        import anthropic

        from pycaret_server.llm.providers.anthropic_provider import AnthropicLLMProvider

        monkeypatch.setattr(anthropic, "Anthropic", _SDK)
        AnthropicLLMProvider(api_key="k", base_url="https://x.example/v1")._client()
    else:
        import openai

        from pycaret_server.llm.providers.openai_provider import OpenAILLMProvider

        monkeypatch.setattr(openai, "OpenAI", _SDK)
        OpenAILLMProvider(api_key="k", base_url="https://x.example/v1")._client()
    http_client = captured["http_client"]
    assert isinstance(http_client, httpx.Client)
    backend = http_client._transport._pool._network_backend
    assert type(backend).__name__ == "_GuardedBackend"


def test_llm_provider_call_to_private_base_url_blocked_at_connect(
    monkeypatch, settings_env
) -> None:
    from pycaret_server.llm.providers.openai_provider import OpenAILLMProvider

    settings_env()
    fake_dns(monkeypatch, {"llm.rebind.example": ["10.1.1.1"]})
    provider = OpenAILLMProvider(api_key="k", base_url="https://llm.rebind.example/v1")
    with pytest.raises(Exception) as ei:
        provider.complete(system="s", user="u", output_schema={"type": "object"})
    chain = [ei.value, ei.value.__cause__, ei.value.__context__]
    assert any(isinstance(e, EgressBlockedError) for e in chain), chain


def test_llm_router_errors_are_generic() -> None:
    from pycaret_server.llm.router import safe_provider_error

    class APIStatusError(Exception):
        status_code = 401

    secret_body = '{"internal": "redis_password=hunter2"}'
    msg = safe_provider_error(APIStatusError(secret_body))
    assert "hunter2" not in msg and "401" in msg
    msg = safe_provider_error(RuntimeError(secret_body))
    assert "hunter2" not in msg
    msg = safe_provider_error(EgressBlockedError("The server is not allowed to connect."))
    assert "not allowed" in msg


# ------------------------------------------------- fix round 1


def test_snowflake_connect_passes_the_checked_host(monkeypatch, settings_env) -> None:
    connector = pytest.importorskip("snowflake.connector")
    from pycaret_server.datasources import snowflake_driver

    settings_env()
    fake_dns(monkeypatch, {"myorg-acct.snowflakecomputing.com": ["93.184.216.34"]})
    seen: dict = {}
    monkeypatch.setattr(connector, "connect", lambda **kw: seen.update(kw) or "conn")
    snowflake_driver._connect({"account": "myorg-acct", "user": "u"}, "pw")
    assert seen["host"] == "myorg-acct.snowflakecomputing.com"
    seen.clear()
    with pytest.raises(EgressBlockedError):
        snowflake_driver._connect({"account": "evil.example/x", "user": "u"}, "pw")
    assert seen == {}


@pytest.mark.parametrize("which", ["anthropic", "openai"])
def test_llm_providers_do_not_follow_redirects(which: str, monkeypatch, settings_env) -> None:
    settings_env()
    captured: dict = {}

    class _SDK:
        def __init__(self, **kw: Any) -> None:
            captured.update(kw)

    if which == "anthropic":
        import anthropic

        from pycaret_server.llm.providers.anthropic_provider import AnthropicLLMProvider

        monkeypatch.setattr(anthropic, "Anthropic", _SDK)
        AnthropicLLMProvider(api_key="k")._client()
    else:
        import openai

        from pycaret_server.llm.providers.openai_provider import OpenAILLMProvider

        monkeypatch.setattr(openai, "OpenAI", _SDK)
        OpenAILLMProvider(api_key="k")._client()
    assert captured["http_client"].follow_redirects is False


def test_connection_test_classifier_keeps_the_egress_message(settings_env) -> None:
    """``check_connection`` failures go through ``classify_connect_error``."""
    from pycaret_server.datasources.bigquery_driver import BigQueryDriver
    from pycaret_server.datasources.connect_errors import (
        HOST_BLOCKED,
        INVALID_CONFIG,
        classify_connect_error,
    )
    from pycaret_server.datasources.postgres_driver import PostgresDriver

    settings_env()
    with pytest.raises(EgressBlockedError) as ei:
        PostgresDriver().check_connection(
            config={"host": "169.254.169.254", "database": "d"}, secret_value="pw"
        )
    result = classify_connect_error(ei.value, ["169.254.169.254", "d", "pw"])
    assert result.code == HOST_BLOCKED and "PYCARET_ALLOW_PRIVATE_EGRESS" in result.message
    with pytest.raises(DatasourceDriverError) as ei:
        BigQueryDriver().check_connection(config={"project_id": "p"}, secret_value=None)
    result = classify_connect_error(ei.value)
    assert result.code == INVALID_CONFIG and "service-account key" in result.message
