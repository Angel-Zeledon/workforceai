"""The short written summary of a key-driver analysis.

Two ways to write it, one contract:

* **Template** (always available, no LLM): sentences built from the numbers of
  the analysis, in English or Spanish.
* **LLM** (optional, advisory): the workspace's own model, through the LLM
  router, rewrites the same facts as a few plain sentences. It only ever sees
  the computed numbers, already formatted; every number in its answer is
  checked against those facts and an answer with an unknown number is thrown
  away for the template. The numbers therefore always come from the analysis.

Every sentence carries ``refs`` naming the rows it comes from: ``totals`` or
``segment:<index>`` (the position in ``analysis["segments"]``), so the page can
point at the table behind each claim.
"""

from __future__ import annotations

import re
from typing import Any

from pycaret_server.drivers.analysis import segment_label
from pycaret_server.llm.prompt_safety import UNTRUSTED_INPUT_RULE, clean_text, plain_text
from pycaret_server.llm.schemas import LLMAdvice

LANGS = ("en", "es")
MAX_SENTENCES = 6
MAX_SENTENCE_CHARS = 320
FACT_SEGMENTS = 5

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "up": "{metric} rose by {change} ({pct}), from {base} in {b_label} to {cur} in {c_label}.",
        "down": "{metric} fell by {change} ({pct}), from {base} in {b_label} to {cur} in {c_label}.",
        "up_nopct": "{metric} rose by {change}, from {base} in {b_label} to {cur} in {c_label}.",
        "down_nopct": "{metric} fell by {change}, from {base} in {b_label} to {cur} in {c_label}.",
        "flat": "{metric} did not change between {b_label} and {c_label} ({cur}).",
        "seg_up": "{seg} rose by {change}{share}.",
        "seg_down": "{seg} fell by {change}{share}.",
        "seg_new": "{seg} is new: {change} that was not there in {b_label}.",
        "seg_gone": "{seg} disappeared: {change} less than in {b_label}.",
        "share": ", which is {share} of the total change",
        "against": "Moving the other way: {seg} ({change}).",
        "caution": "This shows where the change happened, not why: check what changed in those segments.",
        "few_rows": "One of the two periods has very few rows, so treat this with care.",
        "basis_previous": "Compared with the previous period ({b_label}), not with the same period last year.",
        "basis_year_ago": "Compared with the same period last year ({b_label}).",
        "basis_custom": "Compared with {b_label}.",
        "seasonal": "The same period last year moved the same way ({pct}), so part of this change may be the season and not news.",
        "rate_mix": " ({rate} from its own value, {mix} from how much of the total it weighs)",
        "pvm": "Revenue bridge: {parts}.",
        "pvm_price": "price {v}",
        "pvm_volume": "volume {v}",
        "pvm_mix": "product mix {v}",
        "pvm_new": "new products {v}",
        "pvm_lost": "lost products {v}",
        "pvm_residual": "not explained (no quantity) {v}",
    },
    "es": {
        "up": "{metric} subió {change} ({pct}), de {base} en {b_label} a {cur} en {c_label}.",
        "down": "{metric} bajó {change} ({pct}), de {base} en {b_label} a {cur} en {c_label}.",
        "up_nopct": "{metric} subió {change}, de {base} en {b_label} a {cur} en {c_label}.",
        "down_nopct": "{metric} bajó {change}, de {base} en {b_label} a {cur} en {c_label}.",
        "flat": "{metric} no cambió entre {b_label} y {c_label} ({cur}).",
        "seg_up": "{seg} subió {change}{share}.",
        "seg_down": "{seg} bajó {change}{share}.",
        "seg_new": "{seg} es nuevo: {change} que no estaban en {b_label}.",
        "seg_gone": "{seg} desapareció: {change} menos que en {b_label}.",
        "share": ", que es el {share} del cambio total",
        "against": "En sentido contrario: {seg} ({change}).",
        "caution": "Esto muestra dónde ocurrió el cambio, no por qué: revisa qué cambió en esos segmentos.",
        "few_rows": "Uno de los dos periodos tiene muy pocas filas, así que toma esto con cuidado.",
        "basis_previous": "Comparado con el periodo anterior ({b_label}), no con el mismo periodo del año pasado.",
        "basis_year_ago": "Comparado con el mismo periodo del año pasado ({b_label}).",
        "basis_custom": "Comparado con {b_label}.",
        "seasonal": "El mismo periodo del año pasado se movió igual ({pct}), así que parte de este cambio puede ser la temporada y no una novedad.",
        "rate_mix": " ({rate} por su propio valor, {mix} por lo que pesa en el total)",
        "pvm": "Puente de ingresos: {parts}.",
        "pvm_price": "precio {v}",
        "pvm_volume": "volumen {v}",
        "pvm_mix": "mezcla de productos {v}",
        "pvm_new": "productos nuevos {v}",
        "pvm_lost": "productos perdidos {v}",
        "pvm_residual": "sin explicar (sin cantidad) {v}",
    },
}


