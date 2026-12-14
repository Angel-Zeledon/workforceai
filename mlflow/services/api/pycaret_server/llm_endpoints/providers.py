"""Provider presets, URL validation and the "could not connect" hints."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

from pycaret_server.config import get_settings
from pycaret_server.security.egress import (
    EgressBlockedError,
    EgressPolicy,
    check_llm_base_url,
    current_policy,
)


@dataclass(frozen=True)
class Preset:
    kind: str
    label: str
    protocol: str  # openai | anthropic
    base_url: str  # suggested default ("" = the operator types it)
    local: bool  # runs on the customer's own machine / network
    needs_key: bool


PRESETS: dict[str, Preset] = {
    p.kind: p
    for p in (
        Preset("openai", "OpenAI", "openai", "https://api.openai.com/v1", False, True),
        Preset("anthropic", "Anthropic", "anthropic", "https://api.anthropic.com", False, True),
        Preset(
            "gemini",
            "Google Gemini",
            "openai",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            False,
            True,
        ),
        Preset("deepseek", "DeepSeek", "openai", "https://api.deepseek.com/v1", False, True),
        Preset("ollama", "Ollama", "openai", "http://localhost:11434/v1", True, False),
        Preset("lmstudio", "LM Studio", "openai", "http://localhost:1234/v1", True, False),
        Preset("vllm", "vLLM", "openai", "http://localhost:8000/v1", True, False),
        Preset("llamacpp", "llama.cpp", "openai", "http://localhost:8080/v1", True, False),
        Preset("litellm", "LiteLLM proxy", "openai", "http://localhost:4000/v1", True, True),
        Preset("runpod", "RunPod (vLLM)", "openai", "", False, True),
        Preset("custom", "OpenAI-compatible", "openai", "", False, False),
    )
}

#: Hosted providers whose error message is safe to show (a public, known API).
PUBLIC_KINDS = frozenset({"openai", "anthropic", "gemini", "deepseek"})


def normalise_base_url(url: str) -> str:
    return url.strip().rstrip("/")


def allowed_ports() -> frozenset[int]:
    out: set[int] = set()
    for raw in get_settings().llm_ep_allowed_ports.split(","):
        raw = raw.strip()
        if raw.isdigit() and 0 < int(raw) < 65536:
            out.add(int(raw))
    return frozenset(out)


def check_port(host: str, port: int | None, policy: EgressPolicy | None = None) -> None:
    """Hosted servers dial only the usual web ports (a provider URL is not a port scanner).

    Self-hosted private egress and operator allow-listed hosts may use any port.
    """
    if port is None:
        return
    policy = policy or current_policy()
    h = host.strip().strip("[]").lower().rstrip(".")
    exempt = policy.allow_private or policy.host_allowlisted(h)
    if not exempt:
        try:
            exempt = policy.ip_allowlisted(ipaddress.ip_address(h))
        except ValueError:
            exempt = False
    if not exempt and port not in allowed_ports():
        raise EgressBlockedError("This port is not allowed for an LLM provider.")


def validate_base_url(url: str, policy: EgressPolicy | None = None) -> str:
    """The cleaned URL, or :class:`EgressBlockedError` (https only, no private hosts)."""
    clean = normalise_base_url(url)
    if not clean:
        raise EgressBlockedError("The base URL is empty.")
    policy = policy or current_policy()
    check_llm_base_url(clean, policy)
    parts = urlsplit(clean)
    if parts.query or parts.fragment or "?" in clean or "#" in clean:
        raise EgressBlockedError("The base URL must not contain a query string or a fragment.")
    try:
        port = parts.port
    except ValueError as exc:
        raise EgressBlockedError("The base URL has an invalid port.") from exc
    check_port(parts.hostname or "", port, policy)
    return clean


def official_host(kind: str) -> str | None:
    """Host of a public hosted provider's preset (the only hosts whose error text is shown)."""
    if kind not in PUBLIC_KINDS:
        return None
    preset = PRESETS.get(kind)
    return (urlsplit(preset.base_url).hostname or None) if preset else None


def is_official(kind: str, base_url: str) -> bool:
    """True when ``base_url`` is the preset host of ``kind`` (not any public host)."""
    host = official_host(kind)
    return bool(host) and (urlsplit(base_url).hostname or "").lower() == host


def target_url(protocol: str, base_url: str, path: str) -> str:
    """Absolute upstream URL of ``path`` (``chat/completions``, ``embeddings``, ``models``)."""
    base = normalise_base_url(base_url)
    if protocol == "anthropic":
        stem = base if base.endswith("/v1") else f"{base}/v1"
        return f"{stem}/{'messages' if path == 'chat/completions' else path}"
    return f"{base}/{path}"
