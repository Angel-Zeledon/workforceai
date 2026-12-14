"""AI gateway: which model answers each call (tiers), prompt caching and the optional semantic cache switches.

Everything here is pure logic (no network). The server decides per organization and sends it with each request
(``model_tiers`` and ``gateway``); with nothing sent the runtime behaves exactly as before.

Tiers (routing by complexity and cost):
  - ``small``    : routing, classification, summaries, splitting (a cheap model is enough);
  - ``standard`` : the provider's normal model (chat, consults, task execution, review);
  - ``large``    : planning and complex reasoning.
A tier names a model PER PROVIDER (``{"small": {"openai": "gpt-4.1-mini", "anthropic": "claude-haiku-4-5"}}``), so the
provider order and the fallbacks the organization already has keep working: when a call falls back to another provider,
that provider's model for the tier is used. A tier only ever swaps the model of a provider that already passed the data
policy (allowed list, residency, zero retention are decided on the PROVIDER, before any tier), it never adds a provider,
and a model the key does not have falls back to the provider's normal model (providers._kickoff).
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field, replace
from typing import Any

from .providers import ProviderConfig, litellm_model

SMALL, STANDARD, LARGE = "small", "standard", "large"
TIERS = (SMALL, STANDARD, LARGE)

# Default tier per kind of call. Anything not listed is "standard" (the provider's normal model, as before).
DEFAULT_TIER_BY_KIND: dict[str, str] = {
    "route": SMALL, "summarize": SMALL, "split": SMALL, "extract": SMALL,
    "plan": LARGE, "plan_phases": LARGE, "plan_phase": LARGE, "replan": LARGE, "synthesize": LARGE, "debate": LARGE,
}
# Kinds that may drop to the small tier when the organization turns on adaptive routing and the prompt is short.
ADAPTIVE_KINDS = frozenset({"chat", "consult", "review", "counterargument"})
DEFAULT_ADAPTIVE_SMALL_TOKENS = 1200

_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-/]{0,79}$")


def _clean_models(raw: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for p, m in raw.items():
            if isinstance(p, str) and isinstance(m, str) and _MODEL_NAME.match(m.strip()):
                out[p.strip().lower()] = m.strip()
    return out


@dataclass(frozen=True)
class SemanticConfig:
    enabled: bool = False
    threshold: float = 0.95
    ttl_s: int = 3600
    kinds: tuple[str, ...] = ()  # intersected with semantic_cache.ELIGIBLE_KINDS (a hard allow-list)


@dataclass(frozen=True)
class GatewayConfig:
    tiers: dict[str, dict[str, str]] = field(default_factory=dict)  # tier -> provider -> model
    tier_by_kind: dict[str, str] = field(default_factory=dict)
    adaptive: bool = False
    adaptive_small_tokens: int = DEFAULT_ADAPTIVE_SMALL_TOKENS
    prompt_cache: bool = True  # Anthropic cache_control breakpoints on the stable prefix (OpenAI caches by itself)
    semantic: SemanticConfig = field(default_factory=SemanticConfig)


def gateway_from_request(req: object) -> GatewayConfig:
    """The organization's gateway settings from the request (never raises: malformed parts are ignored)."""
    tiers: dict[str, dict[str, str]] = {}
    raw_tiers = getattr(req, "model_tiers", None)
    if isinstance(raw_tiers, dict):
        for t, models in raw_tiers.items():
            if t in TIERS and t != STANDARD:
                m = _clean_models(models)
                if m:
                    tiers[t] = m
    g = getattr(req, "gateway", None)
    g = g if isinstance(g, dict) else {}
    by_kind = {str(k).strip().lower(): v for k, v in (g.get("tier_by_kind") or {}).items() if v in TIERS} \
        if isinstance(g.get("tier_by_kind"), dict) else {}
    ad = g.get("adaptive")
    ad = ad if isinstance(ad, dict) else {}
    try:
        small = int(ad.get("small_max_tokens") or DEFAULT_ADAPTIVE_SMALL_TOKENS)
    except (TypeError, ValueError):
        small = DEFAULT_ADAPTIVE_SMALL_TOKENS
    sc = g.get("semantic_cache")
    sc = sc if isinstance(sc, dict) else {}
    try:
        thr = float(sc.get("threshold", 0.95))
    except (TypeError, ValueError):
        thr = 0.95
    try:
        ttl = int(sc.get("ttl_s", 3600))
    except (TypeError, ValueError):
        ttl = 3600
    kinds = sc.get("kinds")
    semantic = SemanticConfig(
        enabled=sc.get("enabled") is True and semantic_allowed_by_operator(),  # off unless the org asks, and the operator allows
        threshold=min(1.0, max(0.90, thr)), ttl_s=min(86400, max(10, ttl)),
        kinds=tuple(str(k).strip().lower() for k in kinds) if isinstance(kinds, list) else ())
    return GatewayConfig(tiers=tiers, tier_by_kind=by_kind, adaptive=ad.get("enabled") is True,
                         adaptive_small_tokens=min(8000, max(100, small)),
                         prompt_cache=g.get("prompt_cache", True) is not False and prompt_cache_allowed_by_operator(),
                         semantic=semantic)


