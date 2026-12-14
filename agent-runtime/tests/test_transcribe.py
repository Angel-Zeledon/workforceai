"""POST /v1/transcribe: dictation through the provider policy. Written to break it: zero retention or a region that no
audio-capable provider meets, a provider that cannot hear, audio that is not audio, a transcript the department's rules
forbid, and audio that must never be logged."""
from __future__ import annotations

import base64
import logging

import pytest
from fastapi.testclient import TestClient

from app import transcribe as tr
from app.main import create_app
from app.providers import ProviderConfig
from app.simulation import SimulationEngine

G = ProviderConfig("gemini", "gemini/gemini-3.6-flash", "k")
A = ProviderConfig("anthropic", "anthropic/claude-sonnet-5-5", "k")
AUDIO = base64.b64encode(b"RIFFfakeaudio" * 50).decode()


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for k in ("ALLOWED_PROVIDERS", "LLM_ZERO_RETENTION", "SIMULATION", "TRANSCRIBE_MODEL_GEMINI", "TRANSCRIBE_MODEL_OPENAI"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("app.providers.configured_providers", lambda: [A, G])
    monkeypatch.setattr("app.main.configured_providers", lambda: [A, G])
    calls = []

    def fake(cfg, audio, mime, lang):
        calls.append((cfg.id, len(audio), mime))
        return "hola mundo, mi correo es ana@example.com", 120, 12

    monkeypatch.setattr(tr, "litellm_call", fake)
    return calls


@pytest.fixture
def client():
    return TestClient(create_app(SimulationEngine(latency_scale=0)))


def body(**kw):
    return {"audio_b64": AUDIO, "mime": "audio/webm;codecs=opus", "lang": "es", **kw}


def test_dictation_returns_text_and_usage_from_an_audio_capable_provider(client, env):
    r = client.post("/v1/transcribe", json=body())
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["text"].startswith("hola mundo") and j["provider"] == "gemini" and j["usage"]["input_tokens"] == 120
    assert env == [("gemini", len(base64.b64decode(AUDIO)), "audio/webm;codecs=opus")]  # anthropic cannot hear: skipped


def test_zero_retention_region_and_allowed_providers_stop_it_before_any_call(client, env):
    assert client.post("/v1/transcribe", json=body(zero_retention_required=True)).json()["detail"]["code"] == "zero_retention_unavailable"
    r = client.post("/v1/transcribe", json=body(data_regions=["eu"], provider_regions={"gemini": "us"}))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "region_blocked"
    r = client.post("/v1/transcribe", json=body(allowed_providers=["anthropic"]))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "no_audio_provider"  # allowed, but it cannot hear
    r = client.post("/v1/transcribe", json=body(allowed_providers=[]))
    assert r.json()["detail"]["code"] == "no_allowed_provider"
    assert env == []
    ok = client.post("/v1/transcribe", json=body(zero_retention_required=True, zdr_attested=["gemini"]))
    assert ok.status_code == 200 and env


def test_dry_run_answers_whether_the_rules_allow_it_without_any_audio(client, env):
    assert client.post("/v1/transcribe", json={"dry_run": True}).json()["available"] is True
    r = client.post("/v1/transcribe", json={"dry_run": True, "zero_retention_required": True})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "zero_retention_unavailable" and env == []


def test_what_is_not_audio_is_refused(client, env):
    assert client.post("/v1/transcribe", json=body(mime="text/html")).json()["detail"]["code"] == "bad_audio"
    assert client.post("/v1/transcribe", json=body(audio_b64="not base64!!")).json()["detail"]["code"] == "bad_audio"
    big = base64.b64encode(b"x" * (tr.MAX_AUDIO_BYTES + 1)).decode()
    assert client.post("/v1/transcribe", json=body(audio_b64=big)).json()["detail"]["code"] == "bad_audio"
    assert env == []


def test_the_department_rules_apply_to_the_text_that_comes_back(client):
    blocked = client.post("/v1/transcribe", json=body(dlp_rules={"detectors": {"email": "block"}}))
    assert blocked.status_code == 422 and blocked.json()["detail"]["code"] == "data_policy_blocked"
    assert "ana@example.com" not in blocked.text
    strict = client.post("/v1/transcribe", json=body(pii_mode="strict", dlp_rules={"detectors": {"email": "mask"}})).json()
    assert "ana@example.com" not in strict["text"]


def test_the_audio_is_never_logged(client, caplog):
    caplog.set_level(logging.DEBUG)
    client.post("/v1/transcribe", json=body())
    client.post("/v1/transcribe", json=body(mime="text/html"))  # a validation path too
    assert AUDIO[:40] not in caplog.text


def test_a_failing_provider_falls_to_the_next_allowed_one(client, monkeypatch):
    O = ProviderConfig("openai", "openai/gpt-4.1", "k")
    monkeypatch.setattr("app.providers.configured_providers", lambda: [G, O])
    seen = []

    def fake(cfg, audio, mime, lang):
        seen.append(cfg.id)
        if cfg.id == "gemini":
            raise RuntimeError("503 service unavailable")
        return "texto", 10, 2

    monkeypatch.setattr(tr, "litellm_call", fake)
    r = client.post("/v1/transcribe", json=body())
    assert r.status_code == 200 and seen == ["gemini", "openai"] and r.json()["provider"] == "openai"
