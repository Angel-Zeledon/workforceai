"""The data doctor's rules: pure functions of a DataFrame and a target.

Every rule reuses what the product already computes (leakage scores, class
balance, number-in-text parsing, ID detection, kind inference) instead of
deriving a second opinion; this module adds the plain-words findings, their
severities and the fixes that map onto existing pipeline settings. No LLM,
no randomness beyond a seeded row sample.

Severities
    ``blocker``  the result would be meaningless or training refused
    ``warning``  it trains, but the score will probably mislead
    ``info``     worth knowing; often handled automatically

Caps (all reported in the output so a client can say "checked on a sample")
    ``MAX_ROWS`` rows (seeded, stratified by a discrete target)
    ``MAX_COLUMNS`` columns (the target and the first ones by position)
    ``TIME_BUDGET_SECONDS`` between checks; the rest are listed in ``skipped``
"""

from __future__ import annotations

import hashlib
import math
import re
import time
import warnings as _warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.api import profile_signals as sig

#: Bump when a rule changes: part of the cache key.
DOCTOR_VERSION = 1
MAX_ROWS = 100_000
MAX_COLUMNS = 200
TIME_BUDGET_SECONDS = 2.5
SAMPLE_SEED = 0

SUPERVISED = ("classification", "regression")
TASKS = (*SUPERVISED, "time_series", "clustering", "anomaly")

# Thresholds (named so the rules read as policy).
LEAK_CERTAIN = 0.95
LEAK_SUSPECT = sig.LEAKAGE_SUSPICIOUS_THRESHOLD  # 0.80
NAME_DERIVED_MIN = 0.5
AFTER_OUTCOME_CERTAIN = 0.9
AFTER_OUTCOME_SUSPECT = 0.6
AFTER_OUTCOME_MIN_ROWS = 50
MIN_ROWS_BLOCK = 10
FEW_ROWS = 50
MANY_NULLS = 0.5
DROP_NULLS = 0.8
SOME_NULLS = 0.05
NEAR_CONSTANT = 0.995
ID_UNIQUE_SHARE = 0.98
HIGH_CARDINALITY = 50
DATES_MIN_SHARE = 0.9
DATES_HALF_SHARE = 0.5
IMBALANCE_INFO = sig.IMBALANCE_WARN_RATIO  # 3
IMBALANCE_WARN = sig.IMBALANCE_SEVERE_RATIO  # 10
RARE_CLASS_ROWS = 10
DUP_INFO = 0.01
DUP_WARN = 0.10
DRIFT_SHARE = 0.15
DRIFT_SD = 0.5
MAX_LISTED = 50

#: Classifiers that take ``class_weight`` (ids of the model catalogue).
CLASS_WEIGHT_MODELS = ("lr", "svm", "rf", "et", "dt")

_AFTER_NAME = re.compile(
    r"(cancel|churn|clos(ed|ure|e_)|resolv|refund|return|terminat|expir|settle|complet|"
    r"deliver|payment|paid|discharge|outcome|result|decision|approv|default|convert|"
    r"(^|_)end(ed)?($|_)|finish|win|lost)",
    re.I,
)
_ID_NAME = re.compile(r"(^|[_\s-])(id|uuid|guid)$|^id($|[_\s-])", re.I)


@dataclass
class Finding:
    """One thing wrong (or worth knowing), with the fixes that apply to it."""

    code: str
    severity: str
    columns: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    message: str = ""
    why: str = ""
    fixes: list[dict[str, Any]] = field(default_factory=list)

    @property
    def key(self) -> str:
        """Stable identity of the finding (what a dismissal refers to)."""
        if not self.columns:
            return self.code
        joined = ",".join(sorted(self.columns))
        if len(joined) > 120:
            joined = hashlib.sha1(joined.encode()).hexdigest()[:16]  # noqa: S324
        return f"{self.code}:{joined}"

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "code": self.code,
            "severity": self.severity,
            "columns": self.columns[:MAX_LISTED],
            "columns_total": len(self.columns),
            "params": self.params,
            "message": self.message,
            "why": self.why,
            "fixes": self.fixes,
        }


# ------------------------------------------------------------------ context


@dataclass
class _Ctx:
    df: pd.DataFrame  # sampled, column-capped
    target: str | None
    task: str | None
    facts: dict[str, dict[str, Any]]
    n_total: int
    target_counts: pd.Series | None  # class counts on the whole table
    target_nulls_pct: float
    scores: list[dict[str, Any]] | None = None

    @property
    def features(self) -> list[str]:
        return [c for c in self.facts if c != self.target]

    def scale(self, pct: float) -> int:
        """Rows a share of the sample stands for in the whole table."""
        return int(round(pct * self.n_total))


