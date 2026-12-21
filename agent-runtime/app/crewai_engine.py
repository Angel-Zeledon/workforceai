"""CrewAIEngine: un Agent/Task/Crew de CrewAI por rol.

CrewAI se importa de forma perezosa en __init__ para que el resto del runtime
(SimulationEngine, API) funcione aunque CrewAI no este instalado.

Seguridad: los agentes se crean SIN herramientas (tools=[]) y sin delegacion;
el runtime nunca ejecuta nada. Las solicitudes de herramienta salen del modelo
como datos (tool_requests) y las decide el backend.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import re
import time
from typing import Any

from pydantic import BaseModel, Field

from .cost_control import (
    CallBudgetError,
    crew_max_iter,
    crew_max_retry_limit,
    direct_call_enabled,
    estimate_tokens,
    call_deadline_s,
    max_retry_wait_s,
    max_tokens_for,
    non_reasoning_model,
    output_cap,
    preflight,
    reasoning_kwargs,
)
from .engine import AgentEngine, estimate_cost
from . import rate_limit
from .usage_tokens import cache_write_from_raw_list, tokens_from_metrics, tokens_from_raw_list
from . import gateway as gw_mod
from . import semantic_cache as sem
from .fast_path import try_fast_plan
from .model_access import permits
from .hier_plan import normalize_phase_tasks, normalize_phases
from .models import (
    OCRPage,
    ChatReplyRequest,
    ChatReplyResponse,
    ConsultRequest,
    ConsultResponse,
    PlanPhaseRequest,
    PlanPhaseResponse,
    PlanPhasesRequest,
    PlanPhasesResponse,
    PlanRequest,
    PlanResponse,
    ReplyConsult,
    ReviewRequest,
    ReviewResponse,
    RouteRequest,
    RouteResponse,
    RunTaskRequest,
    RunTaskResponse,
    Section,
    StructuredOutput,
    SynthesizeRequest,
    SynthesizeResponse,
    TaskResult,
    TaskResultHelp,
    Usage,
)
from .providers import (
    record_provider_spend,
    sends_store_false,
    _api_key,
    DEFAULT_MODELS,
    ERR_BAD_OUTPUT,
    ERR_INTERNAL,
    ERR_MODEL_MISSING,
    ERR_NO_ALLOWED_PROVIDER,
    ERR_NO_BALANCE,
    ERR_RATE_LIMITED,
    ERR_DEPT_MODEL,
    ERR_TIMEOUT,
    ERR_UNAVAILABLE,
    KEY_OWN,
    KEY_PLATFORM,
    ProviderConfig,
    ProviderError,
    ProviderPolicy,
    candidates,
    classify_error,
    failure_code,
    fixed_temperature_model,
    is_local_endpoint,
    is_no_balance,
    is_overloaded,
    is_rate_limited,
    is_transient,
    retry_after_from_exc,
    policy_from_request,
    scrub,
    temperature_for,
    vision_candidates,
    worst_code,
)
from .vision import (
    NOTICE_VISION_UNAVAILABLE,
    build_ocr_prompt,
    build_vision_messages,
    estimate_image_tokens,
    prepare_images,
    unavailable_note,
)
from .review import build_review_prompt, normalize_review
from .models import SplitPart, SplitRequest, SplitResponse
from .split import _SplitLLM, build_split_prompt, split_backstory, split_rules
from .routing import compose_reply, detect_locale, rules_route, validate_route
from .desk import _DeskLLM, build_desk_prompt, build_desk_system_prompt, desk_passages, normalize_desk
from .desk import _escalate_text as desk_escalate_text
from .security import (
    PLAN_SIZE_RULE,
    build_chat_prompt,
    build_chat_system_prompt,
    build_route_prompt,
    language_rule,
    system_rules,
    build_consult_prompt,
    build_synthesis_prompt,
    build_system_prompt,
    build_task_prompt,
    plan_goal_lines,
    wrap_untrusted,
)

DEFAULT_MODEL = DEFAULT_MODELS["anthropic"]
log = logging.getLogger("agent_runtime")

# Same-provider retries for transient errors (timeout / 5xx / network) before failing over.
PROVIDER_RETRIES = max(0, int(os.getenv("PROVIDER_RETRIES", "1") or 1))
PROVIDER_RETRY_BACKOFF_S = float(os.getenv("PROVIDER_RETRY_BACKOFF_S", "1.0") or 1.0)
PROVIDER_TIMEOUT_S = float(os.getenv("PROVIDER_TIMEOUT_S", "120") or 120)
# Same-provider retries for a RATE LIMIT (429): each waits what the provider asked for (cost_control.max_retry_wait_s
# bounds it per kind of call). This is the only retry layer: the SDK's own retries are off (max_retries=0 below).
PROVIDER_RATE_LIMIT_RETRIES = max(0, int(os.getenv("PROVIDER_RATE_LIMIT_RETRIES", "2") or 0))
# A busy provider (Gemini 503 "high demand", Anthropic 529): retried with exponential backoff (2 s, 4 s, ...), each wait
# bounded like a rate limit's (short for chat). Google answers these often on the free tier; they pass in seconds.
PROVIDER_OVERLOAD_RETRIES = max(0, int(os.getenv("PROVIDER_OVERLOAD_RETRIES", "2") or 0))
PROVIDER_OVERLOAD_BACKOFF_S = float(os.getenv("PROVIDER_OVERLOAD_BACKOFF_S", "2.0") or 2.0)
# Per-request timeout for the call being made now (an interactive call's remaining deadline); None = PROVIDER_TIMEOUT_S.
# A contextvar so _llm_kwargs sees it without changing the signature of every `once` (set in the worker thread).
_CALL_TIMEOUT: contextvars.ContextVar[float | None] = contextvars.ContextVar("call_timeout", default=None)
MIN_CALL_S = 3.0  # no request is started with less time than this left before the deadline
# A JSON answer whose output used at least this share of its cap was cut by the cap: retrying with the same cap
# repeats the cut, so the one JSON retry doubles it instead.
TRUNCATION_SHARE = 0.97
ANTHROPIC_CACHE_WRITE_PREMIUM = 0.25  # cache writes cost 1.25x the input price (reads ~0.1x: model_prices.json)
# Whether this call may carry Anthropic cache_control breakpoints (the organization's gateway setting): a contextvar so
# the single-call functions keep their signature (set in the worker thread by _kickoff).
_PROMPT_CACHE: contextvars.ContextVar[bool] = contextvars.ContextVar("prompt_cache", default=True)


class _UsageTap:
    """Per-request provider usage of ONE call, recorded as it happens.

    Two live findings (2026-11-02, CrewAI 1.x native OpenAI client, Gemini):
      * LLM.get_token_usage_summary() is cumulative for the life of the LLM object; with a cached LLM every call
        reported the tokens of all the earlier calls of the same kind (third run_task: 4999 in / 1424 out for a
        1802 / 506 call). The engine now builds one LLM per call.
      * CrewAI rebuilds total_tokens as prompt + completion, so Gemini's thinking tokens (billed as output, only
        visible in the provider's total_tokens) were dropped: a route that thought 286 tokens reported 10.
    The tap wraps the instance's _track_token_usage_internal and keeps every raw usage dict (provider total
    included). Falls back to the framework metrics when the LLM object cannot be tapped (test doubles)."""

    def __init__(self, llm: Any):
        self.raw: list[dict] = []
        self.ok = False
        orig = getattr(llm, "_track_token_usage_internal", None)
        if callable(orig):
            def track(usage_data: Any, _orig: Any = orig) -> Any:
                if isinstance(usage_data, dict):
                    self.raw.append(dict(usage_data))
                return _orig(usage_data)
            try:
                object.__setattr__(llm, "_track_token_usage_internal", track)
                self.ok = True
            except Exception:  # pragma: no cover - a frozen/slotted object: metrics fallback
                self.ok = False

    def cache_writes(self) -> int:
        """Prompt tokens this call wrote to the provider's cache (Anthropic breakpoints); 0 when unknown."""
        return cache_write_from_raw_list(self.raw) if self.ok else 0

    def tokens(self, cfg: ProviderConfig, metrics: Any = None) -> tuple[int, int, int]:
        if self.ok and self.raw:
            return tokens_from_raw_list(self.raw)
        return tokens_from_metrics(metrics, cfg.id)


