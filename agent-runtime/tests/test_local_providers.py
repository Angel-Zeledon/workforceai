"""On-premise models: vLLM, Ollama, LM Studio, TGI and Azure OpenAI as first-class providers, and what a LOCAL endpoint
can (and cannot) promise about zero retention and residency. Everything here is pure logic: no network, no real keys."""
import os

import pytest

from app.engine import estimate_cost
from app.gateway import GatewayConfig, apply_tier
from app.providers import (
    ERR_NO_ALLOWED_PROVIDER, ERR_REGION_BLOCKED, ERR_ZERO_RETENTION, KNOWN_PROVIDERS, ProviderConfig, ProviderError,
    ProviderPolicy, candidates, config_from_credential, configured_providers, global_order, is_local_endpoint,
    is_private_host, litellm_model, vision_capable, zdr_mode,
)

LOCALS = ("vllm", "ollama", "lmstudio", "tgi")
ENV_PREFIXES = ("VLLM", "OLLAMA", "LMSTUDIO", "TGI", "AZURE_OPENAI")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith(ENV_PREFIXES) or k.startswith(("PROVIDER_REGION_", "MODEL_TIER_")) or k in (
                "ALLOWED_PROVIDERS", "MODEL_PROVIDER_ORDER", "OFFLINE_MODE", "ON_PREM_REGION", "PREFER_LOCAL_MODELS",
                "LOCAL_ENDPOINT_HOSTS", "LOCAL_ENDPOINT_DOMAINS", "LLM_ZERO_RETENTION", "DEEPSEEK_API_KEY", "GEMINI_API_KEY",
                "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "KIMI_API_KEY", "CUSTOM_LLM_BASE_URL", "MODEL"):
            monkeypatch.delenv(k, raising=False)


def cfg(pid, base, model="openai/m"):
    return ProviderConfig(pid, model, "not-needed", base_url=base)


# ---- they exist and are configured from the environment ----
def test_all_local_ids_are_known_providers():
    for p in LOCALS + ("azure_openai",):
        assert p in KNOWN_PROVIDERS


def test_each_local_server_is_configured_by_its_base_url(monkeypatch):
    monkeypatch.setenv("VLLM_BASE_URL", "http://vllm.models.svc:8000/v1")
    monkeypatch.setenv("VLLM_MODEL", "meta-llama/Llama-3.3-70B-Instruct")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://10.0.4.7:11434/v1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3:32b")
    monkeypatch.setenv("LMSTUDIO_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("TGI_BASE_URL", "http://tgi:8080/v1")
    got = {c.id: c for c in configured_providers()}
    assert set(got) == set(LOCALS)
    assert got["vllm"].model == "openai/meta-llama/Llama-3.3-70B-Instruct"
    assert got["ollama"].model == "openai/qwen3:32b"
    assert got["lmstudio"].api_key == "not-needed"  # no key needed on the customer's own network


def test_without_a_base_url_a_local_provider_is_not_configured(monkeypatch):
    monkeypatch.setenv("VLLM_API_KEY", "x")
    assert configured_providers() == []


def test_azure_needs_both_endpoint_and_key(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_BASE_URL", "https://acme.openai.azure.com/openai/v1")
    assert configured_providers() == []
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k" * 20)
    monkeypatch.setenv("AZURE_OPENAI_MODEL", "gpt-4.1")
    (c,) = configured_providers()
    assert c.id == "azure_openai" and c.model == "openai/gpt-4.1"


def test_litellm_model_uses_the_openai_protocol():
    for p in LOCALS + ("azure_openai",):
        assert litellm_model(p, "llama3") == "openai/llama3"
        assert litellm_model(p, "openai/llama3") == "openai/llama3"


def test_organization_own_credential_for_a_local_server():
    class Cred:
        provider, api_key, base_url, model = "vllm", "", "http://vllm:8000/v1", "mistral"
    c = config_from_credential(Cred())
    assert c is not None and c.base_url == "http://vllm:8000/v1" and c.byo
    Cred.base_url = ""  # no endpoint: unusable
    assert config_from_credential(Cred()) is None


def test_prefer_local_models_puts_the_customers_own_models_first(monkeypatch):
    assert global_order()[0] == "gemini"
    monkeypatch.setenv("PREFER_LOCAL_MODELS", "true")
    assert set(global_order()[:4]) == set(LOCALS)


# ---- model tiers map to local models ----
def test_tiers_map_to_local_models(monkeypatch):
    monkeypatch.setenv("MODEL_TIER_SMALL_OLLAMA", "llama3.2:3b")
    monkeypatch.setenv("MODEL_TIER_LARGE_VLLM", "llama-3.3-70b")
    assert apply_tier(cfg("ollama", "http://ollama:11434/v1", "openai/qwen3:32b"), "small", GatewayConfig()).model == "openai/llama3.2:3b"
    assert apply_tier(cfg("vllm", "http://vllm:8000/v1"), "large", GatewayConfig()).model == "openai/llama-3.3-70b"
    org = GatewayConfig(tiers={"small": {"vllm": "phi-4-mini"}})
    assert apply_tier(cfg("vllm", "http://vllm:8000/v1"), "small", org).model == "openai/phi-4-mini"


# ---- what is local ----
@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "10.1.2.3", "172.20.0.5", "192.168.1.9", "vllm", "gpu01.corp.local",
                                  "llm.models.svc.cluster.local", "[::1]", "fd00::5"])
def test_private_hosts(host):
    assert is_private_host(host.strip("[]"))


@pytest.mark.parametrize("host", ["api.openai.com", "8.8.8.8", "llm.example.com", "acme.openai.azure.com", ""])
def test_public_hosts_are_not_private(host):
    assert not is_private_host(host)


def test_operator_can_declare_internal_names(monkeypatch):
    monkeypatch.setenv("LOCAL_ENDPOINT_DOMAINS", "ai.bigcorp.com")
    monkeypatch.setenv("LOCAL_ENDPOINT_HOSTS", "special.example.org")
    assert is_private_host("gpu.ai.bigcorp.com") and is_private_host("special.example.org")
    assert not is_private_host("evilai.bigcorp.com")  # a suffix match needs the dot boundary


def test_a_local_provider_pointed_at_a_public_address_is_not_local():
    assert is_local_endpoint(cfg("vllm", "http://10.0.0.9:8000/v1"))
    assert not is_local_endpoint(cfg("vllm", "https://api.somecloud.com/v1"))
    assert not is_local_endpoint(cfg("openai", "http://10.0.0.9:8000/v1"))  # only the on-prem ids can be local
    assert not is_local_endpoint(cfg("custom", "http://10.0.0.9:8000/v1"))


def test_azure_is_local_only_when_the_operator_declares_private_link(monkeypatch):
    az = cfg("azure_openai", "https://acme.openai.azure.com/openai/v1")
    assert not is_local_endpoint(az)
    monkeypatch.setenv("AZURE_OPENAI_PRIVATE", "true")
    assert is_local_endpoint(az)
    assert not is_local_endpoint(cfg("azure_openai", "https://evil.example.com/v1"))  # the declaration covers Azure hosts only


# ---- zero retention is satisfied by local providers, and only by them ----
def policy(**kw):
    return ProviderPolicy(**kw)


def test_zero_retention_is_met_by_a_local_endpoint_without_attestation():
    order = candidates([cfg("vllm", "http://vllm:8000/v1"), cfg("anthropic", None, "anthropic/c")],
                       policy(zero_retention_required=True))
    assert [c.id for c in order] == ["vllm"]
    assert zdr_mode(cfg("vllm", "http://vllm:8000/v1")) == "local"


def test_zero_retention_is_not_met_by_a_misconfigured_public_endpoint():
    with pytest.raises(ProviderError) as e:
        candidates([cfg("vllm", "https://api.somecloud.com/v1")], policy(zero_retention_required=True))
    assert e.value.code == ERR_ZERO_RETENTION


def test_azure_public_still_needs_the_contract_azure_private_does_not(monkeypatch):
    az = cfg("azure_openai", "https://acme.openai.azure.com/openai/v1")
    with pytest.raises(ProviderError):
        candidates([az], policy(zero_retention_required=True))
    assert [c.id for c in candidates([az], policy(zero_retention_required=True, zdr_attested=("azure_openai",)))] == ["azure_openai"]
    monkeypatch.setenv("AZURE_OPENAI_PRIVATE", "true")
    assert [c.id for c in candidates([az], policy(zero_retention_required=True))] == ["azure_openai"]


# ---- residency: a local model cannot break a region rule ----
def test_local_region_defaults_to_onprem_and_blocks_a_named_region_rule():
    with pytest.raises(ProviderError) as e:
        candidates([cfg("ollama", "http://ollama:11434/v1")], policy(data_regions=("mx",)))
    assert e.value.code == ERR_REGION_BLOCKED  # the rule says Mexico, the install did not say where it is


def test_operator_declares_where_the_data_center_is(monkeypatch):
    monkeypatch.setenv("ON_PREM_REGION", "mx")
    assert [c.id for c in candidates([cfg("ollama", "http://ollama:11434/v1")], policy(data_regions=("mx",)))] == ["ollama"]
    with pytest.raises(ProviderError):  # the same install cannot satisfy a rule for another region
        candidates([cfg("ollama", "http://ollama:11434/v1")], policy(data_regions=("eu",)))


def test_without_a_declared_region_the_install_is_just_onprem():
    assert candidates([cfg("ollama", "http://ollama:11434/v1")], policy(data_regions=("onprem",)))


def test_a_public_endpoint_never_inherits_the_on_prem_region(monkeypatch):
    monkeypatch.setenv("ON_PREM_REGION", "mx")
    with pytest.raises(ProviderError) as e:
        candidates([cfg("vllm", "https://api.somecloud.com/v1")], policy(data_regions=("mx",)))
    assert e.value.code == ERR_REGION_BLOCKED


def test_region_rule_cannot_be_bypassed_by_fallback_order(monkeypatch):
    monkeypatch.setenv("ON_PREM_REGION", "mx")
    configs = [cfg("anthropic", None, "anthropic/c"), cfg("vllm", "http://vllm:8000/v1")]
    assert [c.id for c in candidates(configs, policy(data_regions=("mx",)))] == ["vllm"]


# ---- offline (air-gapped): only the customer's perimeter may answer ----
def test_offline_mode_excludes_every_cloud_provider(monkeypatch):
    monkeypatch.setenv("OFFLINE_MODE", "true")
    configs = [cfg("anthropic", None, "anthropic/c"), cfg("openai", None, "openai/gpt"), cfg("vllm", "http://vllm:8000/v1")]
    assert [c.id for c in candidates(configs, policy())] == ["vllm"]
    with pytest.raises(ProviderError) as e:
        candidates(configs[:2], policy())
    assert e.value.code == ERR_NO_ALLOWED_PROVIDER


def test_offline_mode_cannot_be_overridden_by_the_organization_policy(monkeypatch):
    monkeypatch.setenv("OFFLINE_MODE", "true")
    with pytest.raises(ProviderError):
        candidates([cfg("anthropic", None, "anthropic/c")], policy(allowed=("anthropic",)))


# ---- cost and capabilities ----
def test_local_models_cost_nothing_unless_the_customer_sets_an_internal_rate(monkeypatch):
    assert estimate_cost(1_000_000, 1_000_000, "openai/llama", "vllm") == 0
    monkeypatch.setenv("VLLM_PRICE_IN_PER_M", "0.2")
    monkeypatch.setenv("VLLM_PRICE_OUT_PER_M", "0.4")
    assert round(estimate_cost(1_000_000, 1_000_000, "openai/llama", "vllm"), 2) == 0.6


def test_vision_is_off_for_local_models_unless_declared(monkeypatch):
    c = cfg("ollama", "http://ollama:11434/v1", "openai/llava")
    assert not vision_capable(c)
    monkeypatch.setenv("OLLAMA_VISION", "true")
    assert vision_capable(c)


def test_provider_daily_cap_skips_the_provider_at_its_limit(monkeypatch):
    from app import providers as P
    monkeypatch.setenv("PROVIDER_DAILY_USD_CAP_OPENAI", "1.0")
    P._spend.clear()
    cfgs = [P.ProviderConfig("openai", "gpt-4.1", "k"), P.ProviderConfig("vllm", "openai/m", "x", "http://10.0.0.5:8000/v1")]
    pol = P.ProviderPolicy()
    assert [c.id for c in P.candidates(cfgs, pol)] == ["openai", "vllm"]
    P.record_provider_spend("openai", 1.2)
    assert [c.id for c in P.candidates(cfgs, pol)] == ["vllm"]
    P._spend.clear()
