"""Azure connectors with fakes: ODBC Entra keywords, Entra tokens, Cosmos DB."""

from __future__ import annotations

import json
from typing import Any

import pytest

from pycaret_server.connectors import common
from pycaret_server.connectors.cloud import azure, creds
from pycaret_server.datasources.sql_guard import InvalidNameError

BASE = {"host": "srv.database.windows.net", "database": "app", "user": "alice"}


def test_azure_sql_password_is_plain() -> None:
    url = azure.AzureSqlDriver()._url(BASE, "pw")
    assert "Authentication" not in url.query and url.password == "pw"


def test_azure_sql_entra_password_keyword() -> None:
    url = azure.AzureSqlDriver()._url({**BASE, "auth": "entra_password"}, "pw")
    assert url.query["Authentication"] == "ActiveDirectoryPassword"


def test_azure_sql_service_principal_uses_client_id_as_user() -> None:
    secret = json.dumps({"tenant_id": "t", "client_id": "cid", "client_secret": "cs"})
    url = azure.AzureSqlDriver()._url({**BASE, "auth": "entra_service_principal"}, secret)
    assert url.username == "cid" and url.password == "cs"
    assert url.query["Authentication"] == "ActiveDirectoryServicePrincipal"


def test_azure_sql_service_principal_needs_the_three_parts() -> None:
    with pytest.raises(Exception) as err:
        azure.AzureSqlDriver()._url({**BASE, "auth": "entra_service_principal"}, json.dumps({"tenant_id": "t", "client_id": "c", "account_key": "k"}))
    assert getattr(err.value, "code", "") == "iam_auth_failed"


def test_azure_sql_msi_needs_the_operator_switch(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(azure, "ambient_allowed", lambda scope: calls.append(scope))
    url = azure.AzureSqlDriver()._url({**BASE, "auth": "entra_msi"}, None)
    assert url.query["Authentication"] == "ActiveDirectoryMsi" and url.password is None
    assert calls == ["srv.database.windows.net"]


def test_unknown_auth_is_refused() -> None:
    with pytest.raises(InvalidNameError):
        azure.AzureSqlDriver()._url({**BASE, "auth": "entra_token"}, "x")


def test_synapse_is_the_same_family() -> None:
    assert azure.SynapseDriver.kind == "synapse"
    assert azure.SynapseDriver()._url({**BASE, "auth": "entra_password"}, "p").query["Authentication"]


def test_azure_postgres_entra_token_is_the_password(monkeypatch) -> None:
    monkeypatch.setattr(creds, "azure_db_token", lambda *a, **k: "ENTRA")
    url = azure.AzurePostgresDriver()._url(
        {"host": "p.postgres.database.azure.com", "database": "d", "user": "u", "auth": "entra_msi"}, None
    )
    assert url.password == "ENTRA" and url.query["sslmode"] == "require"


def test_azure_mysql_token_requires_tls(monkeypatch) -> None:
    monkeypatch.setattr(creds, "azure_db_token", lambda *a, **k: "ENTRA")
    url = azure.AzureMySQLDriver()._url(
        {"host": "m.mysql.database.azure.com", "database": "d", "user": "u", "auth": "entra_token"}, "TOK"
    )
    assert url.password == "ENTRA" and "ssl_check_hostname" in url.query


def test_entra_token_secret_is_used_as_is() -> None:
    assert creds.azure_db_token({"auth": "entra_token"}, " abc ", scope="x") == "abc"
    with pytest.raises(Exception):
        creds.azure_db_token({"auth": "entra_token"}, None, scope="x")


# ------------------------------------------------------------------- Cosmos


class _Container:
    def __init__(self, items: list[dict]) -> None:
        self.items, self.kw = items, {}

    def query_items(self, **kw: Any):
        self.kw = kw
        return iter(self.items)


class _Db:
    def __init__(self, container: _Container) -> None:
        self.container = container

    def get_container_client(self, name: str) -> _Container:
        return self.container

    def list_containers(self):
        return [{"id": "b"}, {"id": "a"}]

    def read(self) -> dict:
        return {}


def _cosmos(monkeypatch, items):
    cont = _Container(items)
    drv = azure.CosmosDriver()
    monkeypatch.setattr(drv, "_connect", lambda config, secret: _Db(cont))
    return drv, cont


def test_cosmos_strips_system_fields_and_flattens(monkeypatch) -> None:
    drv, cont = _cosmos(monkeypatch, [{"id": "1", "_rid": "x", "_ts": 5, "a": {"b": 2}}])
    df = drv.read_full(config={"container": "c"}, secret_value=None)
    assert list(df.columns) == ["id", "_ts", "a.b"]
    assert cont.kw["query"] == "SELECT TOP 1000001 * FROM c" or cont.kw["query"].startswith("SELECT TOP")
    assert cont.kw["enable_cross_partition_query"] is True


def test_cosmos_incremental_is_parameterised(monkeypatch) -> None:
    drv, cont = _cosmos(monkeypatch, [{"id": "2"}])
    drv.read_full(config={"container": "c", "_increment": {"key": "meta.updated", "after": 7}}, secret_value=None)
    assert 'WHERE c["meta"]["updated"] > @after' in cont.kw["query"]
    assert cont.kw["parameters"] == [{"name": "@after", "value": 7}]


def test_cosmos_rejects_an_injected_key(monkeypatch) -> None:
    drv, _ = _cosmos(monkeypatch, [])
    with pytest.raises(InvalidNameError):
        drv.read_full(config={"container": "c", "_increment": {"key": "x] OR 1=1 --", "after": 1}}, secret_value=None)


def test_cosmos_lists_containers(monkeypatch) -> None:
    drv, _ = _cosmos(monkeypatch, [])
    assert drv.list_tables(config={}, secret_value=None) == ["a", "b"]


def test_cosmos_endpoint_is_checked(monkeypatch) -> None:
    seen: list[tuple] = []
    monkeypatch.setattr(common, "checked_endpoint", lambda h, p=None: seen.append((h, p)) or h)
    assert azure.CosmosDriver()._endpoint({"account": "My-Acct"}) == "https://my-acct.documents.azure.com:443/"
    assert seen == [("my-acct.documents.azure.com", 443)]
    with pytest.raises(InvalidNameError):
        azure.CosmosDriver()._endpoint({"endpoint_url": "http://x.example.com"})
    with pytest.raises(InvalidNameError):
        azure.CosmosDriver()._endpoint({"account": "bad name!"})


def test_adls_registers_as_blob_backend(monkeypatch) -> None:
    from pycaret_server.datasources import object_backends

    built: list[str] = []
    monkeypatch.setattr(object_backends, "_azure_container", lambda c, s: built.append("az") or object())
    monkeypatch.setattr("pycaret_server.security.egress.check_host", lambda *a, **k: ["1.2.3.4"])
    backend = object_backends.build_backend("adls_gen2", {"account": "acct123", "container": "lake"}, "key")
    assert built == ["az"] and isinstance(backend, object_backends.AzureBackend)
