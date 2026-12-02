"""The audit log never buffers uploads or inference bodies (production hotfix)."""

from __future__ import annotations

import json

import pytest

from pycaret_server import audit
from pycaret_server.audit import AUDIT_BODY_CAP, AuditLogMiddleware
from pycaret_server.request_hygiene import RequestHygieneMiddleware


def _run(app, path, ctype, chunks, content_length=True, method="POST"):
    """Drive ``app`` over raw ASGI; returns (scope, bytes the app saw, bytes handed out)."""
    total = sum(len(c) for c in chunks)
    headers = [(b"content-type", ctype.encode())]
    if content_length:
        headers.append((b"content-length", str(total).encode()))
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "client": ("1.2.3.4", 1),
    }
    queue = list(chunks)
    handed = [0]

    async def receive():
        if not queue:
            return {"type": "http.disconnect"}
        c = queue.pop(0)
        handed[0] += len(c)
        return {"type": "http.request", "body": c, "more_body": bool(queue)}

    sent: list[dict] = []

    async def send(m):
        sent.append(m)

    import asyncio

    asyncio.run(app(scope, receive, send))
    return scope, sent, handed


class _Echo:
    """Reads the whole body, answers 200 with its length and sha-ish checksum."""

    def __init__(self):
        self.body = b""

    async def __call__(self, scope, receive, send):
        body = b""
        while True:
            m = await receive()
            body += m.get("body", b"")
            if not m.get("more_body"):
                break
        self.body = body
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


@pytest.fixture
def rows(monkeypatch):
    captured: list[dict | None] = []
    monkeypatch.setattr(
        AuditLogMiddleware,
        "_persist",
        lambda self, scope, status, path, method, payload: captured.append(payload),
    )
    return captured


def test_20mb_multipart_is_not_read_by_audit(rows):
    chunks = [b"x" * (1024 * 1024)] * 20
    echo = _Echo()
    scope, _sent, handed = _run(
        AuditLogMiddleware(echo), "/api/v1/data-sources/upload", "multipart/form-data; boundary=b", chunks
    )
    assert scope["audit_bytes_read"] == 0
    assert len(echo.body) == 20 * 1024 * 1024
    assert rows[0]["_body_stored"] is False
    assert rows[0]["_body_bytes"] == 20 * 1024 * 1024
    assert rows[0]["_content_type"].startswith("multipart/form-data")


@pytest.mark.parametrize("ctype", ["application/octet-stream", "application/x-www-form-urlencoded", "text/csv"])
def test_other_content_types_never_read(rows, ctype):
    echo = _Echo()
    scope, _s, _h = _run(AuditLogMiddleware(echo), "/api/v1/backups/restore", ctype, [b"a" * 5000])
    assert scope["audit_bytes_read"] == 0
    assert len(echo.body) == 5000
    assert "a" * 10 not in json.dumps(rows[0])


def test_big_json_is_passed_intact_and_not_stored(rows):
    body = json.dumps({"name": "x", "blob": "y" * (AUDIT_BODY_CAP * 4)}).encode()
    chunks = [body[i : i + 8192] for i in range(0, len(body), 8192)]
    echo = _Echo()
    # no Content-Length (chunked): audit may read at most cap + one chunk
    scope, _s, _h = _run(
        AuditLogMiddleware(echo), "/api/v1/projects", "application/json", chunks, content_length=False
    )
    assert echo.body == body
    assert scope["audit_bytes_read"] <= AUDIT_BODY_CAP + 8192
    assert "yyyy" not in json.dumps(rows[0])
    assert rows[0]["_body_stored"] is False


def test_declared_big_json_not_read_at_all(rows):
    body = json.dumps({"blob": "y" * (AUDIT_BODY_CAP * 2)}).encode()
    echo = _Echo()
    scope, _s, _h = _run(AuditLogMiddleware(echo), "/api/v1/projects", "application/json", [body])
    assert scope["audit_bytes_read"] == 0
    assert echo.body == body
    assert rows[0]["_body_bytes"] == len(body)


def test_small_json_payload_is_scrubbed_and_replayed(rows):
    body = json.dumps({"name": "n", "password": "hunter2"}).encode()
    echo = _Echo()
    _run(AuditLogMiddleware(echo), "/api/v1/projects", "application/json", [body])
    assert echo.body == body
    assert rows[0]["name"] == "n"
    assert "hunter2" not in json.dumps(rows[0])


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/deployments/abc/predict",
        "/api/v1/public/deployments/abc/predict",
        "/api/v1/batch-predictions",
    ],
)
def test_predict_bodies_never_stored(rows, path):
    body = json.dumps({"rows": [{"img": "QUJD" * 100}]}).encode()
    echo = _Echo()
    scope, _s, _h = _run(AuditLogMiddleware(echo), path, "application/json", [body])
    assert scope["audit_bytes_read"] == 0
    assert echo.body == body
    assert "QUJD" not in json.dumps(rows[0])


def test_hygiene_still_refuses_nul_and_does_not_touch_uploads():
    echo = _Echo()
    app = RequestHygieneMiddleware(echo)
    _scope, sent, _h = _run(app, "/api/v1/x", "application/json", [b'{"a": "b\u0000c"}'])
    assert sent[0]["status"] == 422

    echo = _Echo()
    big = [b"\x00\u0000NaN" * 1000] * 5
    _run(RequestHygieneMiddleware(echo), "/api/v1/up", "multipart/form-data; boundary=b", big)
    assert echo.body == b"".join(big)


def test_hygiene_oversize_json_passes_through_untouched():
    from pycaret_server import request_hygiene as rh

    echo = _Echo()
    chunks = [b'{"a": "' + b"z" * 1000, b"z" * 1000 + b'"}']
    old = rh._SCAN_CAP
    rh._SCAN_CAP = 500
    try:
        _run(RequestHygieneMiddleware(echo), "/api/v1/x", "application/json", chunks, content_length=False)
    finally:
        rh._SCAN_CAP = old
    assert echo.body == b"".join(chunks)


def test_audit_module_exports():
    assert audit.AUDIT_BODY_CAP == 16 * 1024
