"""Model provider registry, data policy and failover ordering.

Pure logic (no network, no CrewAI import) so it can be tested without real keys.

Providers: ``gemini`` (Google, through its OpenAI-compatible endpoint; first in the default order),
``deepseek``, ``anthropic`` (Claude), ``openai``, ``kimi`` (Moonshot, OpenAI-compatible) and ``custom`` (one OpenAI-compatible endpoint: regional, self-hosted vLLM/Ollama,
Azure-style gateway...). A provider is "configured" when its API key (and, for custom, its base URL) is
present in the environment, OR when the request carries the organization's own key for it
(bring-your-own-model, ``provider_credentials``): the organization's key always wins over the environment.

Candidate order for a call (first match wins as the primary, the rest are fallbacks):
  1. MODEL_PROVIDER_ORDER_<ROLE>   (per role/task kind, e.g. MODEL_PROVIDER_ORDER_LEGAL)
  2. request.preferred_providers   (optional field sent by the backend)
  3. MODEL_PROVIDER_ORDER          (global; default: gemini,deepseek,anthropic,openai,kimi,custom)
Later sources only add providers missing from the earlier ones, so every configured and
allowed provider is a fallback. The DATA POLICY is applied after ordering and BEFORE any
send: ALLOWED_PROVIDERS (env, operator ceiling) intersected with request.allowed_providers.
"""
from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable

from .model_access import AccessRule, fit, rules_from_request

# Self-hosted model servers speaking the OpenAI protocol (the customer runs them: vLLM, Ollama, LM Studio, Hugging Face TGI)
# and Azure OpenAI (a cloud endpoint, private when the customer reaches it over Private Link). They are first-class providers
# next to the cloud ones; what they can promise about retention and residency is decided in is_local_endpoint() below.
SELF_HOSTED: tuple[str, ...] = ("vllm", "ollama", "lmstudio", "tgi")
OPENAI_COMPAT_EXTRA: tuple[str, ...] = SELF_HOSTED + ("azure_openai",)
KNOWN_PROVIDERS: tuple[str, ...] = ("deepseek", "anthropic", "openai", "kimi", "gemini", "custom") + OPENAI_COMPAT_EXTRA
# Gemini first: it is the platform model when GEMINI_API_KEY is set. Only configured providers take part, so an
# install without that key keeps the previous order (deepseek, anthropic, openai, kimi, custom).
DEFAULT_ORDER: tuple[str, ...] = ("gemini", "deepseek", "anthropic", "openai", "kimi", "custom") + OPENAI_COMPAT_EXTRA

KIMI_BASE_URL = "https://api.moonshot.ai/v1"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
# Providers reached through an OpenAI-compatible endpoint (litellm prefix openai/ + base_url).
_OPENAI_COMPATIBLE = ("kimi", "gemini", "custom") + OPENAI_COMPAT_EXTRA
DEFAULT_MODELS = {
    "anthropic": "anthropic/claude-sonnet-5-5",
    "deepseek": "deepseek/deepseek-chat",
    "openai": "openai/gpt-4.1",
    "kimi": "openai/kimi-k2-0905-preview",  # Moonshot speaks the OpenAI protocol: litellm prefix is openai/
    "gemini": "openai/gemini-3.6-flash",  # Google's OpenAI-compatible endpoint (gemini-3.5-flash routes here)
    "custom": "openai/custom-model",  # overridden by CUSTOM_LLM_MODEL
    **{p: "openai/local-model" for p in OPENAI_COMPAT_EXTRA},  # overridden by <PROVIDER>_MODEL
}
_KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "deepseek": "DEEPSEEK_API_KEY", "openai": "OPENAI_API_KEY",
            "kimi": "KIMI_API_KEY", "gemini": "GEMINI_API_KEY", "custom": "CUSTOM_LLM_API_KEY",
            **{p: f"{p.upper()}_API_KEY" for p in OPENAI_COMPAT_EXTRA}}
# litellm prefix per provider. Kimi and custom are OpenAI-compatible endpoints reached through base_url.
_LITELLM_PREFIX = {"deepseek": "deepseek", "anthropic": "anthropic", "openai": "openai", "kimi": "openai",
                   "gemini": "openai", "custom": "openai", **{p: "openai" for p in OPENAI_COMPAT_EXTRA}}


def litellm_model(provider: str, name: str) -> str:
    """The litellm model string for a provider and a bare (or already prefixed) model name."""
    name = (name or "").strip()
    prefix = _LITELLM_PREFIX.get(provider, provider)
    if not name:
        return DEFAULT_MODELS.get(provider, f"{prefix}/model")
    if provider in _OPENAI_COMPATIBLE:
        return name if name.startswith("openai/") else f"openai/{name.removeprefix(provider + '/')}"
    return name if name.startswith(prefix + "/") else f"{prefix}/{name}"

# Provider keys come ONLY from the environment (or from the organization's own credentials via the backend).
# There is deliberately no built-in default key: a key committed to the repository is a leaked key.
def _api_key(provider: str) -> str:
    return os.getenv(_KEY_ENV[provider], "").strip()

