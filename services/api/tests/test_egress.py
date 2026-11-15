"""Egress guard (DC-3, LL-2): address classes, policy switches, httpx and SQL hooks.

No test touches the network: name resolution goes through a fake
``getaddrinfo`` and socket connects are replaced by recorders.
"""

from __future__ import annotations

import socket
from typing import Any

import httpcore
import httpx
import pytest

from pycaret_server.config import get_settings
from pycaret_server.security import egress
from pycaret_server.security.egress import EgressBlockedError, EgressPolicy

PUBLIC = "93.184.216.34"


def fake_dns(monkeypatch: pytest.MonkeyPatch, table: dict[str, list[str]]) -> list[str]:
    """Route ``egress.resolve`` to ``table``; return the list of looked-up names."""
    seen: list[str] = []

    def _gai(host: str, port: Any, *args: Any, **kwargs: Any) -> list[tuple]:
        seen.append(host)
        if host not in table:
            raise socket.gaierror(11001, "getaddrinfo failed")
        out = []
        for ip in table[host]:
            fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
            out.append((fam, socket.SOCK_STREAM, 6, "", (ip, port or 0)))
        return out

    monkeypatch.setattr(egress, "_getaddrinfo", _gai)
    return seen


@pytest.fixture
def settings_env(monkeypatch: pytest.MonkeyPatch):
    """Set PYCARET_* env vars and reload the cached settings."""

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


# ----------------------------------------------------------- classification


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.9",
        "192.168.1.1",
        "100.64.0.1",
        "::1",
        "fd12:3456::1",
        "::ffff:10.0.0.1",
        "::ffff:127.0.0.1",
        "64:ff9b::a00:1",
    ],
)
def test_private_and_loopback_are_private(ip: str) -> None:
    import ipaddress

    assert egress.classify(ipaddress.ip_address(ip)) == "private"


@pytest.mark.parametrize(
    "ip",
    [
        "169.254.169.254",
        "169.254.1.1",
        "fe80::1",
        "fd00:ec2::254",
        "100.100.100.200",
        "0.0.0.0",
        "::",
        "224.0.0.1",
        "255.255.255.255",
        "240.0.0.1",
        "192.0.2.1",
        "::ffff:169.254.169.254",
    ],
)
def test_link_local_metadata_and_reserved_are_blocked(ip: str) -> None:
    import ipaddress

    assert egress.classify(ipaddress.ip_address(ip)) == "blocked"


def test_public_addresses_are_public() -> None:
    import ipaddress

    assert egress.classify(ipaddress.ip_address(PUBLIC)) == "public"
    assert egress.classify(ipaddress.ip_address("2606:4700::1111")) == "public"


# ------------------------------------------------------------------ policy


def test_default_policy_blocks_private_and_allows_public(settings_env) -> None:
    settings_env()
    egress.check_ip(PUBLIC)
    with pytest.raises(EgressBlockedError, match="PYCARET_ALLOW_PRIVATE_EGRESS"):
        egress.check_ip("10.0.0.5")


def test_allow_private_switch_opens_private_but_never_metadata(settings_env) -> None:
    settings_env(allow_private_egress="true")
    egress.check_ip("10.0.0.5")
    egress.check_ip("127.0.0.1")
    with pytest.raises(EgressBlockedError):
        egress.check_ip("169.254.169.254")


def test_allowlist_hosts_suffixes_and_cidrs() -> None:
    policy = EgressPolicy.from_settings(False, "db.internal, *.corp.example, 10.9.0.0/16")
    assert policy.host_allowlisted("db.internal")
    assert policy.host_allowlisted("pg.corp.example")
    assert not policy.host_allowlisted("corp.example.evil.com")
    egress.check_ip("10.9.3.4", policy)
    with pytest.raises(EgressBlockedError):
        egress.check_ip("10.8.3.4", policy)


def test_check_host_refuses_a_name_with_any_private_record(monkeypatch) -> None:
    fake_dns(monkeypatch, {"mixed.example": [PUBLIC, "10.0.0.1"]})
    with pytest.raises(EgressBlockedError):
        egress.check_host("mixed.example", 443, EgressPolicy())


def test_check_host_metadata_names_blocked_without_dns(monkeypatch) -> None:
    seen = fake_dns(monkeypatch, {})
    with pytest.raises(EgressBlockedError):
        egress.check_host("metadata.google.internal", 80, EgressPolicy(allow_private=True))
    with pytest.raises(EgressBlockedError):
        egress.check_host("LOCALHOST.", 80, EgressPolicy())
    assert seen == []


def test_check_host_allowlisted_name_skips_ip_checks(monkeypatch) -> None:
    fake_dns(monkeypatch, {"db.internal": ["10.0.0.7"]})
    policy = EgressPolicy.from_settings(False, "db.internal")
    assert egress.check_host("db.internal", 5432, policy) == ["10.0.0.7"]


def test_check_host_unresolvable_raises_oserror(monkeypatch) -> None:
    fake_dns(monkeypatch, {})
    with pytest.raises(OSError):
        egress.check_host("nope.example", 80, EgressPolicy())


