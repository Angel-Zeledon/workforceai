"""SSRF guard: connections are pinned to the vetted IP, every hop is re-vetted,
proxy env vars are ignored, and size limits fail fast. No network: a fake
resolver and an httpx MockTransport stand in for DNS and the remote server."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from mlflow_es_mcp.safe_fetch import UnsafeURLError, safe_fetch

PUBLIC = "93.184.216.34"


class Resolver:
    """Scripted DNS: each lookup of a name pops the next answer."""

    def __init__(self, answers: dict[str, list[list[str]]]) -> None:
        self.answers = {k: list(v) for k, v in answers.items()}
        self.calls: list[str] = []

    def __call__(self, host: str, port: int) -> list[str]:
        self.calls.append(host)
        queue = self.answers[host]
        return queue.pop(0) if len(queue) > 1 else queue[0]


def _fetch(url, handler, resolver, max_bytes=1_000_000):
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    path, name = safe_fetch(
        url, max_bytes, 5.0, resolver=resolver, transport=httpx.MockTransport(record)
    )
    return path, name, seen


def test_connects_to_vetted_ip_with_original_host_and_sni():
    resolver = Resolver({"data.example.com": [[PUBLIC]]})
    path, name, seen = _fetch(
        "https://data.example.com/sets/churn.csv",
        lambda r: httpx.Response(200, content=b"a,b\n1,2\n"),
        resolver,
    )
    try:
        assert Path(path).read_bytes() == b"a,b\n1,2\n" and name == "churn.csv"
        (req,) = seen
        assert req.url.host == PUBLIC  # pinned: no second DNS lookup by httpx
        assert req.headers["host"] == "data.example.com"
        assert req.extensions["sni_hostname"] == "data.example.com"
        assert resolver.calls == ["data.example.com"]
    finally:
        Path(path).unlink()


def test_public_redirect_to_loopback_is_refused():
    resolver = Resolver({"data.example.com": [[PUBLIC]]})
    with pytest.raises(UnsafeURLError, match="non-public"):
        _fetch(
            "http://data.example.com/x.csv",
            lambda r: httpx.Response(
                302, headers={"Location": "http://127.0.0.1:8020/api/v1/admin"}
            ),
            resolver,
        )


def test_rebinding_resolver_private_on_second_resolution_is_refused():
    # First lookup public, second (the redirect hop to the same name) private.
    resolver = Resolver({"rebind.example.com": [[PUBLIC], ["169.254.169.254"]]})
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        return httpx.Response(302, headers={"Location": "/latest/meta-data"})

    with pytest.raises(UnsafeURLError, match="non-public"):
        _fetch("http://rebind.example.com/a.csv", handler, resolver)
    assert len(hits) == 1 and resolver.calls == ["rebind.example.com"] * 2


def test_mixed_answers_are_refused():
    resolver = Resolver({"multi.example.com": [[PUBLIC, "10.0.0.5"]]})
    with pytest.raises(UnsafeURLError):
        _fetch("http://multi.example.com/a.csv", lambda r: httpx.Response(200), resolver)


def test_proxy_environment_is_ignored(monkeypatch):
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.setenv(var, "http://proxy.invalid:3128")
    resolver = Resolver({"data.example.com": [[PUBLIC]]})
    path, _, seen = _fetch(
        "https://data.example.com/a.csv", lambda r: httpx.Response(200, content=b"x\n"), resolver
    )
    Path(path).unlink()
    # With trust_env the request would have been routed to the proxy transport.
    assert len(seen) == 1 and seen[0].url.host == PUBLIC


def test_content_length_over_cap_fails_before_reading():
    resolver = Resolver({"data.example.com": [[PUBLIC]]})
    with pytest.raises(ValueError, match="exceeds"):
        _fetch(
            "https://data.example.com/big.csv",
            lambda r: httpx.Response(200, headers={"Content-Length": "999999999"}, content=b"x"),
            resolver,
            max_bytes=10,
        )


def test_streamed_body_over_cap_fails():
    resolver = Resolver({"data.example.com": [[PUBLIC]]})
    with pytest.raises(ValueError, match="exceeds"):
        _fetch(
            "https://data.example.com/big.csv",
            lambda r: httpx.Response(200, content=b"x" * 100),
            resolver,
            max_bytes=10,
        )


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://data.example.com/a", "http://[::1]/a", "http://0.0.0.0/"]
)
def test_bad_schemes_and_literal_private_ips(url):
    resolver = Resolver({"data.example.com": [[PUBLIC]]})
    with pytest.raises(UnsafeURLError):
        _fetch(url, lambda r: httpx.Response(200), resolver)