# Stable machine-readable error codes (the backend and the screens switch on these; see
# docs/superpowers/specs/2026-11-29-errores-entendibles-design.md). Never rename one.
ERR_NO_ALLOWED_PROVIDER = "no_allowed_provider"
# Zero retention is mandatory for this request and no allowed provider can promise it (no per-request control and no
# contract attested by the organization). Nothing was sent.
ERR_ZERO_RETENTION = "zero_retention_unavailable"
# The organization's data may only be processed in some regions and no allowed provider/endpoint is in one of them
# (or its region is not declared). Nothing was sent.
ERR_REGION_BLOCKED = "region_blocked"
# The models this person's department may use are not available (none configured, or the one allowed is down). Never answered by
# a model outside the department's rules.
ERR_DEPT_MODEL = "department_model_unavailable"
# Every provider that was tried has no money left (DeepSeek "Insufficient Balance", OpenAI
# "insufficient_quota", Anthropic "credit balance is too low"): retrying cannot help, a person
# must top up or switch models.
ERR_NO_BALANCE = "provider_no_balance"
# Every provider tried is rate limiting us right now (HTTP 429 / RESOURCE_EXHAUSTED per minute, after the retries
# that honour the provider's own retry delay). Transient: the same request works later. HTTP 429 so the backend
# treats it as retryable (its RuntimeError marks every other 4xx as final); detail.retry_after_s says when.
ERR_RATE_LIMITED = "provider_rate_limited"
ERR_AUTH = "provider_auth"  # the key is invalid, expired or revoked (401/403)
ERR_MODEL_MISSING = "provider_model_not_found"  # the configured model does not exist or is not allowed for the key
ERR_CONTENT_BLOCKED = "provider_content_blocked"  # the provider refused the content (safety / policy filter)
ERR_UNAVAILABLE = "provider_unavailable"  # provider down, overloaded, network or 5xx
ERR_TIMEOUT = "model_timeout"  # the call ran out of time
ERR_BAD_OUTPUT = "model_bad_output"  # empty or invalid answer, also after the retry
ERR_INTERNAL = "internal"  # anything not classified

# HTTP status per code. 424 (Failed Dependency) for a bad key: 401 would be read by the backend as "the runtime
# token was refused" (its own session/auth failure), 403 likewise.
STATUS_BY_CODE = {
    ERR_AUTH: 424, ERR_NO_BALANCE: 402, ERR_MODEL_MISSING: 422, ERR_NO_ALLOWED_PROVIDER: 422,
    ERR_ZERO_RETENTION: 422, ERR_REGION_BLOCKED: 422, ERR_DEPT_MODEL: 422,
    ERR_CONTENT_BLOCKED: 422, ERR_RATE_LIMITED: 429, ERR_UNAVAILABLE: 502, ERR_TIMEOUT: 504, ERR_BAD_OUTPUT: 502,
    ERR_INTERNAL: 500,
}
# Fixed sentences: never the provider's text, never an exception name (that goes to the log, with `ref`).
MESSAGES = {
    ERR_AUTH: "The model provider rejected the API key.",
    ERR_NO_BALANCE: "The model provider account has no balance left.",
    ERR_MODEL_MISSING: "The configured model is not available for this key.",
    ERR_NO_ALLOWED_PROVIDER: "No allowed model provider is configured for this request; nothing was sent.",
    ERR_ZERO_RETENTION: "Zero retention is required for this data and no allowed model provider guarantees it; nothing was sent.",
    ERR_REGION_BLOCKED: "No allowed model provider processes data in the regions this organization requires; nothing was sent.",
    ERR_DEPT_MODEL: "No model this department may use is available right now; nothing was sent to any other.",
    ERR_CONTENT_BLOCKED: "The model provider refused to process this content.",
    ERR_RATE_LIMITED: "The model provider is rate limiting requests.",
    ERR_UNAVAILABLE: "The model provider is unavailable right now.",
    ERR_TIMEOUT: "The model did not answer in time.",
    ERR_BAD_OUTPUT: "The model returned an empty or invalid answer.",
    ERR_INTERNAL: "The request could not be completed.",
}
# Which cause the person must hear about when several providers failed for different reasons (worst first).
SEVERITY = (ERR_AUTH, ERR_NO_BALANCE, ERR_MODEL_MISSING, ERR_CONTENT_BLOCKED, ERR_RATE_LIMITED, ERR_UNAVAILABLE,
            ERR_TIMEOUT, ERR_BAD_OUTPUT, ERR_INTERNAL)
KEY_OWN, KEY_PLATFORM = "own", "platform"


def new_ref() -> str:
    """Short reference that ties the customer's message to the server log line holding the raw error."""
    return uuid.uuid4().hex[:8]


class ProviderError(Exception):
    """Stable, non-silent provider failure. ``code`` is part of the API; ``message`` is a fixed sentence."""

    status_code = 502

    def __init__(self, code: str, message: str | None = None, *, tried: list[str] | None = None,
                 allowed: list[str] | None = None, configured: list[str] | None = None,
                 retry_after_s: float | None = None, key_source: str = "", ref: str = ""):
        message = message or MESSAGES.get(code, MESSAGES[ERR_INTERNAL])
        super().__init__(message)
        self.code = code
        self.message = message
        self.tried = tried or []
        self.allowed = allowed
        self.configured = configured or []
        self.retry_after_s = retry_after_s
        self.key_source = key_source
        self.ref = ref or new_ref()
        self.usage = None  # tokens the failed attempts already burned (models.Usage), when any
        self.status_code = STATUS_BY_CODE.get(code, 502)

    def detail(self) -> dict:
        out = {"code": self.code, "message": self.message, "key_source": self.key_source, "ref": self.ref,
               "providers_tried": self.tried, "allowed_providers": self.allowed,
               "configured_providers": self.configured}
        if self.retry_after_s is not None:
            out["retry_after_s"] = round(float(self.retry_after_s), 1)
        if self.usage is not None:  # what the failed attempts cost, so the caller can charge it (never hidden)
            out["spent_usd"] = float(getattr(self.usage, "cost_usd", 0) or 0)
        return out


@dataclass(frozen=True)
class ProviderConfig:
    id: str
    model: str  # litellm-style "prefix/name"
    api_key: str = field(repr=False, default="")
    base_url: str | None = None
    org_id: str = ""  # OpenAI organization (optional)
    project_id: str = ""  # OpenAI project (optional)
    byo: bool = False  # the organization's own key (never cached across requests)