def prompt_cache_allowed_by_operator() -> bool:
    return os.getenv("PROMPT_CACHE", "1").strip().lower() not in ("0", "false", "no", "off")


def semantic_allowed_by_operator() -> bool:
    """SEMANTIC_CACHE (default on = organizations may opt in; 0 = nobody can, a kill switch for the operator)."""
    return os.getenv("SEMANTIC_CACHE", "1").strip().lower() not in ("0", "false", "no", "off")


def tier_for(kind: str, prompt_tokens: int, gw: GatewayConfig | None) -> str:
    """small | standard | large for one call."""
    kind = (kind or "").lower()
    tier = (gw.tier_by_kind.get(kind) if gw else None) or DEFAULT_TIER_BY_KIND.get(kind, STANDARD)
    if tier == STANDARD and gw is not None and gw.adaptive and kind in ADAPTIVE_KINDS \
            and prompt_tokens <= gw.adaptive_small_tokens:
        return SMALL
    return tier


def _env_model(tier: str, provider: str) -> str:
    raw = (os.getenv(f"MODEL_TIER_{tier.upper()}_{provider.upper()}") or "").strip()
    return raw if _MODEL_NAME.match(raw) else ""


def tier_model(cfg: ProviderConfig, tier: str, gw: GatewayConfig | None) -> str:
    """The model of ``cfg``'s provider for the tier ("" = keep cfg's own). The organization's table wins; the operator's
    environment (MODEL_TIER_<TIER>_<PROVIDER>) only serves the platform's own keys, never an organization's own
    endpoint (its model names are its own business)."""
    if tier == STANDARD:
        return ""
    name = ((gw.tiers.get(tier) or {}).get(cfg.id) if gw else None) or ("" if cfg.byo else _env_model(tier, cfg.id))
    return name or ""


def apply_tier(cfg: ProviderConfig, tier: str, gw: GatewayConfig | None, role_model: str = "") -> ProviderConfig:
    """``cfg`` with the tier's model, or ``cfg`` itself. An explicit model the organization chose for this role
    (role_models) is never overridden by a tier."""
    if role_model and role_model.split("/", 1)[0].lower() == cfg.id:
        return cfg
    name = tier_model(cfg, tier, gw)
    if not name:
        return cfg
    model = (name if "/" in name else f"openai/{name}") if cfg.id == "custom" else litellm_model(cfg.id, name)
    return cfg if model == cfg.model else replace(cfg, model=model)


# ------------------------------------------------------------------ metrics (counts only: never content)
class Metrics:
    """Process-wide counters for /v1/gateway-stats. Keys are kinds and tiers, never an organization's data."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.c: dict[str, int] = {}

    def inc(self, name: str, n: int = 1) -> None:
        with self._lock:
            self.c[name] = self.c.get(name, 0) + n

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(sorted(self.c.items()))

    def reset(self) -> None:
        with self._lock:
            self.c.clear()


METRICS = Metrics()
