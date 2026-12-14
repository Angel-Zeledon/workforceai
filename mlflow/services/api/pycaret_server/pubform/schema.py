"""The form schema: built from a model's training data, edited by the editor, enforced on every answer.

``fields`` is a list of dicts, one per model input column::

    {key: "f0", column, kind: number|choice|yesno|date|text, label, help, hidden,
     default, baseline, options?, integer?, lo?, hi?}

``key`` is what the public page and the JSON route use (never the column name);
``baseline`` is the typical value the explanation compares with (never shown);
``default`` is what a hidden field sends. Only the categories of choice fields
and numeric bounds are derived from the data; no row ever reaches the schema.
"""

from __future__ import annotations

import math
import re
import unicodedata
from datetime import date
from typing import Any

MAX_OPTIONS = 50
TEXT_MAX = 100
LONGTEXT_MAX = 2000  # the text of a text classifier: a textarea, not a single line
LABEL_MAX = 80
HELP_MAX = 200
MIN_YEAR, MAX_YEAR = 1900, 2100
SAMPLE_ROWS = 50_000
MAX_CLASSES = 20
_DATE_LIKE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_TRUE = {"true", "yes", "si", "sí", "1", "on", "y", "s"}
_FALSE = {"false", "no", "0", "off", "n"}
_HUGE = 1e12

#: Codes of a bad answer; the page and the API translate them.
ERROR_CODES = (
    "required",
    "number",
    "integer",
    "range",
    "choice",
    "date",
    "too_long",
    "unknown",
)


def clean_text(value: Any, limit: int) -> str:
    """``value`` as a short single-line string without control or invisible characters."""
    out = []
    for ch in str(value):
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Cs", "Co", "Cn", "Zl", "Zp"):
            continue
        out.append(" " if cat in ("Cc", "Zs") else ch)
    return " ".join("".join(out).split())[:limit]


def humanize(column: str) -> str:
    text = clean_text(column.replace("_", " ").replace("-", " "), LABEL_MAX)
    return text[:1].upper() + text[1:] if text else column[:LABEL_MAX]


def _jsonable(v: Any) -> Any:
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
    except ImportError:  # pragma: no cover
        pass
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


# --------------------------------------------------------------------- build


def _kind_of(s: Any) -> str:
    import pandas as pd

    if pd.api.types.is_bool_dtype(s):
        return "yesno"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "date"
    if pd.api.types.is_numeric_dtype(s):
        return "number"
    nn = s.dropna()
    if nn.empty:
        return "text"
    if all(isinstance(v, bool) for v in nn.head(200)):
        return "yesno"
    sample = nn.astype(str).head(200)
    if sample.str.match(_DATE_LIKE).mean() > 0.9:
        try:
            pd.to_datetime(sample, errors="raise")
            return "date"
        except (ValueError, TypeError):
            pass
    return "choice"


