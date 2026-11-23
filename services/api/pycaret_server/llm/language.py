"""Response language for LLM consultations.

The web app sends its UI language as ``Accept-Language``. Every consultation
appends a directive to its system prompt so free-text fields (advice,
reasoning, risk explanations) come back in that language, while machine
fields (JSON keys, enum values, identifiers, column names) stay as-is.
"""

from __future__ import annotations

from fastapi import Request

DEFAULT_LANGUAGE = "en"

#: Supported UI languages -> the name used inside the prompt.
LANGUAGE_NAMES: dict[str, str] = {
    "en": "English",
    "es": "Spanish (neutral, informal 'tú' register)",
}


def parse_accept_language(header: str | None) -> str:
    """Pick the best supported language code from an ``Accept-Language`` value.

    Parameters
    ----------
    header : str or None
        Raw header, e.g. ``"es-ES,es;q=0.9,en;q=0.8"``.

    Returns
    -------
    str
        A key of :data:`LANGUAGE_NAMES`; :data:`DEFAULT_LANGUAGE` when the
        header is missing, malformed or names only unsupported languages.
    """
    if not header:
        return DEFAULT_LANGUAGE
    ranked: list[tuple[float, int, str]] = []
    for idx, part in enumerate(header.split(",")):
        tag, _, params = part.strip().partition(";")
        tag = tag.strip().lower()
        if not tag:
            continue
        q = 1.0
        params = params.strip().replace(" ", "")
        if params.startswith("q="):
            try:
                q = float(params[2:])
            except ValueError:
                continue
        if q <= 0:
            continue
        ranked.append((-q, idx, tag.split("-")[0]))
    for _q, _idx, primary in sorted(ranked):
        if primary in LANGUAGE_NAMES:
            return primary
    return DEFAULT_LANGUAGE


def request_language(request: Request) -> str:
    """The response language for a request (see :func:`parse_accept_language`)."""
    return parse_accept_language(request.headers.get("accept-language"))


def language_directive(language: str | None) -> str:
    """Instruction appended to a system prompt; empty for the default language."""
    if not language or language == DEFAULT_LANGUAGE or language not in LANGUAGE_NAMES:
        return ""
    return (
        f"\n\nRESPONSE LANGUAGE: write every human-readable text value "
        f"(suggested_action, reasoning_summary, explanations, any prose inside "
        f"suggested_config_json) in {LANGUAGE_NAMES[language]}. Keep JSON keys, "
        f"enum values, risk-flag identifiers, column names, metric names and "
        f"code identifiers exactly as specified, unchanged and untranslated."
    )