def _truncated(output_tokens: int, cap: int | None) -> bool:
    return bool(cap) and output_tokens >= TRUNCATION_SHARE * int(cap)


def _empty_answer(exc: BaseException) -> bool:
    """crewai >= 1.15.4x raises EmptyLLMResponseError where it used to hand back "". Live (production, gpt-5-mini,
    2026-12-06): a reasoning model that reaches its output cap returns no content at all, so 6 of 7 consults (800-token
    cap, ~600-750 used when they pass) failed without the cut-at-the-cap retry ever running. Matched by name: the
    class does not exist in older crewai."""
    return type(exc).__name__ == "EmptyLLMResponseError"



def bad_output(why: str) -> ProviderError:
    """The model answered but with nothing usable (no plan, empty text) even after the retry."""
    err = ProviderError(ERR_BAD_OUTPUT)
    log.warning("model output unusable ref=%s: %s", err.ref, why)
    return err


def parse_json_output(raw: str, schema: type[BaseModel]) -> Any:
    """Tolerant parsing: strip ```json fences and extract the first {...} object if there is surrounding text.
    Raises ValueError (JSONDecodeError/ValidationError) when invalid."""
    text = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if m:
        text = m.group(1).strip()
    try:
        return schema.model_validate(json.loads(text))
    except json.JSONDecodeError:
        i, j = text.find("{"), text.rfind("}")
        if i < 0 or j <= i:
            raise
        return schema.model_validate(json.loads(text[i:j + 1]))


def native_structured_output(cfg: ProviderConfig) -> bool:
    """Whether the provider accepts a JSON-schema response_format (structured output).
    Only Anthropic here. DeepSeek and Kimi (Moonshot) only support {"type": "json_object"}; custom OpenAI-compatible
    endpoints vary; OpenAI's strict json_schema mode rejects schemas with defaults or free-form dicts (live 400
    "'required' is required to be supplied ... every key in properties" on _RouteLLM, gpt-5-mini, 2026-11-03). They all
    get JSON mode and the schema in the prompt, parsed and validated here."""
    return cfg.id == "anthropic"


MAX_SCHEMA_DESCRIPTION_CHARS = 320  # longer prose is dropped from the schema sent in the prompt


def _compact_schema(node: Any) -> Any:
    """The JSON Schema without prose: "title" and "description" repeat what the field names and the task rules
    already say (the ToolRequest.args description alone was ~900 chars). Keys named title/description that are
    real properties are kept."""
    if isinstance(node, dict):
        props = node.get("properties") if isinstance(node.get("properties"), dict) else None
        out = {}
        for k, v in node.items():
            if k == "title" and not isinstance(v, (dict, list)):
                continue
            if k == "description" and isinstance(v, str) and len(v) > MAX_SCHEMA_DESCRIPTION_CHARS:
                continue
            out[k] = {pk: _compact_schema(pv) for pk, pv in v.items()} if (k == "properties" and props is not None) \
                else _compact_schema(v)
        return out
    if isinstance(node, list):
        return [_compact_schema(x) for x in node]
    return node


def json_instructions(schema: type[BaseModel]) -> str:
    """Prompt-side contract for providers without structured output."""
    return ("\n\nResponde SOLO con un objeto JSON valido (sin texto antes ni despues, sin ```), "
            "que cumpla exactamente este JSON Schema:\n"
            + json.dumps(_compact_schema(schema.model_json_schema()), ensure_ascii=False, separators=(",", ":")))


class _ConsultAnswer(BaseModel):
    answer: str


def zero_retention_enabled() -> bool:
    """LLM_ZERO_RETENTION (default on): ask the provider not to keep what we send. Set it to 0 only to debug."""
    return os.getenv("LLM_ZERO_RETENTION", "1").strip().lower() not in ("0", "false", "no", "off")


class _RouteLLM(BaseModel):
    intent: str
    topic: str = "general"
    primary_agent_id: str
    contributor_agent_ids: list[str] = Field(default_factory=list)
    reasons: dict[str, str] = Field(default_factory=dict)


class _SummaryLLM(BaseModel):
    text: str


class _OCRLLM(BaseModel):
    pages: list[OCRPage] = Field(default_factory=list)


class _ExtractedLLM(BaseModel):
    key: str
    value: str = ""
    confidence: float = 0.0
    page: int = 0
    quote: str = ""


class _ExtractLLM(BaseModel):
    values: list[_ExtractedLLM] = []


class _ChatLLM(BaseModel):
    text: str
    consult_to_agent_id: str | None = None
    consult_question: str | None = None


class _ReviewLLM(BaseModel):
    verdict: str
    reasons: list[str] = Field(default_factory=list)
    criteria: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)


class _CounterargumentLLM(BaseModel):
    counterargument: str
    risks: list[str] = Field(default_factory=list)
    checks: list[str] = Field(default_factory=list)


class _DebateTurnLLM(BaseModel):
    agent_id: str
    kind: str
    text: str


class _DebateSynthLLM(BaseModel):
    choice: str = ""
    rationale: str = ""
    dissent: list[str] = Field(default_factory=list)


class _DebateLLM(BaseModel):
    options: list[str] = Field(default_factory=list)
    turns: list[_DebateTurnLLM] = Field(default_factory=list)
    synthesis: _DebateSynthLLM = Field(default_factory=_DebateSynthLLM)


class _Synth(BaseModel):
    title: str
    summary: str
    sections: list[Section] = Field(default_factory=list)


def allowed_help(req: RunTaskRequest, res: Any):
    """The agent's help_request, only when the backend allows asking (and with something to ask)."""
    hr = getattr(res, "help_request", None)
    if not req.help_allowed or hr is None or not (hr.need or hr.what_happened):
        return None
    return hr