def _field(index: int, column: str, s: Any, min_count: int, max_ratio: float) -> dict[str, Any]:
    import pandas as pd

    kind = _kind_of(s)
    nn = s.dropna()
    f: dict[str, Any] = {
        "key": f"f{index}",
        "column": column,
        "kind": kind,
        "label": humanize(column),
        "help": "",
        "hidden": False,
    }
    if kind == "number":
        vals = nn.astype(float)
        if vals.empty:
            vals = pd.Series([0.0])
        mn, mx = float(vals.min()), float(vals.max())
        span = (mx - mn) or max(abs(mx), 1.0)
        integer = bool(pd.api.types.is_integer_dtype(s))
        med = float(vals.median())
        f.update(
            integer=integer,
            # Wide on purpose: a tight range would let a visitor probe the training min and max.
            lo=max(mn - 1000 * span, -_HUGE),
            hi=min(mx + 1000 * span, _HUGE),
            baseline=int(round(med)) if integer else med,
        )
    elif kind == "yesno":
        f["baseline"] = bool(nn.astype(bool).mode().iloc[0]) if not nn.empty else False
    elif kind == "date":
        d = pd.to_datetime(nn, errors="coerce").dropna()
        if d.empty:
            base = "2000-01-01"
        else:
            base = d.sort_values().iloc[len(d) // 2].date().isoformat()
        f["baseline"] = base
    elif kind == "choice":
        counts = nn.value_counts()
        # Rare categories may identify one person, and a column of mostly distinct
        # values (names, ids) is not a list at all: both become free text.
        kept = counts[counts >= min_count]
        if len(counts) > MAX_OPTIONS or len(counts) / max(len(nn), 1) > max_ratio or kept.empty:
            kind = f["kind"] = "text"
        else:
            # Alphabetical, so the order does not reveal which category is most common.
            f["options"] = sorted((_jsonable(v) for v in kept.index), key=str)
            f["baseline"] = _jsonable(kept.index[0])
    if kind == "text":  # nothing from the data; a missing value is the typical one
        f["baseline"] = None
    f["default"] = f["baseline"]
    return f


def build_fields(
    df: Any, columns: list[str], *, min_count: int = 5, max_ratio: float = 0.5
) -> list[dict[str, Any]]:
    """One field per model input column, typed from the training frame."""
    if len(df) > SAMPLE_ROWS:
        df = df.sample(SAMPLE_ROWS, random_state=0)
    return [_field(i, c, df[c], min_count, max_ratio) for i, c in enumerate(columns)]


def longtext_field(column: str) -> dict[str, Any]:
    """The one field of a text classifier's form: free text, required, shown as a textarea."""
    return {
        "key": "f0",
        "column": column,
        "kind": "longtext",
        "label": humanize(column),
        "help": "",
        "hidden": False,
        "baseline": None,
        "default": None,
    }


def admin_view(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the editor sees: everything but the explanation baseline and the numeric bounds."""
    return [{k: v for k, v in f.items() if k not in ("baseline", "lo", "hi")} for f in fields]


def public_view(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What a stranger sees: the visible fields, their type, label, help and choices."""
    out = []
    for f in fields:
        if f.get("hidden"):
            continue
        item: dict[str, Any] = {
            "key": f["key"],
            "kind": f["kind"],
            "label": f["label"],
            "help": f.get("help") or "",
        }
        if f["kind"] == "choice":
            item["options"] = [str(o) for o in f["options"]]
        if f["kind"] == "number":
            item["integer"] = bool(f.get("integer"))
        out.append(item)
    return out


# ------------------------------------------------------------------ coercion


class FieldError(ValueError):
    """An answer that does not fit its field; ``code`` is one of :data:`ERROR_CODES`."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _blank(raw: Any) -> bool:
    return raw is None or (isinstance(raw, str) and not raw.strip())


def coerce(field: dict[str, Any], raw: Any) -> Any:
    """The python value the model gets for ``raw`` (a string from a page or a JSON value).

    Whatever the input (huge integers, odd types), the answer is a value or a
    ``FieldError``, never another exception.
    """
    try:
        return _coerce(field, raw)
    except FieldError:
        raise
    except OverflowError:
        raise FieldError("range") from None
    except (ValueError, TypeError, RecursionError, MemoryError):
        raise FieldError("number" if field["kind"] == "number" else "choice") from None


def _coerce(field: dict[str, Any], raw: Any) -> Any:
    kind = field["kind"]
    if isinstance(raw, int) and not isinstance(raw, bool) and abs(raw) > 10**15:
        raise FieldError("range")
    if kind == "number":
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            raise FieldError("number")
        if isinstance(raw, str):
            text = raw.strip().replace(" ", "")
            if len(text) > 40:
                raise FieldError("number")
            if "," in text and "." not in text and text.count(",") == 1:
                text = text.replace(",", ".")
            try:
                num = float(text)
            except ValueError:
                raise FieldError("number") from None
        else:
            num = float(raw)
        if not math.isfinite(num):
            raise FieldError("number")
        if num < field["lo"] or num > field["hi"]:
            raise FieldError("range")
        if field.get("integer"):
            if num != int(num):
                raise FieldError("integer")
            return int(num)
        return num
    if kind == "choice":
        if isinstance(raw, (dict, list)):
            raise FieldError("choice")
        by_text = {str(o): o for o in field["options"]}
        key = str(raw).strip()
        if key not in by_text:
            raise FieldError("choice")
        return by_text[key]
    if kind == "yesno":
        if isinstance(raw, bool):
            return raw
        key = str(raw).strip().lower()
        if key in _TRUE:
            return True
        if key in _FALSE:
            return False
        raise FieldError("choice")
    if kind == "date":
        if not isinstance(raw, str) or len(raw.strip()) != 10:
            raise FieldError("date")
        try:
            d = date.fromisoformat(raw.strip())
        except ValueError:
            raise FieldError("date") from None
        if not MIN_YEAR <= d.year <= MAX_YEAR:
            raise FieldError("date")
        return d.isoformat()
    if kind == "longtext":
        if not isinstance(raw, str) or len(raw) > LONGTEXT_MAX * 4:
            raise FieldError("too_long")
        text = clean_text(raw, LONGTEXT_MAX + 1)
        if len(text) > LONGTEXT_MAX:
            raise FieldError("too_long")
        return text
    # text
    if not isinstance(raw, str):
        raise FieldError("too_long")
    if len(raw) > TEXT_MAX * 4:
        raise FieldError("too_long")
    text = clean_text(raw, TEXT_MAX + 1)
    if len(text) > TEXT_MAX:
        raise FieldError("too_long")
    return text


def validate_input(
    fields: list[dict[str, Any]], values: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """``({column: value}, {key: error code})`` for one submitted form.

    Unknown keys and keys of hidden fields are errors (a stranger cannot
    override a fixed value); a hidden field always sends the editor's default.
    """
    by_key = {f["key"]: f for f in fields}
    errors: dict[str, str] = {}
    for k in values:
        f = by_key.get(k)
        if f is None or f.get("hidden"):
            errors[str(k)[:40]] = "unknown"
    row: dict[str, Any] = {}
    for f in fields:
        if f.get("hidden"):
            row[f["column"]] = f.get("default")
            continue
        raw = values.get(f["key"])
        if _blank(raw):
            if f["kind"] == "text":
                row[f["column"]] = None
            else:
                errors[f["key"]] = "required"
            continue
        try:
            row[f["column"]] = coerce(f, raw)
        except FieldError as exc:
            errors[f["key"]] = exc.code
    return row, errors


# ------------------------------------------------------------------ editing


def apply_edits(fields: list[dict[str, Any]], edits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The fields with the editor's label / help / hidden / default changes applied.

    Raises :class:`FieldError` (code ``unknown`` for a key that does not exist,
    the default's own code for one that does not fit) so the API can answer 422.
    """
    out = [dict(f) for f in fields]
    by_key = {f["key"]: f for f in out}
    for e in edits:
        f = by_key.get(e.get("key"))
        if f is None:
            raise FieldError("unknown")
        if e.get("label") is not None:
            f["label"] = clean_text(e["label"], LABEL_MAX) or humanize(f["column"])
        if e.get("help") is not None:
            f["help"] = clean_text(e["help"], HELP_MAX)
        if e.get("hidden") is not None:
            f["hidden"] = bool(e["hidden"])
        if "default" in e:
            d = e["default"]
            if _blank(d):
                if f["kind"] != "text":
                    raise FieldError("required")
                f["default"] = None
            else:
                f["default"] = coerce(f, d)
    return out


def check_hidden_defaults(fields: list[dict[str, Any]]) -> None:
    """A hidden field must carry a usable fixed value (text may be empty)."""
    for f in fields:
        if f.get("hidden") and f.get("default") is None and f["kind"] != "text":
            raise FieldError("required")
