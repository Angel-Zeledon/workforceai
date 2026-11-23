"""Language-independent verdict codes for the deployment and drift consultations.

The model returns a ``verdict`` enum value next to its (localised) prose. This
module validates that value and, for a response that omits it (or an older
stored row), falls back to the English prefix the previous prompt asked for.
"""

from __future__ import annotations

from collections.abc import Callable

from pycaret_server.llm.prompt_safety import plain_text_advice
from pycaret_server.llm.schemas import LLMAdvice

DEPLOYMENT_VERDICTS: tuple[str, ...] = ("approve", "caveats", "block")
DRIFT_VERDICTS: tuple[str, ...] = ("retrain", "investigate", "monitor", "no_action")

# Longest prefixes first so "APPROVE WITH CAVEATS" never reads as "APPROVE".
_DEPLOYMENT_PREFIXES: tuple[tuple[str, str], ...] = (
    ("APPROVE WITH CAVEATS", "caveats"),
    ("DO NOT DEPLOY", "block"),
    ("APPROVE", "approve"),
)
_DRIFT_PREFIXES: tuple[tuple[str, str], ...] = (
    ("RETRAIN", "retrain"),
    ("INVESTIGATE", "investigate"),
    ("MONITOR", "monitor"),
    ("NO ACTION", "no_action"),
)


def normalize_verdict(
    advice: LLMAdvice,
    allowed: tuple[str, ...],
    prefixes: tuple[tuple[str, str], ...],
) -> str | None:
    """The advice's verdict code: its own when valid, else derived, else ``None``."""
    raw = (advice.verdict or "").strip().lower().replace(" ", "_")
    if raw in allowed:
        return raw
    head = advice.suggested_action.strip().upper()
    for prefix, code in prefixes:
        if head.startswith(prefix):
            return code
    return None


def _with_verdict(
    allowed: tuple[str, ...], prefixes: tuple[tuple[str, str], ...]
) -> Callable[[LLMAdvice], LLMAdvice]:
    def hook(advice: LLMAdvice) -> LLMAdvice:
        advice = plain_text_advice(advice)
        return advice.model_copy(update={"verdict": normalize_verdict(advice, allowed, prefixes)})

    return hook


#: Router ``postprocess`` hooks (link stripping + verdict normalisation).
deployment_review_advice = _with_verdict(DEPLOYMENT_VERDICTS, _DEPLOYMENT_PREFIXES)
drift_analysis_advice = _with_verdict(DRIFT_VERDICTS, _DRIFT_PREFIXES)
