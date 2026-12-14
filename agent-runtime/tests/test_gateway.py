"""AI gateway: model tiers, prompt caching and the semantic cache. Written to break them: an answer served to another
department, a fallback tier that goes around region or zero retention, a cache that confuses two different amounts."""
from __future__ import annotations

import pytest

from app import semantic_cache as sc
from app.crewai_engine import CrewAIEngine, _PROMPT_CACHE
from app.gateway import (GatewayConfig, METRICS, SemanticConfig, apply_tier, gateway_from_request, tier_for)
from app.models import Usage, _Base  # noqa: F401
from app.providers import (ERR_MODEL_MISSING, ERR_REGION_BLOCKED, ERR_ZERO_RETENTION, ProviderConfig, ProviderError,
                           ProviderPolicy, policy_from_request)
from pydantic import BaseModel


class Out(BaseModel):
    text: str = ""


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ("ALLOWED_PROVIDERS", "LLM_ZERO_RETENTION", "MODEL_PROVIDER_ORDER", "SEMANTIC_CACHE", "PROMPT_CACHE",
              "LLM_DIRECT_CALL", "ADAPTIVE_ROUTING", "ADAPTIVE_SMALL_TOKENS") + tuple(f"MODEL_TIER_{t}_{p}" for t in ("SMALL", "LARGE")
                                         for p in ("OPENAI", "ANTHROPIC", "DEEPSEEK", "CUSTOM", "GEMINI")) + tuple(
            f"PROVIDER_REGION_{p}" for p in ("OPENAI", "ANTHROPIC", "DEEPSEEK", "CUSTOM", "GEMINI", "KIMI")):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("app.crewai_engine.PROVIDER_RETRY_BACKOFF_S", 0)
    sc.CACHE.clear()
    METRICS.reset()
    yield
    sc.CACHE.clear()


A = ProviderConfig("anthropic", "anthropic/claude-sonnet-5-5", "k")
O = ProviderConfig("openai", "openai/gpt-4.1", "k")
D = ProviderConfig("deepseek", "deepseek/deepseek-chat", "k")
TIERS = {"small": {"anthropic": "claude-haiku-4-5", "openai": "gpt-4.1-mini"},
         "large": {"anthropic": "claude-opus-5-5", "openai": "gpt-5"}}


class Req:
    """Stands in for a request: only the gateway fields."""

    def __init__(self, **kw):
        self.__dict__.update(kw)


def gw(**kw) -> GatewayConfig:
    return gateway_from_request(Req(model_tiers=kw.pop("tiers", TIERS), gateway=kw or None))


class Fake(CrewAIEngine):
    """An engine whose single provider call is a fake: records (provider, model) and can fail on demand."""

    def __init__(self, providers, fail=None):
        self.providers, self._llms = providers, {}
        self.calls: list[tuple[str, str]] = []
        self.fail = fail or {}

    def _kickoff_once(self, cfg, **kw):
        self.calls.append((cfg.id, cfg.model))
        exc = self.fail.get((cfg.id, cfg.model))
        if exc:
            raise exc
        return Out(text=f"answer from {cfg.model}"), Usage(model=cfg.model, input_tokens=100, output_tokens=10,
                                                            cost_usd=0.01, duration_ms=1, provider=cfg.id)


def call(eng, kind, policy=None, **kw):
    base = dict(role="r", goal="g", backstory="system", description="resume esto", expected="json", schema=Out, kind=kind)
    base.update(kw)
    return eng._kickoff(policy=policy or ProviderPolicy(gateway=gw()), **base)


# ------------------------------------------------------------------ tiers
def test_nothing_configured_changes_nothing():
    eng = Fake([A, O])
    parsed, usage = call(eng, "route", ProviderPolicy())
    assert eng.calls == [("anthropic", "anthropic/claude-sonnet-5-5")] and usage.tier is None