# ------------------------------------------------------------ LLM base_url


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com/v1",
        "https://169.254.169.254/latest",
        "https://127.0.0.1:8080",
        "https://localhost/v1",
        "https://metadata.google.internal/",
        "https://user:pw@api.example.com/",
        "file:///etc/passwd",
        "gopher://api.example.com/",
    ],
)
def test_llm_base_url_rejected_by_default(url: str) -> None:
    with pytest.raises(EgressBlockedError):
        egress.check_llm_base_url(url, EgressPolicy())


def test_llm_base_url_https_public_ok_and_http_ok_for_opened_internal() -> None:
    egress.check_llm_base_url("https://api.example.com/v1", EgressPolicy())
    egress.check_llm_base_url("http://localhost:11434/v1", EgressPolicy(allow_private=True))
    egress.check_llm_base_url(
        "http://ollama.lan:11434", EgressPolicy.from_settings(False, "ollama.lan")
    )
    with pytest.raises(EgressBlockedError):
        egress.check_llm_base_url("http://169.254.169.254/", EgressPolicy(allow_private=True))


# --------------------------------------------------------------- httpx


def _record_connects(monkeypatch) -> list[tuple[str, int]]:
    dialled: list[tuple[str, int]] = []

    def _connect(self, host, port, timeout=None, local_address=None, socket_options=None):
        dialled.append((host, port))
        raise httpcore.ConnectError("recorded")

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", _connect)
    return dialled


def test_guarded_client_blocks_private_resolution_before_dialling(
    monkeypatch, settings_env
) -> None:
    settings_env()
    fake_dns(monkeypatch, {"internal.example": ["10.0.0.5"]})
    dialled = _record_connects(monkeypatch)
    with egress.guarded_http_client() as client, pytest.raises(EgressBlockedError):
        client.get("http://internal.example/")
    assert dialled == []


def test_guarded_client_dials_the_validated_ip_not_the_name(monkeypatch, settings_env) -> None:
    settings_env()
    fake_dns(monkeypatch, {"api.example.com": [PUBLIC]})
    dialled = _record_connects(monkeypatch)
    with egress.guarded_http_client() as client, pytest.raises(httpx.ConnectError):
        client.get("https://api.example.com/x")
    assert dialled == [(PUBLIC, 443)]


def test_guarded_client_rebinding_is_caught_at_connect(monkeypatch, settings_env) -> None:
    """The name answers public first, private on the next lookup: refused."""
    settings_env()
    answers = iter([[PUBLIC], ["127.0.0.1"]])

    def _gai(host, port, *a, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in next(answers)]

    monkeypatch.setattr(egress, "_getaddrinfo", _gai)
    egress.check_host("rebind.example", 80)  # the "validation" lookup
    dialled = _record_connects(monkeypatch)
    with egress.guarded_http_client() as client, pytest.raises(EgressBlockedError):
        client.get("http://rebind.example/")
    assert dialled == []


def test_guarded_client_ip_literal_metadata_blocked(monkeypatch, settings_env) -> None:
    settings_env(allow_private_egress="true")
    dialled = _record_connects(monkeypatch)
    with egress.guarded_http_client() as client, pytest.raises(EgressBlockedError):
        client.get("http://169.254.169.254/latest/meta-data/")
    assert dialled == []


# --------------------------------------------------------------- SQL


def test_sql_engine_guard_blocks_private_host_on_connect(monkeypatch, settings_env) -> None:
    from sqlalchemy import create_engine

    settings_env()
    fake_dns(monkeypatch, {"db.corp": ["10.0.0.9"]})
    eng = egress.guard_sql_engine(create_engine("postgresql+psycopg://u:p@db.corp:5432/d"))
    with pytest.raises(EgressBlockedError):
        eng.connect()


def test_sql_engine_guard_pins_postgres_hostaddr(monkeypatch, settings_env) -> None:
    from sqlalchemy import create_engine, event

    settings_env()
    fake_dns(monkeypatch, {"db.example.com": [PUBLIC]})
    eng = egress.guard_sql_engine(create_engine("postgresql+psycopg://u:p@db.example.com/d"))
    seen: dict = {}

    class _Stop(Exception):
        pass

    @event.listens_for(eng, "do_connect")
    def _after(_d, _r, _a, cparams):  # registered after the guard: sees its edits
        seen.update(cparams)
        raise _Stop

    with pytest.raises(_Stop):
        eng.connect()
    assert seen["hostaddr"] == PUBLIC and seen["host"] == "db.example.com"


def test_sql_engine_guard_allows_private_with_switch(monkeypatch, settings_env) -> None:
    from sqlalchemy import create_engine, event

    settings_env(allow_private_egress="true")
    fake_dns(monkeypatch, {"localhost": ["127.0.0.1"]})
    eng = egress.guard_sql_engine(create_engine("mysql+pymysql://u:p@localhost:3306/d"))

    class _Stop(Exception):
        pass

    @event.listens_for(eng, "do_connect")
    def _after(*_a):
        raise _Stop

    with pytest.raises(_Stop):
        eng.connect()


def test_sql_engine_guard_ignores_sqlite_and_fakes() -> None:
    from sqlalchemy import create_engine

    eng = egress.guard_sql_engine(create_engine("sqlite:///:memory:"))
    with eng.connect():
        pass
    assert egress.guard_sql_engine("fake") == "fake"