class CrewAIEngine(AgentEngine):
    mode = "live"

    def __init__(self, model: str | None = None, api_key: str | None = None, provider: str = "anthropic",
                 providers: list[ProviderConfig] | None = None, allow_empty: bool = False):
        from crewai import LLM, Agent, Crew, Process, Task  # import aislado

        self._LLM, self._Agent, self._Task, self._Crew, self._Process = LLM, Agent, Task, Crew, Process
        if providers is None:  # legacy single-provider construction
            name = model or os.getenv("MODEL") or DEFAULT_MODELS[provider]
            if "/" not in name:
                name = f"{provider}/{name}"
            env_name = "DEEPSEEK_API_KEY" if provider == "deepseek" else "ANTHROPIC_API_KEY"
            api_key = api_key or _api_key(provider)
            if not api_key:
                raise RuntimeError(f"{env_name} requerido para CrewAIEngine")
            providers = [ProviderConfig(id=provider, model=name, api_key=api_key)]
        if not providers and not allow_empty:
            raise RuntimeError("no model provider configured for CrewAIEngine")
        self.providers = list(providers)
        # allow_empty: an engine that only serves requests carrying the organization's own key
        self.provider = self.providers[0].id if self.providers else "byo"  # primary (reported by /healthz)
        self.model = self.providers[0].model if self.providers else ""
        self._llms: dict[str, Any] = {}

    def _llm_for(self, cfg: ProviderConfig, max_tokens: int | None = None, creativity: str = "") -> Any:
        """A NEW LLM object for every call. It used to be cached per (provider, cap, temperature), but CrewAI keeps
        lifetime token counters on the object: a cached LLM billed each call for every earlier call of its kind and
        mixed concurrent calls (see _UsageTap). Building one is cheap (no network); an organization's own key was
        never cached anyway. self._llms stays empty (kept for code that inspects it)."""
        return self._LLM(**self._llm_kwargs(cfg, max_tokens, temperature_for(cfg.id, creativity)))

    @staticmethod
    def _llm_kwargs(cfg: ProviderConfig, max_tokens: int | None, temperature: float | None) -> dict[str, Any]:
        # No reasoning/thinking unless LLM_REASONING is set (cost_control): a reasoning alias maps to the plain model.
        kw: dict[str, Any] = {"model": non_reasoning_model(cfg.model), "api_key": cfg.api_key, "temperature": temperature,
                              "max_tokens": max_tokens or max_tokens_for("default"),
                              "timeout": min(PROVIDER_TIMEOUT_S, _CALL_TIMEOUT.get() or PROVIDER_TIMEOUT_S),
                              # The OpenAI/Anthropic SDKs retry 429/5xx twice on their own, blind to Gemini's retryDelay
                              # and invisible to the budget: the runtime's _kickoff is the only retry layer.
                              "max_retries": 0}
        kw.update(reasoning_kwargs(cfg.id, cfg.model))
        if temperature is None or (cfg.id == "openai" and fixed_temperature_model(cfg.model)):
            kw.pop("temperature")  # reasoning models only accept their default
        if cfg.id in ("deepseek", "kimi", "gemini", "openai"):
            # Live finding (DeepSeek): long consolidations came back as invalid JSON (unescaped quotes
            # around char 13k). JSON mode guarantees syntactically valid JSON (the schema still goes in
            # the instructions). Moonshot's Kimi has the same json_object mode and no json_schema; Gemini's
            # OpenAI-compatible endpoint takes json_object as well (verified live 2026-10-27).
            kw["response_format"] = {"type": "json_object"}
            # (the old floor of 8192 output tokens is gone: every kind of call has its own env-configurable cap)
        if cfg.base_url:
            kw["base_url"] = cfg.base_url
        if cfg.id == "openai":
            if cfg.org_id:
                kw["organization"] = cfg.org_id
            if cfg.project_id:
                kw["project"] = cfg.project_id
            if zero_retention_enabled() and not cfg.base_url:  # (Azure behind `openai` is handled below)
                # Zero data retention (docs/seguridad-datos-y-retencion.md): OpenAI is asked not to store the
                # request/response. Only the official endpoint: OpenAI-compatible third parties may reject the field.
                # (CrewAI's own `store` option only reaches the Responses API; Chat Completions gets it as an extra
                # request parameter. tests/test_store_false_on_the_wire.py captures the real request body.)
                kw["additional_params"] = {"store": False}
            if fixed_temperature_model(cfg.model):
                # Live finding (production, gpt-5-mini, 2026-11-03): OpenAI's reasoning models (gpt-5, o-series)
                # reject max_tokens with a 400 and cap the answer with max_completion_tokens instead.
                kw["max_completion_tokens"] = kw.pop("max_tokens")
        if sends_store_false(cfg):
            # Azure OpenAI (behind `custom`, or `openai` with an Azure base URL): the same `store: false`
            # (providers.sends_store_false; the abuse-monitoring opt-out itself is an account contract).
            kw["additional_params"] = {"store": False}
        return kw

    def test_provider(self, cfg: ProviderConfig) -> dict[str, Any]:
        """A tiny real call with the given credential. Never raises: returns a stable code
        (ok | invalid_key | quota | model_not_found | network | unknown) and a redacted message."""
        t0 = time.monotonic()
        try:
            kw = self._llm_kwargs(cfg, 64, None)
            kw["timeout"] = min(PROVIDER_TIMEOUT_S, 30)
            kw.pop("response_format", None)  # a plain text probe
            kw["max_completion_tokens" if "max_completion_tokens" in kw else "max_tokens"] = 64
            self._LLM(**kw).call([{"role": "user", "content": "Reply with the single word: OK"}])
            code, msg = "ok", "Connection works."
        except Exception as exc:  # classified, redacted, never propagated
            code = classify_error(exc)
            msg = scrub(f"{type(exc).__name__}: {exc}", [cfg])[:300]
            log.warning("provider test %s failed: %s", cfg.id, code)
        return {"ok": code == "ok", "code": code, "message": msg, "provider": cfg.id, "model": cfg.model,
                "latency_ms": int((time.monotonic() - t0) * 1000)}

    # ------------------------------------------------------------ nucleo
    @staticmethod
    def _usage(cfg: ProviderConfig, tokens: tuple[int, int, int], t0: float, **extra: Any) -> Usage:
        i, c, o = tokens
        cost = estimate_cost(i, o, cfg.model, cfg.id, c)
        writes = int(extra.get("cache_write_tokens") or 0)
        if writes > 0 and cfg.id == "anthropic":  # a cache write is billed 25% above the normal input price
            cost = round(cost + estimate_cost(writes, 0, cfg.model, cfg.id) * ANTHROPIC_CACHE_WRITE_PREMIUM, 5)
        extra["cache_write_tokens"] = writes or None
        record_provider_spend(cfg.id, cost)
        return Usage(model=cfg.model, input_tokens=i, output_tokens=o, cost_usd=cost,
                     duration_ms=int((time.monotonic() - t0) * 1000), provider=cfg.id, cached_tokens=c or None, **extra)

    @classmethod
    def _spent(cls, exc: BaseException, cfg: ProviderConfig, tokens: tuple[int, int, int], t0: float) -> BaseException:
        """Attach to a failed attempt the tokens it already burned (the first answer of a JSON retry, say), so
        _kickoff can charge them against the call's allowance before it retries or falls back."""
        if tokens[0] > 0 or tokens[2] > 0:
            exc.usage = cls._usage(cfg, tokens, t0)  # type: ignore[attr-defined]
        return exc

    def _crew_for(self, cfg: ProviderConfig, cap: int | None, *, role: str, goal: str, backstory: str,
                  description: str, expected: str, schema: type[BaseModel], creativity: str) -> tuple[Any, _UsageTap]:
        llm = self._llm_for(cfg, cap, creativity)
        tap = _UsageTap(llm)
        agent = self._Agent(role=role, goal=goal, backstory=backstory, llm=llm,
                            tools=[], allow_delegation=False, verbose=False,
                            # A tool-less agent answers in one pass. The framework default (25 iterations) re-sends the
                            # whole growing conversation on every format retry: the main source of the ~76k input tokens.
                            max_iter=crew_max_iter(), max_retry_limit=crew_max_retry_limit(), reasoning=False)
        if native_structured_output(cfg):
            task = self._Task(description=description, expected_output=expected,
                              agent=agent, output_pydantic=schema)
        else:
            # Providers without JSON-schema response_format (DeepSeek answers 400 "This
            # response_format type is unavailable"): the schema goes into the instructions and
            # the raw answer is parsed and validated below (one retry on invalid JSON).
            task = self._Task(description=description, expected_output=expected + json_instructions(schema),
                              agent=agent)
        return self._Crew(agents=[agent], tasks=[task], process=self._Process.sequential, verbose=False), tap

    def _kickoff_once(self, cfg: ProviderConfig, *, role: str, goal: str, backstory: str, description: str,
                      expected: str, schema: type[BaseModel], max_tokens: int | None = None,
                      creativity: str = "") -> tuple[Any, Usage]:
        """One CrewAI call; on invalid JSON one retry: the same crew (its LLM counts both requests), or, when the
        answer used its whole output cap (cut, not malformed), a new crew with the cap doubled."""
        args = dict(role=role, goal=goal, backstory=backstory, description=description, expected=expected,
                    schema=schema, creativity=creativity)
        crew, tap = self._crew_for(cfg, max_tokens, **args)
        t0 = time.monotonic()
        done = (0, 0, 0)  # tokens of crews already finished with (a truncated first attempt)
        result = None

        def burned() -> tuple[int, int, int]:
            now = tap.tokens(cfg, getattr(result, "token_usage", None))
            return done[0] + now[0], done[1] + now[1], done[2] + now[2]

        retried = False
        try:
            try:
                result = crew.kickoff()
            except Exception as exc:
                if not _empty_answer(exc):
                    raise
                # an empty answer is an answer cut at the cap: one retry with the cap doubled, as for a cut JSON
                done, result, retried = burned(), None, True
                bigger = 2 * int(max_tokens or max_tokens_for("default"))
                log.warning("provider %s: empty answer at its %s-token cap; retrying with %s", cfg.id,
                            max_tokens, bigger)
                crew, tap = self._crew_for(cfg, bigger, **args)
                result = crew.kickoff()
            parsed = getattr(result, "pydantic", None)
            if parsed is None:  # tolerant parse of the raw text + one retry if the JSON is invalid
                try:
                    parsed = parse_json_output(getattr(result, "raw", "") or "", schema)
                except ValueError:
                    if retried:
                        raise
                    first = burned()
                    if _truncated(first[2], max_tokens):
                        log.warning("provider %s: answer cut at its %s-token cap; retrying with %s", cfg.id,
                                    max_tokens, 2 * int(max_tokens or 0))
                        done, result = first, None
                        crew, tap = self._crew_for(cfg, 2 * int(max_tokens or 0), **args)
                    else:  # the retry doubles the call's cost: never silent (live: one in 30 DeepSeek run_tasks)
                        log.warning("provider %s: invalid JSON for %s (%d output tokens); retrying once", cfg.id,
                                    schema.__name__, first[2])
                    result = crew.kickoff()
                    parsed = getattr(result, "pydantic", None)
                    if parsed is None:
                        parsed = parse_json_output(getattr(result, "raw", "") or "", schema)
        except Exception as exc:
            self._spent(exc, cfg, burned(), t0)
            raise
        return parsed, self._usage(cfg, burned(), t0, cache_write_tokens=tap.cache_writes())

    @staticmethod
    def _direct_messages(cfg: ProviderConfig, backstory: str, description: str, expected: str,
                         schema: type[BaseModel]) -> list[dict[str, Any]]:
        """The messages of the plain chat completion. For Anthropic (when the organization's gateway allows prompt
        caching) the STABLE part of the prompt, the system prompt plus the answer contract and its JSON schema, goes in
        the system message with a cache breakpoint, so every call of the same agent and kind re-reads it from the
        provider's cache at ~10% of the price; the volatile task stays after the breakpoint. Other providers get the
        classic layout (OpenAI, Gemini and DeepSeek cache a stable prefix by themselves)."""
        if cfg.id == "anthropic" and _PROMPT_CACHE.get():
            from crewai.llms.cache import mark_cache_breakpoint

            return [mark_cache_breakpoint({"role": "system", "content": f"{backstory}\n\n{expected}{json_instructions(schema)}"}),
                    {"role": "user", "content": description}]
        return [{"role": "system", "content": backstory},
                {"role": "user", "content": f"{description}\n\n{expected}{json_instructions(schema)}"}]

    def _direct_once(self, cfg: ProviderConfig, *, role: str, goal: str, backstory: str, description: str,
                     expected: str, schema: type[BaseModel], max_tokens: int | None = None,
                     creativity: str = "") -> tuple[Any, Usage]:
        """LLM_DIRECT_CALL=true: ONE plain chat completion (system + user), JSON parsed and validated here.
        No Agent/Task/Crew, no ReAct wrapper, no iterations. Same contract as _kickoff_once (and the same
        truncation-aware JSON retry)."""
        messages = self._direct_messages(cfg, backstory, description, expected, schema)
        t0 = time.monotonic()
        state: dict[str, Any] = {"done": (0, 0, 0)}

        def new_llm(cap: int | None) -> None:
            llm = self._LLM(**self._llm_kwargs(cfg, cap, temperature_for(cfg.id, creativity)))
            state.update(llm=llm, tap=_UsageTap(llm), summary=getattr(llm, "get_token_usage_summary", None))

        def burned() -> tuple[int, int, int]:
            s = state["summary"]
            now = state["tap"].tokens(cfg, s() if callable(s) else None)
            d = state["done"]
            return d[0] + now[0], d[1] + now[1], d[2] + now[2]

        def ask() -> str:
            raw = state["llm"].call(messages)
            return raw if isinstance(raw, str) else str(getattr(raw, "raw", raw) or "")

        new_llm(max_tokens)
        text = ""
        retried = False
        try:
            try:
                text = ask()
            except Exception as exc:
                if not _empty_answer(exc):
                    raise
                bigger = 2 * int(max_tokens or max_tokens_for("default"))
                log.warning("provider %s: empty answer at its %s-token cap; retrying with %s", cfg.id,
                            max_tokens, bigger)
                state["done"], retried = burned(), True
                new_llm(bigger)
                text = ask()
            try:
                parsed = parse_json_output(text, schema)
            except ValueError:  # one retry on invalid JSON, like the crew path
                if retried:
                    raise
                first = burned()
                if _truncated(first[2], max_tokens):
                    log.warning("provider %s: answer cut at its %s-token cap; retrying with %s", cfg.id,
                                max_tokens, 2 * int(max_tokens or 0))
                    state["done"] = first
                    new_llm(2 * int(max_tokens or 0))
                else:
                    log.warning("provider %s: invalid JSON for %s (%d output tokens); retrying once", cfg.id,
                                schema.__name__, first[2])
                text = ask()
                parsed = parse_json_output(text, schema)
        except Exception as exc:
            self._spent(exc, cfg, burned(), t0)
            raise
        i, c, o = burned()
        if i <= 0:
            i, c = (len(backstory) + len(description) + len(expected)) // 4, 0
        if o <= 0:
            o = max(1, len(text) // 4)
        return parsed, self._usage(cfg, (i, c, o), t0, cache_write_tokens=state["tap"].cache_writes())

    @staticmethod
    def _prompt_texts(cfg: ProviderConfig, kw: dict[str, Any]) -> list[str]:
        """Every string the call will send, for the pre-call estimate (the schema goes in the prompt for
        providers without native structured output)."""
        texts = [str(kw.get(k) or "") for k in ("backstory", "description", "expected", "system", "user")]
        schema = kw.get("schema")
        if schema is not None and not native_structured_output(cfg):
            texts.append(json_instructions(schema))
        return texts

    def _kickoff(self, *, policy: ProviderPolicy | None = None, order: list[ProviderConfig] | None = None,
                 once: Any = None, **kw) -> tuple[Any, Usage]:
        """AI gateway in front of the failover: the data policy first (candidates() raises before anything else, so a
        cached answer can never get around region / zero retention / allowed providers), then the optional semantic
        cache, then the providers (model tiers and failover in _kickoff_core)."""
        pol = policy or ProviderPolicy()
        order = order if order is not None else candidates(self.providers, pol)
        gw = pol.gateway
        token = _PROMPT_CACHE.set(gw.prompt_cache if gw is not None else True)
        key = None
        try:
            kind = kw.get("kind") or "default"
            volatile = str(kw.get("description") or "")
            if once is None and gw is not None and kw.get("schema") is not None and sem.SemanticCache.eligible(
                    kind, gw, pol.cache_scope, volatile, tainted=pol.no_cache, tools=False):
                schema = kw["schema"]
                ctx = sem.SemanticCache.context_key(
                    pol.cache_scope, kind, pol, kw.get("backstory"), kw.get("system"), kw.get("expected"), kw.get("role"),
                    kw.get("goal"), kw.get("creativity"), kw.get("locale"), schema.__name__,
                    json.dumps(schema.model_json_schema(), sort_keys=True, default=str))
                key = (pol.cache_scope, ctx, volatile)
                hit = sem.CACHE.lookup(pol.cache_scope, ctx, volatile, gw)
                if hit is not None:
                    sem.count("hit", kind)
                    parsed = schema.model_validate(hit["parsed"])
                    return parsed, Usage(model=hit["model"], provider=hit["provider"], input_tokens=0, output_tokens=0,
                                         cost_usd=0.0, duration_ms=0, semantic_cache="hit", local=hit.get("local"))
                sem.count("miss", kind)
            parsed, usage = self._kickoff_core(policy=pol, order=order, once=once, **kw)
            if key is not None:
                usage.semantic_cache = "miss"
                try:
                    sem.CACHE.store(key[0], key[1], key[2], {"parsed": parsed.model_dump(mode="json"), "model": usage.model,
                                                             "provider": usage.provider, "local": usage.local}, gw)
                    sem.count("store", kind)
                except Exception:  # a cache problem never fails the call
                    log.warning("semantic cache: could not store", exc_info=True)
            return parsed, usage
        finally:
            _PROMPT_CACHE.reset(token)

    def _kickoff_core(self, *, policy: ProviderPolicy, order: list[ProviderConfig], once: Any = None, **kw) -> tuple[Any, Usage]:
        """Failover wrapper: providers in order (already data-policy filtered), each with the model its tier asks for.
        Transient errors are retried on the same provider; any failure then moves to the next one.
        once (the single call) is optional; a call that brings its own (vision) keeps the models it chose."""
        gw = policy.gateway
        vision = once is not None
        once = once or (self._direct_once if direct_call_enabled() else self._kickoff_once)
        kind = kw.pop("kind", "") or "default"
        allowance = kw.pop("max_cost_usd", 0.0) or 0.0
        visible_cap = kw.get("max_tokens") or max_tokens_for(kind)
        wait_cap = max_retry_wait_s(kind)
        budget_s = call_deadline_s(kind)  # interactive calls: total time, retries included (backend gives up at 30 s)
        deadline = time.monotonic() + budget_s if budget_s else None

        def time_left() -> float:
            return deadline - time.monotonic() if deadline is not None else float("inf")

        def can_wait(pause: float) -> bool:
            """A retry after `pause` still has time to finish before the deadline."""
            return time_left() - pause >= MIN_CALL_S

        over: CallBudgetError | None = None  # the pre-call guard refused every provider tried so far
        failed: list[str] = []
        codes: dict[str, str] = {}  # provider id -> stable failure code (providers that failed for good)
        retry_hint: float | None = None  # the shortest wait a rate-limiting provider asked for
        last: BaseException | None = None
        spent = 0.0  # USD already burned by failed attempts of THIS call (exc.usage.cost_usd when the error carries it)
        burned: list[Usage] = []  # the same attempts as Usage, reported on the final error (never silently dropped)

        def note_limit(cfg: ProviderConfig, wait: float | None) -> None:
            nonlocal retry_hint
            codes[cfg.id] = ERR_RATE_LIMITED
            if wait is not None and (retry_hint is None or wait < retry_hint):
                retry_hint = wait

        # Model tier of this call (routing by complexity and cost). The tier only swaps the MODEL of a provider that already
        # passed the data policy; right behind each swapped provider comes its normal model, used only when the tier's
        # model is not available to the key (provider_model_not_found), never after any other failure.
        tier = gw_mod.STANDARD
        if gw is not None and not vision and order:
            tier = gw_mod.tier_for(kind, estimate_tokens(*self._prompt_texts(order[0], kw)), gw)
        plan_: list[tuple[ProviderConfig, str, bool]] = []  # (provider config, tier served, is the normal-model twin)
        for base in order:
            swapped = gw_mod.apply_tier(base, tier, gw, policy.role_model)
            if swapped is not base and permits(swapped, policy.access):  # a tier never leaves the department's list
                plan_.append((swapped, tier, False))
                plan_.append((base, "", True))
            else:
                plan_.append((base, "", False))
        for cfg, served_tier, twin in plan_:
            if twin:
                if codes.get(cfg.id) != ERR_MODEL_MISSING:
                    continue
                if cfg.id in failed:
                    failed.remove(cfg.id)
                codes.pop(cfg.id, None)
                gw_mod.METRICS.inc("tier.model_unavailable")
            attempt = 0  # transient (timeout / 5xx) retries on this provider
            limit_attempt = 0  # rate-limit retries on this provider
            busy_attempt = 0  # overload (503 high demand / 529) retries on this provider
            cap = output_cap(cfg.id, visible_cap)  # + room for hidden thinking where the cap counts it (Gemini)
            while True:
                try:  # budget guard BEFORE every send, against what is left after the failed attempts so far
                    left = allowance - spent if allowance > 0 else 0.0
                    if allowance > 0 and left <= 0:
                        left = 1e-12  # nothing left: any estimate is above it
                    texts = self._prompt_texts(cfg, kw)
                    try:
                        preflight(kind=kind, model=cfg.model, provider=cfg.id, prompt_texts=texts, max_tokens=cap,
                                  allowance_usd=left)
                    except CallBudgetError:
                        if cap == visible_cap:
                            raise
                        # the thinking headroom alone crosses the allowance: send the plain cap (still guarded)
                        preflight(kind=kind, model=cfg.model, provider=cfg.id, prompt_texts=texts,
                                  max_tokens=visible_cap, allowance_usd=left)
                        cap = visible_cap
                except CallBudgetError as exc:
                    log.warning("provider %s skipped by the budget guard (spent $%.4f): %s", cfg.id, spent, exc)
                    over = over or exc
                    if attempt or limit_attempt:
                        failed.append(cfg.id)
                        codes[cfg.id] = failure_code(last) if last is not None else ERR_INTERNAL
                    break
                if time_left() < MIN_CALL_S:  # an interactive call out of time: nothing more is sent
                    log.warning("provider %s: %s call out of time (%.0fs deadline); not sending", cfg.id, kind,
                                budget_s or 0)
                    failed.append(cfg.id)
                    codes[cfg.id] = ERR_TIMEOUT
                    last = last or TimeoutError(f"{kind} deadline of {budget_s:.0f}s reached")
                    break
                still = rate_limit.acquire(cfg.id, max(0.0, min(wait_cap, time_left() - MIN_CALL_S)))
                if still > 0:  # it would have to wait longer than this kind of call can: nothing is sent
                    log.warning("provider %s rate limited for %.0fs more (local pacing); not sending", cfg.id, still)
                    failed.append(cfg.id)
                    note_limit(cfg, still)
                    last = RuntimeError(f"rate limited by local pacing for {still:.0f}s")
                    break
                try:
                    token = _CALL_TIMEOUT.set(time_left() if deadline is not None else None)
                    try:
                        parsed, usage = once(cfg, **{**kw, "max_tokens": cap})
                    finally:
                        _CALL_TIMEOUT.reset(token)
                    if failed:
                        log.warning("provider failover: %s failed, answered by %s (%s)",
                                    ",".join(failed), cfg.id, cfg.model)
                        usage.failed_providers = list(failed)
                    if isinstance(usage, Usage):
                        usage.local = is_local_endpoint(cfg)
                    if served_tier:
                        usage.tier = served_tier
                        gw_mod.METRICS.inc(f"tier.{served_tier}.{kind}")
                    return parsed, usage
                except Exception as exc:
                    last = exc
                    u = getattr(exc, "usage", None)
                    spent += float(getattr(u, "cost_usd", 0) or 0)
                    if isinstance(u, Usage):
                        burned.append(u)
                    if is_no_balance(exc):
                        log.warning("provider %s has no balance left", cfg.id)
                        failed.append(cfg.id)
                        codes[cfg.id] = ERR_NO_BALANCE
                        break
                    if is_rate_limited(exc):
                        wait = retry_after_from_exc(exc)
                        rate_limit.note_rate_limited(cfg.id, wait)
                        if (limit_attempt < PROVIDER_RATE_LIMIT_RETRIES and (wait is None or wait <= wait_cap)
                                and can_wait(min(wait_cap, (wait or 0) + 0.5))):
                            limit_attempt += 1
                            # the provider's own delay when it gave one (+ a little), else exponential backoff
                            pause = min(wait_cap, (wait + 0.5) if wait is not None
                                        else PROVIDER_RETRY_BACKOFF_S * 2 ** limit_attempt)
                            log.warning("provider %s rate limited (retry in %s); waiting %.1fs, retry %d", cfg.id,
                                        f"{wait:.1f}s" if wait is not None else "?", pause, limit_attempt)
                            time.sleep(pause)
                            continue
                        log.warning("provider %s still rate limited (asked to wait %s)", cfg.id,
                                    f"{wait:.0f}s" if wait is not None else "?")
                        failed.append(cfg.id)
                        note_limit(cfg, wait)
                        break
                    hint = retry_after_from_exc(exc) if is_overloaded(exc) else None
                    pause = min(wait_cap, hint if hint is not None
                                else PROVIDER_OVERLOAD_BACKOFF_S * 2 ** busy_attempt)
                    if is_overloaded(exc) and busy_attempt < PROVIDER_OVERLOAD_RETRIES and can_wait(pause):
                        busy_attempt += 1
                        log.warning("provider %s overloaded (%s); waiting %.1fs, retry %d", cfg.id,
                                    type(exc).__name__, pause, busy_attempt)
                        time.sleep(pause)
                        continue
                    if (is_transient(exc) and not is_overloaded(exc) and attempt < PROVIDER_RETRIES
                            and can_wait(PROVIDER_RETRY_BACKOFF_S * (attempt + 1))):
                        attempt += 1
                        log.warning("provider %s transient error (%s); retry %d", cfg.id,
                                    type(exc).__name__, attempt)
                        time.sleep(PROVIDER_RETRY_BACKOFF_S * attempt)
                        continue
                    log.warning("provider %s failed: %s: %s", cfg.id, type(exc).__name__,
                                scrub(str(exc), order)[:200])
                    failed.append(cfg.id)
                    codes[cfg.id] = failure_code(exc)
                    break
        if over is not None and (not failed or spent > 0):
            raise over
        # One code for the whole call: when providers failed for different reasons, the one that matters most to
        # the person (a dead key before a busy server). The raw text goes to the log only, under a short `ref`.
        code = worst_code(codes.values())
        if policy.access and code in (ERR_UNAVAILABLE, ERR_TIMEOUT):
            code = ERR_DEPT_MODEL  # the only model the department may use is down: said as such, never another model
        who = [c for c in order if codes.get(c.id) == code] or [c for c in order if c.id in codes]
        sources = {KEY_OWN if c.byo else KEY_PLATFORM for c in who}
        err = ProviderError(code, tried=failed, allowed=[c.id for c in order],
                            configured=[c.id for c in self.providers],
                            key_source=sources.pop() if len(sources) == 1 else "",
                            retry_after_s=retry_hint if code == ERR_RATE_LIMITED else None)
        log.warning("model call failed ref=%s code=%s kind=%s tried=%s last=%s: %s", err.ref, code, kind, failed,
                    type(last).__name__, scrub(str(last), order)[:300])
        if burned:  # what the failed attempts cost: the caller can still charge it
            err.usage = Usage(model=burned[-1].model, provider=burned[-1].provider,
                              input_tokens=sum(b.input_tokens for b in burned),
                              output_tokens=sum(b.output_tokens for b in burned),
                              cost_usd=round(sum(b.cost_usd for b in burned), 6),
                              duration_ms=sum(b.duration_ms for b in burned),
                              cached_tokens=sum(b.cached_tokens or 0 for b in burned) or None)
        raise err

    async def _run(self, **kw) -> tuple[Any, Usage]:
        return await asyncio.to_thread(self._kickoff, **kw)

    # -------------------------------------------------------------- API
    async def plan(self, req: PlanRequest) -> PlanResponse:
        if (fast := try_fast_plan(req)) is not None:  # simple request: one task, no planning call (PLANNER_FAST_PATH)
            return fast
        agents = [{"id": a.id, "role": a.role, "title": a.title, "responsibilities": a.responsibilities}
                  for a in req.agents]
        desc = (
            f"SOLICITUD DEL USUARIO: {req.request_text}\n\n"
            f"Agentes disponibles (usa SOLO estos agent_id): {json.dumps(agents, ensure_ascii=False)}\n"
            # no budget_usd here: it caps the AI spend and the model took it for a business budget (QA case 36)
            f"\n{language_rule(req.locale, req.tone)}\n\n"
            "Descompone la solicitud en objetivos y tareas. Cada tarea tiene key unica, title, "
            "description, agent_id y depends_on (lista de keys). Maximiza el paralelismo, sin ciclos. "
            f"{PLAN_SIZE_RULE} "
            "Si falta informacion critica, agrega clarifying_questions. "
            "En cada tarea agrega reason: una frase corta y humana que explique por que ESE agente tiene esa tarea. "
            "Si la solicitud exige una decision de alto impacto entre alternativas (elegir proveedor, precio, contratar, "
            "invertir), marca decision=true SOLO en la tarea que toma esa decision (como maximo una); en las demas omitelo."
        )
        if goal := plan_goal_lines(req):  # F1: the company goal the request serves, as untrusted data
            desc += "\n" + "\n".join(goal)
        plan, usage = await self._run(
            role="Orquestadora / Asistente Ejecutiva",
            goal="Planificar el trabajo de la empresa asignando tareas a los agentes correctos",
            backstory=system_rules(req.locale, req.tone), description=desc,
            expected="JSON con objectives, tasks y clarifying_questions", schema=PlanResponse,
            policy=policy_from_request(req, "plan"), kind="plan", max_cost_usd=req.max_cost_usd)
        valid = {a.id for a in req.agents}
        if valid:
            plan.tasks = [t for t in plan.tasks if t.agent_id in valid]
        keys = {t.key for t in plan.tasks}
        for t in plan.tasks:
            t.depends_on = [d for d in t.depends_on if d in keys and d != t.key]
        if not plan.tasks:
            raise bad_output("el plan generado no contiene tareas validas")
        plan.provider, plan.model = usage.provider, usage.model
        plan.usage = usage
        return plan

    async def plan_phases(self, req: PlanPhasesRequest) -> PlanPhasesResponse:
        agents = [{"id": a.id, "role": a.role, "title": a.title} for a in req.agents]
        desc = (
            f"SOLICITUD DEL USUARIO (proyecto grande): {req.request_text}\n\n"
            f"Agentes disponibles: {json.dumps(agents, ensure_ascii=False)}\n"
            f"\n{language_rule(req.locale, req.tone)}\n\n"  # no budget_usd: the AI spend cap, not a business budget
            f"Divide el proyecto en FASES (hoja de ruta de 3 a {req.max_phases} fases, en orden logico). "
            "Cada fase tiene key unica (p1, p2...), title, goal (1-2 frases), size (S, M, L o XL segun cuanto "
            "trabajo contiene: S~6 tareas, M~12, L~16, XL~22) y depends_on (keys de fases anteriores que deben "
            "terminar antes; deja en paralelo las fases independientes, sin ciclos). "
            "NO listes tareas todavia. Si falta informacion critica, agrega clarifying_questions."
        )
        res, usage = await self._run(
            role="Orquestadora / Asistente Ejecutiva",
            goal="Planificar por fases un proyecto grande de la empresa",
            backstory=system_rules(req.locale, req.tone), description=desc,
            expected="JSON con objectives, phases y clarifying_questions", schema=PlanPhasesResponse,
            policy=policy_from_request(req, "plan"), kind="plan_phases", max_cost_usd=req.max_cost_usd)
        res.phases = normalize_phases(res.phases, req.max_phases)
        if not res.phases:
            raise bad_output("el plan generado no contiene fases validas")
        res.usage, res.provider, res.model = usage, usage.provider, usage.model
        return res

    async def plan_phase(self, req: PlanPhaseRequest) -> PlanPhaseResponse:
        agents = [{"id": a.id, "role": a.role, "title": a.title, "responsibilities": a.responsibilities}
                  for a in req.agents]
        roadmap = [{"key": p.key, "title": p.title} for p in req.other_phases]
        desc = (
            f"SOLICITUD DEL USUARIO (proyecto grande): {req.request_text}\n\n"
            f"FASE A DESCOMPONER: {json.dumps(req.phase.model_dump(), ensure_ascii=False)}\n"
            f"Resto de la hoja de ruta (solo contexto, no planifiques estas fases): {json.dumps(roadmap, ensure_ascii=False)}\n"
            f"Agentes disponibles (usa SOLO estos agent_id): {json.dumps(agents, ensure_ascii=False)}\n\n"
            f"{language_rule(req.locale, req.tone)}\n\n"
            f"Descompone SOLO esta fase en unas {req.target_tasks} tareas (maximo {req.max_tasks}). Cada tarea: key unica "
            "dentro de la fase (t1, t2...), title, description, agent_id, complexity (S, M, L o XL), depends_on "
            "(keys de tareas de ESTA fase; maximiza el paralelismo, sin ciclos) y reason (una frase corta). "
            "Las tareas sin depends_on arrancan la fase; las dependencias con otras fases las resuelve el sistema."
        )
        res, usage = await self._run(
            role="Orquestadora / Asistente Ejecutiva",
            goal="Descomponer una fase de un proyecto grande en tareas asignadas a los agentes correctos",
            backstory=system_rules(req.locale, req.tone), description=desc,
            expected="JSON con tasks", schema=PlanPhaseResponse,
            policy=policy_from_request(req, "plan"), kind="plan_phase", max_cost_usd=req.max_cost_usd)
        res.tasks = normalize_phase_tasks(res.tasks, req.agents, req.max_tasks)
        if not res.tasks:
            raise bad_output("la fase generada no contiene tareas validas")
        res.usage, res.provider, res.model = usage, usage.provider, usage.model
        return res

    async def run_task(self, req: RunTaskRequest) -> RunTaskResponse:
        # El system prompt (persona/reglas) va en backstory; los datos no confiables solo en la descripcion.
        policy = policy_from_request(req, req.agent.role)
        description = build_task_prompt(req)
        images, notices = prepare_images(req.images)
        if images:
            # Vision: only providers the data policy allows AND that can see images (vision_candidates
            # raises no_allowed_provider exactly like a text call would).
            order = vision_candidates(self.providers, policy)
            if order:
                res, usage = await asyncio.to_thread(
                    self._kickoff, order=order, once=self._vision_once,
                    system=build_system_prompt(req.agent, req.locale, req.tone, req.house_rules), user=description, images=images,
                    schema=TaskResultHelp if req.help_allowed else TaskResult, creativity=req.agent.creativity, locale=req.locale, kind="run_task",
                    max_cost_usd=req.max_cost_usd)
                out = StructuredOutput.model_validate(res.output.model_dump())
                return RunTaskResponse(output=out, consults=res.consults, tool_requests=res.tool_requests, usage=usage,
                                       provider=usage.provider, model=usage.model, notices=notices or None,
                                       help_request=allowed_help(req, res))
            # Nobody allowed can see images: never send them elsewhere; say so and go on with the text.
            log.warning("vision: no allowed provider can see images; continuing with text only")
            notices.append(NOTICE_VISION_UNAVAILABLE)
            description += unavailable_note(images, req.locale)
        res, usage = await self._run(
            role=req.agent.title or req.agent.role,
            goal=f"Completar la tarea asignada como {req.agent.title or req.agent.role}",
            backstory=build_system_prompt(req.agent, req.locale, req.tone, req.house_rules),
            description=description,
            expected="JSON con output (StructuredOutput), consults y tool_requests"
                     + (" (y help_request solo si necesitas a una persona)" if req.help_allowed else ""),
            schema=TaskResultHelp if req.help_allowed else TaskResult, policy=policy, creativity=req.agent.creativity, kind="run_task",
            max_cost_usd=req.max_cost_usd)
        out = StructuredOutput.model_validate(res.output.model_dump())  # validacion estricta
        return RunTaskResponse(output=out, consults=res.consults,
                               tool_requests=res.tool_requests, usage=usage,
                               provider=usage.provider, model=usage.model, notices=notices or None,
                               help_request=allowed_help(req, res))

    def _vision_once(self, cfg: ProviderConfig, *, system: str, user: str, images: list, schema: type[BaseModel],
                     max_tokens: int | None = None, creativity: str = "", locale: str = "es") -> tuple[Any, Usage]:
        """One multimodal call: the images go as content blocks (OpenAI-style data URLs; CrewAI's native
        Anthropic provider converts them), each preceded by its untrusted-data label. A fresh LLM per call
        (never cached: the images belong to one organization, and the usage counter is per call)."""
        llm = self._LLM(**self._llm_kwargs(cfg, max_tokens, temperature_for(cfg.id, creativity)))
        tap = _UsageTap(llm)  # raw provider usage (Gemini thinking included), per call
        messages = build_vision_messages(system, user + json_instructions(schema), images, locale)
        t0 = time.monotonic()
        summary = getattr(llm, "get_token_usage_summary", None)
        try:
            raw = llm.call(messages)
            text = raw if isinstance(raw, str) else str(getattr(raw, "raw", raw) or "")
            try:
                parsed = parse_json_output(text, schema)
            except ValueError:  # one retry on invalid JSON, like the text path
                raw = llm.call(messages)
                text = raw if isinstance(raw, str) else str(getattr(raw, "raw", raw) or "")
                parsed = parse_json_output(text, schema)
        except Exception as exc:  # the images were sent and billed even when the answer is unusable
            self._spent(exc, cfg, tap.tokens(cfg, summary() if callable(summary) else None), t0)
            raise
        img_tokens = sum(estimate_image_tokens(i) for i in images)
        i, c, o = tap.tokens(cfg, summary() if callable(summary) else None)
        if i <= 0:  # the provider gave no usage: estimate (text at ~4 chars/token plus the images)
            i, c = (len(system) + len(user)) // 4 + img_tokens, 0
        if o <= 0:
            o = max(1, len(text) // 4)
        return parsed, self._usage(cfg, (i, c, o), t0, image_count=len(images), image_tokens=img_tokens)

    async def split(self, req: SplitRequest) -> SplitResponse:
        """/v1/split: the rules answer when they can (no model call); otherwise the model decides, and only a split
        it calls independent is offered. The finalize step in app/split.py validates whatever comes back."""
        if (fast := split_rules(req)) is not None:
            return fast
        res, usage = await self._run(
            role="Orquestadora / Asistente Ejecutiva",
            goal="Decidir si una solicitud se divide en partes independientes que se hacen en paralelo",
            backstory=split_backstory(req), description=build_split_prompt(req),
            expected="JSON con worth_it, independent, reason, parts y join_instructions", schema=_SplitLLM,
            policy=policy_from_request(req, "plan"), kind="split", max_cost_usd=req.max_cost_usd)
        if not res.worth_it or not res.independent:
            return SplitResponse(worth_it=False, reason=res.reason, source="llm", usage=usage)
        parts = [SplitPart(label=p.label, instructions=p.instructions, item_refs=p.item_refs) for p in res.parts]
        return SplitResponse(worth_it=True, reason=res.reason, parts=parts, join_instructions=res.join_instructions,
                             source="llm", usage=usage)

    async def review(self, req: ReviewRequest) -> ReviewResponse:
        """Quality review (Q1): the reviewer persona (internal auditor or neutral) judges ONE output."""
        persona = req.reviewer
        res, usage = await self._run(
            role=(persona.title or persona.role) if persona else "Revisor",
            goal="Revisar un entregable contra sus criterios de aceptacion con rigor y sin inventar datos",
            backstory=build_system_prompt(persona, req.locale, req.tone) if persona else system_rules(req.locale, req.tone),
            description=build_review_prompt(req),
            expected="JSON con verdict, reasons, criteria y evidence", schema=_ReviewLLM,
            policy=policy_from_request(req, "review"), kind="review", max_cost_usd=req.max_cost_usd)
        data = normalize_review(res.model_dump(), req)
        return ReviewResponse(**data, usage=usage, provider=usage.provider, model=usage.model)

    async def counterargument(self, req):
        """Devil's advocate (B8): argues against ONE high-risk approval. Advisory: the model never decides anything."""
        from .devils_advocate import CounterargumentResponse, build_counterargument_prompt, normalize_counterargument

        res, usage = await self._run(
            role="Abogado del diablo", goal="Exponer la postura contraria y lo que podria salir mal antes de aprobar, sin decidir",
            backstory=system_rules(req.locale, req.tone), description=build_counterargument_prompt(req),
            expected="JSON con counterargument, risks y checks", schema=_CounterargumentLLM,
            policy=policy_from_request(req, "counterargument"), kind="counterargument", max_cost_usd=req.max_cost_usd)
        data = normalize_counterargument(res.model_dump())
        if not data["counterargument"]:
            raise bad_output("empty counterargument")
        return CounterargumentResponse(**data, usage=usage, provider=usage.provider, model=usage.model)

    async def debate(self, req):
        """Team debate (B5): ONE bounded call that voices every participant and the moderator's synthesis. Advisory."""
        from .debate import DebateResponse, build_debate_prompt, normalize_debate

        res, usage = await self._run(
            role="Moderadora de un debate de equipo", goal="Que el equipo exponga posturas y objeciones breves antes de decidir, sin decidir",
            backstory=system_rules(req.locale, req.tone), description=build_debate_prompt(req),
            expected="JSON con options, turns y synthesis", schema=_DebateLLM,
            policy=policy_from_request(req, "debate"), kind="debate", max_cost_usd=req.max_cost_usd)
        data = normalize_debate(res.model_dump(), req)
        if not data["turns"]:
            raise bad_output("empty debate")
        return DebateResponse(**data, usage=usage, provider=usage.provider, model=usage.model)

    async def consult(self, req: ConsultRequest) -> ConsultResponse:
        res, usage = await self._run(
            role=req.to_agent_id, goal="Responder consultas de colegas con precision",
            backstory=system_rules(req.locale, req.tone),
            description=build_consult_prompt(req.from_agent_id, req.to_agent_id, req.question,
                                             req.context, req.locale, req.tone),
            expected="JSON con answer", schema=_ConsultAnswer,
            policy=policy_from_request(req, "consult"), kind="consult", max_cost_usd=req.max_cost_usd)
        return ConsultResponse(answer=res.answer, usage=usage, provider=usage.provider, model=usage.model)

    async def synthesize(self, req: SynthesizeRequest) -> SynthesizeResponse:
        res, usage = await self._run(
            role="Asistente Ejecutiva", goal="Consolidar los resultados en un reporte ejecutivo",
            backstory=system_rules(req.locale, req.tone),
            description=build_synthesis_prompt(req.request_text, req.outputs, req.locale, req.tone,
                                           req.stage, req.part, req.parts),
            expected="JSON con title, summary y sections", schema=_Synth,
            policy=policy_from_request(req, "synthesize"), kind="synthesize", max_cost_usd=req.max_cost_usd)
        return SynthesizeResponse(title=res.title, summary=res.summary, sections=res.sections,
                                  provider=usage.provider, model=usage.model, usage=usage)

    async def ocr(self, req):
        """Structured OCR: the page images go ONLY to providers the data policy allows and that can see images
        (vision_candidates raises no_allowed_provider like a text call would). Nothing is retried elsewhere."""
        from .models import OCRResponse

        images, _ = prepare_images(req.images)
        if not images:
            raise bad_output("no usable images")
        policy = policy_from_request(req, "ocr")
        order = vision_candidates(self.providers, policy)
        if not order:
            raise ProviderError(ERR_NO_ALLOWED_PROVIDER)
        res, usage = await asyncio.to_thread(
            self._kickoff, order=order, once=self._vision_once,
            system="Eres un lector de documentos escaneados: transcribes con fidelidad.",
            user=build_ocr_prompt(images, req.locale), images=images, schema=_OCRLLM, creativity="", locale=req.locale,
            kind="ocr", max_cost_usd=getattr(req, "max_cost_usd", None))
        asked = {i.page or n for n, i in enumerate(images, start=1)}
        pages = [p for p in res.pages if p.page in asked]
        return OCRResponse(pages=pages, usage=usage, provider=usage.provider, model=usage.model)

    async def summarize(self, req):
        """Slash commands (compact / meeting / daily). Works without structured output: the JSON contract is in the
        instructions (_kickoff_once) and the answer is parsed tolerantly with one retry."""
        from .commands import build_summarize_prompt
        from .models import SummarizeResponse

        res, usage = await self._run(
            role="Asistente Ejecutiva", goal="Resumir con fidelidad, sin inventar datos",
            backstory=system_rules(req.locale, req.tone), description=build_summarize_prompt(req),
            expected="JSON con text", schema=_SummaryLLM, policy=policy_from_request(req, "summarize"), kind="summarize",
            max_cost_usd=req.max_cost_usd)
        text = (res.text or "").strip()
        if not text:
            raise bad_output("empty summary")
        return SummarizeResponse(text=text, usage=usage, provider=usage.provider, model=usage.model)

    async def assist_plan(self, req):
        """Interface assistant: steps for the screen, as JSON. Any failure of the model is a failure of this call (the
        backend then uses its deterministic rules); what comes back is validated by the backend, never trusted."""
        from .assist import AssistLLM, build_assist_prompt
        from .models import AssistPlanResponse

        res, usage = await self._run(
            role="Asistente de la interfaz", goal="Convertir lo que dice una persona en pasos sobre la pantalla, sin inventar destinos ni campos",
            backstory=system_rules(req.locale, "neutral"),
            description=build_assist_prompt(req.utterance, req.route, req.targets, req.form, req.locale),
            expected="JSON con steps y summary", schema=AssistLLM, policy=policy_from_request(req, "assist"), kind="assist",
            max_cost_usd=req.max_cost_usd)
        steps = [s.model_dump() for s in res.steps][:12]
        return AssistPlanResponse(steps=steps, summary=(res.summary or "")[:200], usage=usage, provider=usage.provider, model=usage.model)

    async def extract(self, req):
        """Values of a schema out of a document, with their citations. Same provider policy as every call (the
        organization's keys, allowed providers, tiers, region, zero retention), the budget guard and the usage record."""
        from .extract import build_extract_prompt, clean_values
        from .models import ExtractResponse

        if not req.fields or not any(p.strip() for p in req.pages):
            from .extract import empty_response
            return empty_response("none")
        res, usage = await self._run(
            role="Analista de documentos", goal="Extraer campos de un documento citando el texto exacto, sin inventar",
            backstory=system_rules(req.locale, "neutral"), description=build_extract_prompt(req),
            expected="JSON con values", schema=_ExtractLLM, policy=policy_from_request(req, "extract"), kind="extract",
            max_cost_usd=req.max_cost_usd)
        return ExtractResponse(values=clean_values([v.model_dump() for v in res.values], req), usage=usage,
                               provider=usage.provider, model=usage.model)

    # ------------------------------------------------------------ chat layer
    async def route(self, req: RouteRequest) -> RouteResponse:
        """LLM classification with validated JSON; ANY failure ends in the deterministic rules (never fails)."""
        try:
            res, usage = await self._run(
                role="Recepcionista del equipo", goal="Decidir quien responde un mensaje de chat",
                backstory=system_rules(req.locale, req.tone),
                description=build_route_prompt(req.text, req.conversation, req.agents, req.history, req.locale),
                expected="JSON con intent, topic, primary_agent_id, contributor_agent_ids y reasons",
                schema=_RouteLLM, policy=policy_from_request(req, "route"), kind="route")
            out = validate_route(res.model_dump(), req)
            rules = rules_route(req)
            if rules.consult is not None:  # wrong-area asks (1:1 or addressed by name) follow the deterministic rules
                rules.usage, rules.provider, rules.model = usage, usage.provider, usage.model
                return rules
            if out is not None:
                out.usage, out.provider, out.model = usage, usage.provider, usage.model
                return out
            log.warning("route: invalid LLM routing, using rules")
            spent = usage
        except Exception as exc:  # provider failure, data policy, bad JSON...: the rules are the safe path
            log.warning("route: LLM unavailable (%s), using rules", type(exc).__name__)
            spent = getattr(exc, "usage", None)
        fallback = rules_route(req)
        if isinstance(spent, Usage) and (spent.input_tokens or spent.output_tokens):
            # the rules decided, but the model calls that failed were real and billed: report them (source stays
            # "rules") so the backend's ledger records them instead of losing them
            fallback.usage, fallback.provider, fallback.model = spent, spent.provider, spent.model
        return fallback

    async def _desk_reply(self, req: ChatReplyRequest) -> ChatReplyResponse:
        """Help desk: answer only from the published passages and cite them (app/desk.py). Without passages there is
        nothing to ask the model: the question goes to a person at no cost."""
        if not desk_passages(req):
            return ChatReplyResponse(text=desk_escalate_text(req), cites=[], escalate=True, usage=Usage(
                model="scripted", input_tokens=0, output_tokens=0, cost_usd=0.0, duration_ms=0))
        res, usage = await self._run(
            role=req.agent.title or req.agent.role, goal="Responder la ventanilla del departamento solo con sus documentos",
            backstory=build_desk_system_prompt(req), description=build_desk_prompt(req),
            expected="JSON con text, cites y escalate", schema=_DeskLLM,
            policy=policy_from_request(req, req.agent.role), kind="chat", max_cost_usd=req.max_cost_usd)
        text, cites, escalate = normalize_desk(res, req)
        return ChatReplyResponse(text=text, cites=cites, escalate=escalate, usage=usage, provider=usage.provider, model=usage.model)

    async def chat_reply(self, req: ChatReplyRequest) -> ChatReplyResponse:
        if req.desk is not None:  # the help desk has its own prompt and never the chat's context
            return await self._desk_reply(req)
        if req.limit or req.handoff:  # "I can't" lines and handoffs are scripted: no LLM call, no cost
            text, kind, consult = compose_reply(req)
            return ChatReplyResponse(text=text, kind=kind, consult=consult, usage=Usage(
                model="scripted", input_tokens=0, output_tokens=0, cost_usd=0.0, duration_ms=0))
        res, usage = await self._run(
            role=req.agent.title or req.agent.role, goal="Responder en el chat de la oficina como una persona",
            backstory=build_chat_system_prompt(req.agent, detect_locale(req.text, req.locale), req.tone, req.house_rules),
            description=build_chat_prompt(req), expected="JSON con text y, si aplica, consult",
            schema=_ChatLLM, policy=policy_from_request(req, req.agent.role), kind="chat", max_cost_usd=req.max_cost_usd)
        text = (res.text or "").strip()
        if not text:
            raise bad_output("empty chat reply")
        consult = None
        valid = {a.id for a in req.agents}
        if (res.consult_to_agent_id and res.consult_question and res.consult_to_agent_id in valid
                and res.consult_to_agent_id != req.agent.id and req.consult is None
                and req.consult_to == res.consult_to_agent_id):  # only the colleague the router named, never chained
            consult = ReplyConsult(to_agent_id=res.consult_to_agent_id, question=res.consult_question.strip()[:300])
        kind = "answer" if req.consult is not None else "chat"
        return ChatReplyResponse(text=text[:1200], kind=kind, consult=consult, usage=usage,
                                 provider=usage.provider, model=usage.model)
