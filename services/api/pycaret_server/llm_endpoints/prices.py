"""Model prices (USD per 1M tokens): indicative built-ins plus workspace overrides.

Because the unit is USD per million tokens, ``tokens * price`` is micro-USD.
Local servers (Ollama, LM Studio, vLLM, llama.cpp) cost nothing per token, so
an unknown model there is priced at zero. For every other provider an unknown
model has no price: an endpoint with a budget needs one (the workspace adds it
in the price table).
"""

from __future__ import annotations

import math

#: Indicative list prices, longest matching prefix wins. Editable per workspace.
DEFAULT_PRICES: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "text-embedding-3-small": (0.02, 0.0),
    "text-embedding-3-large": (0.13, 0.0),
    "claude-3-5-haiku": (0.80, 4.00),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-sonnet-4": (3.00, 15.00),
    "claude-opus-4": (15.00, 75.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-flash": (0.075, 0.30),
    "gemini-1.5-pro": (1.25, 5.00),
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
}

Price = tuple[float, float]


def default_price(model: str) -> Price | None:
    """Built-in price of the longest prefix of ``model`` in :data:`DEFAULT_PRICES`."""
    m = model.lower()
    best = max((k for k in DEFAULT_PRICES if m.startswith(k)), key=len, default=None)
    return DEFAULT_PRICES[best] if best else None


def price_for(model: str, overrides: dict[str, Price], *, local: bool = False) -> Price | None:
    """Price of ``model``: workspace override, built-in, zero for a local server, else ``None``."""
    if model in overrides:
        return overrides[model]
    built_in = default_price(model)
    if built_in is not None:
        return built_in
    return (0.0, 0.0) if local else None


def cost_micro(input_tokens: int, output_tokens: int, price: Price) -> int:
    """Cost in micro-USD, rounded up."""
    raw = max(input_tokens, 0) * price[0] + max(output_tokens, 0) * price[1]
    return math.ceil(round(raw, 6))


def micro_to_usd(micro: int) -> float:
    return round(micro / 1_000_000, 6)


def usd_to_micro(usd: float) -> int:
    return int(round(usd * 1_000_000))
