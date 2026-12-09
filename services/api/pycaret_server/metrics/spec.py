"""Validation of a metric definition's content, and its plain-language description.

``normalise_spec`` returns the canonical dict stored in ``metric_versions.spec``
or raises :class:`MetricError`. No text of a definition is ever evaluated: the
formula goes through ``expr`` (own parser), filters through the Ask-your-data
filter grammar, everything else is a fixed vocabulary.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from pycaret_server.ask_data import dsl
from pycaret_server.ask_data.dsl import Column
from pycaret_server.llm.prompt_safety import clean_text
from pycaret_server.metrics import expr

AGGREGATIONS = ("sum", "count", "count_distinct", "avg", "ratio")
UNITS = ("money", "count", "percent", "other")
MAX_NAME = 80
MAX_SYNONYMS = 10
MAX_SYNONYM_CHARS = 40
MAX_DESCRIPTION = 400
MAX_FILTERS = dsl.MAX_FILTERS
_KEYS = {
    "name", "synonyms", "description", "aggregation", "expression", "column", "numerator",
    "denominator", "filters", "time_column", "unit", "currency",
}
_SLUG = re.compile(r"[a-z0-9][a-z0-9_]{0,47}")


class MetricError(ValueError):
    """``kind``: invalid | formula | column_unknown | column_not_numeric | component."""

    def __init__(self, kind: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.params = params


def fold(text: str) -> str:
    """Lower-case, accent-free, single-spaced (for matching words)."""
    nfd = unicodedata.normalize("NFD", text.lower())
    plain = "".join(c for c in nfd if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def slugify(name: str) -> str:
    s = fold(name).replace(" ", "_")[:48].strip("_")
    return s if _SLUG.fullmatch(s or "x") and s else "metric"


def _invalid(field: str, why: str = "") -> MetricError:
    return MetricError("invalid", f"{field}: {why}".strip(": "), field=field)


def _text(v: Any, field: str, limit: int, required: bool = False) -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise _invalid(field, "required")
        return None
    if not isinstance(v, str):
        raise _invalid(field, "must be text")
    out = clean_text(v, limit)
    if required and not out:
        raise _invalid(field, "required")
    return out or None


def _synonyms(raw: Any) -> dict[str, list[str]]:
    if raw is None:
        return {"en": [], "es": []}
    if not isinstance(raw, dict) or set(raw) - {"en", "es"}:
        raise _invalid("synonyms", "use {en: [...], es: [...]}")
    out: dict[str, list[str]] = {}
    for lang in ("en", "es"):
        items = raw.get(lang) or []
        if not isinstance(items, list) or len(items) > MAX_SYNONYMS:
            raise _invalid(f"synonyms.{lang}", f"at most {MAX_SYNONYMS} words")
        clean: list[str] = []
        for it in items:
            if not isinstance(it, str):
                raise _invalid(f"synonyms.{lang}", "words only")
            w = clean_text(it, MAX_SYNONYM_CHARS)
            if w and fold(w) and w.lower() not in [c.lower() for c in clean]:
                clean.append(w)
        out[lang] = clean
    return out


def _column(name: Any, field: str, cols: dict[str, Column], kind: str | None = None) -> str:
    if not isinstance(name, str) or not name:
        raise _invalid(field, "choose a column")
    c = cols.get(name)
    if c is None:
        raise MetricError("column_unknown", "unknown column", column=name[:60])
    if kind and c.kind != kind:
        if kind == "numeric":
            raise MetricError("column_not_numeric", "the column is not a number", column=name[:60])
        raise _invalid(field, f"must be a {kind} column")
    return c.name


def normalise_spec(
    raw: Any,
    columns: list[Column],
    *,
    components: dict[str, dict] | None = None,
    own_slug: str | None = None,
) -> dict[str, Any]:
    """Canonical spec. ``components`` maps slug -> spec of the other metrics of the source."""
    if not isinstance(raw, dict):
        raise _invalid("spec", "must be an object")
    extra = sorted(str(k) for k in raw if k not in _KEYS)
    if extra:
        raise _invalid(extra[0][:40], "unknown field")
    cols = {c.name: c for c in columns}
    kinds = {c.name: c.kind for c in columns}
    agg = raw.get("aggregation")
    if agg not in AGGREGATIONS:
        raise _invalid("aggregation", "sum, count, count_distinct, avg or ratio")
    out: dict[str, Any] = {
        "name": _text(raw.get("name"), "name", MAX_NAME, required=True),
        "synonyms": _synonyms(raw.get("synonyms")),
        "description": _text(raw.get("description"), "description", MAX_DESCRIPTION),
        "aggregation": agg,
        "expression": None,
        "column": None,
        "numerator": None,
        "denominator": None,
    }
    if agg in ("sum", "avg"):
        text = raw.get("expression")
        if not isinstance(text, str):
            raise _invalid("expression", "write the column or formula to add up")
        try:
            tree = expr.check(text, kinds)
        except expr.ExprError as exc:
            if exc.kind == "unknown_column":
                raise MetricError("column_unknown", "unknown column", **exc.params) from exc
            if exc.kind == "not_numeric":
                raise MetricError("column_not_numeric", "not a number", **exc.params) from exc
            raise MetricError("formula", str(exc), reason=exc.kind) from exc
        out["expression"] = expr.to_text(tree)
    elif agg == "count_distinct":
        out["column"] = _column(raw.get("column"), "column", cols)
    elif agg == "count":
        if raw.get("expression") or raw.get("column"):
            raise _invalid("expression", "a count of rows takes no column")
    else:  # ratio
        num, den = raw.get("numerator"), raw.get("denominator")
        for field, slug in (("numerator", num), ("denominator", den)):
            if not isinstance(slug, str) or slug == own_slug:
                raise MetricError("component", "pick another metric", field=field)
            comp = (components or {}).get(slug)
            if comp is None or comp["aggregation"] == "ratio":
                raise MetricError("component", "not a usable metric", field=field, slug=str(slug)[:48])
        if num == den:
            raise MetricError("component", "two different metrics are needed", field="denominator")
        out["numerator"], out["denominator"] = num, den
    filters = raw.get("filters") or []
    if agg == "ratio" and filters:
        raise _invalid("filters", "a ratio takes its filters from the two metrics")
    if not isinstance(filters, list) or len(filters) > MAX_FILTERS:
        raise _invalid("filters", f"at most {MAX_FILTERS}")
    try:
        out["filters"] = [dsl._filter(f, f"filters[{i}]", cols) for i, f in enumerate(filters)]
    except dsl.PlanError as exc:
        if exc.kind == "unknown_column":
            raise MetricError("column_unknown", "unknown column", column=str(exc.params.get("column", ""))) from exc
        raise MetricError("invalid", str(exc), field=str(exc.params.get("path", "filters"))[:60]) from exc
    tc = raw.get("time_column")
    out["time_column"] = _column(tc, "time_column", cols, "datetime") if tc else None
    unit = raw.get("unit") or "other"
    if unit not in UNITS:
        raise _invalid("unit", "money, count, percent or other")
    out["unit"] = unit
    cur = raw.get("currency")
    if cur is not None and cur != "":
        if not isinstance(cur, str) or not re.fullmatch(r"[A-Za-z]{3}|[^\w\s]{1,3}", cur.strip()):
            raise _invalid("currency", "a 3-letter code such as EUR")
        cur = cur.strip().upper() if cur.strip().isalpha() else cur.strip()
    out["currency"] = cur or None
    if unit != "money" and out["currency"]:
        raise _invalid("currency", "only for money")
    return out


def merge(old: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """The previous spec with the patch's keys applied (keys sent as null are cleared)."""
    return {**{k: v for k, v in old.items()}, **patch}