def safe(value: object, cap: int = 160) -> str:
    """Text that came from a data cell, as one line without links (it ends up in mail)."""
    return plain_text(clean_text(value, cap))[0]


def norm_lang(lang: str | None) -> str:
    return lang if lang in LANGS else "en"


def fmt_number(x: float, lang: str = "en") -> str:
    """12345.6 -> ``12,346`` (en) / ``12.346`` (es); small values keep up to 2 decimals."""
    a = abs(x)
    if a >= 1000:
        s = f"{a:,.0f}"
    elif a >= 100:
        s = f"{a:,.1f}".rstrip("0").rstrip(".")
    else:
        s = f"{a:,.2f}".rstrip("0").rstrip(".")
    if lang == "es":
        s = s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return s


def fmt_pct(x: float, lang: str = "en") -> str:
    s = f"{abs(x) * 100:,.1f}".rstrip("0").rstrip(".") if abs(x) < 10 else f"{abs(x) * 100:,.0f}"
    if lang == "es":
        s = s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return s + "%"


def _signed(x: float, lang: str) -> str:
    return ("+" if x > 0 else "-" if x < 0 else "") + fmt_number(x, lang)


PVM_PARTS = ("price", "volume", "mix", "new", "lost", "residual")


def basis_sentence(analysis: dict[str, Any], lang: str) -> dict[str, Any]:
    """Which comparison the numbers rest on (the first thing a reader must know)."""
    st = STRINGS[norm_lang(lang)]
    kind = (analysis.get("basis") or {}).get("kind", "custom")
    key = {"previous": "basis_previous", "year_ago": "basis_year_ago"}.get(kind, "basis_custom")
    return {"text": st[key].format(b_label=safe(analysis["baseline"]["label"], 80)), "refs": ["totals"]}


def pvm_sentence(analysis: dict[str, Any], lang: str) -> dict[str, Any] | None:
    p = analysis.get("pvm")
    if not p:
        return None
    lang = norm_lang(lang)
    st = STRINGS[lang]
    parts = [
        st[f"pvm_{k}"].format(v=_signed(p[k], lang))
        for k in PVM_PARTS
        if p[k] != 0 or k == "residual"
    ]
    return {"text": st["pvm"].format(parts=", ".join(parts)), "refs": ["totals"]}


def seasonal_sentence(analysis: dict[str, Any], lang: str) -> dict[str, Any] | None:
    s = analysis.get("seasonality")
    if not s or not s.get("repeats"):
        return None
    lang = norm_lang(lang)
    return {
        "text": STRINGS[lang]["seasonal"].format(pct=fmt_pct(s["previous_year_pct_change"], lang)),
        "refs": ["totals"],
    }


