"""Import from a URL: the guarded fetch (SSRF, size, time, type, redirects)."""

from __future__ import annotations

import gzip
import io
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pandas as pd
import pytest

from pycaret_server.config import get_settings
from pycaret_server.datasources import url_fetch
from pycaret_server.datasources.url_fetch import (
    MAX_REDIRECTS,
    UrlImportError,
    fetch_to_file,
    normalise_url,
    sniff_format,
    validate_url,
)
from pycaret_server.security import egress

PUBLIC = "93.184.216.34"
CSV = b"a,b\n1,x\n2,y\n3,z\n"


def R(status: int = 200, content=b"", headers=None) -> httpx.Response:
    """A response whose body is *streamed* (a bytes body is read at construction, which
    would make ``iter_raw`` raise ``StreamConsumed``; real network responses stream)."""
    h = dict(headers or {})
    if isinstance(content, bytes):
        h.setdefault("content-length", str(len(content)))
        content = iter([content]) if content else iter(())
    return httpx.Response(status, headers=h, content=content)


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    for k in ("PYCARET_ALLOW_PRIVATE_EGRESS", "PYCARET_EGRESS_ALLOWED_HOSTS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("PYCARET_URL_IMPORT_MAX_BYTES", "32768")
    monkeypatch.setenv("PYCARET_URL_IMPORT_TOTAL_TIMEOUT_SECONDS", "5")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def dns(monkeypatch):
    """Name resolution without a network: ``dns.table[host] = [ips]`` (default public)."""
    table: dict[str, list[str]] = {}

    def fake(host, port=0, *a, **k):
        ips = table.get(host, [PUBLIC])
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(egress, "_getaddrinfo", fake)
    fake.table = table  # type: ignore[attr-defined]
    return fake


def serve(monkeypatch, handler: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
    """Replace the guarded client by one that answers with ``handler``; returns the request log."""
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(
        url_fetch,
        "_make_client",
        lambda timeout: httpx.Client(
            transport=httpx.MockTransport(wrapped), timeout=timeout, follow_redirects=False
        ),
    )
    return seen


def fetch(url: str, tmp_path: Path):
    return fetch_to_file(url, tmp_path / "dl.bin")


def code_of(url: str, tmp_path: Path) -> str:
    with pytest.raises(UrlImportError) as ei:
        fetch(url, tmp_path)
    assert not (tmp_path / "dl.bin").exists(), "a refused download leaves no file"
    return ei.value.code


# ------------------------------------------------------------- the URL itself


@pytest.mark.parametrize(
    "url,code",
    [
        ("", "url_invalid"),
        ("not a url", "url_invalid"),
        ("ftp://example.com/a.csv", "url_invalid"),
        ("file:///etc/passwd", "url_invalid"),
        ("gopher://example.com/", "url_invalid"),
        ("http://", "url_invalid"),
        ("https://exa mple.com/a.csv", "url_invalid"),
        ("https://example.com/" + "a" * 3000, "url_invalid"),
        ("http://user:pw@example.com/a.csv", "url_has_credentials"),
        ("https://user@example.com/a.csv", "url_has_credentials"),
        ("http://example.com:8080/a.csv", "url_port_not_allowed"),
        ("https://example.com:22/a.csv", "url_port_not_allowed"),
        ("http://example.com:65536/a.csv", "url_invalid"),
    ],
)
def test_url_shape_is_refused_before_any_connection(url, code, tmp_path):
    with pytest.raises(UrlImportError) as ei:
        validate_url(url)
    assert ei.value.code == code


def test_standard_ports_are_fine():
    assert validate_url(" https://example.com:443/a.csv ") == "https://example.com:443/a.csv"
    assert validate_url("http://example.com:80/a.csv")


def test_github_and_google_sheets_links_are_rewritten():
    assert (
        normalise_url("https://github.com/o/r/blob/main/data/x.csv")
        == "https://raw.githubusercontent.com/o/r/main/data/x.csv"
    )
    assert normalise_url("https://raw.githubusercontent.com/o/r/main/x.csv").endswith("main/x.csv")
    pub = normalise_url("https://docs.google.com/spreadsheets/d/e/2PACX-abc/pubhtml?gid=0&single=true")
    assert pub.startswith("https://docs.google.com/spreadsheets/d/e/2PACX-abc/pub?")
    assert "output=csv" in pub and "gid=0" in pub and "single" not in pub
    pub2 = normalise_url("https://docs.google.com/spreadsheets/d/e/2PACX-abc/pub?output=html")
    assert "output=csv" in pub2 and "output=html" not in pub2
    share = normalise_url("https://docs.google.com/spreadsheets/d/1AbC_d/edit#gid=123")
    assert share == "https://docs.google.com/spreadsheets/d/1AbC_d/export?format=csv&gid=123"
    # Another host that merely looks similar is untouched.
    other = "https://evil.example/github.com/o/r/blob/main/x.csv"
    assert normalise_url(other) == other


# ---------------------------------------------------------- blocked addresses


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/a.csv",
        "http://127.1.2.3/a.csv",
        "http://localhost/a.csv",
        "http://foo.localhost/a.csv",
        "http://[::1]/a.csv",
        "http://10.0.0.5/a.csv",
        "http://172.16.3.4/a.csv",
        "http://192.168.1.10/a.csv",
        "http://100.64.0.1/a.csv",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://[fd00:ec2::254]/latest/",
        "http://[::ffff:127.0.0.1]/a.csv",
        "http://[::ffff:169.254.169.254]/a.csv",
        "http://0.0.0.0/a.csv",
        "http://224.0.0.1/a.csv",
    ],
)
def test_private_loopback_and_metadata_addresses_are_blocked(url, tmp_path, dns, monkeypatch):
    seen = serve(monkeypatch, lambda r: R(200, content=CSV))
    assert code_of(url, tmp_path) == "url_unreachable"
    assert seen == [], "nothing was requested"