@dataclass(frozen=True)
class ProviderPolicy:
    """Per-call routing input. ``allowed=None`` means "no request-level restriction"."""

    allowed: tuple[str, ...] | None = None
    preferred: tuple[str, ...] = ()
    role: str = ""
    role_order: tuple[str, ...] = ()  # organization policy for this role (request field role_providers)
    role_model: str = ""  # "provider/model" from the organization policy (request field role_models)
    credentials: tuple[ProviderConfig, ...] = ()  # the organization's own keys (provider_credentials)
    byo_only: bool = False  # only `credentials` may answer
    own_unusable: bool = False  # the organization's own key was required/sent but none is usable: fail closed
    # Zero retention (docs/seguridad-datos-y-retencion.md §2): when mandatory, only providers whose request carries the
    # provider's own no-store flag, or that the organization attested as covered by a ZDR contract, may answer.
    zero_retention_required: bool = False
    zdr_attested: tuple[str, ...] = ()
    # Residency: regions where the data may be processed (empty = no restriction) and where each provider/endpoint
    # runs, as declared by the organization (provider_regions) or by the operator (PROVIDER_REGION_<ID>).
    data_regions: tuple[str, ...] = ()
    provider_regions: tuple[tuple[str, str], ...] = ()
    # Which models the department of the person who asks may use (app/model_access.py): all must hold. () = no rule.
    access: tuple[AccessRule, ...] = ()
    # AI gateway (app/gateway.py): the organization's model tiers, prompt cache and semantic cache switches, and the scope
    # string (organization + department + agent + permission scope) the semantic cache is keyed by. ``no_cache`` is set
    # when the request carries tainted/untrusted data: such a call is never cached.
    gateway: Any = None
    cache_scope: str = ""
    no_cache: bool = False


def _norm_list(values: Iterable[str] | None) -> tuple[str, ...] | None:
    if values is None:
        return None
    out: list[str] = []
    for v in values:
        s = str(v).strip().lower()
        if s and s not in out:
            out.append(s)
    return tuple(out)


def _env_list(name: str) -> tuple[str, ...] | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    return _norm_list(raw.split(","))


def _role_key(role: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (role or "").lower()).strip("_")


def policy_from_request(req: object, role: str = "") -> ProviderPolicy:
    key = _role_key(role)
    by_role = {_role_key(k): v for k, v in (getattr(req, "role_providers", None) or {}).items()}
    models = {_role_key(k): v for k, v in (getattr(req, "role_models", None) or {}).items()}
    model = str(models.get(key, "") or "").strip() if key else ""
    if model and ("/" not in model or model.split("/", 1)[0].lower() not in KNOWN_PROVIDERS):
        model = ""  # malformed: ignored (the backend validates; this is a second barrier)
    creds = tuple(c for c in (config_from_credential(x) for x in (getattr(req, "provider_credentials", None) or []))
                  if c is not None)
    sent = getattr(req, "provider_credentials", None) or []
    byo_only = bool(getattr(req, "byo_only", False))
    # Fail closed: the backend sends a credential with an empty key when it cannot open the organization's own key,
    # and byo_only means the platform key may never answer. Without a usable own key the call is refused
    # (provider_auth, key_source=own), never answered by the environment's key.
    regions = tuple(_norm_list(getattr(req, "data_regions", None)) or ())
    pregions = tuple(sorted((str(k).strip().lower(), str(v).strip().lower())
                            for k, v in (getattr(req, "provider_regions", None) or {}).items() if str(v).strip()))
    from .gateway import gateway_from_request  # late: gateway imports this module

    gw = gateway_from_request(req)
    scope = str(getattr(req, "cache_scope", "") or "").strip()[:200]
    no_cache = bool(getattr(req, "tainted", False) or getattr(req, "untrusted", None) or getattr(req, "recalled", None))
    return ProviderPolicy(allowed=_norm_list(getattr(req, "allowed_providers", None)),
                          access=rules_from_request(getattr(req, "model_access", None)),
                          gateway=gw, cache_scope=scope, no_cache=no_cache,
                          zero_retention_required=bool(getattr(req, "zero_retention_required", False)),
                          zdr_attested=tuple(_norm_list(getattr(req, "zdr_attested", None)) or ()),
                          data_regions=regions, provider_regions=pregions,
                          credentials=creds, byo_only=byo_only and bool(creds),
                          own_unusable=not creds and (byo_only or bool(sent)),
                          preferred=_norm_list(getattr(req, "preferred_providers", None)) or (),
                          role=role,
                          role_order=_norm_list(by_role.get(key)) or () if key else (),
                          role_model=model)


def _role_env(role: str) -> str:
    return "MODEL_PROVIDER_ORDER_" + re.sub(r"[^A-Za-z0-9]+", "_", role or "").strip("_").upper()


def _model_for(provider: str, first_in_order: bool) -> str:
    legacy = (os.getenv("MODEL") or "").strip()
    if provider in OPENAI_COMPAT_EXTRA:
        name = (os.getenv(f"{provider.upper()}_MODEL") or "").strip()
        if not name:
            return DEFAULT_MODELS[provider]
        return name if name.startswith("openai/") else f"openai/{name}"
    if provider == "custom":
        name = (os.getenv("CUSTOM_LLM_MODEL") or "").strip()
        if not name:
            return DEFAULT_MODELS["custom"]
        return name if "/" in name else f"openai/{name}"
    name = (os.getenv(f"{provider.upper()}_MODEL") or "").strip()
    if provider in ("kimi", "gemini"):
        return litellm_model(provider, name)
    if not name and legacy:
        # Legacy MODEL: "deepseek/x" targets deepseek; a bare name targets the primary provider.
        if "/" in legacy and legacy.split("/", 1)[0].lower() == provider:
            name = legacy
        elif "/" not in legacy and first_in_order:
            name = legacy
    name = name or DEFAULT_MODELS[provider]
    return name if "/" in name else f"{provider}/{name}"