def test_small_for_routing_large_for_planning_standard_for_the_rest():
    eng = Fake([A])
    assert call(eng, "route")[1].tier == "small" and eng.calls[-1][1] == "anthropic/claude-haiku-4-5"
    assert call(eng, "summarize")[1].tier == "small"
    assert call(eng, "plan")[1].tier == "large" and eng.calls[-1][1] == "anthropic/claude-opus-5-5"
    u = call(eng, "run_task")[1]
    assert u.tier is None and eng.calls[-1][1] == "anthropic/claude-sonnet-5-5"


def test_the_org_can_move_a_kind_between_tiers():
    g = gw(tier_by_kind={"run_task": "large", "plan": "standard"})
    assert tier_for("run_task", 10, g) == "large" and tier_for("plan", 10, g) == "standard"
    assert tier_for("route", 10, g) == "small"


def test_adaptive_routing_sends_short_chat_to_small_but_never_a_long_one():
    g = gw(adaptive={"enabled": True, "small_max_tokens": 500})
    assert tier_for("chat", 300, g) == "small" and tier_for("chat", 900, g) == "standard"
    assert tier_for("run_task", 100, g) == "standard"  # execution never adaptive
    assert tier_for("chat", 100, gw()) == "standard"  # off unless asked


def test_fallback_provider_uses_its_own_tier_model():
    eng = Fake([A, O], fail={("anthropic", "anthropic/claude-haiku-4-5"): ValueError("x")})
    # a non-transient, non-model failure: the next provider answers with ITS small model
    import app.crewai_engine as ce
    ce.failure_code  # noqa: B018
    parsed, usage = call(eng, "route")
    assert eng.calls == [("anthropic", "anthropic/claude-haiku-4-5"), ("openai", "openai/gpt-4.1-mini")]
    assert usage.provider == "openai" and usage.tier == "small"


def test_model_not_available_falls_back_to_the_normal_model_of_the_same_provider_only():
    nf = RuntimeError("404 model not found: claude-haiku-4-5")
    eng = Fake([A, O], fail={("anthropic", "anthropic/claude-haiku-4-5"): nf})
    parsed, usage = call(eng, "route")
    assert eng.calls == [("anthropic", "anthropic/claude-haiku-4-5"), ("anthropic", "anthropic/claude-sonnet-5-5")]
    assert usage.tier is None and usage.model == "anthropic/claude-sonnet-5-5"
    # any other failure of the small model must NOT silently re-run on the normal model of the same provider
    eng2 = Fake([A, O], fail={("anthropic", "anthropic/claude-haiku-4-5"): ValueError("bad")})
    call(eng2, "route")
    assert ("anthropic", "anthropic/claude-sonnet-5-5") not in eng2.calls


def test_tier_cannot_add_a_provider_or_go_around_the_allowed_list():
    # openai is not configured: a tier table naming it changes nothing and never calls it
    eng = Fake([A])
    call(eng, "route")
    assert {c[0] for c in eng.calls} == {"anthropic"}
    # allowed list excludes anthropic: candidates() would raise before any tier
    eng = Fake([A, O])
    with pytest.raises(ProviderError):
        eng._kickoff(policy=ProviderPolicy(allowed=("deepseek",), gateway=gw()), role="r", goal="g", backstory="s",
                     description="d", expected="e", schema=Out, kind="route")
    assert eng.calls == []


def test_region_and_zero_retention_apply_to_every_tier():
    # only openai is in the EU; the small tier of anthropic must never be used even though a small model exists for it
    pol = ProviderPolicy(gateway=gw(), data_regions=("eu",), provider_regions=(("openai", "eu"), ("anthropic", "us")))
    eng = Fake([A, O])
    for kind in ("route", "plan", "run_task"):
        call(eng, kind, pol)
    assert {c[0] for c in eng.calls} == {"openai"}
    pol = ProviderPolicy(gateway=gw(), data_regions=("eu",), provider_regions=(("openai", "us"),))
    with pytest.raises(ProviderError) as e:
        call(Fake([A, O]), "route", pol)
    assert e.value.code == ERR_REGION_BLOCKED
    # zero retention: only openai (request-controlled) or an attested provider, on every tier
    pol = ProviderPolicy(gateway=gw(), zero_retention_required=True)
    eng = Fake([A, O])
    for kind in ("route", "plan"):
        call(eng, kind, pol)
    assert {c[0] for c in eng.calls} == {"openai"}
    with pytest.raises(ProviderError) as e:
        call(Fake([A, D]), "plan", ProviderPolicy(gateway=gw(), zero_retention_required=True))
    assert e.value.code == ERR_ZERO_RETENTION


