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


# ------------------------------------------------------------------ real calls: one code per cause
SECRET = "sk-proj-LEAKYabcdefghijklmnop1234567890"
KEYS = {"code", "message", "key_source", "ref", "providers_tried", "allowed_providers", "configured_providers"}


class FakeProviderError(Exception):
    def __init__(self, text, status=None):
        super().__init__(text)
        self.status_code = status


def engine(monkeypatch, outcomes, providers):
    pytest.importorskip("crewai")
    eng = crewai_engine.CrewAIEngine(providers=providers)
    calls = []

    def fake_once(cfg, **kw):
        calls.append(cfg.id)
        out = outcomes[cfg.id]
        if isinstance(out, Exception):
            raise out
        res = TaskResult(output=StructuredOutput(summary="ok", confidence=0.9))
        return res, Usage(model=cfg.model, input_tokens=1, output_tokens=1,
                          cost_usd=estimate_cost(1, 1, cfg.model, cfg.id), duration_ms=1, provider=cfg.id)

    monkeypatch.setattr(eng, "_kickoff_once", fake_once)
    eng.calls = calls
    return eng


def no_retries(monkeypatch):
    monkeypatch.setattr(crewai_engine, "PROVIDER_RATE_LIMIT_RETRIES", 0)
    monkeypatch.setattr(crewai_engine, "PROVIDER_RETRIES", 0)
    monkeypatch.setattr(crewai_engine, "PROVIDER_OVERLOAD_RETRIES", 0)


def one(monkeypatch, exc, *, byo=False):
    no_retries(monkeypatch)
    cfgs = [ProviderConfig("deepseek", "deepseek/deepseek-chat", SECRET, byo=byo)]
    eng = engine(monkeypatch, {"deepseek": exc}, cfgs)
    with pytest.raises(ProviderError) as e:
        asyncio.run(eng.run_task(req()))
    return e.value


@pytest.mark.parametrize("exc,code,status", [
    (FakeProviderError(f"AuthenticationError: Incorrect API key provided: {SECRET}", 401), "provider_auth", 424),
    (FakeProviderError("401 expired_secret_key: the secret key has expired"), "provider_auth", 424),
    (FakeProviderError("PermissionDeniedError: forbidden", 403), "provider_auth", 424),
    (FakeProviderError("insufficient_quota: You exceeded your current quota, check billing", 429),
     "provider_no_balance", 402),
    (FakeProviderError("Insufficient Balance", 402), "provider_no_balance", 402),
    (FakeProviderError("NotFoundError: The model `gpt-9` does not exist", 404), "provider_model_not_found", 422),
    (FakeProviderError("PermissionDeniedError: you do not have access to model gpt-9", 403),
     "provider_model_not_found", 422),
    (FakeProviderError("ContentPolicyViolationError: blocked by the safety filter"), "provider_content_blocked", 422),
    (FakeProviderError("RateLimitError: 429 too many requests", 429), "provider_rate_limited", 429),
    (FakeProviderError("InternalServerError: 503 service unavailable", 503), "provider_unavailable", 502),
    (FakeProviderError("APIConnectionError: connection reset by peer"), "provider_unavailable", 502),
    (FakeProviderError("ReadTimeout: request timed out"), "model_timeout", 504),
    (ValueError("Expecting value: line 1 column 1 (char 0)"), "model_bad_output", 502),
    (RuntimeError("something nobody expected"), "internal", 500),
])
def test_each_cause_has_its_code_status_and_clean_message(monkeypatch, exc, code, status):
    err = one(monkeypatch, exc)
    assert (err.code, err.status_code) == (code, status)
    d = err.detail()
    assert KEYS <= set(d) and d["providers_tried"] == ["deepseek"] and d["ref"]
    low = d["message"].lower()
    assert SECRET not in str(d) and "sk-" not in str(d)
    assert all(w not in low for w in ("error", "exception", "401", "429", "503", "incorrect", "expired_secret"))
    assert len(d["message"]) < 90


def test_key_source_is_platform_for_the_environment_key_and_own_for_the_byo_key(monkeypatch):
    auth = FakeProviderError("401 invalid api key", 401)
    assert one(monkeypatch, auth, byo=False).detail()["key_source"] == "platform"
    assert one(monkeypatch, auth, byo=True).detail()["key_source"] == "own"


def test_key_source_is_empty_when_own_and_platform_keys_are_mixed(monkeypatch):
    no_retries(monkeypatch)
    cfgs = [ProviderConfig("deepseek", "deepseek/deepseek-chat", "k1", byo=True),
            ProviderConfig("anthropic", "anthropic/claude-sonnet-4-5", "k2", byo=False)]
    auth = FakeProviderError("401 invalid api key", 401)
    eng = engine(monkeypatch, {"deepseek": auth, "anthropic": auth}, cfgs)
    with pytest.raises(ProviderError) as e:
        asyncio.run(eng.run_task(req()))
    assert e.value.code == "provider_auth" and e.value.key_source == ""