def config_from_credential(cred: object) -> ProviderConfig | None:
    """A ProviderConfig from the organization's credential (ProviderCredential). None = unusable (ignored)."""
    pid = str(getattr(cred, "provider", "") or "").strip().lower()
    if pid not in KNOWN_PROVIDERS:
        return None
    key = getattr(cred, "api_key", None)
    key = key.get_secret_value() if hasattr(key, "get_secret_value") else str(key or "")
    key = key.strip()
    base = (getattr(cred, "base_url", None) or "").strip() or None
    if pid == "kimi":
        base = base or KIMI_BASE_URL
    if pid == "gemini":
        base = base or GEMINI_BASE_URL
    if (pid == "custom" or pid in OPENAI_COMPAT_EXTRA) and not base:
        return None
    if pid == "azure_openai" and not key:
        return None
    if pid == "deepseek" or pid == "anthropic":
        base = base if base else None  # a proxy/gateway is allowed but never required
    if not key and pid != "custom" and pid not in SELF_HOSTED:
        return None
    return ProviderConfig(id=pid, model=litellm_model(pid, str(getattr(cred, "model", "") or "")),
                          api_key=key or "not-needed", base_url=base,
                          org_id=str(getattr(cred, "org_id", "") or "").strip(),
                          project_id=str(getattr(cred, "project_id", "") or "").strip(), byo=True)


def scrub(text: str, configs: Iterable[ProviderConfig] = ()) -> str:
    """Remove the exact API keys of `configs` (and anything shaped like a credential) from a message."""
    from .redact import redact_secrets

    for c in configs:
        if c.api_key and len(c.api_key) >= 6:
            text = text.replace(c.api_key, "[REDACTED:provider_key]")
    return redact_secrets(text)


# Error classification (provider test and logs). Stable codes the backend and the UI switch on.
ERR_INVALID_KEY, ERR_QUOTA, ERR_MODEL_NOT_FOUND, ERR_NETWORK, ERR_UNKNOWN = (
    "invalid_key", "quota", "model_not_found", "network", "unknown")
_RE_QUOTA = re.compile(r"insufficient.?quota|exceeded your current quota|billing|credit balance|insufficient.?balance|"
                       r"rate.?limit|\b429\b|too many requests|account is not active|suspended", re.I)
_RE_MODEL = re.compile(r"model.?not.?found|does not exist|unknown model|invalid model|no such model|"
                       r"not_found_error|resource_not_found|\b404\b|not supported model|permission.*model", re.I)
_RE_KEY = re.compile(r"invalid.?api.?key|incorrect api key|invalid x-api-key|authentication|unauthori[sz]ed|\b401\b|"
                     r"\b403\b|api key.*(invalid|not valid|revoked|expired)|invalid_request_error.*key|permission.?denied", re.I)
_RE_NET = re.compile(r"timeout|timed out|connection|connect|dns|name or service|resolve|unreachable|ssl|certificate|"
                     r"\b50[234]\b|network|temporarily|unavailable", re.I)


def classify_error(exc: BaseException) -> str:
    """invalid_key | quota | model_not_found | network | unknown, from the exception type and text."""
    text = f"{type(exc).__name__} {exc}"
    # Order matters: a quota 429 also says "rate limit"; a wrong model also says 404.
    if _RE_KEY.search(text):
        return ERR_INVALID_KEY
    if _RE_QUOTA.search(text):
        return ERR_QUOTA
    if _RE_MODEL.search(text):
        return ERR_MODEL_NOT_FOUND
    if _RE_NET.search(text):
        return ERR_NETWORK
    return ERR_UNKNOWN


def global_order() -> tuple[str, ...]:
    order = list(_env_list("MODEL_PROVIDER_ORDER") or ())
    order = [p for p in order if p in KNOWN_PROVIDERS]
    full = tuple(order + [p for p in DEFAULT_ORDER if p not in order])
    if _truthy_env("PREFER_LOCAL_MODELS"):  # on-premise installs: the customer's own models answer first
        return tuple(p for p in full if p in SELF_HOSTED) + tuple(p for p in full if p not in SELF_HOSTED)
    return full


def configured_providers() -> list[ProviderConfig]:
    """Providers with credentials in the environment, in global order."""
    order = global_order()
    out: list[ProviderConfig] = []
    for p in order:
        key = _api_key(p)
        base = None
        if p == "custom":
            base = (os.getenv("CUSTOM_LLM_BASE_URL") or "").strip() or None
            if not base:
                continue
            key = key or "not-needed"  # local servers often need no key
        elif p in OPENAI_COMPAT_EXTRA:
            base = (os.getenv(f"{p.upper()}_BASE_URL") or "").strip() or None
            if not base or (p == "azure_openai" and not key):
                continue
            key = key or "not-needed"  # local servers often need no key
        elif p == "kimi":
            if not key:
                continue
            base = (os.getenv("KIMI_BASE_URL") or "").strip() or KIMI_BASE_URL
        elif p == "gemini":
            if not key:
                continue
            base = (os.getenv("GEMINI_BASE_URL") or "").strip() or GEMINI_BASE_URL
        elif p == "openai":
            if not key:
                continue
            base = (os.getenv("OPENAI_BASE_URL") or "").strip() or None
        elif not key:
            continue
        out.append(ProviderConfig(id=p, model="", api_key=key, base_url=base))
    return [ProviderConfig(c.id, _model_for(c.id, i == 0), c.api_key, c.base_url) for i, c in enumerate(out)]


def default_provider(configs: list[ProviderConfig] | None = None) -> str:
    """The provider used first: Gemini when its key is present, otherwise DeepSeek, otherwise Anthropic, otherwise
    the first other configured provider ("" when none). That is the head of the default global order; an operator
    who sets MODEL_PROVIDER_ORDER overrides it."""
    configs = configured_providers() if configs is None else configs
    return configs[0].id if configs else ""


def effective_allowed(policy: ProviderPolicy) -> tuple[str, ...] | None:
    """Operator ceiling (ALLOWED_PROVIDERS) intersected with the request list. None = unrestricted."""
    env = _env_list("ALLOWED_PROVIDERS")
    if offline_mode():  # air-gapped: nothing outside the customer's perimeter may answer, whatever the policy says
        env = tuple(p for p in (env if env is not None else KNOWN_PROVIDERS) if p in OPENAI_COMPAT_EXTRA + ("custom",))
    req = policy.allowed
    if env is None:
        return req
    if req is None:
        return env
    return tuple(p for p in req if p in env)


# ---- Per-provider daily spend cap (on-premise: the company limits what each external provider can cost) ----
# PROVIDER_DAILY_USD_CAP_<ID>=50 ; counted per runtime replica and per UTC day; a provider at its cap is skipped by the
# failover (the next one answers), and when none is left the request fails as «no allowed provider». 0/empty = no cap.
_spend: dict[tuple[str, str], float] = {}