def describe(spec: dict[str, Any], names: dict[str, str] | None = None, lang: str = "en") -> str:
    """One plain sentence: what is counted and what is left out."""
    es = lang == "es"
    agg = spec["aggregation"]
    if agg == "ratio":
        n = (names or {}).get(spec["numerator"], spec["numerator"])
        d = (names or {}).get(spec["denominator"], spec["denominator"])
        base = f"{n} / {d}"
    elif agg == "count":
        base = "número de filas" if es else "number of rows"
    elif agg == "count_distinct":
        base = (f"valores distintos de {spec['column']}" if es else f"distinct values of {spec['column']}")
    elif agg == "avg":
        base = (f"media de {spec['expression']}" if es else f"average of {spec['expression']}")
    else:
        base = (f"suma de {spec['expression']}" if es else f"sum of {spec['expression']}")
    if spec["filters"]:
        parts = []
        for f in spec["filters"]:
            col = f"{f['part']} of {f['column']}" if f.get("part") else f["column"]
            v = f.get("value")
            if isinstance(v, list):
                v = ", ".join(str(x) for x in v)
            parts.append(f"{col} {f['op']} {v}".rstrip() if v is not None else f"{col} {f['op']}")
        base += (" donde " if es else " where ") + (" y " if es else " and ").join(parts)
    return base