def test_mixed_causes_report_the_one_that_matters_most(monkeypatch):
    no_retries(monkeypatch)
    cfgs = [ProviderConfig("deepseek", "deepseek/deepseek-chat", "k1", byo=True),
            ProviderConfig("anthropic", "anthropic/claude-sonnet-4-5", "k2")]
    eng = engine(monkeypatch, {"deepseek": FakeProviderError("503 service unavailable", 503),
                               "anthropic": FakeProviderError("401 invalid api key", 401)}, cfgs)
    with pytest.raises(ProviderError) as e:
        asyncio.run(eng.run_task(req()))
    # auth outranks unavailable, and the key source is the one of the provider that failed that way
    assert e.value.code == "provider_auth" and e.value.key_source == "platform"
    assert e.value.tried == ["deepseek", "anthropic"]


def test_severity_order():
    from app.providers import worst_code
    order = ["provider_auth", "provider_no_balance", "provider_model_not_found", "provider_content_blocked",
             "provider_rate_limited", "provider_unavailable", "model_timeout"]
    for i, c in enumerate(order):
        assert worst_code(order[i:]) == c and worst_code(reversed(order[i:])) == c


def test_rate_limit_carries_retry_after_but_not_in_the_message(monkeypatch):
    err = one(monkeypatch, FakeProviderError("429 RESOURCE_EXHAUSTED. Please retry in 7s.", 429))
    assert err.code == "provider_rate_limited" and err.detail()["retry_after_s"] == 7.0
    assert "7" not in err.message


def test_the_raw_text_goes_to_the_log_with_the_same_ref(monkeypatch, caplog):
    caplog.set_level("WARNING")
    err = one(monkeypatch, FakeProviderError(f"AuthenticationError: bad key {SECRET}", 401))
    logged = [r.getMessage() for r in caplog.records if f"ref={err.ref}" in r.getMessage()]
    assert logged and "AuthenticationError" in logged[-1] and SECRET not in logged[-1]


# ------------------------------------------------------------------ HTTP: the detail is always a dict
def client_for(eng):
    return TestClient(create_app(eng), raise_server_exceptions=False)


def test_http_detail_is_a_dict_with_the_contract_keys(monkeypatch):
    no_retries(monkeypatch)
    cfgs = [ProviderConfig("deepseek", "deepseek/deepseek-chat", SECRET)]
    eng = engine(monkeypatch, {"deepseek": FakeProviderError(f"AuthenticationError {SECRET}", 401)}, cfgs)
    with client_for(eng) as c:
        r = c.post("/v1/run-task", json=run_req("legal"))
    d = r.json()["detail"]
    assert r.status_code == 424 and isinstance(d, dict) and KEYS <= set(d)
    assert d["code"] == "provider_auth" and d["key_source"] == "platform"
    assert SECRET not in r.text and "AuthenticationError" not in r.text


def test_unclassified_engine_failure_is_internal_with_a_ref_and_no_text():
    class Boom:
        mode = "live"

        async def run_task(self, req):
            raise RuntimeError(f"db password={SECRET} exploded")

    with client_for(Boom()) as c:
        r = c.post("/v1/run-task", json=run_req("legal"))
    d = r.json()["detail"]
    assert r.status_code == 500 and d["code"] == "internal" and d["ref"] and isinstance(d, dict)
    assert "exploded" not in r.text and SECRET not in r.text


def test_invalid_json_from_the_model_is_model_bad_output_not_engine_error():
    class Bad:
        mode = "live"

        async def run_task(self, req):
            raise ValueError("Expecting value: line 1 column 1 (char 0)")

    with client_for(Bad()) as c:
        r = c.post("/v1/run-task", json=run_req("legal"))
    d = r.json()["detail"]
    assert r.status_code == 502 and d["code"] == "model_bad_output" and "Expecting" not in r.text


def test_empty_plan_and_empty_answer_are_model_bad_output():
    from app.crewai_engine import bad_output
    e = bad_output("el plan generado no contiene tareas validas")
    assert e.code == "model_bad_output" and e.status_code == 502 and "plan" not in e.message


def test_call_budget_detail_has_the_common_keys_too():
    from app.cost_control import CallBudgetError

    class Over:
        mode = "live"

        async def run_task(self, req):
            raise CallBudgetError(kind="run_task", model="m", input_tokens=1, max_tokens=1, estimated_usd=2.0,
                                  allowance_usd=1.0)

    with client_for(Over()) as c:
        d = c.post("/v1/run-task", json=run_req("legal")).json()["detail"]
    assert d["code"] == "call_budget_exceeded" and "key_source" in d and "providers_tried" in d


def test_validation_and_token_errors_are_dicts_too(monkeypatch):
    monkeypatch.setenv("SIMULATION", "true")
    monkeypatch.setenv("RUNTIME_TOKEN", "t0ken")
    from app.simulation import SimulationEngine
    c = TestClient(create_app(SimulationEngine(latency_scale=0)))
    r = c.post("/v1/run-task", json={})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "internal"
    r = c.post("/v1/run-task", json={}, headers={"Authorization": "Bearer t0ken"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "internal" and r.json()["detail"]["errors"]


def test_no_allowed_provider_is_422_with_the_contract_keys():
    with pytest.raises(ProviderError) as e:
        candidates(PLATFORM, policy_from_request(req(allowed_providers=["anthropic"]), "legal"))
    assert e.value.code == "no_allowed_provider" and e.value.status_code == 422 and KEYS <= set(e.value.detail())