def _today() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


def provider_daily_cap(provider: str) -> float:
    try:
        return max(0.0, float(os.environ.get(f"PROVIDER_DAILY_USD_CAP_{provider.upper()}", "") or 0))
    except ValueError:
        return 0.0


def record_provider_spend(provider: str, usd: float) -> None:
    if usd and usd > 0 and provider_daily_cap(provider) > 0:
        day = _today()
        for k in [k for k in _spend if k[1] != day]:
            del _spend[k]
        _spend[(provider, day)] = _spend.get((provider, day), 0.0) + float(usd)


def provider_at_cap(provider: str) -> bool:
    cap = provider_daily_cap(provider)
    return cap > 0 and _spend.get((provider, _today()), 0.0) >= cap


def candidates(configs: list[ProviderConfig], policy: ProviderPolicy) -> list[ProviderConfig]:
    """Ordered failover list after the data policy. Raises ProviderError if empty."""
    configs = list(configs)
    if policy.own_unusable:
        raise ProviderError(ERR_AUTH, key_source=KEY_OWN, allowed=None, configured=[])
    if policy.credentials:  # the organization's own keys win over the environment's, for the same provider
        mine = {c.id: c for c in policy.credentials}
        if policy.byo_only:
            configs = list(mine.values())
        else:
            configs = [mine.pop(c.id, c) for c in configs] + list(mine.values())
    by_id = {c.id: c for c in configs}
    if policy.role_model:
        prov, name = policy.role_model.split("/", 1)
        prov = prov.lower()
        if prov in by_id:  # only swaps the model of a configured provider, never adds one
            c = by_id[prov]
            if prov == "custom":  # litellm name of an OpenAI-compatible endpoint
                model = name if "/" in name else f"openai/{name}"
            else:
                model = litellm_model(prov, name)
            by_id[prov] = ProviderConfig(c.id, model, c.api_key, c.base_url, c.org_id, c.project_id, c.byo)
    order: list[str] = []
    for src in (_env_list(_role_env(policy.role)) if policy.role else None, policy.role_order, policy.preferred,
                tuple(c.id for c in configs)):
        for p in src or ():
            if p in by_id and p not in order:
                order.append(p)
    allowed = effective_allowed(policy)
    if allowed is not None:
        order = [p for p in order if p in allowed]
    if not order:
        raise ProviderError(
            ERR_NO_ALLOWED_PROVIDER,
            key_source=KEY_OWN if policy.byo_only else "",
            allowed=list(allowed) if allowed is not None else None,
            configured=[c.id for c in configs])
    if policy.access:  # the department's rules: a provider keeps its model, takes one of the listed ones, or drops out
        by_id = {p: c for p in order if (c := fit(by_id[p], policy.access)) is not None}
        order = [p for p in order if p in by_id]
        if not order:
            raise ProviderError(ERR_DEPT_MODEL, key_source=KEY_OWN if policy.byo_only else "",
                                allowed=[], configured=[c.id for c in configs])
    # Residency and zero retention are part of the data policy: applied to EVERY candidate, so a fallback provider
    # can never be the way around them (the failover loop only walks this list).
    if policy.data_regions:
        order = [p for p in order if region_ok(by_id[p], policy)]
        if not order:
            raise ProviderError(ERR_REGION_BLOCKED, key_source=KEY_OWN if policy.byo_only else "",
                                allowed=list(allowed) if allowed is not None else None, configured=[c.id for c in configs])
    if policy.zero_retention_required:
        order = [p for p in order if zdr_ok(by_id[p], policy)]
        if not order:
            raise ProviderError(ERR_ZERO_RETENTION, key_source=KEY_OWN if policy.byo_only else "",
                                allowed=list(allowed) if allowed is not None else None, configured=[c.id for c in configs])
    open_ = [p for p in order if not provider_at_cap(p)]
    if not open_:
        raise ProviderError(ERR_NO_ALLOWED_PROVIDER, key_source=KEY_OWN if policy.byo_only else "",
                            allowed=list(allowed) if allowed is not None else None, configured=[c.id for c in configs])
    return [by_id[p] for p in open_]


# ---- Local endpoints (on-premise) -----------------------------------------------------------------------------
def _truthy_env(name: str) -> bool | None:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return None
    return raw in {"1", "true", "yes", "on", "si"}


def offline_mode() -> bool:
    """OFFLINE_MODE=true: air-gapped install. Only endpoints inside the customer's perimeter may receive anything."""
    return bool(_truthy_env("OFFLINE_MODE"))


_PRIVATE_SUFFIXES = (".local", ".internal", ".lan", ".svc", ".cluster.local", ".intranet", ".home.arpa")


def host_of(base_url: str | None) -> str:
    return re.sub(r"^[a-z]+://", "", (base_url or "").strip().lower()).split("/", 1)[0].rsplit("@", 1)[-1].split(":", 1)[0].strip("[]")


def is_private_host(host: str) -> bool:
    """Loopback, RFC1918/link-local/ULA address, localhost, a single-label name (a compose/Kubernetes service), a
    private-DNS suffix or a name the operator listed in LOCAL_ENDPOINT_HOSTS / LOCAL_ENDPOINT_DOMAINS. No DNS lookup."""
    import ipaddress

    host = (host or "").strip().lower().rstrip(".")
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        pass
    if host == "localhost" or "." not in host or host.endswith(_PRIVATE_SUFFIXES):
        return True
    if host in (_env_list("LOCAL_ENDPOINT_HOSTS") or ()):
        return True
    return any(host == d.lstrip(".") or host.endswith("." + d.lstrip(".")) for d in (_env_list("LOCAL_ENDPOINT_DOMAINS") or ()))