def test_the_role_model_the_org_chose_beats_a_tier():
    p = ProviderPolicy(gateway=gw(), role_model="anthropic/claude-sonnet-5-5")
    eng = Fake([A])
    call(eng, "plan", p)
    assert eng.calls[-1][1] == "anthropic/claude-sonnet-5-5"


def test_operator_env_tiers_serve_platform_keys_not_the_orgs_own_endpoint(monkeypatch):
    monkeypatch.setenv("MODEL_TIER_SMALL_OPENAI", "gpt-4.1-nano")
    g = gw(tiers={})
    assert apply_tier(O, "small", g).model == "openai/gpt-4.1-nano"
    mine = ProviderConfig("openai", "openai/my-ft", "k", byo=True)
    assert apply_tier(mine, "small", g).model == "openai/my-ft"
    # but the org's own table does apply to its own key
    assert apply_tier(mine, "small", gw(tiers={"small": {"openai": "my-small"}})).model == "openai/my-small"


def test_org_adaptive_value_replaces_the_installations_and_without_one_the_installation_decides(monkeypatch):
    # nothing from the org: the installation's default (off unless ADAPTIVE_ROUTING)
    assert tier_for("chat", 100, gw()) == "standard"
    monkeypatch.setenv("ADAPTIVE_ROUTING", "1")
    assert tier_for("chat", 100, gw()) == "small"
    # the org says off: it wins over the installation
    assert tier_for("chat", 100, gw(adaptive={"enabled": False})) == "standard"
    # the org says on while the installation is off
    monkeypatch.setenv("ADAPTIVE_ROUTING", "0")
    assert tier_for("chat", 100, gw(adaptive={"enabled": True})) == "small"
    monkeypatch.setenv("ADAPTIVE_SMALL_TOKENS", "50")
    assert gw(adaptive={"enabled": True}).adaptive_small_tokens == 100  # clamped to the floor
    assert gw(adaptive={"enabled": True, "small_max_tokens": 700}).adaptive_small_tokens == 700


def test_department_ceiling_lowers_the_tier_and_never_raises_it():
    g = gw(max_tier="standard")
    assert tier_for("plan", 10, g) == "standard"      # large capped
    assert tier_for("route", 10, g) == "small"        # already below
    assert tier_for("run_task", 10, g) == "standard"
    s = gw(max_tier="small")
    assert tier_for("plan", 10, s) == "small" and tier_for("run_task", 10, s) == "small"
    assert tier_for("plan", 10, gw(max_tier="large")) == "large"
    assert tier_for("plan", 10, gw(max_tier="nonsense")) == "large"  # a malformed ceiling is ignored


def test_the_ceiling_reaches_the_model_actually_called():
    eng = Fake([A])
    call(eng, "plan", ProviderPolicy(gateway=gw(max_tier="standard")))
    assert eng.calls[-1][1] == "anthropic/claude-sonnet-5-5"  # not the large model
    call(eng, "plan", ProviderPolicy(gateway=gw()))
    assert eng.calls[-1][1] == "anthropic/claude-opus-5-5"


def test_the_org_can_choose_the_model_of_the_standard_tier():
    g = gw(tiers={"standard": {"anthropic": "claude-sonnet-4-5"}})
    assert apply_tier(A, "standard", g).model == "anthropic/claude-sonnet-4-5"
    assert apply_tier(O, "standard", g) is O  # no choice for that provider: its normal model
    eng = Fake([A])
    call(eng, "run_task", ProviderPolicy(gateway=g))
    assert eng.calls[-1][1] == "anthropic/claude-sonnet-4-5"


