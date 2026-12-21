"""Which models a department may use: every rule must hold, a fallback or a tier is never a way around them."""
from __future__ import annotations

import pytest

from app.model_access import AccessRule, fit, permits, rules_from_request
from app.providers import ProviderConfig, ProviderError, ProviderPolicy, candidates, policy_from_request
from app.semantic_cache import policy_fingerprint
from tests.test_gateway import Fake, Req, call, clean, gw  # noqa: F401  (clean: autouse environment)

LOCAL = ProviderConfig("ollama", "openai/llama3.2:3b", base_url="http://10.0.0.5:11434/v1")
PUBLIC = ProviderConfig("ollama", "openai/llama3.2:3b", base_url="https://ollama.example.com/v1")
CLOUD = ProviderConfig("openai", "openai/gpt-4.1", "k")
ONLY_LOCAL = (AccessRule("local"),)
GPT41 = (AccessRule("list", ("openai/gpt-4.1",)),)


def ids(configs, rules=()):
    return [c.id for c in candidates(configs, ProviderPolicy(access=rules))]


def test_no_rules_changes_nothing():
    assert ids([CLOUD, LOCAL]) == ["openai", "ollama"]


def test_local_only_drops_the_cloud_and_public_self_hosted():
    assert ids([CLOUD, LOCAL], ONLY_LOCAL) == ["ollama"]
    with pytest.raises(ProviderError) as e:
        ids([CLOUD, PUBLIC], ONLY_LOCAL)
    assert e.value.code == "department_model_unavailable" and e.value.status_code == 422


def test_every_rule_must_hold():
    with pytest.raises(ProviderError):
        ids([CLOUD, LOCAL], (AccessRule("local"), AccessRule("list", ("openai/*",))))
    assert ids([CLOUD, LOCAL], (AccessRule("local"), AccessRule("list", ("openai/*", "ollama/*")))) == ["ollama"]


def test_a_listed_model_replaces_the_normal_one():
    p = ProviderPolicy(access=(AccessRule("list", ("openai/gpt-4.1-mini",)),))
    assert candidates([CLOUD], p)[0].model == "openai/gpt-4.1-mini"


def test_the_replacement_also_meets_the_other_rules():
    rules = (AccessRule("list", ("openai/a", "openai/b")), AccessRule("list", ("openai/b",)))
    assert fit(CLOUD, rules).model == "openai/b"
    assert fit(CLOUD, (AccessRule("list", ("openai/a",)), AccessRule("list", ("openai/b",)))) is None


def test_the_role_model_is_held_to_the_list():
    p = ProviderPolicy(access=GPT41, role_model="openai/gpt-5")
    assert candidates([CLOUD], p)[0].model == "openai/gpt-4.1"


def test_malformed_rules_deny():
    deny = (AccessRule("deny"),)
    assert rules_from_request(None) == () and rules_from_request([]) == ()
    for raw in ("x", {}, [1], [{"mode": "other"}], [{"mode": "list"}], [{"mode": "list", "models": "openai/*"}], [{"mode": "local"}, {}]):
        assert rules_from_request(raw) == deny, raw
    assert not permits(LOCAL, deny) and fit(LOCAL, deny) is None


def test_the_rules_come_from_the_request_and_separate_the_cache():
    p = policy_from_request(Req(model_access=[{"mode": "local"}]))
    assert p.access == ONLY_LOCAL
    assert policy_fingerprint(p) != policy_fingerprint(policy_from_request(Req()))


def test_a_tier_cannot_pick_a_model_outside_the_list():
    eng = Fake([CLOUD])
    call(eng, "route", ProviderPolicy(access=GPT41, gateway=gw(tiers={"small": {"openai": "gpt-4.1-nano"}})))
    assert eng.calls == [("openai", "openai/gpt-4.1")]


def test_local_down_never_reaches_the_cloud():
    eng = Fake([LOCAL, CLOUD], fail={("ollama", LOCAL.model): ConnectionError("connection refused")})
    with pytest.raises(ProviderError) as e:
        call(eng, "chat", ProviderPolicy(access=ONLY_LOCAL))
    assert {c[0] for c in eng.calls} == {"ollama"}
    assert e.value.code == "department_model_unavailable"


def test_an_answer_says_whether_it_stayed_inside():
    assert call(Fake([LOCAL]), "chat", ProviderPolicy())[1].local is True
    assert call(Fake([CLOUD]), "chat", ProviderPolicy())[1].local is False