def is_local_endpoint(cfg: ProviderConfig) -> bool:
    """True when this provider is one of the self-hosted/Azure ids AND its endpoint is inside the customer's perimeter.
    A self-hosted provider pointed at a public address is NOT local (it is just somebody's server: contract only, region
    unknown). Azure OpenAI counts only over a private address or when the operator declares Private Link
    (AZURE_OPENAI_PRIVATE=true), because its hostname looks public whatever the DNS behind it does."""
    if cfg.id not in OPENAI_COMPAT_EXTRA:
        return False
    if cfg.id == "azure_openai" and _truthy_env("AZURE_OPENAI_PRIVATE") and is_azure_endpoint(cfg.base_url):
        return True
    return is_private_host(host_of(cfg.base_url))


def external_endpoints() -> list[dict[str, str]]:
    """The configured model endpoints that are NOT inside the customer's perimeter (provider id and host, never a key).
    A cloud provider without a custom base URL is reported with its public host."""
    public_hosts = {"deepseek": "api.deepseek.com", "anthropic": "api.anthropic.com", "openai": "api.openai.com",
                    "kimi": "api.moonshot.ai", "gemini": "generativelanguage.googleapis.com"}
    out: list[dict[str, str]] = []
    for c in configured_providers():
        host = host_of(c.base_url) or public_hosts.get(c.id, "")
        if c.id in OPENAI_COMPAT_EXTRA or c.id == "custom":
            if is_local_endpoint(c) or (c.id == "custom" and is_private_host(host)):
                continue
        elif host and is_private_host(host):
            continue
        out.append({"provider": c.id, "host": host or "unknown"})
    return out


# ---- Zero retention per provider -------------------------------------------------------------------------------
ZDR_REQUEST = "request"  # the request itself carries the provider's no-store control
ZDR_CONTRACT = "contract"  # no per-request control: only a contract (attested by the organization) can promise it
_AZURE_HOSTS = (".openai.azure.com", ".cognitiveservices.azure.com", ".services.ai.azure.com")


def is_azure_endpoint(base_url: str | None) -> bool:
    """Azure OpenAI (an OpenAI-compatible endpoint of the `custom` provider, or `openai` pointed at one)."""
    host = re.sub(r"^[a-z]+://", "", (base_url or "").strip().lower()).split("/", 1)[0].split(":", 1)[0]
    return any(host.endswith(h) for h in _AZURE_HOSTS)


def zero_retention_flag_enabled() -> bool:
    """LLM_ZERO_RETENTION (default on). Same switch as crewai_engine.zero_retention_enabled (kept here to stay pure)."""
    return os.getenv("LLM_ZERO_RETENTION", "1").strip().lower() not in ("0", "false", "no", "off")


def sends_store_false(cfg: ProviderConfig) -> bool:
    """Whether the request to this provider carries `store: false`: OpenAI's official endpoint, and Azure OpenAI
    (its Chat Completions accept `store`; the abuse-monitoring opt-out stays an account contract)."""
    if not zero_retention_flag_enabled():
        return False
    if cfg.id == "openai" and not cfg.base_url:
        return True
    return is_azure_endpoint(cfg.base_url) and cfg.id in ("custom", "openai", "azure_openai")


ZDR_LOCAL = "local"  # the model runs inside the customer's perimeter: nobody else ever receives the data


def zdr_mode(cfg: ProviderConfig) -> str:
    """What the flag can do for this provider. Only OpenAI's official endpoint is fully controlled by the request
    (`store: false`). Azure OpenAI gets the same field, but its 30-day abuse log is switched off per ACCOUNT (modified
    abuse monitoring), so it still needs the attestation. Anthropic, DeepSeek, Gemini, Kimi and custom endpoints have no
    per-request control at all: contract only (Anthropic ZDR addendum, an enterprise agreement, a self-hosted endpoint)."""
    if is_local_endpoint(cfg):
        return ZDR_LOCAL
    if cfg.id == "openai" and not cfg.base_url and sends_store_false(cfg):
        return ZDR_REQUEST
    return ZDR_CONTRACT


def zdr_ok(cfg: ProviderConfig, policy: ProviderPolicy) -> bool:
    return zdr_mode(cfg) in (ZDR_REQUEST, ZDR_LOCAL) or cfg.id in policy.zdr_attested


# ---- Residency -------------------------------------------------------------------------------------------------
def provider_region(cfg: ProviderConfig, policy: ProviderPolicy) -> str:
    """Where this provider/endpoint processes data: the organization's declaration, else the operator's
    PROVIDER_REGION_<ID>. "" = unknown, and an unknown region never satisfies a residency rule (fail closed)."""
    declared = dict(policy.provider_regions).get(cfg.id, "")
    if declared:
        return declared
    op = (os.getenv(f"PROVIDER_REGION_{cfg.id.upper()}") or "").strip().lower()
    if op:
        return op
    # A model that really runs inside the customer's perimeter is where the customer says it is (ON_PREM_REGION, e.g. "mx"),
    # or just "onprem". Never inherited by an endpoint that is not local: that one stays unknown (fail closed).
    if is_local_endpoint(cfg):
        return (os.getenv("ON_PREM_REGION") or "onprem").strip().lower()
    return ""


def region_ok(cfg: ProviderConfig, policy: ProviderPolicy) -> bool:
    if not policy.data_regions:
        return True
    r = provider_region(cfg, policy)
    return bool(r) and r in policy.data_regions


_TRANSIENT = re.compile(r"timeout|timed out|rate.?limit|429|overload|high demand|502|503|504|529|connection|temporar|"
                        r"unavailable", re.I)


_NO_BALANCE = re.compile(r"insufficient.?balance|insufficient_quota|exceeded your current quota|credit balance is too low|"
                         r"payment required|\b402\b|billing hard limit|no remaining (quota|credit)", re.I)