def _fix(action: str, **params: Any) -> dict[str, Any]:
    return {"action": action, "params": params}


def _names(cols: list[str], limit: int = 3) -> str:
    shown = ", ".join(f"'{c}'" for c in cols[:limit])
    return shown + (f" and {len(cols) - limit} more" if len(cols) > limit else "")


def _one_or_many(cols: list[str], one: str, many: str) -> str:
    return (one if len(cols) == 1 else many).format(cols=_names(cols), n=len(cols))


def _facts(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """Per-column facts (same vocabulary and rules as the dataset profile)."""
    from pycaret.steps.dtypes import infer_kind

    n = int(df.shape[0])
    out: dict[str, dict[str, Any]] = {}
    for col in df.columns:
        s = df[col]
        missing = int(s.isna().sum())
        non_null = max(0, n - missing)
        try:
            unique = int(s.nunique(dropna=True))
        except TypeError:  # unhashable values (lists, dicts)
            unique = non_null
            s = s.astype(str)
        if pd.api.types.is_bool_dtype(s):
            kind = "boolean"
        elif pd.api.types.is_datetime64_any_dtype(s):
            kind = "datetime"
        elif pd.api.types.is_numeric_dtype(s):
            kind = "numeric"
        else:
            kind = infer_kind(s)
            if kind not in ("datetime", "text", "boolean"):
                kind = "categorical"
        integer_valued = False
        if kind == "numeric" and non_null:
            clean = s.dropna()
            try:
                integer_valued = bool(
                    pd.api.types.is_integer_dtype(s)
                    or (np.isfinite(clean).all() and (clean % 1 == 0).all())
                )
            except Exception:  # noqa: BLE001
                integer_valued = False
        out[str(col)] = {
            "name": str(col),
            "kind": kind,
            "is_text_dtype": not (
                pd.api.types.is_numeric_dtype(s)
                or pd.api.types.is_bool_dtype(s)
                or pd.api.types.is_datetime64_any_dtype(s)
            ),
            "missing": missing,
            "missing_pct": missing / max(1, n),
            "non_null": non_null,
            "unique": unique,
            "cardinality_pct": (unique / non_null) if non_null else 0.0,
            "is_constant": unique <= 1,
            "integer_valued": integer_valued,
            "is_id_like": bool(
                n > 1
                and unique == n
                and (kind in ("categorical", "text") or (kind == "numeric" and integer_valued))
            ),
        }
    return out


# ------------------------------------------------------------ target checks


def _check_rows(ctx: _Ctx) -> list[Finding]:
    n = ctx.n_total
    if n < MIN_ROWS_BLOCK:
        return [
            Finding(
                "too_few_rows",
                "blocker",
                params={"rows": n, "minimum": MIN_ROWS_BLOCK},
                message=f"The data has only {n} rows; at least {MIN_ROWS_BLOCK} are needed.",
                why="With so few rows a model cannot learn anything that holds on new data, "
                "and validation cannot even split the rows.",
            )
        ]
    if n < FEW_ROWS:
        return [
            Finding(
                "too_few_rows",
                "warning",
                params={"rows": n, "minimum": FEW_ROWS},
                message=f"The data has only {n} rows; scores will be a rough guess.",
                why="With a few dozen rows the score changes a lot from one split to the next, "
                "so a good-looking result may be luck.",
            )
        ]
    return []


def _check_target(ctx: _Ctx) -> list[Finding]:
    t = ctx.target
    if not t or ctx.task not in SUPERVISED:
        return []
    out: list[Finding] = []
    pct = ctx.target_nulls_pct
    if pct > 0:
        severe = pct >= 0.5
        out.append(
            Finding(
                "target_missing_values",
                "blocker" if severe else "warning",
                [t],
                {"pct": round(pct * 100, 1), "rows": ctx.scale(pct)},
                f"{pct * 100:.1f}% of the rows have no value in '{t}', the column to predict.",
                "Rows without an answer cannot teach the model. They are left out when "
                "training, so the model learns from fewer rows than the file has.",
            )
        )
    counts = ctx.target_counts
    if counts is not None and len(counts) == 1:
        out.append(
            Finding(
                "target_constant",
                "blocker",
                [t],
                {"value": str(counts.index[0])},
                f"'{t}' has a single value ({counts.index[0]}); there is nothing to predict.",
                "A model needs at least two different answers in the data to learn the difference.",
            )
        )
    return out


def _check_classes(ctx: _Ctx) -> list[Finding]:
    counts = ctx.target_counts
    if ctx.task != "classification" or counts is None or len(counts) < 2 or not ctx.target:
        return []
    t = ctx.target
    out: list[Finding] = []
    single = [str(k) for k, v in counts.items() if v < sig.MIN_CLASS_ROWS]
    if single:
        keepable = len(counts) - len(single) >= 2
        out.append(
            Finding(
                "rare_class",
                "blocker",
                [t],
                {"classes": single[:5], "count": len(single)},
                f"{_names(single)} appear{'s' if len(single) == 1 else ''} in a single row of '{t}'.",
                "A class with one row cannot be in both the training part and the check part, "
                "so validation fails or silently ignores it.",
                [_fix("drop_rare_classes", classes=single[:5], rows=len(single))] if keepable else [],
            )
        )
    smallest = int(counts.min())
    few = [str(k) for k, v in counts.items() if sig.MIN_CLASS_ROWS <= v < RARE_CLASS_ROWS]
    if few and smallest >= sig.MIN_CLASS_ROWS:
        out.append(
            Finding(
                "few_rows_per_class",
                "warning",
                [t],
                {"classes": few[:5], "count": len(few), "smallest": smallest},
                f"{_names(few)} {'has' if len(few) == 1 else 'have'} fewer than "
                f"{RARE_CLASS_ROWS} rows in '{t}'.",
                "Validation cuts the data into parts; with so few rows a class can be missing "
                "from a part and its score becomes unreliable. Fewer parts (folds) helps.",
                [_fix("set_folds", fold=max(2, min(10, smallest)))] if smallest < 10 else [],
            )
        )
    ratio = float(counts.iloc[0]) / max(1, int(counts.iloc[-1]))
    if ratio >= IMBALANCE_INFO and smallest >= sig.MIN_CLASS_ROWS:
        top = float(counts.iloc[0]) / max(1, int(counts.sum()))
        out.append(
            Finding(
                "class_imbalance",
                "warning" if ratio >= IMBALANCE_WARN else "info",
                [t],
                {
                    "ratio": round(ratio, 1),
                    "majority": str(counts.index[0]),
                    "minority": str(counts.index[-1]),
                    "majority_pct": round(top * 100, 1),
                },
                f"'{t}' is unbalanced: '{counts.index[0]}' is {ratio:.1f} times more common "
                f"than '{counts.index[-1]}'.",
                f"A model that always answers '{counts.index[0]}' is right {top * 100:.0f}% of "
                "the time, so plain accuracy looks great while the rare answer is missed. "
                "Balancing the classes makes the model pay attention to the rare one.",
                [_fix("set_class_weight", value="balanced", models=list(CLASS_WEIGHT_MODELS))],
            )
        )
    return out


# ---------------------------------------------------------- column hygiene


def _check_columns(ctx: _Ctx) -> list[Finding]:
    f = ctx.facts
    out: list[Finding] = []
    feats = ctx.features

    ids = [
        c
        for c in feats
        if f[c]["is_id_like"]
        or (
            f[c]["kind"] in ("categorical", "text", "numeric")
            and f[c]["non_null"] >= 20
            and f[c]["cardinality_pct"] >= ID_UNIQUE_SHARE
            and _ID_NAME.search(c)
            and f[c]["kind"] != "datetime"
        )
        or _looks_sequential(ctx.df[c], f[c])
    ]
    if ids:
        out.append(
            Finding(
                "id_like",
                "warning",
                ids,
                {},
                _one_or_many(
                    ids,
                    "{cols} has a different value on every row; it looks like an ID.",
                    "{cols} have a different value on every row; they look like IDs.",
                ),
                "An ID only numbers the rows. The model can memorise it, which makes training "
                "look perfect and then fails on new rows. Leaving it out costs nothing.",
                [_fix("drop_columns", columns=ids)],
            )
        )

    constant = [c for c in feats if f[c]["is_constant"]]
    if constant:
        out.append(
            Finding(
                "constant_column",
                "warning",
                constant,
                {},
                _one_or_many(
                    constant,
                    "{cols} has the same value on every row.",
                    "{cols} have the same value on every row.",
                ),
                "A column that never changes cannot tell one row from another, so it only adds noise.",
                [_fix("drop_columns", columns=constant)],
            )
        )
    near = []
    for c in feats:
        if f[c]["is_constant"] or f[c]["non_null"] < 20:
            continue
        top = ctx.df[c].value_counts(normalize=True, dropna=True)
        if len(top) and float(top.iloc[0]) >= NEAR_CONSTANT:
            near.append(c)
    if near:
        out.append(
            Finding(
                "near_constant",
                "info",
                near,
                {},
                _one_or_many(
                    near,
                    "{cols} is almost always the same value.",
                    "{cols} are almost always the same value.",
                ),
                "A column with almost no variety rarely helps a model, and the few different "
                "rows can make it fit noise.",
                [_fix("drop_columns", columns=near)],
            )
        )

    many = [c for c in feats if f[c]["missing_pct"] >= MANY_NULLS]
    if many:
        worst = max(f[c]["missing_pct"] for c in many)
        dropc = [c for c in many if f[c]["missing_pct"] >= DROP_NULLS]
        out.append(
            Finding(
                "many_nulls",
                "warning",
                many,
                {"worst_pct": round(worst * 100, 1), "pcts": {c: round(f[c]["missing_pct"] * 100, 1) for c in many[:10]}},
                _one_or_many(
                    many,
                    "{cols} is empty in half of the rows or more.",
                    "{cols} are empty in half of the rows or more.",
                ),
                "When most of a column is empty, what fills the gaps is a guess. The model "
                "learns from the guess, not from your data.",
                [_fix("drop_columns", columns=dropc)] if dropc else [],
            )
        )
    some = [
        c
        for c in feats
        if SOME_NULLS <= f[c]["missing_pct"] < MANY_NULLS and f[c]["kind"] in ("numeric", "categorical", "boolean")
    ]
    if some:
        num = [c for c in some if f[c]["kind"] == "numeric"]
        cat = [c for c in some if f[c]["kind"] != "numeric"]
        fixes = []
        if num:
            fixes.append(_fix("add_step", type="imputation", columns=num, step_params={"strategy": "median"}))
        if cat:
            fixes.append(_fix("add_step", type="imputation", columns=cat, step_params={"strategy": "most_frequent"}))
        out.append(
            Finding(
                "some_nulls",
                "info",
                some,
                {"pcts": {c: round(f[c]["missing_pct"] * 100, 1) for c in some[:10]}},
                _one_or_many(
                    some,
                    "{cols} has empty cells.",
                    "{cols} have empty cells.",
                ),
                "Models cannot use an empty cell. If you do nothing, numbers are filled with the "
                "middle value and the rest with the most common one; a fill step lets you choose.",
                fixes,
            )
        )

    dup_cols = [g for g in sig.duplicate_column_groups(ctx.df[feats]) if len(g) > 1] if len(feats) > 1 else []
    if dup_cols:
        extra = [c for g in dup_cols for c in g[1:]]
        out.append(
            Finding(
                "duplicate_columns",
                "info",
                extra,
                {"groups": dup_cols[:5]},
                _one_or_many(
                    extra,
                    "{cols} repeats another column exactly.",
                    "{cols} repeat other columns exactly.",
                ),
                "Two identical columns count the same fact twice, which skews some models.",
                [_fix("drop_columns", columns=extra)],
            )
        )
    return out


def _looks_sequential(s: pd.Series, info: dict[str, Any]) -> bool:
    """1, 2, 3, ... style row numbers (reuses the run check's rule)."""
    if info["kind"] != "numeric" or not info["integer_valued"] or info["non_null"] < 20:
        return False
    from pycaret_server.runs.run_preflight import _is_row_id

    try:
        return bool(_is_row_id(s))
    except Exception:  # noqa: BLE001
        return False


def _check_text_formats(ctx: _Ctx) -> list[Finding]:
    """Dates and numbers stored as text."""
    f = ctx.facts
    out: list[Finding] = []
    from pycaret_server.runs.number_text import parse_number_text

    as_text_dates: list[str] = []
    bad_dates: dict[str, list[str]] = {}
    mixed_dates: list[str] = []
    numbers: list[str] = []
    plain_numbers: list[str] = []
    for c in ctx.features:
        info = f[c]
        if not info["is_text_dtype"] or info["non_null"] == 0:
            continue
        s = ctx.df[c].dropna().head(2000)
        if info["kind"] == "datetime":
            as_text_dates.append(c)
            examples = _unparseable_dates(s)
            if examples:
                bad_dates[c] = examples
            if _mixed_day_month(s):
                mixed_dates.append(c)
            continue
        if info["kind"] == "boolean":
            continue
        # Some values read as dates, some do not: a date column with junk.
        if info["kind"] in ("categorical", "text"):
            bad = _mostly_dates_with_junk(s)
            if bad:
                bad_dates[c] = bad
                continue
        parsed = parse_number_text(s)
        if parsed is not None:
            numbers.append(c)
            if _plain_float(s):
                plain_numbers.append(c)
    if as_text_dates:
        out.append(
            Finding(
                "dates_as_text",
                "info",
                as_text_dates,
                {},
                _one_or_many(
                    as_text_dates,
                    "{cols} holds dates written as text.",
                    "{cols} hold dates written as text.",
                ),
                "Text dates are split into year, month and day for you, but you may want only "
                "some of those parts (for example the weekday). A date step lets you choose.",
                [_fix("add_step", type="date_extraction", columns=as_text_dates, step_params={})],
            )
        )
    if bad_dates:
        cols = list(bad_dates)
        out.append(
            Finding(
                "bad_dates",
                "warning",
                cols,
                {"examples": {c: bad_dates[c][:3] for c in cols[:5]}},
                _one_or_many(
                    cols,
                    "{cols} looks like dates but some values cannot be read as one"
                    + _example(bad_dates[cols[0]]) + ".",
                    "{cols} look like dates but some values cannot be read as one.",
                ),
                "A date that cannot be read becomes an empty value. If many are lost, the "
                "model loses the time information; fix them in the file.",
            )
        )
    if mixed_dates:
        out.append(
            Finding(
                "mixed_date_formats",
                "warning",
                mixed_dates,
                {},
                _one_or_many(
                    mixed_dates,
                    "{cols} mixes day-first and month-first dates.",
                    "{cols} mix day-first and month-first dates.",
                ),
                "A date like 03/04/2020 is March 4 in one country and April 3 in another. Mixing "
                "both shifts dates by months without any error.",
            )
        )
    if numbers:
        out.append(
            Finding(
                "numbers_as_text",
                "warning",
                numbers,
                {"convertible": plain_numbers},
                _one_or_many(
                    numbers,
                    "{cols} holds numbers written as text.",
                    "{cols} hold numbers written as text.",
                ),
                "Numbers stored as text are treated as labels, so the model cannot tell that 20 "
                "is bigger than 3. Convert them to numbers"
                + ("." if plain_numbers else " (they contain symbols such as $ or commas; clean the file)."),
                [_fix("add_step", type="change_dtype", columns=plain_numbers, step_params={"dtype": "float"})]
                if plain_numbers
                else [],
            )
        )

    hc = [
        c
        for c in ctx.features
        if f[c]["kind"] == "categorical"
        and f[c]["unique"] > HIGH_CARDINALITY
        and f[c]["cardinality_pct"] < ID_UNIQUE_SHARE
        and not f[c]["is_id_like"]
    ]
    if hc:
        out.append(
            Finding(
                "high_cardinality",
                "info",
                hc,
                {"unique": {c: f[c]["unique"] for c in hc[:10]}},
                _one_or_many(
                    hc,
                    "{cols} has very many different values.",
                    "{cols} have very many different values.",
                ),
                "A category with hundreds of values gets too few rows per value to learn from, "
                "and spreading it into one column per value makes training slow.",
                [_fix("add_step", type="frequency_encoding", columns=hc, step_params={})],
            )
        )
    return out


def _example(items: list[str]) -> str:
    return f" (for example '{items[0]}')" if items else ""


def _plain_float(s: pd.Series) -> bool:
    try:
        s.astype(float)
        return True
    except (TypeError, ValueError):
        return False


def _unparseable_dates(s: pd.Series) -> list[str]:
    """Values of a mostly-date column that no date format reads."""
    with _warnings.catch_warnings():
        _warnings.simplefilter("ignore")
        parsed = pd.to_datetime(s.astype(str), errors="coerce", format="mixed")
    return [str(v) for v in s[parsed.isna()].drop_duplicates().head(5)]


def _mostly_dates_with_junk(s: pd.Series) -> list[str]:
    """Examples of unreadable values when 50-90% of a text column are dates."""
    text = s.astype(str).str.strip()
    plausible = text.str.contains(r"\d") & text.str.contains(r"[-/:.]")
    if plausible.mean() < DATES_HALF_SHARE or len(text) < 10:
        return []
    with _warnings.catch_warnings():
        _warnings.simplefilter("ignore")
        parsed = pd.to_datetime(text, errors="coerce", format="mixed")
    ok_share = float(parsed.notna().mean())
    if DATES_HALF_SHARE <= ok_share < DATES_MIN_SHARE:
        return [str(v) for v in text[parsed.isna()].drop_duplicates().head(5)]
    return []


_SLASH_DATE = re.compile(r"^\s*(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})")


def _mixed_day_month(s: pd.Series) -> bool:
    m = s.astype(str).str.extract(_SLASH_DATE).dropna()
    if len(m) < 10:
        return False
    first, second = m[0].astype(int), m[1].astype(int)
    return bool((first > 12).any() and (second > 12).any())


# ---------------------------------------------------------------- leakage


def _scores(ctx: _Ctx) -> list[dict[str, Any]]:
    if ctx.scores is None:
        cols = list(ctx.facts.values())
        scores, _warn, _meta = sig.leakage_signals_with_meta(ctx.df, cols, ctx.target)
        ctx.scores = scores
    return ctx.scores


def _check_leak(ctx: _Ctx) -> list[Finding]:
    t = ctx.target
    if not t or ctx.task not in SUPERVISED or len(ctx.df) < sig.LEAKAGE_MIN_ROWS:
        return []
    f = ctx.facts
    scores = _scores(ctx)
    strength = {s["column"]: s["strength"] for s in scores}
    certain = [c for c, v in strength.items() if v >= LEAK_CERTAIN]
    suspect = [c for c, v in strength.items() if LEAK_SUSPECT <= v < LEAK_CERTAIN]

    # A column that alone fixes the answer even when the score missed it.
    try:
        from pycaret_server.runs.result_checks import leak_suspects

        pool = [
            c
            for c in ctx.features
            if not f[c]["is_constant"] and not f[c]["is_id_like"] and f[c]["kind"] in ("numeric", "categorical", "boolean")
        ]
        head = ctx.df.head(20_000)
        determined = [c for c in leak_suspects(head[pool], head[t], ctx.task) if c not in certain] if pool else []
    except Exception:  # noqa: BLE001 - advice only
        determined = []
    certain += determined
    suspect = [c for c in suspect if c not in certain]

    out: list[Finding] = []
    if certain:
        out.append(
            Finding(
                "target_leak",
                "blocker",
                certain,
                {"target": t, "strengths": {c: strength.get(c, 1.0) for c in certain[:10]}},
                _one_or_many(
                    certain,
                    "{cols} gives away the answer in '" + t + "'.",
                    "{cols} give away the answer in '" + t + "'.",
                ),
                "A column that almost perfectly predicts the answer was probably made from it or "
                "recorded after it. The model will look perfect in testing and fail on new rows, "
                "where that column is not known yet.",
                [_fix("drop_columns", columns=certain)],
            )
        )
    if suspect:
        out.append(
            Finding(
                "target_leak_suspect",
                "warning",
                suspect,
                {"target": t, "strengths": {c: strength[c] for c in suspect[:10]}},
                _one_or_many(
                    suspect,
                    "{cols} is suspiciously close to '" + t + "'.",
                    "{cols} are suspiciously close to '" + t + "'.",
                ),
                "Real features are rarely this closely tied to the answer. Check that you will "
                "know this value before you need the prediction; if not, leave it out.",
                [_fix("drop_columns", columns=suspect)],
            )
        )
    flagged = set(certain) | set(suspect)
    tl = re.sub(r"[^a-z0-9]", "", t.lower())
    derived = [
        c
        for c in ctx.features
        if c not in flagged
        and len(tl) >= 3
        and tl in re.sub(r"[^a-z0-9]", "", c.lower())
        and strength.get(c, 0.0) >= NAME_DERIVED_MIN
    ]
    if derived:
        out.append(
            Finding(
                "target_name_derived",
                "warning",
                derived,
                {"target": t, "strengths": {c: strength[c] for c in derived[:10]}},
                _one_or_many(
                    derived,
                    "{cols} has '" + t + "' in its name and follows it closely; it may be made from it.",
                    "{cols} have '" + t + "' in their name and follow it closely; they may be made from it.",
                ),
                "A column built from the answer (a copy, a rescaled value, a yes/no version) "
                "teaches the model nothing new and is not available when you predict.",
                [_fix("drop_columns", columns=derived)],
            )
        )
    return out


def _check_after_outcome(ctx: _Ctx) -> list[Finding]:
    """Columns only filled in once the outcome is known (empty in step with the target)."""
    t = ctx.target
    if not t or ctx.task not in SUPERVISED or len(ctx.df) < AFTER_OUTCOME_MIN_ROWS:
        return []
    f = ctx.facts
    df = ctx.df
    bins = sig._bin_count(len(df))
    y = sig._discretise(df[t], bins)
    certain: list[str] = []
    suspect: list[str] = []
    dated: list[str] = []
    strengths: dict[str, float] = {}
    for c in ctx.features:
        info = f[c]
        name_hint = info["kind"] == "datetime" and bool(_AFTER_NAME.search(c))
        if (info["is_constant"] and info["missing_pct"] == 0) or info["non_null"] == 0:
            continue
        nmi = 0.0
        if 0.01 <= info["missing_pct"] <= 0.99:
            indicator = df[c].isna().map({True: "empty", False: "filled"})
            nmi = sig._normalised_mutual_information(indicator, y)
        strengths[c] = round(nmi, 3)
        if nmi >= AFTER_OUTCOME_CERTAIN or (name_hint and nmi >= AFTER_OUTCOME_SUSPECT):
            certain.append(c)
        elif nmi >= AFTER_OUTCOME_SUSPECT:
            suspect.append(c)
        elif name_hint:
            dated.append(c)
    out: list[Finding] = []
    why = (
        "If a column is only filled in once the outcome has happened (a cancellation date, a "
        "refund reason, a closing date), the model learns 'filled means yes'. In real use the "
        "value does not exist yet, so the predictions fail."
    )
    if certain:
        out.append(
            Finding(
                "after_outcome",
                "blocker",
                certain,
                {"target": t, "strengths": {c: strengths[c] for c in certain[:10]}},
                _one_or_many(
                    certain,
                    "{cols} is only filled in when '" + t + "' has already happened.",
                    "{cols} are only filled in when '" + t + "' has already happened.",
                ),
                why,
                [_fix("drop_columns", columns=certain)],
            )
        )
    if suspect:
        out.append(
            Finding(
                "after_outcome_suspect",
                "warning",
                suspect,
                {"target": t, "strengths": {c: strengths[c] for c in suspect[:10]}},
                _one_or_many(
                    suspect,
                    "{cols} is empty or filled in step with '" + t + "'; it may be recorded after the outcome.",
                    "{cols} are empty or filled in step with '" + t + "'; they may be recorded after the outcome.",
                ),
                why,
                [_fix("drop_columns", columns=suspect)],
            )
        )
    if dated:
        out.append(
            Finding(
                "date_after_outcome",
                "info",
                dated,
                {"target": t},
                _one_or_many(
                    dated,
                    "{cols} is a date whose name suggests it is recorded after the outcome.",
                    "{cols} are dates whose names suggest they are recorded after the outcome.",
                ),
                why,
                [_fix("drop_columns", columns=dated)],
            )
        )
    return out


# ------------------------------------------------------------ rows and time


def _check_duplicates(ctx: _Ctx) -> list[Finding]:
    if len(ctx.df) < 2:
        return []
    try:
        n = int(ctx.df.duplicated().sum())
    except TypeError:
        return []
    pct = n / len(ctx.df)
    if pct < DUP_INFO:
        return []
    return [
        Finding(
            "duplicate_rows",
            "warning" if pct >= DUP_WARN else "info",
            [],
            {"pct": round(pct * 100, 1), "rows": ctx.scale(pct)},
            f"{pct * 100:.1f}% of the rows (about {ctx.scale(pct):,}) are exact copies of another row.",
            "Copies can land on both sides of the training/test split, so the model is tested "
            "on rows it has already seen and its score looks better than it is.",
        )
    ]


def _date_columns(ctx: _Ctx) -> list[str]:
    cols = list(ctx.facts.values())
    return [c for c in sig.datetime_like_columns(ctx.df, cols) if c != ctx.target]


def _check_time(ctx: _Ctx) -> list[Finding]:
    t = ctx.target
    if not t or ctx.task not in SUPERVISED or len(ctx.df) < FEW_ROWS:
        return []
    dates = _date_columns(ctx)
    if not dates:
        return []
    f = ctx.facts
    col = min(dates, key=lambda c: f[c]["missing_pct"])
    with _warnings.catch_warnings():
        _warnings.simplefilter("ignore")
        when = pd.to_datetime(ctx.df[col], errors="coerce", format="mixed")
    ok = when.notna() & ctx.df[t].notna()
    if int(ok.sum()) < FEW_ROWS:
        return []
    d = pd.DataFrame({"when": when[ok], "y": ctx.df.loc[ok, t]})
    sorted_in_file = bool(d["when"].is_monotonic_increasing and d["when"].nunique() > 1)
    d = d.sort_values("when", kind="stable")
    half = len(d) // 2
    early, late = d["y"].iloc[:half], d["y"].iloc[half:]
    drift = False
    detail: dict[str, Any] = {"column": col}
    if ctx.task == "classification":
        a = early.value_counts(normalize=True)
        b = late.value_counts(normalize=True)
        gap = float((a.reindex(a.index.union(b.index), fill_value=0) - b.reindex(a.index.union(b.index), fill_value=0)).abs().max())
        drift = gap >= DRIFT_SHARE
        detail["shift"] = round(gap * 100, 1)
    else:
        try:
            ye, yl = early.astype(float), late.astype(float)
            sd = float(pd.concat([ye, yl]).std())
            shift = abs(float(yl.mean()) - float(ye.mean())) / sd if sd > 0 else 0.0
        except (TypeError, ValueError):
            shift = 0.0
        drift = shift >= DRIFT_SD
        detail["shift"] = round(shift, 2)
    why = (
        "By default the check mixes old and new rows, so the model is tested on days that sit "
        "between days it trained on. Real predictions are always about the future, so the "
        "score can be too optimistic."
    )
    if drift:
        return [
            Finding(
                "time_drift",
                "warning",
                [col],
                detail,
                f"'{t}' behaves differently early and late in '{col}'; the data changes over time.",
                why + " Here the answer clearly changes over time, so the gap is likely real.",
            )
        ]
    if sorted_in_file:
        return [
            Finding(
                "time_ordered",
                "info",
                [col],
                detail,
                f"The rows are in time order by '{col}'.",
                why,
            )
        ]
    return []


# ------------------------------------------------------------------ driver

#: ``(name, check)`` in priority order; later ones are skipped when time runs out.
CHECKS: list[tuple[str, Callable[[_Ctx], list[Finding]]]] = [
    ("rows", _check_rows),
    ("target", _check_target),
    ("classes", _check_classes),
    ("columns", _check_columns),
    ("text_formats", _check_text_formats),
    ("leak", _check_leak),
    ("after_outcome", _check_after_outcome),
    ("duplicates", _check_duplicates),
    ("time", _check_time),
]

_ORDER = {"blocker": 0, "warning": 1, "info": 2}


def _sample(df: pd.DataFrame, target: str | None, discrete: bool, max_rows: int) -> pd.DataFrame:
    n = len(df)
    if n <= max_rows:
        return df
    frac = max_rows / n
    if discrete and target:
        return df.groupby(target, group_keys=False, dropna=False).sample(frac=frac, random_state=SAMPLE_SEED)
    return df.sample(n=max_rows, random_state=SAMPLE_SEED)


def infer_task(df: pd.DataFrame, target: str, facts: dict[str, Any]) -> str:
    return "classification" if sig._is_discrete_target(df, target, facts) else "regression"


def diagnose(
    df: pd.DataFrame,
    target: str | None = None,
    task: str | None = None,
    *,
    time_budget: float = TIME_BUDGET_SECONDS,
    max_rows: int = MAX_ROWS,
    max_columns: int = MAX_COLUMNS,
) -> dict[str, Any]:
    """Run every check on ``df`` and return the report (without cache/dismissal fields)."""
    started = time.monotonic()
    n_total, cols_total = int(df.shape[0]), int(df.shape[1])
    df = df.copy(deep=False)
    df.columns = [str(c) for c in df.columns]
    target = target if target and target in df.columns else None
    if task not in TASKS:
        task = None

    if cols_total > max_columns:
        keep = [c for c in df.columns if c != target][: max_columns - (1 if target else 0)]
        df = df[([target] if target else []) + keep]

    target_counts = None
    target_nulls = 0.0
    discrete = False
    if target is not None:
        t_facts = _facts(df[[target]])[target]
        discrete = bool(sig._is_discrete_target(df, target, t_facts))
        if task is None:
            task = "classification" if discrete else "regression"
        target_nulls = float(df[target].isna().mean()) if n_total else 0.0
        if task == "classification":
            try:
                target_counts = df[target].value_counts(dropna=True)
            except TypeError:
                target_counts = None
    sampled_df = _sample(df, target, discrete and task == "classification", max_rows)
    facts = _facts(sampled_df)
    ctx = _Ctx(sampled_df, target, task, facts, n_total, target_counts, target_nulls)

    findings: list[Finding] = []
    skipped: list[str] = []
    for name, check in CHECKS:
        if time.monotonic() - started > time_budget:
            skipped.append(name)
            continue
        try:
            findings.extend(check(ctx))
        except Exception:  # noqa: BLE001 - one broken rule must not hide the others
            skipped.append(name)
    findings.sort(key=lambda x: _ORDER[x.severity])  # stable: check order within a severity
    counts = {s: sum(1 for x in findings if x.severity == s) for s in _ORDER}
    return {
        "target": target,
        "task": task,
        "rows": n_total,
        "rows_used": int(sampled_df.shape[0]),
        "columns": cols_total,
        "columns_used": int(sampled_df.shape[1]),
        "sampled": bool(sampled_df.shape[0] < n_total or sampled_df.shape[1] < cols_total),
        "truncated": bool(skipped),
        "skipped": skipped,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "counts": counts,
        "findings": [x.to_json() for x in findings],
        "version": DOCTOR_VERSION,
    }


def _finite(x: float) -> bool:
    return isinstance(x, float) and math.isfinite(x)
