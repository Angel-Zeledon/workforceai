import hashlib
import hmac
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest  # noqa: E402

from aiworkforce import ApiError, Client, authorize_url, exchange_code, new_pkce, verify_webhook  # noqa: E402


@pytest.fixture
def fake():
    """A fake server of the public API: records requests, answers from `replies` (a list of (status, body, headers))."""
    seen, replies = [], []

    class H(BaseHTTPRequestHandler):
        def _do(self):
            n = int(self.headers.get("Content-Length") or 0)
            seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": self.rfile.read(n).decode()})
            status, body, headers = replies.pop(0) if replies else (200, {}, {})
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = _do

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", seen, replies
    srv.shutdown()


def test_chat_sends_bearer_and_acting_person_and_names_the_agent(fake):
    base, seen, replies = fake
    replies.append((200, {"status": "answered", "agent": "Contabilidad", "answer": "Listo", "sources": ["a.pdf"], "request_id": "r1"}, {}))
    a = Client(base, "aiwk_live_x", on_behalf_of="ana@acme.com").chat("¿saldo?", wait_seconds=5, idempotency_key="k1")
    assert a.agent == "Contabilidad" and a.sources == ["a.pdf"] and a.request_id == "r1"
    s = seen[0]
    assert s["path"] == "/api/public/v1/chat"
    assert s["headers"]["Authorization"] == "Bearer aiwk_live_x"
    assert s["headers"]["X-On-Behalf-Of"] == "ana@acme.com"
    assert s["headers"]["Idempotency-Key"] == "k1"
    assert json.loads(s["body"]) == {"text": "¿saldo?", "wait_seconds": 5}


def test_errors_carry_a_stable_code(fake):
    base, _, replies = fake
    replies.append((403, {"code": "on_behalf_refused", "message": "No puede actuar por esa persona."}, {}))
    with pytest.raises(ApiError) as e:
        Client(base, "t").chat("x")
    assert e.value.status == 403 and e.value.code == "on_behalf_refused" and "persona" in e.value.message


def test_get_retries_on_429_but_post_does_not(fake):
    base, seen, replies = fake
    waits = []
    replies += [(429, {"code": "rate_limited"}, {"Retry-After": "1"}), (200, {"items": []}, {})]
    assert Client(base, "t", sleep=waits.append).agents() == {"items": []}
    assert len(seen) == 2 and waits == [1]
    replies.append((500, {}, {}))
    with pytest.raises(ApiError):
        Client(base, "t").submit("hola")
    assert len(seen) == 3


def test_oauth_pkce_and_code_exchange(fake):
    base, seen, replies = fake
    verifier, challenge = new_pkce()
    assert hashlib.sha256(verifier.encode()).digest().hex() and 43 <= len(verifier) <= 128
    url = authorize_url("https://w.acme.com/", "app1", "https://app/cb", ["chat:write"], "s", challenge)
    assert "code_challenge_method=S256" in url and "scope=chat%3Awrite" in url
    replies.append((200, {"access_token": "aiwu_1", "refresh_token": "aiwr_1", "token_type": "Bearer", "expires_in": 3600, "scope": "chat:write"}, {}))
    t = exchange_code(base, "app1", "c", verifier, "https://app/cb")
    assert t["access_token"] == "aiwu_1"
    assert "grant_type=authorization_code" in seen[0]["body"] and f"code_verifier={verifier}" in seen[0]["body"]
    replies.append((400, {"error": "invalid_grant"}, {}))
    with pytest.raises(ApiError) as e:
        exchange_code(base, "app1", "c", verifier, "https://app/cb")
    assert e.value.code == "invalid_grant"


def _sign(secret, t, body):
    return f"t={t},v1=" + hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()


def test_webhook_verification():
    secret, body, now = "whsec_test", b'{"id":"e1","type":"request.done"}', 1_800_000_000
    assert verify_webhook(secret, _sign(secret, now, body), body, now=now)
    assert not verify_webhook(secret, _sign(secret, now, body), body + b" ", now=now)
    assert not verify_webhook("whsec_other", _sign(secret, now, body), body, now=now)
    assert not verify_webhook(secret, _sign(secret, now - 3600, body), body, now=now), "replay"
    assert not verify_webhook(secret, _sign(secret, now + 3600, body), body, now=now)
    assert not verify_webhook(secret, "garbage", body, now=now)
    assert verify_webhook(secret, _sign(secret, now, body) + ",v1=" + "0" * 64, body, now=now), "rotation"
