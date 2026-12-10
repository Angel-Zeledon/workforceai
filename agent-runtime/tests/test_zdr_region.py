"""Zero retention per provider and data residency: both are applied in candidates(), so no fallback can go around them."""
import pytest

from app.providers import (
    ERR_REGION_BLOCKED, ERR_ZERO_RETENTION, ProviderConfig, ProviderError, ProviderPolicy, candidates, is_azure_endpoint,
    policy_from_request, sends_store_false, zdr_mode,
)

AZURE = "https://acme.openai.azure.com/openai/v1"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("ALLOWED_PROVIDERS", "LLM_ZERO_RETENTION", "MODEL_PROVIDER_ORDER") + tuple(
            f"PROVIDER_REGION_{p}" for p in ("OPENAI", "ANTHROPIC", "DEEPSEEK", "CUSTOM", "GEMINI", "KIMI")):
        monkeypatch.delenv(k, raising=False)


def cfgs():
    return [ProviderConfig("anthropic", "anthropic/claude-sonnet-5-5", "k"),
            ProviderConfig("deepseek", "deepseek/deepseek-chat", "k"),
            ProviderConfig("openai", "openai/gpt-4.1", "k"),
            ProviderConfig("custom", "openai/gpt-4.1", "k", base_url=AZURE),
            ProviderConfig("gemini", "openai/gemini-3.6-flash", "k", base_url="https://g.example/v1")]


def ids(order):
    return [c.id for c in order]


# ---- what the flag does per provider ----
def test_only_openai_official_endpoint_is_request_controlled():
    assert zdr_mode(ProviderConfig("openai", "openai/gpt-4.1", "k")) == "request"
    for c in cfgs():
        if c.id != "openai":
            assert zdr_mode(c) == "contract", c.id
    # an OpenAI-compatible proxy behind "openai" is not the official endpoint
    assert zdr_mode(ProviderConfig("openai", "openai/gpt-4.1", "k", base_url="https://proxy.example/v1")) == "contract"


def test_azure_gets_store_false_but_still_needs_the_contract():
    azure = ProviderConfig("custom", "openai/gpt-4.1", "k", base_url=AZURE)
    assert is_azure_endpoint(AZURE) and not is_azure_endpoint("https://evil.example/x.openai.azure.com.evil.io/v1")
    assert sends_store_false(azure)
    assert zdr_mode(azure) == "contract"
    assert not sends_store_false(ProviderConfig("anthropic", "anthropic/x", "k"))


def test_switching_the_env_flag_off_removes_the_request_control(monkeypatch):
    monkeypatch.setenv("LLM_ZERO_RETENTION", "0")
    assert zdr_mode(ProviderConfig("openai", "openai/gpt-4.1", "k")) == "contract"


# ---- mandatory zero retention ----
def test_not_mandatory_changes_nothing():
    assert ids(candidates(cfgs(), ProviderPolicy())) == ["anthropic", "deepseek", "openai", "custom", "gemini"]


def test_mandatory_without_attestation_leaves_only_openai():
    assert ids(candidates(cfgs(), ProviderPolicy(zero_retention_required=True))) == ["openai"]


def test_attestation_unlocks_that_provider_only():
    out = candidates(cfgs(), ProviderPolicy(zero_retention_required=True, zdr_attested=("anthropic",)))
    assert ids(out) == ["anthropic", "openai"]


def test_mandatory_blocks_when_nobody_can_promise_it():
    only = [c for c in cfgs() if c.id in ("anthropic", "deepseek")]
    with pytest.raises(ProviderError) as e:
        candidates(only, ProviderPolicy(zero_retention_required=True))
    assert e.value.code == ERR_ZERO_RETENTION and e.value.status_code == 422


def test_an_attestation_for_a_provider_not_configured_does_not_help():
    only = [c for c in cfgs() if c.id == "deepseek"]
    with pytest.raises(ProviderError):
        candidates(only, ProviderPolicy(zero_retention_required=True, zdr_attested=("anthropic",)))


def test_mandatory_openai_without_flag_is_blocked(monkeypatch):
    monkeypatch.setenv("LLM_ZERO_RETENTION", "0")
    with pytest.raises(ProviderError) as e:
        candidates([ProviderConfig("openai", "openai/gpt-4.1", "k")], ProviderPolicy(zero_retention_required=True))
    assert e.value.code == ERR_ZERO_RETENTION