def facts(analysis: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    """The numbers a summary may use, formatted, each with the row it comes from."""
    lang = norm_lang(lang)
    t = analysis["totals"]
    m = analysis["metric"]["label"]
    out: list[dict[str, Any]] = [
        {
            "id": "T",
            "ref": "totals",
            "what": safe(m, 80),
            "baseline_period": safe(analysis["baseline"]["label"], 80),
            "current_period": safe(analysis["current"]["label"], 80),
            "baseline": fmt_number(t["baseline"], lang),
            "current": fmt_number(t["current"], lang),
            "change": _signed(t["change"], lang),
            "change_percent": fmt_pct(t["pct_change"], lang) if t["pct_change"] is not None else None,
            "comparison": basis_sentence(analysis, lang)["text"],
        }
    ]
    for i, s in enumerate(analysis["segments"][:FACT_SEGMENTS]):
        out.append(
            {
                "id": f"S{i + 1}",
                "ref": f"segment:{i}",
                "segment": safe(segment_label(s), 160),
                "baseline": fmt_number(s["baseline"], lang),
                "current": fmt_number(s["current"], lang),
                "change": _signed(s["change"], lang),
                "share_of_total_change": (
                    fmt_pct(s["share_of_change"], lang) if s["share_of_change"] is not None else None
                ),
                **(
                    {
                        "from_own_value": _signed(s["rate_effect"], lang),
                        "from_weight": _signed(s["mix_effect"], lang),
                    }
                    if "rate_effect" in s
                    else {}
                ),
            }
        )
    if analysis.get("pvm"):
        p = analysis["pvm"]
        out.append(
            {"id": "P", "ref": "totals", "what": "revenue bridge", **{k: _signed(p[k], lang) for k in PVM_PARTS}}
        )
    return out


# ---------------------------------------------------------------- template


def template_sentences(analysis: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    lang = norm_lang(lang)
    st = STRINGS[lang]
    t = analysis["totals"]
    m = safe(analysis["metric"]["label"], 80)
    b_label, c_label = safe(analysis["baseline"]["label"], 80), safe(analysis["current"]["label"], 80)
    out: list[dict[str, Any]] = []
    common = {
        "metric": m,
        "b_label": b_label,
        "c_label": c_label,
        "base": fmt_number(t["baseline"], lang),
        "cur": fmt_number(t["current"], lang),
        "change": fmt_number(t["change"], lang),
    }
    if t["change"] == 0:
        out.append({"text": st["flat"].format(**common), "refs": ["totals"]})
        out.append(basis_sentence(analysis, lang))
        return out
    direction = "up" if t["change"] > 0 else "down"
    if t["pct_change"] is None:
        key = f"{direction}_nopct"
        out.append({"text": st[key].format(**common), "refs": ["totals"]})
    else:
        out.append(
            {
                "text": st[direction].format(pct=fmt_pct(t["pct_change"], lang), **common),
                "refs": ["totals"],
            }
        )
    out.append(basis_sentence(analysis, lang))
    same = [
        (i, s)
        for i, s in enumerate(analysis["segments"])
        if (s["change"] > 0) == (t["change"] > 0)
    ][:3]
    for i, s in same:
        share = ""
        if s["share_of_change"] is not None:
            share = st["share"].format(share=fmt_pct(s["share_of_change"], lang))
        if s["kind"] == "new":
            key = "seg_new"
        elif s["kind"] == "gone":
            key = "seg_gone"
        else:
            key = "seg_up" if s["change"] > 0 else "seg_down"
        if "rate_effect" in s:
            share += st["rate_mix"].format(
                rate=_signed(s["rate_effect"], lang), mix=_signed(s["mix_effect"], lang)
            )
        out.append(
            {
                "text": st[key].format(
                    seg=safe(segment_label(s)),
                    change=fmt_number(s["change"], lang),
                    share=share,
                    b_label=b_label,
                ),
                "refs": [f"segment:{i}"],
            }
        )
    against = next(
        ((i, s) for i, s in enumerate(analysis["segments"]) if (s["change"] > 0) != (t["change"] > 0)),
        None,
    )
    if against is not None:
        i, s = against
        out.append(
            {
                "text": st["against"].format(
                    seg=safe(segment_label(s)), change=_signed(s["change"], lang)
                ),
                "refs": [f"segment:{i}"],
            }
        )
    for extra in (pvm_sentence(analysis, lang), seasonal_sentence(analysis, lang)):
        if extra:
            out.append(extra)
    if "few_rows" in analysis.get("warnings", []):
        out.append({"text": st["few_rows"], "refs": []})
    out.append({"text": st["caution"], "refs": []})
    return out[: MAX_SENTENCES + 5]


def template_narrative(analysis: dict[str, Any], lang: str) -> dict[str, Any]:
    return {"source": "template", "language": norm_lang(lang), "sentences": template_sentences(analysis, lang)}


# --------------------------------------------------------------------- LLM

SYSTEM = (
    "You write the short summary of a business metric for a busy owner who does not do data "
    "science. You receive FACTS that were already computed: one total (id T) and the segments "
    "that moved it most (ids S1, S2, ...), and sometimes a revenue bridge (id P). Write 3 to 5 plain "
    "sentences. Say what the change is compared with (the T fact says it) and, when a segment "
    "has from_own_value and from_weight, which of the two explains it.\n"
    "Rules: use only these facts; copy every number exactly as written in the facts (never "
    "round, convert, add or compute a new number); do not state or guess causes, only where "
    "the change happened; no advice that needs numbers you were not given; no links.\n"
    "Output suggested_config_json = {\"sentences\": [{\"text\": \"...\", \"refs\": [\"T\", \"S1\"]}]} "
    "where refs lists the fact ids each sentence relies on. Leave the other fields empty."
) + UNTRUSTED_INPUT_RULE

OUTPUT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["suggested_config_json", "suggested_action", "reasoning_summary", "risk_flags"],
    "properties": {
        "suggested_config_json": {
            "type": "object",
            "description": "{'sentences': [{'text': str, 'refs': [fact ids]}]}",
            "additionalProperties": True,
        },
        "suggested_action": {"type": "string", "description": "Leave empty."},
        "reasoning_summary": {"type": "string", "description": "Leave empty."},
        "risk_flags": {"type": "array", "items": {"type": "string"}},
    },
}

_NUM = re.compile(r"\d[\d.,]*")


def _digits(token: str) -> str:
    return re.sub(r"\D", "", token)


def allowed_numbers(fact_list: list[dict[str, Any]]) -> set[str]:
    allowed: set[str] = set()
    for f in fact_list:
        for v in f.values():
            if isinstance(v, str):
                allowed.update(_digits(tok) for tok in _NUM.findall(v))
    return {a for a in allowed if a}


def build_prompt(analysis: dict[str, Any], lang: str) -> tuple[str, str, list[dict[str, Any]]]:
    import json

    fl = facts(analysis, lang)
    return SYSTEM, json.dumps({"facts": fl}, ensure_ascii=False, indent=1), fl


def check_sentences(raw: Any, fact_list: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Validated sentences, or ``None`` when the answer cannot be trusted."""
    if not isinstance(raw, dict) or not isinstance(raw.get("sentences"), list):
        return None
    ids = {f["id"]: f["ref"] for f in fact_list}
    allowed = allowed_numbers(fact_list)
    out: list[dict[str, Any]] = []
    for item in raw["sentences"][:MAX_SENTENCES]:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            return None
        text, _ = plain_text(clean_text(item["text"], MAX_SENTENCE_CHARS))
        if not text:
            continue
        for tok in _NUM.findall(text):
            d = _digits(tok)
            if d and d not in allowed:
                return None
        refs_in = item.get("refs") if isinstance(item.get("refs"), list) else []
        refs = [ids[r] for r in refs_in if isinstance(r, str) and r in ids]
        out.append({"text": text, "refs": list(dict.fromkeys(refs))})
    return out or None


def llm_narrative(
    session: Any,
    *,
    analysis: dict[str, Any],
    lang: str,
    workspace_id: str,
    user_id: str,
) -> tuple[dict[str, Any], str | None]:
    """``(narrative, fallback_reason)``: the LLM text when valid, else the template.

    ``fallback_reason`` is ``None`` when the LLM text was used, else one of
    ``no_llm``, ``llm_failed``, ``numbers_unverified``.
    """
    from pycaret_server.llm.router import (
        ConsultationContext,
        ConsultationFailed,
        NoLLMConfigured,
        get_router,
    )

    lang = norm_lang(lang)
    system, user_msg, fl = build_prompt(analysis, lang)
    ctx = ConsultationContext(
        workspace_id=workspace_id,
        user_id=user_id,
        consultation_type="driver_summary",
        system=system,
        user=user_msg,
        output_schema=OUTPUT_SCHEMA,
        language=lang,
    )
    try:
        advice, _row = get_router().consult(session, ctx)
    except NoLLMConfigured:
        return template_narrative(analysis, lang), "no_llm"
    except (ConsultationFailed, RuntimeError):
        return template_narrative(analysis, lang), "llm_failed"
    sentences = check_sentences(advice.suggested_config_json if isinstance(advice, LLMAdvice) else None, fl)
    if sentences is None:
        return template_narrative(analysis, lang), "numbers_unverified"
    sentences.insert(0, basis_sentence(analysis, lang))
    for extra in (pvm_sentence(analysis, lang), seasonal_sentence(analysis, lang)):
        if extra:
            sentences.append(extra)
    sentences.append({"text": STRINGS[lang]["caution"], "refs": []})
    return {"source": "llm", "language": lang, "sentences": sentences}, None
