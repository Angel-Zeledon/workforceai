"""Every failure of a real model call has a stable code the customer can understand (no provider text, no
exception names, no keys). No network: the per-provider call is scripted."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app import crewai_engine
from app.engine import estimate_cost
from app.main import create_app
from app.models import RunTaskRequest, StructuredOutput, TaskResult, Usage
from app.providers import ProviderConfig, ProviderError, candidates, policy_from_request
from conftest import run_req

PLATFORM = [ProviderConfig("deepseek", "deepseek/deepseek-chat", "platform-key")]
ENV = ("SIMULATION", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "KIMI_API_KEY",
       "CUSTOM_LLM_API_KEY", "CUSTOM_LLM_BASE_URL", "MODEL", "MODEL_PROVIDER_ORDER", "ALLOWED_PROVIDERS")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(crewai_engine, "PROVIDER_RETRY_BACKOFF_S", 0)


def req(**extra):
    return RunTaskRequest.model_validate({**run_req("legal"), **extra})


# ------------------------------------------------------------------ fail closed: the own key could not be opened
def test_byo_only_with_an_unreadable_own_key_never_uses_the_platform_key():
    # the backend sends the credential with an empty key when it cannot decrypt it, so the runtime refuses it
    p = policy_from_request(req(provider_credentials=[{"provider": "openai", "api_key": ""}], byo_only=True), "legal")
    with pytest.raises(ProviderError) as e:
        candidates(PLATFORM, p)
    assert e.value.code == "provider_auth" and e.value.key_source == "own"
    assert e.value.detail()["key_source"] == "own"


def test_byo_only_without_any_credential_fails_closed_too():
    p = policy_from_request(req(byo_only=True), "legal")
    with pytest.raises(ProviderError) as e:
        candidates(PLATFORM, p)
    assert e.value.code == "provider_auth" and e.value.key_source == "own"


def test_credentials_sent_but_all_unusable_do_not_fall_back_to_the_platform():
    p = policy_from_request(req(provider_credentials=[{"provider": "openai", "api_key": "  "}]), "legal")
    with pytest.raises(ProviderError) as e:
        candidates(PLATFORM, p)
    assert e.value.code == "provider_auth" and e.value.key_source == "own"


def test_one_usable_own_key_among_unusable_ones_still_works():
    p = policy_from_request(req(provider_credentials=[{"provider": "openai", "api_key": ""},
                                                      {"provider": "anthropic", "api_key": "sk-ant-own-1234567890"}],
                                byo_only=True), "legal")
    assert [c.id for c in candidates(PLATFORM, p)] == ["anthropic"]


def test_no_credentials_and_not_byo_only_still_uses_the_platform():
    p = policy_from_request(req(), "legal")
    assert [c.id for c in candidates(PLATFORM, p)] == ["deepseek"]