# ---- residency ----
def test_no_regions_no_restriction():
    assert len(candidates(cfgs(), ProviderPolicy())) == 5


def test_undeclared_region_never_satisfies_a_rule():
    with pytest.raises(ProviderError) as e:
        candidates(cfgs(), ProviderPolicy(data_regions=("eu",)))
    assert e.value.code == ERR_REGION_BLOCKED


def test_declared_region_selects_providers():
    pol = ProviderPolicy(data_regions=("eu",), provider_regions=(("anthropic", "eu"), ("custom", "eu"), ("openai", "us")))
    assert ids(candidates(cfgs(), pol)) == ["anthropic", "custom"]


def test_operator_env_declares_region(monkeypatch):
    monkeypatch.setenv("PROVIDER_REGION_DEEPSEEK", "EU")
    assert ids(candidates(cfgs(), ProviderPolicy(data_regions=("eu",)))) == ["deepseek"]


def test_organization_declaration_wins_over_operator_env(monkeypatch):
    monkeypatch.setenv("PROVIDER_REGION_DEEPSEEK", "eu")
    pol = ProviderPolicy(data_regions=("eu",), provider_regions=(("deepseek", "cn"),))
    with pytest.raises(ProviderError):
        candidates([c for c in cfgs() if c.id == "deepseek"], pol)


def test_fallback_provider_cannot_bypass_the_region():
    """The failover loop walks candidates(): a provider outside the region is not in it, so it can never be the fallback."""
    pol = ProviderPolicy(data_regions=("eu",), provider_regions=(("anthropic", "eu"), ("openai", "us"),
                                                                 ("deepseek", "cn")), preferred=("openai",))
    assert ids(candidates(cfgs(), pol)) == ["anthropic"]


def test_region_and_zdr_combine():
    pol = ProviderPolicy(data_regions=("eu",), provider_regions=(("anthropic", "eu"), ("openai", "us")),
                         zero_retention_required=True)
    with pytest.raises(ProviderError) as e:  # anthropic is in the EU but without contract; openai has ZDR but is in the US
        candidates(cfgs(), pol)
    assert e.value.code == ERR_ZERO_RETENTION
    ok = ProviderPolicy(data_regions=("eu",), provider_regions=(("anthropic", "eu"), ("openai", "us")),
                        zero_retention_required=True, zdr_attested=("anthropic",))
    assert ids(candidates(cfgs(), ok)) == ["anthropic"]


def test_byo_credentials_follow_the_same_rules():
    own = ProviderConfig("anthropic", "anthropic/x", "own", byo=True)
    pol = ProviderPolicy(credentials=(own,), byo_only=True, zero_retention_required=True)
    with pytest.raises(ProviderError):
        candidates([], pol)


def test_policy_from_request_reads_the_new_fields():
    class Req:
        zero_retention_required = True
        zdr_attested = ["Anthropic", "anthropic"]
        data_regions = ["EU", "eu"]
        provider_regions = {"Anthropic": "EU", "custom": " "}
        allowed_providers = None

    p = policy_from_request(Req())
    assert p.zero_retention_required and p.zdr_attested == ("anthropic",) and p.data_regions == ("eu",)
    assert p.provider_regions == (("anthropic", "eu"),)


def test_azure_request_kwargs_carry_store_false_and_other_providers_do_not():
    from app.crewai_engine import CrewAIEngine

    az = CrewAIEngine._llm_kwargs(ProviderConfig("custom", "openai/gpt-4.1", "k", base_url=AZURE), 64, None)
    assert az.get("additional_params") == {"store": False}
    for pid, model in (("anthropic", "anthropic/claude-sonnet-5-5"), ("deepseek", "deepseek/deepseek-chat")):
        assert "additional_params" not in CrewAIEngine._llm_kwargs(ProviderConfig(pid, model, "k"), 64, None)
    oa = CrewAIEngine._llm_kwargs(ProviderConfig("openai", "openai/gpt-4.1", "k"), 64, None)
    assert oa.get("additional_params") == {"store": False}
