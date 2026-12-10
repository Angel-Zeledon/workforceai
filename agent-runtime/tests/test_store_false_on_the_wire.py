"""store=false really goes out in the JSON body of the OpenAI request (not only in our kwargs)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.providers import ProviderConfig

pytest.importorskip("crewai")


class _Fake(BaseHTTPRequestHandler):
    bodies: list = []

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("content-length", 0))
        _Fake.bodies.append((self.path, json.loads(self.rfile.read(n) or b"{}")))
        out = json.dumps({
            "id": "c1", "object": "chat.completion", "created": 1, "model": "gpt-4.1",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "OK"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):  # silence
        pass


@pytest.fixture
def fake_openai(monkeypatch):
    _Fake.bodies = []
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    # the official endpoint is the SDK default; the environment variable is how a test points it at the fake server
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{srv.server_port}/v1")
    yield _Fake
    srv.shutdown()


def _call(cfg):
    from crewai import LLM

    from app.crewai_engine import CrewAIEngine

    kw = CrewAIEngine._llm_kwargs(cfg, 64, None)
    kw.pop("response_format", None)
    LLM(**kw).call([{"role": "user", "content": "hola"}])


def test_store_false_is_in_the_request_body(fake_openai):
    _call(ProviderConfig(id="openai", model="openai/gpt-4.1", api_key="k"))
    assert fake_openai.bodies, "the fake server received nothing"
    path, body = fake_openai.bodies[-1]
    assert path.endswith("/chat/completions")
    assert body.get("store") is False


def test_store_is_not_sent_when_switched_off(fake_openai, monkeypatch):
    monkeypatch.setenv("LLM_ZERO_RETENTION", "0")
    _call(ProviderConfig(id="openai", model="openai/gpt-4.1", api_key="k"))
    assert "store" not in fake_openai.bodies[-1][1]
