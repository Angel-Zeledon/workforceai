"""Which models a department may use (set by an administrator account, decided by the server for each request).

The request carries every rule of the department's branch; a model may answer only when it meets ALL of them, so a department
can take models away from its branch and never add one. Pure logic, applied in providers.candidates() (the one list chat, tasks,
vision, voice and every fallback walk) and again when a tier swaps the model of a provider.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .providers import ProviderConfig

LOCAL, LIST, DENY = "local", "list", "deny"


@dataclass(frozen=True)
class AccessRule:
    mode: str  # local | list | deny
    models: tuple[str, ...] = ()  # "provider/model" or "provider/*" (mode list)


_DENIED = (AccessRule(DENY),)


def rules_from_request(raw: object) -> tuple[AccessRule, ...]:
    """The rules of the request. Absent or empty = none; anything that cannot be read denies every model (fail closed)."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        return _DENIED
    out: list[AccessRule] = []
    for item in raw:
        mode = item.get("mode") if isinstance(item, dict) else None
        if mode == LOCAL:
            out.append(AccessRule(LOCAL))
            continue
        models = item.get("models") if mode == LIST else None
        if not isinstance(models, list) or not models or not all(isinstance(m, str) and "/" in m for m in models):
            return _DENIED
        out.append(AccessRule(LIST, tuple(m.strip() for m in models)))
    return tuple(out)


def model_name(cfg: ProviderConfig) -> str:
    """The provider's own model name, without the litellm prefix."""
    from .providers import _LITELLM_PREFIX

    return cfg.model.removeprefix(_LITELLM_PREFIX.get(cfg.id, cfg.id) + "/")


def permits(cfg: ProviderConfig, rules: tuple[AccessRule, ...]) -> bool:
    """Whether this provider with this model meets every rule."""
    from .providers import is_local_endpoint

    for r in rules:
        if r.mode == LOCAL:
            ok = is_local_endpoint(cfg)
        elif r.mode == LIST:
            ok = f"{cfg.id}/*" in r.models or f"{cfg.id}/{model_name(cfg)}" in r.models
        else:
            ok = False
        if not ok:
            return False
    return True


def fit(cfg: ProviderConfig, rules: tuple[AccessRule, ...]) -> ProviderConfig | None:
    """``cfg`` when it is allowed; else the same provider with the first listed model that meets every rule; else None."""
    from .providers import litellm_model

    if permits(cfg, rules):
        return cfg
    for r in rules:
        for entry in r.models:
            prov, name = entry.split("/", 1)
            if prov != cfg.id or name == "*":
                continue
            other = replace(cfg, model=litellm_model(cfg.id, name))
            if permits(other, rules):
                return other
    return None