def test_a_name_that_resolves_to_a_private_address_is_blocked(tmp_path, dns, monkeypatch):
    dns.table["intranet.example.com"] = ["10.1.2.3"]
    seen = serve(monkeypatch, lambda r: R(200, content=CSV))
    assert code_of("https://intranet.example.com/a.csv", tmp_path) == "url_unreachable"
    assert seen == []


def test_one_private_record_among_public_ones_blocks_the_name(tmp_path, dns, monkeypatch):
    dns.table["mixed.example.com"] = [PUBLIC, "192.168.0.9"]
    serve(monkeypatch, lambda r: R(200, content=CSV))
    assert code_of("https://mixed.example.com/a.csv", tmp_path) == "url_unreachable"


def test_dns_rebinding_between_the_check_and_the_connect_is_blocked(tmp_path, monkeypatch):
    """First lookup is public (passes the per-hop check), the connect-time one is private."""
    answers = iter([[PUBLIC], ["127.0.0.1"], ["127.0.0.1"]])

    def fake(host, port=0, *a, **k):
        ips = next(answers)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(egress, "_getaddrinfo", fake)
    # The real guarded transport: nothing is dialled because the second check refuses.
    assert code_of("http://rebind.example.com/a.csv", tmp_path) == "url_unreachable"


def test_unresolvable_host_is_unreachable(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise socket.gaierror("nope")

    monkeypatch.setattr(egress, "_getaddrinfo", boom)
    assert code_of("https://does-not-exist.example/a.csv", tmp_path) == "url_unreachable"


def test_operator_switch_does_not_open_metadata(tmp_path, dns, monkeypatch):
    monkeypatch.setenv("PYCARET_ALLOW_PRIVATE_EGRESS", "true")
    get_settings.cache_clear()
    serve(monkeypatch, lambda r: R(200, content=CSV))
    assert code_of("http://169.254.169.254/latest/", tmp_path) == "url_unreachable"


# ------------------------------------------------------------------ redirects


def test_redirect_to_a_private_address_is_blocked(tmp_path, dns, monkeypatch):
    def handler(req):
        if req.url.host == "public.example.com":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/"})
        return R(200, content=CSV)

    seen = serve(monkeypatch, handler)
    assert code_of("https://public.example.com/a.csv", tmp_path) == "url_unreachable"
    assert [r.url.host for r in seen] == ["public.example.com"], "the private hop is never sent"


def test_redirect_to_a_name_that_resolves_private_is_blocked(tmp_path, dns, monkeypatch):
    dns.table["internal.example.com"] = ["10.0.0.7"]

    def handler(req):
        if req.url.host == "public.example.com":
            return httpx.Response(301, headers={"location": "https://internal.example.com/x.csv"})
        return R(200, content=CSV)

    seen = serve(monkeypatch, handler)
    assert code_of("https://public.example.com/a.csv", tmp_path) == "url_unreachable"
    assert len(seen) == 1


def test_redirect_to_another_port_scheme_or_credentials_is_refused(tmp_path, dns, monkeypatch):
    for target, code in (
        ("http://public.example.com:9200/_cat", "url_port_not_allowed"),
        ("ftp://public.example.com/a.csv", "url_invalid"),
        ("http://u:p@public.example.com/a.csv", "url_has_credentials"),
    ):
        serve(
            monkeypatch,
            lambda req, t=target: httpx.Response(302, headers={"location": t})
            if req.url.path == "/a.csv"
            else R(200, content=CSV),
        )
        assert code_of("https://public.example.com/a.csv", tmp_path) == code


def test_relative_redirects_are_followed_and_re_checked(tmp_path, dns, monkeypatch):
    def handler(req):
        if req.url.path == "/a.csv":
            return httpx.Response(302, headers={"location": "/b.csv"})
        return R(200, content=CSV, headers={"content-type": "text/csv"})

    seen = serve(monkeypatch, handler)
    got = fetch("https://public.example.com/a.csv", tmp_path)
    assert got.format == "csv" and len(seen) == 2 and got.filename == "b.csv"


def test_at_most_three_redirects(tmp_path, dns, monkeypatch):
    seen = serve(
        monkeypatch,
        lambda req: httpx.Response(302, headers={"location": f"https://public.example.com/n{len(seen)}"}),
    )
    assert code_of("https://public.example.com/start", tmp_path) == "url_too_many_redirects"
    assert len(seen) == MAX_REDIRECTS + 1


def test_three_redirects_are_allowed(tmp_path, dns, monkeypatch):
    def handler(req):
        n = len(seen)
        if n <= MAX_REDIRECTS:
            return httpx.Response(302, headers={"location": f"https://public.example.com/n{n}"})
        return R(200, content=CSV)

    seen = serve(monkeypatch, handler)
    assert fetch("https://public.example.com/start", tmp_path).format == "csv"
    assert len(seen) == MAX_REDIRECTS + 1


# ----------------------------------------------------------------------- size


def test_too_big_stops_streaming_and_removes_the_file(tmp_path, dns, monkeypatch):
    sent = {"n": 0}

    def gen():
        for _ in range(1000):
            sent["n"] += 1
            yield b"x" * 4096

    serve(monkeypatch, lambda r: R(200, content=gen()))
    assert code_of("https://data.example.com/big.csv", tmp_path) == "url_too_large"
    assert sent["n"] < 20, "the download stopped near the cap, not at the end"


def test_declared_length_over_the_cap_is_refused_without_reading(tmp_path, dns, monkeypatch):
    def handler(req):
        def never():
            raise AssertionError("body must not be read")
            yield b""

        return R(200, headers={"content-length": str(10**9)}, content=never())

    serve(monkeypatch, handler)
    assert code_of("https://data.example.com/big.csv", tmp_path) == "url_too_large"


def test_cap_is_never_above_the_upload_cap(tmp_path, dns, monkeypatch):
    monkeypatch.setenv("PYCARET_URL_IMPORT_MAX_BYTES", str(10**10))
    get_settings.cache_clear()
    serve(
        monkeypatch,
        lambda r: R(200, headers={"content-length": str(65 * 1024 * 1024)}, content=b"a"),
    )
    assert code_of("https://data.example.com/big.csv", tmp_path) == "url_too_large"


def test_a_decompression_bomb_is_cut_at_the_cap(tmp_path, dns, monkeypatch):
    bomb = gzip.compress(b"0" * (20 * 1024 * 1024), compresslevel=9)
    assert len(bomb) < 32768, "small on the wire"
    serve(
        monkeypatch,
        lambda r: R(200, content=bomb, headers={"content-encoding": "gzip"}),
    )
    assert code_of("https://data.example.com/bomb.csv", tmp_path) == "url_too_large"


def test_gzip_and_deflate_bodies_are_decoded(tmp_path, dns, monkeypatch):
    import zlib

    for enc, body in (("gzip", gzip.compress(CSV)), ("deflate", zlib.compress(CSV))):
        serve(monkeypatch, lambda r, b=body, e=enc: R(200, content=b, headers={"content-encoding": e}))
        got = fetch("https://data.example.com/a.csv", tmp_path)
        assert got.path.read_bytes() == CSV and got.wire_bytes != got.size_bytes
        got.path.unlink()


def test_unknown_content_encoding_is_refused(tmp_path, dns, monkeypatch):
    serve(
        monkeypatch,
        lambda r: R(200, content=b"\x00\x01", headers={"content-encoding": "br"}),
    )
    assert code_of("https://data.example.com/a.csv", tmp_path) == "url_encoding_unsupported"


# ----------------------------------------------------------------------- time


def test_a_slow_drip_download_is_cut_by_the_total_timeout(tmp_path, dns, monkeypatch):
    monkeypatch.setenv("PYCARET_URL_IMPORT_TOTAL_TIMEOUT_SECONDS", "0.3")
    get_settings.cache_clear()

    def gen():
        for _ in range(200):
            time.sleep(0.05)
            yield b"a,b\n"

    serve(monkeypatch, lambda r: R(200, content=gen()))
    t0 = time.monotonic()
    assert code_of("https://slow.example.com/a.csv", tmp_path) == "url_timeout"
    assert time.monotonic() - t0 < 3


def test_transport_timeouts_and_connection_errors_are_coded(tmp_path, dns, monkeypatch):
    def timeout(req):
        raise httpx.ReadTimeout("slow", request=req)

    serve(monkeypatch, timeout)
    assert code_of("https://slow.example.com/a.csv", tmp_path) == "url_timeout"

    def refused(req):
        raise httpx.ConnectError("refused", request=req)

    serve(monkeypatch, refused)
    assert code_of("https://down.example.com/a.csv", tmp_path) == "url_unreachable"


def test_client_timeouts_come_from_settings(monkeypatch, tmp_path, dns):
    monkeypatch.setenv("PYCARET_URL_IMPORT_CONNECT_TIMEOUT_SECONDS", "2")
    monkeypatch.setenv("PYCARET_URL_IMPORT_READ_TIMEOUT_SECONDS", "3")
    get_settings.cache_clear()
    got: dict = {}

    def factory(timeout):
        got["t"] = timeout
        return httpx.Client(transport=httpx.MockTransport(lambda r: R(200, content=CSV)))

    monkeypatch.setattr(url_fetch, "_make_client", factory)
    fetch("https://data.example.com/a.csv", tmp_path)
    assert got["t"].connect == 2 and got["t"].read == 3


# ----------------------------------------------------------------------- type


def _html():
    return b"<!DOCTYPE html><html><head><title>Sign in</title></head><body>" + b"x" * 600


@pytest.mark.parametrize(
    "body,ctype,code",
    [
        (_html(), "text/html; charset=utf-8", "url_not_data"),
        (b"  \n<html><body>nope</body></html>" + b" " * 600, None, "url_not_data"),
        (b"a,b\n1,2\n", "text/html", "url_not_data"),
        (b"%PDF-1.7\n" + b"0" * 600, "application/pdf", "url_unsupported_type"),
        (b"\x89PNG\r\n\x1a\n" + b"0" * 600, "image/png", "url_unsupported_type"),
        (b"\xff\xd8\xff\xe0" + b"0" * 600, None, "url_unsupported_type"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 600, None, "url_unsupported_type"),
        (b"Rar!\x1a\x07" + b"0" * 600, None, "url_unsupported_type"),
        (b"a,b\n\x00\x01\x02\n" + b"0" * 600, None, "url_unsupported_type"),
        (b"a,b\n1,2\n", "video/mp4", "url_unsupported_type"),
        (b"", "text/csv", "url_not_data"),
    ],
)
def test_wrong_type_is_refused(body, ctype, code, tmp_path, dns, monkeypatch):
    headers = {"content-type": ctype} if ctype else {}
    serve(monkeypatch, lambda r: R(200, content=body, headers=headers))
    assert code_of("https://data.example.com/file", tmp_path) == code


def test_html_is_detected_from_the_first_bytes_before_the_download_ends(tmp_path, dns, monkeypatch):
    sent = {"n": 0}

    def gen():
        yield _html()
        for _ in range(100):
            sent["n"] += 1
            yield b"x" * 1000

    serve(monkeypatch, lambda r: R(200, content=gen()))
    assert code_of("https://data.example.com/page", tmp_path) == "url_not_data"
    assert sent["n"] == 0


def test_status_codes_are_coded(tmp_path, dns, monkeypatch):
    for status in (401, 403, 404, 429, 500):
        serve(monkeypatch, lambda r, s=status: httpx.Response(s, content=b"nope"))
        with pytest.raises(UrlImportError) as ei:
            fetch("https://data.example.com/a.csv", tmp_path)
        assert ei.value.code == "url_http_status" and ei.value.params == {"http_status": status}


# --------------------------------------------------------------- happy paths


def _parquet() -> bytes:
    pytest.importorskip("pyarrow")
    buf = io.BytesIO()
    pd.DataFrame({"a": [1, 2], "b": ["x", "y"]}).to_parquet(buf)
    return buf.getvalue()


def _xlsx() -> bytes:
    pytest.importorskip("openpyxl")
    buf = io.BytesIO()
    pd.DataFrame({"a": [1, 2]}).to_excel(buf, index=False)
    return buf.getvalue()


@pytest.mark.parametrize(
    "make,fmt",
    [
        (lambda: CSV, "csv"),
        (lambda: b"a\tb\n1\t2\n", "csv"),
        (lambda: b"\xef\xbb\xbfa;b\n1;2\n", "csv"),
        (lambda: b'[{"a": 1}, {"a": 2}]', "json"),
        (lambda: b'{"a": 1}\n{"a": 2}\n', "json"),
        (lambda: _parquet(), "parquet"),
        (lambda: _xlsx(), "excel"),
    ],
)
def test_supported_formats_are_sniffed_from_the_bytes(make, fmt, tmp_path, dns, monkeypatch):
    body = make()
    # The Content-Type and the extension lie: the bytes decide.
    serve(
        monkeypatch,
        lambda r: R(200, content=body, headers={"content-type": "application/octet-stream"}),
    )
    got = fetch("https://data.example.com/whatever.txt", tmp_path)
    assert got.format == fmt and got.size_bytes == len(body)
    assert got.final_url.startswith("https://data.example.com/")


def test_sniff_format_directly():
    assert sniff_format(b"PAR1....") == "parquet"
    assert sniff_format(b"PK\x03\x04..") == "excel"
    assert sniff_format(b"  [1]") == "json"
    assert sniff_format(b"id,name\n1,x") == "csv"


def test_no_credentials_or_cookies_are_sent(tmp_path, dns, monkeypatch):
    seen = serve(monkeypatch, lambda r: R(200, content=CSV))
    fetch("https://data.example.com/a.csv", tmp_path)
    sent = {k.lower() for k in seen[0].headers}
    assert not sent & {"authorization", "cookie", "x-api-key", "x-pycaret-key"}


def test_real_client_does_not_use_environment_proxies(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    client = url_fetch._make_client(httpx.Timeout(5))
    try:
        assert client.follow_redirects is False
        assert not client._mounts, "no proxy mounts"
    finally:
        client.close()


def test_download_slots_are_limited(monkeypatch):
    monkeypatch.setenv("PYCARET_URL_IMPORT_MAX_CONCURRENT", "1")
    get_settings.cache_clear()
    with url_fetch.download_slot():
        with pytest.raises(UrlImportError) as ei, url_fetch.download_slot():
            pass
        assert ei.value.code == "url_import_busy" and ei.value.status == 429
    with url_fetch.download_slot():
        pass


# ----------------------------------------------- review round: policy, one code, deadline


def test_private_and_unresolvable_names_get_the_same_answer(tmp_path, dns, monkeypatch):
    """One code and one message, so internal names cannot be probed."""
    dns.table["intranet.example.com"] = ["10.1.2.3"]
    serve(monkeypatch, lambda r: R(200, content=CSV))
    with pytest.raises(UrlImportError) as private:
        fetch("https://intranet.example.com/a.csv", tmp_path)

    def boom(*a, **k):
        raise socket.gaierror("nope")

    monkeypatch.setattr(egress, "_getaddrinfo", boom)
    with pytest.raises(UrlImportError) as missing:
        fetch("https://does-not-exist.example/a.csv", tmp_path)
    with pytest.raises(UrlImportError) as literal:
        fetch("http://127.0.0.1/a.csv", tmp_path)
    assert private.value.code == missing.value.code == literal.value.code == "url_unreachable"
    assert private.value.message == missing.value.message == literal.value.message
    assert private.value.status == missing.value.status == 422


def test_operator_private_egress_switches_never_apply_to_url_import(tmp_path, dns, monkeypatch):
    monkeypatch.setenv("PYCARET_ALLOW_PRIVATE_EGRESS", "true")
    monkeypatch.setenv("PYCARET_EGRESS_ALLOWED_HOSTS", "ollama.internal,10.0.0.0/8,127.0.0.1")
    get_settings.cache_clear()
    dns.table["ollama.internal"] = ["10.0.0.9"]
    seen = serve(monkeypatch, lambda r: R(200, content=CSV))
    for url in (
        "http://127.0.0.1/a.csv",
        "http://10.0.0.9/a.csv",
        "http://ollama.internal/a.csv",
        "http://localhost/a.csv",
    ):
        assert code_of(url, tmp_path) == "url_unreachable", url
    assert seen == []


def test_the_real_client_is_built_with_the_public_only_policy(monkeypatch):
    monkeypatch.setenv("PYCARET_ALLOW_PRIVATE_EGRESS", "true")
    get_settings.cache_clear()
    pol = url_fetch._policy()
    assert pol.allow_private is False and not pol.allowed_hosts and not pol.allowed_networks


def test_the_plan_cap_lowers_the_byte_cap(tmp_path, dns, monkeypatch):
    serve(monkeypatch, lambda r: R(200, content=b"a,b\n" + b"1,2\n" * 2000))  # about 8 KB
    with pytest.raises(UrlImportError) as ei:
        fetch_to_file("https://data.example.com/a.csv", tmp_path / "dl.bin", cap=2048)
    assert ei.value.code == "url_too_large"
    assert not (tmp_path / "dl.bin").exists()
    got = fetch_to_file("https://data.example.com/a.csv", tmp_path / "dl.bin", cap=1_000_000)
    assert got.size_bytes > 2048


def test_one_download_per_person(monkeypatch):
    with url_fetch.download_slot("user-1"):
        with pytest.raises(UrlImportError) as ei, url_fetch.download_slot("user-1"):
            pass
        assert ei.value.code == "url_import_busy"
        with url_fetch.download_slot("user-2"):  # somebody else is fine
            pass
    with url_fetch.download_slot("user-1"):  # released
        pass


def _trickle_server(chunks: bytes, pause: float):
    """A server that accepts and sends the response head one byte at a time."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    srv.settimeout(0.2)
    stop = threading.Event()

    def handle(conn):
        try:
            conn.recv(4096)
            for b in chunks:
                if stop.is_set():
                    break
                conn.send(bytes([b]))
                time.sleep(pause)
        except OSError:
            pass
        finally:
            conn.close()

    def run():
        while not stop.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                continue
            threading.Thread(target=handle, args=(c,), daemon=True).start()

    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1], stop, srv


def test_a_server_that_trickles_the_headers_is_cut_at_the_total_deadline(tmp_path, monkeypatch):
    """No single socket read times out (a byte every 0.2 s), yet the whole fetch stops on time."""
    monkeypatch.setenv("PYCARET_URL_IMPORT_TOTAL_TIMEOUT_SECONDS", "1")
    monkeypatch.setenv("PYCARET_URL_IMPORT_READ_TIMEOUT_SECONDS", "10")
    get_settings.cache_clear()
    port, stop, srv = _trickle_server(b"HTTP/1.1 200 OK\r\nX-Slow: " + b"a" * 5000, 0.2)
    monkeypatch.setattr(url_fetch, "ALLOWED_PORTS", (port,))
    monkeypatch.setattr(url_fetch, "_policy", lambda: egress.EgressPolicy(allow_private=True))
    try:
        t0 = time.monotonic()
        with pytest.raises(UrlImportError) as ei:
            fetch(f"http://127.0.0.1:{port}/a.csv", tmp_path)
        elapsed = time.monotonic() - t0
        assert ei.value.code == "url_timeout"
        assert elapsed < 4, f"took {elapsed:.1f}s"
        assert not (tmp_path / "dl.bin").exists()
        # The slot and the person's place are free again once the worker unwinds.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                with url_fetch.download_slot("someone"):
                    break
            except UrlImportError:
                time.sleep(0.1)
        else:
            raise AssertionError("slot was never released")
    finally:
        stop.set()
        srv.close()


def test_a_stuck_name_lookup_is_cut_at_the_deadline(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_URL_IMPORT_TOTAL_TIMEOUT_SECONDS", "1")
    get_settings.cache_clear()
    release = threading.Event()

    def hang(*a, **k):
        release.wait(20)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, 0))]

    monkeypatch.setattr(egress, "_getaddrinfo", hang)
    t0 = time.monotonic()
    try:
        with pytest.raises(UrlImportError) as ei:
            fetch("https://slow-dns.example.com/a.csv", tmp_path)
        assert ei.value.code == "url_timeout" and time.monotonic() - t0 < 4
    finally:
        release.set()


def test_a_blocked_body_read_is_cut_at_the_deadline(tmp_path, dns, monkeypatch):
    """The body stalls inside one read; closing the client at the deadline frees it."""
    monkeypatch.setenv("PYCARET_URL_IMPORT_TOTAL_TIMEOUT_SECONDS", "1")
    get_settings.cache_clear()
    closed = threading.Event()

    class Stalled(httpx.SyncByteStream):
        def __iter__(self):
            yield b"a,b\n"
            closed.wait(20)
            raise httpx.ReadError("closed")

        def close(self):
            closed.set()

    class Transport(httpx.BaseTransport):
        def handle_request(self, request):
            return httpx.Response(200, headers={"content-type": "text/csv"}, stream=Stalled())

        def close(self):
            closed.set()

    monkeypatch.setattr(
        url_fetch,
        "_make_client",
        lambda timeout: httpx.Client(transport=Transport(), timeout=timeout),
    )
    t0 = time.monotonic()
    with pytest.raises(UrlImportError) as ei:
        fetch("https://slow.example.com/a.csv", tmp_path)
    assert ei.value.code == "url_timeout" and time.monotonic() - t0 < 4