def test_the_installations_routing_is_reported_for_the_screen_never_with_keys(monkeypatch, client):
    monkeypatch.setenv("MODEL_TIER_SMALL_OLLAMA", "llama3.2:3b")
    monkeypatch.setenv("MODEL_TIER_LARGE_OPENAI", "gpt-5")
    monkeypatch.setenv("MODEL_PROVIDER_ORDER", "ollama,openai")
    monkeypatch.setenv("ADAPTIVE_ROUTING", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-should-never-show")
    r = client.get("/healthz").json()["routing"]
    assert r["tiers"] == {"small": {"ollama": "llama3.2:3b"}, "large": {"openai": "gpt-5"}}
    assert r["order"][:2] == ["ollama", "openai"] and r["adaptive"] is True and r["adaptive_small"] == 1200
    assert "sk-secret" not in str(client.get("/healthz").json())


def test_malformed_tier_tables_are_ignored():
    g = gateway_from_request(Req(model_tiers={"small": {"openai": "bad name; rm -rf"}, "weird": {"x": "y"}, "large": "no"},
                                 gateway={"tier_by_kind": {"route": "huge"}, "semantic_cache": {"enabled": "yes"}}))
    assert g.tiers == {} and g.tier_by_kind == {} and not g.semantic.enabled
    assert gateway_from_request(Req()).semantic.enabled is False


# ------------------------------------------------------------------ semantic cache
SEM = {"semantic_cache": {"enabled": True, "threshold": 0.92}}


def pol(scope="org1|fin|ag1|perm-a", **kw):
    return ProviderPolicy(gateway=gw(tiers={}, **{**SEM, **kw.pop("g", {})}), cache_scope=scope, **kw)


DESC = "Resume la conversacion del equipo de compras sobre el contrato de limpieza del edificio norte y el plan de pagos"


def test_off_by_default_even_with_a_scope():
    eng = Fake([A])
    p = ProviderPolicy(gateway=gw(tiers={}), cache_scope="s")
    call(eng, "summarize", p, description=DESC)
    call(eng, "summarize", p, description=DESC)
    assert len(eng.calls) == 2


def test_hit_and_miss_with_metrics_and_zero_cost():
    eng = Fake([A])
    parsed, u1 = call(eng, "summarize", pol(), description=DESC)
    assert u1.semantic_cache == "miss"
    parsed2, u2 = call(eng, "summarize", pol(), description=DESC + ".")
    assert len(eng.calls) == 1 and u2.semantic_cache == "hit" and u2.cost_usd == 0 and u2.input_tokens == 0
    assert parsed2.text == parsed.text
    m = METRICS.snapshot()
    assert m["semantic_cache.hit"] == 1 and m["semantic_cache.miss"] == 1 and m["semantic_cache.store.summarize"] == 1


def test_BREAK_another_department_never_gets_the_answer():
    eng = Fake([A])
    call(eng, "summarize", pol("org1|fin|ag1|perm"), description=DESC)
    for other in ("org1|rrhh|ag1|perm", "org2|fin|ag1|perm", "org1|fin|ag2|perm", "org1|fin|ag1|perm-wider", ""):
        before = len(eng.calls)
        _, u = call(eng, "summarize", pol(other), description=DESC)
        assert len(eng.calls) == before + 1 and u.semantic_cache != "hit", other


def test_BREAK_a_different_total_is_never_the_same_question():
    eng = Fake([A])
    base = "Resume esta factura del proveedor de limpieza: total a pagar $1,200.00 con vencimiento el 15/03/2026 ref 8841"
    call(eng, "summarize", pol(), description=base)
    for variant in (base.replace("1,200", "1,900"), base.replace("15/03", "16/03"), base.replace("8841", "8842")):
        before = len(eng.calls)
        _, u = call(eng, "summarize", pol(), description=variant)
        assert len(eng.calls) == before + 1 and u.semantic_cache != "hit", variant


def test_BREAK_a_similar_looking_but_different_request_is_a_miss():
    eng = Fake([A])
    a = "Resume el contrato de limpieza del edificio norte y el plan de pagos acordado con el proveedor actual"
    b = "Resume el contrato de seguridad del edificio sur y el plan de pagos acordado con el proveedor anterior"
    c = "Resume el contrato de limpieza del edificio norte y el plan de pagos acordado con el proveedor actual no"
    call(eng, "summarize", pol(), description=a)
    _, u = call(eng, "summarize", pol(), description=b)
    assert u.semantic_cache != "hit"
    assert sc.embed(a) != sc.embed(b) and sc.cosine(sc.embed(a), sc.embed(c)) < 1.0


def test_BREAK_masked_values_are_never_cached():
    eng = Fake([A])
    d = "Resume el caso de [CURP-1] y su correo [EMAIL-1] sobre el contrato de limpieza del edificio norte"
    call(eng, "summarize", pol(), description=d)
    call(eng, "summarize", pol(), description=d)
    assert len(eng.calls) == 2 and sc.CACHE.stats()["entries"] == 0


def test_BREAK_tainted_and_tool_kinds_are_never_cached():
    eng = Fake([A])
    call(eng, "summarize", pol(no_cache=True), description=DESC)
    call(eng, "summarize", pol(no_cache=True), description=DESC)
    assert len(eng.calls) == 2
    for kind in ("run_task", "consult", "chat", "plan", "synthesize", "replan"):
        e2 = Fake([A])
        p = pol(g={"semantic_cache": {"enabled": True, "kinds": [kind, "summarize"]}})
        call(e2, kind, p, description=DESC)
        call(e2, kind, p, description=DESC)
        assert len(e2.calls) == 2, kind


def test_BREAK_a_stricter_policy_never_gets_a_looser_policys_answer():
    eng = Fake([A, O])
    call(eng, "summarize", pol(), description=DESC)  # answered by anthropic under no restriction
    strict = pol(zero_retention_required=True)
    _, u = call(eng, "summarize", strict, description=DESC)
    assert u.semantic_cache != "hit" and eng.calls[-1][0] == "openai"
    eu = pol(data_regions=("eu",), provider_regions=(("openai", "eu"),))
    _, u = call(eng, "summarize", eu, description=DESC)
    assert u.semantic_cache != "hit"


def test_BREAK_a_cached_answer_does_not_get_around_a_policy_that_now_blocks():
    eng = Fake([A])
    call(eng, "summarize", pol(), description=DESC)
    blocked = pol(data_regions=("eu",), provider_regions=(("anthropic", "us"),))
    with pytest.raises(ProviderError) as e:
        call(eng, "summarize", blocked, description=DESC)
    assert e.value.code == ERR_REGION_BLOCKED


def test_BREAK_another_agent_prompt_or_language_never_hits():
    eng = Fake([A])
    call(eng, "summarize", pol(), description=DESC)
    for kw in (dict(backstory="otro agente con otras reglas"), dict(expected="otro contrato"), dict(locale="en"),
               dict(creativity="high")):
        before = len(eng.calls)
        call(eng, "summarize", pol(), description=DESC, **kw)
        assert len(eng.calls) == before + 1, kw


def test_ttl_expiry_and_bounds():
    now = [100.0]
    cache = sc.SemanticCache(clock=lambda: now[0])
    g = gw(tiers={}, semantic_cache={"enabled": True, "ttl_s": 60})
    cache.store("s", "c", DESC, {"x": 1}, g)
    assert cache.lookup("s", "c", DESC, g) == {"x": 1}
    now[0] += 61
    assert cache.lookup("s", "c", DESC, g) is None and cache.stats()["entries"] == 0
    assert gw(tiers={}, semantic_cache={"enabled": True, "ttl_s": 10 ** 9}).semantic.ttl_s == 86400
    assert gw(tiers={}, semantic_cache={"enabled": True, "threshold": 0.1}).semantic.threshold == 0.90
    for i in range(sc.MAX_PER_SCOPE + 50):
        cache.store("big", "c", f"texto numero {i} distinto " + "x" * i, {"i": i}, g)
    assert cache.stats()["entries"] <= sc.MAX_PER_SCOPE + 1


def test_operator_kill_switch(monkeypatch):
    monkeypatch.setenv("SEMANTIC_CACHE", "0")
    assert gw(tiers={}, **SEM).semantic.enabled is False


def test_a_provider_failure_stores_nothing():
    eng = Fake([A], fail={("anthropic", "anthropic/claude-sonnet-5-5"): ValueError("bad")})
    with pytest.raises(ProviderError):
        call(eng, "summarize", pol(), description=DESC)
    assert sc.CACHE.stats()["entries"] == 0


def test_policy_from_request_reads_gateway_scope_and_taint():
    req = Req(model_tiers=TIERS, gateway=SEM, cache_scope="o|d|a|p", tainted=True)
    p = policy_from_request(req, "summarize")
    assert p.cache_scope == "o|d|a|p" and p.no_cache and p.gateway.semantic.enabled and "small" in p.gateway.tiers


# ------------------------------------------------------------------ prompt cache
def test_anthropic_gets_a_breakpoint_on_the_stable_prefix_only():
    msgs = CrewAIEngine._direct_messages(A, "SYSTEM", "tarea volatil", "contrato", Out)
    assert msgs[0]["cache_breakpoint"] is True and "SYSTEM" in msgs[0]["content"] and "contrato" in msgs[0]["content"]
    assert "tarea volatil" not in msgs[0]["content"] and msgs[1]["content"] == "tarea volatil"
    for cfg in (O, D):  # they cache a stable prefix by themselves: layout untouched
        m = CrewAIEngine._direct_messages(cfg, "SYSTEM", "tarea", "contrato", Out)
        assert not any("cache_breakpoint" in x for x in m) and "tarea" in m[1]["content"]
    token = _PROMPT_CACHE.set(False)
    try:
        assert not any("cache_breakpoint" in x for x in CrewAIEngine._direct_messages(A, "S", "t", "c", Out))
    finally:
        _PROMPT_CACHE.reset(token)


def test_breakpoint_becomes_a_real_cache_control_block_for_anthropic():
    from crewai.llms.providers.anthropic.completion import AnthropicCompletion

    llm = AnthropicCompletion(model="claude-sonnet-5-5", api_key="k")
    msgs = CrewAIEngine._direct_messages(A, "SYSTEM RULES", "tarea", "contrato", Out)
    formatted, system = llm._format_messages_for_anthropic(msgs)
    assert isinstance(system, list) and system[0]["cache_control"] == {"type": "ephemeral"}
    assert "SYSTEM RULES" in system[0]["text"] and formatted[0]["content"] == "tarea"


def test_cache_writes_are_counted_and_priced_above_normal_input():
    class LLM:
        def __init__(self, **kw):
            self.n = 0

        def _track_token_usage_internal(self, u):
            pass

        def call(self, messages):
            self._track_token_usage_internal({"input_tokens": 2000, "output_tokens": 50, "cached_prompt_tokens": 0,
                                              "cache_creation_tokens": 1500})
            return '{"text": "ok"}'

        def get_token_usage_summary(self):
            return None

    class E(CrewAIEngine):
        def __init__(self):
            self.providers, self._llms, self._LLM = [], {}, LLM

        def _llm_kwargs(self, cfg, max_tokens, temperature):
            return {}

    _, u = E()._direct_once(A, role="r", goal="g", backstory="b", description="d", expected="e", schema=Out)
    assert u.cache_write_tokens == 1500 and u.cached_tokens is None
    from app.engine import estimate_cost
    plain = estimate_cost(2000, 50, A.model, "anthropic")
    assert u.cost_usd > plain  # the 25% premium of the writes
