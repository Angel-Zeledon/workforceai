"""Sensitivity classes of columns: suggestions by rules, plus an advisory LLM.

The classes, from the least to the most protected: ``public``, ``internal``, ``confidential``,
``pii`` (a person), ``phi`` (health), ``financial``, ``credential``. A suggestion is never applied
on its own: the person accepts it (and it is then stored with ``sensitivity_source`` ``rule`` or
``llm``), exactly like every other LLM output of the platform.

Rules read two things only, both already stored: the column names (English and Spanish words) and
the few sample rows the dataset version kept at ingest. Nothing is read from the source here, and
the LLM gets column names and types, never a cell value.
"""

from __future__ import annotations

import re
from typing import Any

CLASSES: tuple[str, ...] = ("public", "internal", "confidential", "pii", "phi", "financial", "credential")
RANK = {c: i for i, c in enumerate(CLASSES)}
#: Classes a rule or the LLM may propose (a person alone decides ``public`` / ``internal``).
SUGGESTED = ("confidential", "pii", "phi", "financial", "credential")


def _rx(*words: str) -> re.Pattern[str]:
    return re.compile(r"(?:^|[^a-z0-9])(?:" + "|".join(words) + r")(?:$|[^a-z0-9])", re.IGNORECASE)


#: ``(class, rule id, pattern on the column name with separators normalised to ``_``)``.
NAME_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("credential", "password", _rx("password", "passwd", "pwd", "contrase[nñ]a", "secret", "api_?key", "token", "private_?key")),
    ("financial", "card", _rx("card_?(?:number|no|num)?", "credit_?card", "tarjeta", "cvv", "cvc", "pan", "iban", "swift", "bic")),
    ("financial", "money", _rx("salary", "salario", "sueldo", "income", "ingreso", "account_?(?:number|no|num)", "cuenta", "routing")),
    ("phi", "health", _rx("diagnos\\w*", "diagn[oó]stico", "icd\\d*", "medication", "medicamento", "patient\\w*", "paciente", "blood\\w*", "salud", "health\\w*", "allerg\\w*", "prescription", "receta")),
    ("pii", "email", _rx("e_?mail", "correo", "mail")),
    ("pii", "phone", _rx("phone", "tel", "telefono", "tel[eé]fono", "celular", "mobile", "movil", "m[oó]vil", "fax")),
    ("pii", "national_id", _rx("ssn", "dni", "curp", "rfc", "nif", "nie", "passport", "pasaporte", "national_?id", "tax_?id", "cedula", "c[eé]dula")),
    ("pii", "person_name", _rx("first_?name", "last_?name", "full_?name", "sur_?name", "customer_?name", "nombre", "apellido\\w*", "given_?name", "family_?name")),
    ("pii", "birth", _rx("birth\\w*", "dob", "nacimiento", "born")),
    ("pii", "address", _rx("address", "direcci[oó]n", "street", "calle", "zip\\w*", "postal\\w*", "cp", "colonia")),
    ("pii", "location", _rx("latitude", "longitude", "lat", "lon", "lng", "geoloc\\w*", "ip_?(?:address|addr)?")),
    ("pii", "gender", _rx("gender", "sex", "genero", "g[eé]nero", "sexo", "race", "ethnic\\w*", "religion", "religi[oó]n")),
)