# Gemini answers a per-minute rate limit with the same "You exceeded your current quota" text as an empty account,
# but adds "Please retry in 12.3s" / a retryDelay. That one is transient. It is final when the model is not in the
# key's plan ("limit: 0") or the wait is long: the free tier's daily cap (live, 2026-10-27: 20 requests per day per
# model) says "Please retry in 11h27m33s" / "retryDelay: '41253s'", and retrying in seconds cannot help.
_RETRY_HINT = re.compile(r"retry in \d|retrydelay", re.I)
_ZERO_LIMIT = re.compile(r"limit:\s*0\b", re.I)
_RETRY_IN = re.compile(r"retry in\s+(?:(\d+)h)?\s*(?:(\d+)m(?!s))?\s*(?:([\d.]+)s)?", re.I)
_RETRY_DELAY = re.compile(r"retrydelay\W+(\d+(?:\.\d+)?)s", re.I)
_PER_DAY = re.compile(r"per\s?day", re.I)
MAX_TRANSIENT_WAIT_S = 120.0


def retry_after_s(text: str) -> float | None:
    """The wait the provider asks for, in seconds ("retry in 1h2m3.5s" or retryDelay "3723s"); None if absent."""
    m = _RETRY_DELAY.search(text)
    if m:
        return float(m.group(1))
    m = _RETRY_IN.search(text)
    if m and any(m.groups()):
        h, mins, s = m.groups()
        return int(h or 0) * 3600 + int(mins or 0) * 60 + float(s or 0)
    return None


def is_no_balance(exc: BaseException) -> bool:
    """The provider account has no money (or quota) left for now: never worth a retry on the same provider."""
    text = f"{type(exc).__name__} {exc}"
    if _RETRY_HINT.search(text) and not _ZERO_LIMIT.search(text) and not _PER_DAY.search(text):
        wait = retry_after_s(text)
        if wait is None or wait <= MAX_TRANSIENT_WAIT_S:
            return False  # a short rate limit that tells us when to come back: transient
    return bool(_NO_BALANCE.search(text))


# ---- What went wrong, as a stable code (real calls). classify_error above serves the connection test only.
_AUTH_TEXT = re.compile(
    r"invalid.?api.?key|api_key_invalid|incorrect api key|invalid x-api-key|authentication|unauthori[sz]ed|\b401\b|"
    r"\b403\b|api key.{0,40}(invalid|not valid|revoked|expired)|expired.?(secret|key|token|api)|permission.?denied|"
    r"invalid_request_error.{0,40}key|key.{0,20}(has been )?(disabled|deactivated|revoked)", re.I)
_MODEL_TEXT = re.compile(
    r"model.?not.?found|unknown model|invalid model|no such model|model\W.{0,60}does not exist|"
    r"does not exist.{0,40}model|not_found_error|resource_not_found|\b404\b|not supported model|"
    r"permission.{0,40}model|(no|not have) access to (the )?model|model.{0,40}(not available|decommissioned|deprecated)",
    re.I)
_CONTENT_TEXT = re.compile(
    r"content.?(policy|filter)|content.{0,25}(blocked|filtered|rejected|violat)|(prompt|request|response).{0,15}blocked|"
    r"blocked (by|due to)|safety|prohibited.?content|responsible.?ai|usage polic(y|ies)", re.I)
_TIMEOUT_TEXT = re.compile(r"timeout|timed out|deadline", re.I)
_UNAVAILABLE_TEXT = re.compile(
    r"connection|connect|dns|name or service|resolve|unreachable|ssl|certificate|network|temporar|unavailable|"
    r"bad gateway|internal.?server.?error|overloaded|high demand|\b50[0-9]\b", re.I)


def failure_code(exc: BaseException) -> str:
    """The stable code of ONE failed provider call (provider_auth, provider_no_balance, ...). Classifies from the
    HTTP status, the exception type and its text; the text never leaves this function."""
    if isinstance(exc, ProviderError):
        return exc.code
    status = _status_of(exc)
    text = f"{type(exc).__name__} {exc}"
    model_hint = bool(_MODEL_TEXT.search(text))
    if status in (401, 403) or _AUTH_TEXT.search(text):
        if not (model_hint and status != 401 and not re.search(r"api.?key|authentication|unauthori", text, re.I)):
            return ERR_AUTH
    if status == 402 or is_no_balance(exc):
        return ERR_NO_BALANCE
    if status == 404 or model_hint:
        return ERR_MODEL_MISSING
    if _CONTENT_TEXT.search(text):
        return ERR_CONTENT_BLOCKED
    if is_rate_limited(exc):
        return ERR_RATE_LIMITED
    if isinstance(exc, TimeoutError) or status in (408, 504) or "Timeout" in type(exc).__name__             or _TIMEOUT_TEXT.search(text):
        return ERR_TIMEOUT
    if is_overloaded(exc) or (status or 0) >= 500 or _UNAVAILABLE_TEXT.search(text):
        return ERR_UNAVAILABLE
    if isinstance(exc, ValueError):  # JSONDecodeError / pydantic ValidationError / "empty ..." from the parsers
        return ERR_BAD_OUTPUT
    return ERR_INTERNAL


def worst_code(codes: Iterable[str]) -> str:
    """The cause the person must hear about when providers failed for different reasons (auth first)."""
    found = set(codes)
    return next((c for c in SEVERITY if c in found), ERR_INTERNAL)


def is_transient(exc: BaseException) -> bool:
    """Worth retrying on the same provider (timeout / rate limit / 5xx / network)."""
    return bool(_TRANSIENT.search(f"{type(exc).__name__} {exc}"))


_RATE_LIMITED = re.compile(r"RateLimitError|rate.?limit|\b429\b|too many requests|resource.?exhausted|"
                           r"exceeded your current quota", re.I)


def _status_of(exc: BaseException) -> int | None:
    for obj in (exc, getattr(exc, "response", None), getattr(exc, "__cause__", None)):
        code = getattr(obj, "status_code", None) if obj is not None else None
        if isinstance(code, int):
            return code
    return None


_OVERLOADED = re.compile(r"\b(503|529)\b|overloaded|high demand|service unavailable|temporarily unavailable", re.I)
_UNAVAILABLE_STATUS = re.compile(r"\bUNAVAILABLE\b")  # Google's status name, upper case only ("... type is
# unavailable" is DeepSeek's permanent 400, not a busy server)


