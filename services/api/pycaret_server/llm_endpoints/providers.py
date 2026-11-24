"""Provider presets, URL validation and the "could not connect" hints."""

from __future__ import annotations

from dataclasses import dataclass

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


def validate_base_url(url: str, policy: EgressPolicy | None = None) -> str:
    """The cleaned URL, or :class:`EgressBlockedError` (https only, no private hosts)."""
    clean = normalise_base_url(url)
    if not clean:
        raise EgressBlockedError("The base URL is empty.")
    check_llm_base_url(clean, policy or current_policy())
    return clean


def target_url(protocol: str, base_url: str, path: str) -> str:
    """Absolute upstream URL of ``path`` (``chat/completions``, ``embeddings``, ``models``)."""
    base = normalise_base_url(base_url)
    if protocol == "anthropic":
        stem = base if base.endswith("/v1") else f"{base}/v1"
        return f"{stem}/{'messages' if path == 'chat/completions' else path}"
    return f"{base}/{path}"