VALUE_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("pii", "email", re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")),
    ("pii", "phone", re.compile(r"^\+?[\d\s().-]{9,18}$")),
    ("pii", "national_id", re.compile(r"^\d{3}-\d{2}-\d{4}$")),
    ("financial", "iban", re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")),
)


def _luhn(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        flip = not flip
    return total % 10 == 0


def _norm(name: str) -> str:
    return re.sub(r"[\s\-./]+", "_", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(name))).lower()


def _card(value: str) -> bool:
    digits = re.sub(r"[\s-]", "", value)
    return digits.isdigit() and 13 <= len(digits) <= 19 and _luhn(digits)


def suggest(columns: list[dict[str, Any]], sample_rows: list[Any] | None = None) -> list[dict[str, Any]]:
    """Rule suggestions: ``[{column, sensitivity, source: "rule", rule, basis: "name"|"value"}]``.

    ``columns`` is ``[{name, dtype}]``; ``sample_rows`` the stored sample (list of dicts or lists).
    A column gets at most one suggestion, the most protected class its name or values match.
    """
    names = [str(c["name"]) for c in columns if c.get("name") is not None]
    out: dict[str, dict[str, Any]] = {}

    def offer(col: str, klass: str, rule: str, basis: str) -> None:
        cur = out.get(col)
        if cur is None or RANK[klass] > RANK[cur["sensitivity"]]:
            out[col] = {"column": col, "sensitivity": klass, "source": "rule", "rule": rule, "basis": basis}

    for col in names:
        norm = _norm(col)
        for klass, rule, rx in NAME_RULES:
            if rx.search(norm):
                offer(col, klass, rule, "name")
    for col, values in _values_by_column(names, sample_rows).items():
        strs = [v for v in values if isinstance(v, str) and v.strip()]
        if len(strs) < 2:
            continue
        for klass, rule, rx in VALUE_RULES:
            if all(rx.match(v.strip()) for v in strs):
                offer(col, klass, rule, "value")
        if all(_card(v) for v in strs):
            offer(col, "financial", "card", "value")
    return [out[n] for n in names if n in out]


def _values_by_column(names: list[str], rows: list[Any] | None) -> dict[str, list[Any]]:
    vals: dict[str, list[Any]] = {n: [] for n in names}
    for row in (rows or [])[:50]:
        if isinstance(row, dict):
            for n in names:
                if n in row:
                    vals[n].append(row[n])
        elif isinstance(row, (list, tuple)):
            for i, n in enumerate(names[: len(row)]):
                vals[n].append(row[i])
    return vals


def top_class(classes: list[str | None]) -> str | None:
    """The most protected class among ``classes`` (``None`` when none is set)."""
    known = [c for c in classes if c in RANK]
    return max(known, key=lambda c: RANK[c]) if known else None


# ------------------------------------------------------------------ advisory LLM

SYSTEM = (
    "You classify the sensitivity of dataset columns for a data catalog. Use only the column names "
    "and types given; never invent columns. Classes: confidential (business secret), pii (identifies "
    "a person), phi (health), financial (money, cards, accounts), credential (passwords, keys, "
    "tokens). Suggest a class only when the name makes it likely; skip the rest. Return ONLY the "
    "structured JSON of the output schema."
)
OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["suggested_config_json", "suggested_action", "reasoning_summary", "risk_flags"],
    "properties": {
        "suggested_config_json": {
            "type": "object",
            "description": "{columns: [{name, sensitivity, reason}]} with sensitivity one of " + ", ".join(SUGGESTED) + ".",
            "additionalProperties": True,
        },
        "suggested_action": {"type": "string"},
        "reasoning_summary": {"type": "string"},
        "risk_flags": {"type": "array", "items": {"type": "string"}},
    },
}


def llm_prompt(dataset_name: str, columns: list[dict[str, Any]]) -> str:
    from pycaret_server.llm.prompt_safety import MAX_COLUMNS, MAX_NAME_CHARS, UNTRUSTED_INPUT_RULE, clean_text

    lines = [
        f"- {clean_text(str(c['name']), MAX_NAME_CHARS)} ({clean_text(str(c.get('dtype') or 'unknown'), 24)})"
        for c in columns[:MAX_COLUMNS]
    ]
    return (
        f"Dataset: {clean_text(dataset_name, MAX_NAME_CHARS)}\nColumns:\n" + "\n".join(lines) + "\n\n" + UNTRUSTED_INPUT_RULE
    )


def clean_llm(advice: Any, columns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Only real columns and known classes survive; everything else the model said is dropped."""
    known = {str(c["name"]) for c in columns}
    raw = (getattr(advice, "suggested_config_json", None) or {}).get("columns") or []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        name, klass = str(item.get("name", "")), str(item.get("sensitivity", "")).lower()
        if name in known and klass in SUGGESTED and name not in seen:
            seen.add(name)
            out.append(
                {"column": name, "sensitivity": klass, "source": "llm", "rule": None, "basis": "llm",
                 "reason": str(item.get("reason", ""))[:240]}
            )
    return out