def is_overloaded(exc: BaseException) -> bool:
    """The provider is busy right now (Gemini answers 503 UNAVAILABLE "The model is experiencing high demand",
    Anthropic 529 overloaded). Transient: retried with exponential backoff, never counted as a failure of the key."""
    if _status_of(exc) in (503, 529):
        return True
    text = f"{type(exc).__name__} {exc}"
    return bool(_OVERLOADED.search(text) or _UNAVAILABLE_STATUS.search(text))


def is_rate_limited(exc: BaseException) -> bool:
    """A per-minute/short rate limit (HTTP 429, Gemini RESOURCE_EXHAUSTED): worth waiting for, not a failover
    reason by itself. Check is_no_balance first: the free tier's DAILY cap also answers 429 but is final."""
    if _status_of(exc) == 429:
        return True
    return bool(_RATE_LIMITED.search(f"{type(exc).__name__} {exc}"))


def retry_after_from_exc(exc: BaseException) -> float | None:
    """Seconds the provider asked us to wait: the Retry-After / retry-after-ms header when the SDK kept the
    response, else the body (Gemini puts "Please retry in 41.5s" / retryDelay '41s' in the message)."""
    resp = getattr(exc, "response", None) or getattr(getattr(exc, "__cause__", None), "response", None)
    headers = getattr(resp, "headers", None)
    if headers is not None:
        try:
            ms = headers.get("retry-after-ms")
            if ms:
                return max(0.0, float(ms) / 1000)
            s = headers.get("retry-after")
            if s:
                return max(0.0, float(s))
        except (TypeError, ValueError):
            pass
    return retry_after_s(f"{exc}")


# ---- V2: creativity -> bounded temperature ----------------------------------------------------
DEFAULT_TEMPERATURE = 0.3  # what the runtime always used; "medium" and "not set" both map to it

# provider -> (low, medium, high). Every value is clamped to the provider's accepted range, so a
# profile can make an agent more or less exploratory but never push a call outside safe sampling.
_TEMPERATURES = {
    "anthropic": (0.1, DEFAULT_TEMPERATURE, 0.8),
    "deepseek": (0.1, DEFAULT_TEMPERATURE, 1.0),
    "openai": (0.1, DEFAULT_TEMPERATURE, 0.9),
    "kimi": (0.1, DEFAULT_TEMPERATURE, 0.8),  # Moonshot accepts 0..1
    "gemini": (0.1, DEFAULT_TEMPERATURE, 1.0),  # Gemini accepts 0..2
    "custom": (0.1, DEFAULT_TEMPERATURE, 0.8),
}
_TEMPERATURE_MAX = {"anthropic": 1.0, "deepseek": 1.5, "openai": 1.0, "kimi": 1.0, "gemini": 2.0, "custom": 1.0}


def fixed_temperature_model(model: str) -> bool:
    """OpenAI reasoning models (o-series, gpt-5) reject a custom temperature: the runtime must not send one."""
    name = model.split("/")[-1].lower()
    return bool(re.match(r"^(o\d|gpt-5)", name))


def temperature_for(provider: str, creativity: str = "") -> float:
    """Sampling temperature for a provider and a creativity level; unknown/empty -> the current default."""
    level = {"low": 0, "medium": 1, "high": 2}.get((creativity or "").strip().lower())
    if level is None:
        return DEFAULT_TEMPERATURE
    low, med, high = _TEMPERATURES.get(provider, (0.1, DEFAULT_TEMPERATURE, 0.8))
    value = (low, med, high)[level]
    return round(max(0.0, min(value, _TEMPERATURE_MAX.get(provider, 1.0))), 2)


# ---- Vision: which provider/model can SEE images ------------------------------------------------
# Data policy first, capability second: vision_candidates() only ever filters the list candidates()
# already restricted with allowed_providers / ALLOWED_PROVIDERS / byo_only, so an image is never sent
# to a provider the organization did not allow. Kimi and custom endpoints vary by deployment: they are
# off unless the operator says otherwise (KIMI_VISION / CUSTOM_LLM_VISION = true).
ERR_NO_VISION_PROVIDER = "no_vision_provider"  # stable: no allowed provider can see images (the call goes on as text)

_VISION_DEFAULT = {"anthropic": True, "openai": True, "gemini": True, "deepseek": False, "kimi": False, "custom": False}
_VISION_ENV = {**{p: f"{p.upper()}_VISION" for p in OPENAI_COMPAT_EXTRA}, "kimi": "KIMI_VISION", "custom": "CUSTOM_LLM_VISION", "deepseek": "DEEPSEEK_VISION",
               "gemini": "GEMINI_VISION"}
# OpenAI models without image input (the gpt-4o / gpt-4.1 / gpt-5 / o-series families see images).
_OPENAI_TEXT_ONLY = re.compile(r"^(gpt-3\.5|gpt-4-0613|gpt-4-32k|o1-mini|o3-mini|text-|davinci|babbage)", re.I)
_ANTHROPIC_TEXT_ONLY = re.compile(r"^claude-(instant|2)", re.I)


def vision_capable(cfg: ProviderConfig) -> bool:
    """Whether this provider + model accepts images (anthropic: yes; openai gpt-4.1/4o/5: yes; gemini: yes; deepseek-chat: no;
    kimi/custom: KIMI_VISION / CUSTOM_LLM_VISION, default no)."""
    env = _VISION_ENV.get(cfg.id)
    forced = _truthy_env(env) if env else None
    if forced is not None:
        return forced
    if not _VISION_DEFAULT.get(cfg.id, False):
        return False
    name = (cfg.model or "").split("/")[-1]
    if cfg.id == "openai":
        return not _OPENAI_TEXT_ONLY.match(name)
    if cfg.id == "anthropic":
        return not _ANTHROPIC_TEXT_ONLY.match(name)
    return True


def vision_candidates(configs: list[ProviderConfig], policy: ProviderPolicy) -> list[ProviderConfig]:
    """The failover list of candidates() (data policy applied: may raise no_allowed_provider) restricted to
    vision-capable providers, in the same order. Empty = nobody allowed can see images."""
    return [c for c in candidates(configs, policy) if vision_capable(c)]
