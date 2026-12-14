"""Deterministic dataset-quality signals: leakage, balance, duplicates, task.

These are the four §1b items the profile never computed (duplicate
*columns*, possible leakage, class balance, a quality score) plus the
deterministic problem-type suggestion of §2, factored out of
``data_sources.py`` so each rule is a pure function a unit test can call
without an HTTP client, a database or an upload.

**No generative AI anywhere in this module, by design.**
``PORPUSE.md`` §6 forbids an LLM in the recommendation engine, and
``docs/superpowers/specs/2026-08-11-product-gap-analysis.md`` §6.5
extends that to task detection: the suggested task changes every
downstream default, so it has to be reproducible from the data alone,
explainable in one sentence, and available without an API key. Every
function here is a pure function of the DataFrame plus the already
computed per-column profile.

Every emitted warning names the column *and* the statistic that
triggered it — same standard as the engine recommender's ``reasoning``
strings (``packages/engine/pycaret/steps/recommender.py``), because a
user who cannot audit the judgement can at least audit the number it
was based on.
"""

from __future__ import annotations

import math
import warnings as _warnings
from typing import Any

import numpy as np
import pandas as pd

# --------------------------------------------------------------- thresholds
#
# Named constants rather than inline literals so the rule bodies read as
# policy. Where the engine already owns a number we import it instead of
# inventing a second one — see ``_high_correlation_threshold``.

LEAKAGE_SUSPICIOUS_THRESHOLD = 0.80
"""Feature/target association at or above this is reported as suspicious.

Below this, high association is just a strong predictor — which is what
a useful feature looks like. Above it, on real-world tabular data, the
usual explanation is that the feature encodes the answer (a post-outcome
column, a re-scaled copy of the label, an ID that was assigned per
class). It is a warning, not a verdict: the user decides.
"""

LEAKAGE_MIN_ROWS = 20
"""Below this row count no leakage claim is made.

Association estimated from a handful of rows is noise, and a confidently
wrong leakage warning is worse than no warning for a user who cannot
check it themselves.
"""

LEAKAGE_MAX_CATEGORICAL_UNIQUE = 20
"""Non-numeric features with more distinct values than this are skipped.

Mutual information saturates at 1.0 whenever a feature has nearly as
many distinct values as there are rows, regardless of any real
relationship, so scoring such columns would manufacture leakage
warnings. They are already reported by the ``high_cardinality`` and
``id_like`` warnings. Numeric features are *not* skipped: they are
binned first (see ``_association``), which caps their effective
cardinality.
"""

IMBALANCE_WARN_RATIO = 3.0
"""majority/minority class-count ratio at or above this raises a warning."""

IMBALANCE_SEVERE_RATIO = 10.0
"""majority/minority ratio at or above this is raised as ``severity="error"``."""

MIN_CLASS_ROWS = 2
"""A class with fewer rows than this cannot be split into train and test."""

MAX_DISCRETE_TARGET_UNIQUE = 20

# Cost caps for leakage scoring on large inputs. Scoring is a Python-level
# contingency table per feature, so it is bounded in rows (deterministic,
# seeded, stratified sample) and in columns (richest columns first).
LEAKAGE_MAX_ROWS = 50_000
LEAKAGE_MAX_FEATURES = 200
LEAKAGE_SAMPLE_SEED = 0
# Levels kept when a non-numeric series feeds a contingency table; the rest
# are lumped into "other" so a near-unique column cannot build a huge table.
LEAKAGE_MAX_LEVELS = 50
"""A discrete-valued target with at most this many levels reads as classification.

Above it, "predict one of N labels" stops being a plausible reading of a
numeric column and "predict a quantity" takes over.
"""

MANY_OUTLIERS_PCT = 0.05
"""IQR-outlier fraction strictly above this raises the ``outliers`` warning.

Deliberately the same number the engine's RobustScaler rule uses
(``pycaret.steps.recommender.MANY_OUTLIERS_PCT``); it is re-declared
here only so this module stays importable without the engine, and
``_engine_thresholds`` reconciles the two at call time.
"""

# ---------------------------------------------------- quality-score weights
#
# The score is a weighted roll-up of penalties, each in [0, 1]. Only
# *applicable* components count: with no known target there is no
# leakage or class-balance evidence, so those two are dropped and the
# remaining weights are renormalised rather than silently scored as
# perfect. Publishing the weights alongside the number is the whole
# point — an unexplained score is worse than none.
QUALITY_WEIGHTS: dict[str, int] = {
    "missing": 20,
    "leakage": 20,
    "duplicate_rows": 10,
    "duplicate_columns": 10,
    "uninformative_columns": 10,
    "outliers": 10,
    "high_correlation": 10,
    "class_balance": 10,
}

QUALITY_MISSING_FLOOR = 0.20
"""Missing-cell fraction that scores the full ``missing`` penalty."""

QUALITY_DUPLICATE_ROW_FLOOR = 0.10
"""Duplicate-row fraction that scores the full ``duplicate_rows`` penalty."""


def _engine_thresholds() -> tuple[float, float]:
    """Return ``(high_correlation, many_outliers)`` from the engine.

    The engine's rule-based recommender already owns both numbers
    (``pycaret.steps.recommender``) and is the thing the user sees them
    act through, so the profile reuses them instead of shipping a second
    opinion about what "highly correlated" means. Imported lazily
    because ``pycaret.steps`` pulls in sklearn on import and
    ``_compute_dataset_profile`` is meant to stay cheap to unit-test.
    """
    try:
        from pycaret.steps import recommender
    except Exception:  # noqa: BLE001 - engine optional at unit-test time
        return 0.95, MANY_OUTLIERS_PCT
    return (
        float(recommender.HIGH_CORRELATION_THRESHOLD),
        float(recommender.MANY_OUTLIERS_PCT),
    )


# ------------------------------------------------------------------ helpers


def _warning(
    kind: str,
    severity: str,
    column: str | None,
    message: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A profile warning: English ``message`` plus ``kind`` + ``params`` so a
    client can render it in the reader's language (``data:warningText.<kind>``)."""
    return {
        "kind": kind,
        "severity": severity,
        "column": column,
        "message": message,
        "params": params or {},
    }


def _normalise_for_equality(s: pd.Series) -> pd.Series:
    """Return ``s`` in a form where value-equal columns compare equal.

    An ``int64`` column and a ``float64`` column holding the same numbers
    are duplicates for every practical purpose, but hash differently and
    fail ``Series.equals``. Numerics are coerced to float and everything
    else to object so the comparison is about values, not storage.
    """
    if pd.api.types.is_bool_dtype(s) or pd.api.types.is_numeric_dtype(s):
        return pd.to_numeric(s, errors="coerce").astype("float64")
    return s.astype(object)


def duplicate_column_groups(df: pd.DataFrame) -> list[list[str]]:
    """Return groups of columns whose values are identical, row for row.

    ``df.duplicated()`` — the only duplicate check the profile had —
    finds duplicate *rows*. Two identical feature columns are a
    different defect: they double a feature's weight in any
    distance-based or regularised model and make correlation-based
    pruning ambiguous.

    Hashes first (vectorised, C-level) and only compares values inside a
    hash bucket, so the common no-duplicates case stays O(rows × cols).
    """
    if df.shape[1] < 2 or df.shape[0] == 0:
        return []

    buckets: dict[int, list[str]] = {}
    normalised: dict[str, pd.Series] = {}
    for col in df.columns:
        name = str(col)
        try:
            s = _normalise_for_equality(df[col])
            digest = int(pd.util.hash_pandas_object(s, index=False).sum())
        except Exception:  # noqa: BLE001 - unhashable exotic dtype: skip it
            continue
        normalised[name] = s
        buckets.setdefault(digest, []).append(name)

    groups: list[list[str]] = []
    for names in buckets.values():
        if len(names) < 2:
            continue
        # Hash collisions are rare but not impossible — verify by value.
        remaining = list(names)
        while remaining:
            head, rest = remaining[0], remaining[1:]
            same = [head]
            leftover = []
            for other in rest:
                if _values_equal(normalised[head], normalised[other]):
                    same.append(other)
                else:
                    leftover.append(other)
            if len(same) > 1:
                groups.append(same)
            remaining = leftover
    return groups


def _values_equal(a: pd.Series, b: pd.Series) -> bool:
    """True when ``a`` and ``b`` hold the same values, treating NaN as equal."""
    a_na, b_na = a.isna(), b.isna()
    if not a_na.equals(b_na):
        return False
    try:
        return bool((a[~a_na].to_numpy() == b[~b_na].to_numpy()).all())
    except Exception:  # noqa: BLE001
        return False


def duplicate_column_warnings(groups: list[list[str]]) -> list[dict[str, Any]]:
    """One warning per group of identical columns, naming every member."""
    out: list[dict[str, Any]] = []
    for group in groups:
        keep, drop = group[0], group[1:]
        out.append(
            _warning(
                "duplicate_columns",
                "warn",
                keep,
                f"{', '.join(group)} hold identical values in every row — "
                f"{', '.join(drop)} add no information and double the weight of "
                f"{keep} in any distance-based or regularised model. Drop all but one.",
                {"columns": ", ".join(group), "drop": ", ".join(drop), "keep": keep},
            )
        )
    return out


# ----------------------------------------------------------------- leakage


def _bin_count(n_rows: int) -> int:
    """Bins for discretising a numeric column before mutual information.

    Grows with the square root of the row count so each cell of the
    contingency table keeps roughly five expected rows: too many bins on
    too few rows drives mutual information to its maximum for any pair
    of columns, which would fabricate leakage.
    """
    return int(max(2, min(10, math.floor(math.sqrt(max(1, n_rows) / 5.0)))))


def _discretise(s: pd.Series, bins: int) -> pd.Series:
    """Return ``s`` as a small-cardinality categorical for MI estimation."""
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        if s.nunique(dropna=True) <= bins:
            return s.astype(object)
        try:
            return pd.qcut(s, q=bins, duplicates="drop").astype(object)
        except Exception:  # noqa: BLE001 - degenerate distribution
            return s.astype(object)
    out = s.astype(object)
    if out.nunique(dropna=True) > LEAKAGE_MAX_LEVELS:
        keep = out.value_counts().index[:LEAKAGE_MAX_LEVELS]
        out = out.where(out.isin(keep) | out.isna(), "other")
    return out


def _normalised_mutual_information(a: pd.Series, b: pd.Series) -> float:
    """Symmetric normalised mutual information of two discrete series, in [0, 1].

    ``2·I(A;B) / (H(A) + H(B))``. 1.0 means either column determines the
    other; 0.0 means statistically independent. Chosen over a plain
    correlation because it is defined for any dtype pair, so one number
    covers numeric/numeric, categorical/categorical and mixed leaks.
    """
    mask = a.notna() & b.notna()
    a, b = a[mask], b[mask]
    n = len(a)
    if n == 0:
        return 0.0
    joint = pd.crosstab(a, b).to_numpy(dtype="float64")
    if joint.size == 0:
        return 0.0
    pxy = joint / n
    px = pxy.sum(axis=1, keepdims=True)
    py = pxy.sum(axis=0, keepdims=True)

    def _entropy(p: np.ndarray) -> float:
        p = p[p > 0]
        return float(-(p * np.log(p)).sum())

    h_a, h_b = _entropy(px.ravel()), _entropy(py.ravel())
    if h_a <= 0.0 or h_b <= 0.0:
        # A constant column carries no information, so nothing can leak
        # through it — and the constant rule already flags it.
        return 0.0
    nz = pxy > 0
    mi = float((pxy[nz] * np.log(pxy[nz] / (px @ py)[nz])).sum())
    return float(max(0.0, min(1.0, 2.0 * mi / (h_a + h_b))))


def _association(
    feature: pd.Series,
    target: pd.Series,
    n_rows: int,
    *,
    pearson_ok: bool = True,
) -> tuple[float, str]:
    """Return ``(strength, measure_name)`` for one feature against the target.

    Two measures, and the stronger wins:

    - **|Pearson r|** when both sides are numeric and the target is
      continuous or binary (``pearson_ok``) - the measure a user
      recognises. It is skipped for integer-coded multiclass targets,
      where the codes are labels and a linear fit to them is meaningless.
    - **normalised mutual information** on binned values — catches the
      leaks Pearson cannot see: a categorical copy of the label, a
      monotone-but-nonlinear re-encoding, a bucketed version of the
      outcome.
    """
    both_numeric = (
        pd.api.types.is_numeric_dtype(feature)
        and pd.api.types.is_numeric_dtype(target)
        and not pd.api.types.is_bool_dtype(feature)
        and not pd.api.types.is_bool_dtype(target)
    )
    pearson = 0.0
    if both_numeric and pearson_ok:
        try:
            r = float(feature.corr(target))
            pearson = 0.0 if math.isnan(r) else abs(r)
        except Exception:  # noqa: BLE001
            pearson = 0.0

    bins = _bin_count(n_rows)
    nmi = _normalised_mutual_information(_discretise(feature, bins), _discretise(target, bins))
    if pearson >= nmi:
        return pearson, "|Pearson r|"
    return nmi, "normalised mutual information"


def leakage_signals(
    df: pd.DataFrame,
    columns: list[dict[str, Any]],
    target: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Scores and warnings only; see :func:`leakage_signals_with_meta`."""
    scores, warnings, _ = leakage_signals_with_meta(df, columns, target)
    return scores, warnings


def _sample_rows(df: pd.DataFrame, target: str, discrete: bool) -> pd.DataFrame:
    """Deterministic row sample of at most ``LEAKAGE_MAX_ROWS`` rows.

    Stratified by the target for discrete targets so rare classes survive.
    """
    n = int(df.shape[0])
    if n <= LEAKAGE_MAX_ROWS:
        return df
    frac = LEAKAGE_MAX_ROWS / n
    if discrete:
        return df.groupby(target, group_keys=False, dropna=False).sample(
            frac=frac, random_state=LEAKAGE_SAMPLE_SEED
        )
    return df.sample(n=LEAKAGE_MAX_ROWS, random_state=LEAKAGE_SAMPLE_SEED)


def leakage_signals_with_meta(
    df: pd.DataFrame,
    columns: list[dict[str, Any]],
    target: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Score every feature against ``target`` and warn on suspicious ones.

    Returns ``(scores, warnings)``. ``scores`` is one entry per scored
    feature, sorted strongest first, so the UI can show the ranking even
    when nothing crosses the threshold — the ranking itself is useful
    ("these are the columns doing the work").

    Constant, ID-like and high-cardinality non-numeric columns are not
    scored: for each of them the association estimate is an artefact of
    cardinality rather than evidence, and each already has its own
    warning. Datetime features are skipped too (near-unique timestamps
    only build huge contingency tables).

    The third element is metadata recording the cost caps: whether rows
    were sampled (``LEAKAGE_MAX_ROWS``, stratified and seeded), whether
    features were capped (``LEAKAGE_MAX_FEATURES``, most non-null first),
    and how many were eligible.
    """
    meta: dict[str, Any] = {
        "rows_total": int(df.shape[0]),
        "rows_used": int(df.shape[0]),
        "sampled": False,
        "features_eligible": 0,
        "features_scored": 0,
        "feature_cap": LEAKAGE_MAX_FEATURES,
        "capped": False,
    }
    if not target or target not in df.columns:
        return [], [], meta
    n_rows = int(df.shape[0])
    if n_rows < LEAKAGE_MIN_ROWS:
        return [], [], meta
    by_name = {c["name"]: c for c in columns}
    t_info = by_name.get(target, {})
    if t_info.get("is_constant") or t_info.get("kind") == "datetime":
        return [], [], meta

    discrete = _is_discrete_target(df, target, t_info)
    t_unique = int(t_info.get("unique") or 0)
    pearson_ok = not (discrete and t_unique > 2)

    eligible: list[Any] = []
    for col in df.columns:
        name = str(col)
        if name == target:
            continue
        info = by_name.get(name, {})
        if info.get("is_constant") or info.get("is_id_like") or info.get("kind") == "datetime":
            continue
        if (
            info.get("kind") in ("categorical", "text")
            and int(info.get("unique") or 0) > LEAKAGE_MAX_CATEGORICAL_UNIQUE
        ):
            continue
        eligible.append(col)

    meta["features_eligible"] = len(eligible)
    if len(eligible) > LEAKAGE_MAX_FEATURES:
        counts = {c: int(df[c].notna().sum()) for c in eligible}
        order = sorted(range(len(eligible)), key=lambda i: (-counts[eligible[i]], i))
        keep = set(order[:LEAKAGE_MAX_FEATURES])
        eligible = [c for i, c in enumerate(eligible) if i in keep]
        meta["capped"] = True
    meta["features_scored"] = len(eligible)

    work = df[[target, *eligible]]
    if n_rows > LEAKAGE_MAX_ROWS:
        work = _sample_rows(work, target, discrete)
        meta["sampled"] = True
    meta["rows_used"] = int(work.shape[0])
    n_rows = int(work.shape[0])

    y = work[target]
    scores: list[dict[str, Any]] = []
    for col in eligible:
        name = str(col)
        try:
            strength, measure = _association(work[col], y, n_rows, pearson_ok=pearson_ok)
        except Exception:  # noqa: BLE001 - never fail a profile over one column
            continue
        if math.isnan(strength):
            continue
        scores.append(
            {
                "column": name,
                "strength": round(float(strength), 4),
                "measure": measure,
                "measure_code": "pearson" if measure == "|Pearson r|" else "nmi",
            }
        )

    scores.sort(key=lambda s: s["strength"], reverse=True)

    certain_threshold, _ = _engine_thresholds()
    warnings: list[dict[str, Any]] = []
    for s in scores:
        if s["strength"] >= certain_threshold:
            severity, verdict, verdict_code = "error", "almost certainly leakage", "certain"
        elif s["strength"] >= LEAKAGE_SUSPICIOUS_THRESHOLD:
            severity, verdict, verdict_code = (
                "warn",
                "suspiciously strong for a genuine feature",
                "suspicious",
            )
        else:
            continue
        warnings.append(
            _warning(
                "possible_leakage",
                severity,
                s["column"],
                f"{s['column']} scores {s['strength']:.2f} against target {target} "
                f"({s['measure']}, {n_rows} rows) — {verdict}. A column this "
                f"closely tied to the label is usually derived from it or "
                f"recorded after it, in which case the model will look excellent "
                f"in validation and fail on new data. Confirm {s['column']} is "
                f"knowable at prediction time; if not, drop it.",
                {
                    "strength": s["strength"],
                    "measure_code": s["measure_code"],
                    "target": target,
                    "rows": n_rows,
                    "verdict": verdict_code,
                },
            )
        )
    return scores, warnings, meta


# ----------------------------------------------------------- class balance


def _is_discrete_target(df: pd.DataFrame, target: str, info: dict[str, Any]) -> bool:
    """True when ``target`` reads as a label rather than a quantity.

    Non-numeric dtypes are labels by construction. A numeric column is a
    label only when its values are whole numbers *and* it has at most
    ``MAX_DISCRETE_TARGET_UNIQUE`` of them: fractional values mean a
    measurement, and many levels mean a quantity even when they happen
    to be integers (a price in cents, a row count).
    """
    kind = info.get("kind")
    if kind in ("categorical", "text", "boolean"):
        return True
    if kind != "numeric":
        return False
    unique = int(info.get("unique") or 0)
    if unique == 0 or unique > MAX_DISCRETE_TARGET_UNIQUE:
        return False
    clean = df[target].dropna()
    if clean.empty:
        return False
    try:
        return bool(np.all(np.mod(clean.to_numpy(dtype="float64"), 1.0) == 0.0))
    except Exception:  # noqa: BLE001
        return False


def class_balance(
    df: pd.DataFrame,
    columns: list[dict[str, Any]],
    target: str | None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Return ``(balance, warnings)`` for a discrete target, else ``(None, [])``.

    ``balance`` carries the per-class counts and the majority/minority
    ratio. The warning names the actual ratio rather than saying
    "imbalanced", because the ratio is what decides whether accuracy is
    a usable metric and whether the split has to be stratified.
    """
    if not target or target not in df.columns:
        return None, []
    by_name = {c["name"]: c for c in columns}
    info = by_name.get(target)
    if info is None or not _is_discrete_target(df, target, info):
        return None, []

    counts = df[target].value_counts(dropna=True)
    if counts.empty:
        return None, []
    total = int(counts.sum())
    classes = [
        {"value": str(idx), "count": int(cnt), "pct": float(cnt) / max(1, total)}
        for idx, cnt in counts.items()
    ]
    majority, minority = classes[0], classes[-1]
    ratio = float(majority["count"]) / max(1, minority["count"])
    balance = {
        "target": target,
        "n_classes": len(classes),
        "classes": classes,
        "majority_class": majority["value"],
        "minority_class": minority["value"],
        "imbalance_ratio": round(ratio, 2),
    }

    warnings: list[dict[str, Any]] = []
    if ratio >= IMBALANCE_WARN_RATIO:
        severity = "error" if ratio >= IMBALANCE_SEVERE_RATIO else "warn"
        pct_major = majority["pct"] * 100
        pct_minor = minority["pct"] * 100
        warnings.append(
            _warning(
                "class_imbalance",
                severity,
                target,
                f"Target {target} is imbalanced {ratio:.1f}:1 — "
                f"{majority['value']} has {majority['count']} rows ({pct_major:.1f}%) "
                f"against {minority['value']} with {minority['count']} rows "
                f"({pct_minor:.1f}%). A model that always predicts "
                f"{majority['value']} already scores {pct_major:.1f}% accuracy, so "
                f"use F1, balanced accuracy or ROC AUC to judge this run, and "
                f"stratify the train/test split so both classes appear in both "
                f"halves.",
                {
                    "target": str(target),
                    "ratio": round(float(ratio), 1),
                    "majority": str(majority["value"]),
                    "majority_count": int(majority["count"]),
                    "majority_pct": round(float(pct_major), 1),
                    "minority": str(minority["value"]),
                    "minority_count": int(minority["count"]),
                    "minority_pct": round(float(pct_minor), 1),
                },
            )
        )
    starved = [c for c in classes if c["count"] < MIN_CLASS_ROWS]
    if starved:
        names = ", ".join(f"{c['value']} ({c['count']} row)" for c in starved)
        warnings.append(
            _warning(
                "rare_class",
                "error",
                target,
                f"Target {target} has {len(starved)} class(es) with fewer than "
                f"{MIN_CLASS_ROWS} rows: {names}. Such a class cannot appear in "
                f"both the training and the test half, so cross-validation will "
                f"fail or silently drop it. Merge it into a neighbouring class or "
                f"collect more rows.",
                {
                    "target": str(target),
                    "count": len(starved),
                    "min_rows": MIN_CLASS_ROWS,
                    "names": names,
                },
            )
        )
    return balance, warnings


# ------------------------------------------------- correlation + outliers


def high_correlation_warnings(
    columns: list[dict[str, Any]],
    correlations: dict[str, Any] | None,
    target: str | None = None,
) -> list[dict[str, Any]]:
    """Threshold the correlation matrix the profile already emits.

    The matrix was computed and returned but never compared against
    anything, so the user saw a heat map and no statement. The threshold
    is the engine's ``HIGH_CORRELATION_THRESHOLD`` — the same number the
    recommender uses to propose ``correlation_removal``, so the warning
    and the recommendation can never disagree.

    The target is excluded, mirroring the engine's
    ``_drop_highly_correlated_columns``: a feature correlating with the
    *label* is leakage, which has its own warning, and telling the user
    to "drop one of the pair" when one of them is the thing they are
    predicting would be actively wrong advice.
    """
    if not correlations:
        return []
    threshold, _ = _engine_thresholds()
    names = list(correlations.get("columns") or [])
    matrix = correlations.get("matrix") or []
    skip = {c["name"] for c in columns if c.get("is_constant") or c.get("is_id_like")}
    if target:
        skip.add(target)

    out: list[dict[str, Any]] = []
    for i, a in enumerate(names):
        if a in skip or i >= len(matrix):
            continue
        row = matrix[i]
        for j in range(i + 1, len(names)):
            b = names[j]
            if b in skip or j >= len(row):
                continue
            r = row[j]
            if r is None:
                continue
            if abs(float(r)) > threshold:
                out.append(
                    _warning(
                        "high_correlation",
                        "warn",
                        a,
                        f"{a} and {b} have Pearson r={float(r):.3f} (threshold "
                        f"{threshold}) — they carry nearly the same information. "
                        f"Keeping both inflates their combined influence and makes "
                        f"linear-model coefficients unstable; drop one.",
                        {"a": a, "b": b, "r": round(float(r), 3), "threshold": threshold},
                    )
                )
    return out


def outlier_warnings(columns: list[dict[str, Any]], n_rows: int) -> list[dict[str, Any]]:
    """Raise the IQR outlier counts the profile buried inside ``stats``.

    The count was computed per numeric column and then only ever shown
    as a number in a stats grid. It is actionable — it is exactly the
    condition under which the engine recommends RobustScaler — so it
    gets the same threshold and becomes a warning.
    """
    _, many = _engine_thresholds()
    out: list[dict[str, Any]] = []
    if n_rows <= 0:
        return out
    for c in columns:
        stats = c.get("stats") or {}
        count = stats.get("outliers_iqr")
        if not isinstance(count, int) or count <= 0:
            continue
        frac = count / n_rows
        if frac <= many:
            continue
        out.append(
            _warning(
                "outliers",
                "info",
                c["name"],
                f"{c['name']} has {count} of {n_rows} values ({frac * 100:.1f}%) "
                f"outside 1.5×IQR, above the {many * 100:.0f}% threshold. Mean and "
                f"standard deviation are pulled by these rows, so prefer a robust "
                f"scaler over a standard one, and check they are real "
                f"measurements rather than data-entry errors.",
                {
                    "count": int(count),
                    "rows": int(n_rows),
                    "pct": round(float(frac) * 100, 1),
                    "threshold_pct": round(float(many) * 100),
                },
            )
        )
    return out


# ------------------------------------------------------------ quality score


def _grade(score: float) -> str:
    for cutoff, letter in ((90, "A"), (80, "B"), (70, "C"), (60, "D")):
        if score >= cutoff:
            return letter
    return "F"


def quality_score(
    *,
    n_rows: int,
    n_cols: int,
    missing_pct: float,
    duplicate_rows: int,
    duplicate_column_count: int,
    uninformative_columns: int,
    outlier_column_count: int,
    numeric_column_count: int,
    high_correlation_pairs: int,
    imbalance_ratio: float | None,
    leakage_flagged: int,
    has_target: bool,
) -> dict[str, Any]:
    """Roll the individual signals up into one 0-100 number, with its arithmetic.

    Each component contributes a penalty in ``[0, 1]``; the score is
    ``100 × (1 − Σ wᵢpᵢ / Σ wᵢ)`` over the *applicable* components only.
    With no known target there is no leakage or class-balance evidence,
    so those weights are dropped rather than scored as perfect — a
    dataset is not clean just because nobody looked.

    The returned ``components`` list carries every weight, penalty and a
    one-line explanation, so the number can always be taken apart. An
    unexplained score is worse than none: this user cannot audit the
    judgement, only the arithmetic.
    """
    n_cols = max(1, n_cols)
    n_rows_safe = max(1, n_rows)
    components: list[dict[str, Any]] = []

    def add(name: str, penalty: float, detail: str, params: dict[str, Any]) -> None:
        components.append(
            {
                "name": name,
                "weight": QUALITY_WEIGHTS[name],
                "penalty": round(float(max(0.0, min(1.0, penalty))), 4),
                "detail": detail,
                "params": params,
            }
        )

    add(
        "missing",
        missing_pct / QUALITY_MISSING_FLOOR,
        f"{missing_pct * 100:.1f}% of cells are empty "
        f"(full penalty at {QUALITY_MISSING_FLOOR * 100:.0f}%).",
        {"pct": round(missing_pct * 100, 1), "floor": round(QUALITY_MISSING_FLOOR * 100)},
    )
    dup_frac = duplicate_rows / n_rows_safe
    add(
        "duplicate_rows",
        dup_frac / QUALITY_DUPLICATE_ROW_FLOOR,
        f"{duplicate_rows} of {n_rows} rows are exact duplicates "
        f"(full penalty at {QUALITY_DUPLICATE_ROW_FLOOR * 100:.0f}%).",
        {
            "count": duplicate_rows,
            "rows": n_rows,
            "floor": round(QUALITY_DUPLICATE_ROW_FLOOR * 100),
        },
    )
    add(
        "duplicate_columns",
        duplicate_column_count / n_cols,
        f"{duplicate_column_count} of {n_cols} columns duplicate another column.",
        {"count": duplicate_column_count, "cols": n_cols},
    )
    add(
        "uninformative_columns",
        uninformative_columns / n_cols,
        f"{uninformative_columns} of {n_cols} columns are constant or ID-like.",
        {"count": uninformative_columns, "cols": n_cols},
    )
    add(
        "outliers",
        (outlier_column_count / numeric_column_count) if numeric_column_count else 0.0,
        f"{outlier_column_count} of {numeric_column_count} numeric columns carry "
        f"more than {MANY_OUTLIERS_PCT * 100:.0f}% IQR outliers.",
        {
            "count": outlier_column_count,
            "numeric": numeric_column_count,
            "threshold_pct": round(MANY_OUTLIERS_PCT * 100),
        },
    )
    max_pairs = max(1, numeric_column_count * (numeric_column_count - 1) // 2)
    add(
        "high_correlation",
        high_correlation_pairs / max_pairs,
        f"{high_correlation_pairs} of {max_pairs} numeric column pairs are "
        f"near-duplicates by correlation.",
        {"count": high_correlation_pairs, "pairs": max_pairs},
    )
    if has_target:
        add(
            "leakage",
            1.0 if leakage_flagged else 0.0,
            (
                f"{leakage_flagged} column(s) associate with the target strongly "
                f"enough to suggest leakage."
                if leakage_flagged
                else "No column associates with the target strongly enough to suggest leakage."
            ),
            {"count": leakage_flagged},
        )
    if imbalance_ratio is not None:
        add(
            "class_balance",
            (imbalance_ratio - 1.0) / (IMBALANCE_SEVERE_RATIO - 1.0),
            f"Majority/minority class ratio is {imbalance_ratio:.1f}:1 "
            f"(full penalty at {IMBALANCE_SEVERE_RATIO:.0f}:1).",
            {
                "ratio": round(float(imbalance_ratio), 1),
                "floor": round(IMBALANCE_SEVERE_RATIO),
            },
        )

    total_weight = sum(c["weight"] for c in components)
    penalty = sum(c["weight"] * c["penalty"] for c in components) / max(1, total_weight)
    score = round(100.0 * (1.0 - penalty), 1)
    return {
        "score": score,
        "grade": _grade(score),
        "components": components,
        "applicable_weight": total_weight,
        "explanation": (
            "score = 100 × (1 − Σ weightᵢ × penaltyᵢ / Σ weightᵢ) over the "
            "components listed; components with no evidence (leakage and class "
            "balance without a known target) are excluded rather than scored as "
            "perfect."
        ),
    }


# ------------------------------------------------------- task suggestion


_DATE_PUNCTUATION = ("-", "/", ":")


def datetime_like_columns(df: pd.DataFrame, columns: list[dict[str, Any]]) -> list[str]:
    """Columns that are, or unambiguously encode, a timestamp.

    ``pd.read_csv`` does not infer dates, so a CSV upload — the product's
    most common source — hands every date column to the profiler as
    ``object``. A time-series rule keyed only on ``kind == "datetime"``
    would therefore never fire on the one input path that matters.

    The extra recognition is deliberately narrow: an ``object`` column
    qualifies only when every non-null value contains a digit *and* date
    punctuation and the whole column parses without producing a single
    ``NaT``. That keeps ``"north"``, ``"USD"`` and bare numeric strings
    out. Note this affects the *suggestion* only — the column's reported
    ``kind`` is untouched, so no existing consumer sees a different type.
    """
    out: list[str] = []
    for info in columns:
        name = info["name"]
        if info.get("kind") == "datetime":
            out.append(name)
            continue
        if info.get("kind") not in ("categorical", "text") or name not in df.columns:
            continue
        clean = df[name].dropna()
        if clean.empty:
            continue
        # Cheap pre-check on the first values; only a column that passes
        # it is checked in full, so ordinary text columns cost ~100 values.
        head = clean.iloc[:_DATE_PROBE_ROWS].astype(str)
        if not (_looks_dateish(head) and _parses_as_dates(head)):
            continue
        if len(clean) > len(head):
            as_text = clean.astype(str)
            if not (_looks_dateish(as_text) and _parses_as_dates(as_text)):
                continue
        out.append(name)
    return out


_DATE_PROBE_ROWS = 100


def _looks_dateish(as_text: pd.Series) -> bool:
    return bool(
        as_text.map(
            lambda v: any(p in v for p in _DATE_PUNCTUATION) and any(ch.isdigit() for ch in v)
        ).all()
    )


def _parses_as_dates(as_text: pd.Series) -> bool:
    try:
        with _warnings.catch_warnings():
            # A column that turns out not to be dates is the expected
            # outcome here, not something to shout about on stderr.
            _warnings.simplefilter("ignore")
            parsed = pd.to_datetime(as_text, errors="coerce")
    except Exception:  # noqa: BLE001
        return False
    return not parsed.isna().any()


def suggest_task(
    df: pd.DataFrame,
    columns: list[dict[str, Any]],
    target: str | None,
) -> dict[str, Any]:
    """Suggest a problem type from the profile alone, with the reason.

    Deterministic by requirement, not by convenience: the task selects
    the metric set, the model catalogue, the validation strategy and the
    preprocessing defaults, so it has to give the same answer every time
    and has to work with no API key
    (``2026-08-11-product-gap-analysis.md`` §6.5). The suggestion is
    pre-selected in the wizard and freely overridable
    (``PORPUSE.md``:54) — it is a starting point, not a decision.

    The target is never inferred from column names
    (``docs/revamp/DECISIONS.md``:94); it arrives from the caller, which
    resolves it from the Experiments already bound to this DataSource.

    Rules, in order:

    1. no target → ``clustering`` (unsupervised; anomaly detection is
       the alternative and is named in the reason)
    2. exactly one datetime column and the target the only other column
       → ``time_series``
    3. non-numeric target → ``classification``
    4. whole-numbered target with ≤ ``MAX_DISCRETE_TARGET_UNIQUE``
       distinct values → ``classification``
    5. otherwise → ``regression``
    """
    by_name = {c["name"]: c for c in columns}
    n_rows = int(df.shape[0])
    # The time-series rule needs exactly two columns (one datetime plus the
    # target), so the datetime scan is skipped for every other shape.
    datetime_cols = datetime_like_columns(df, columns) if len(columns) == 2 else []

    if not target or target not in by_name:
        return {
            "task": "clustering",
            "target": None,
            "reason_code": "no_target",
            "params": {"rows": n_rows},
            "reason": (
                "No target column is recorded for this dataset, so nothing "
                "supervised can be trained. Clustering groups the "
                f"{n_rows:,} rows by similarity; switch to anomaly detection "
                "instead if the question is which rows are unusual. Pick a "
                "target column to get a classification or regression suggestion."
            ),
        }

    info = by_name[target]
    unique = int(info.get("unique") or 0)
    kind = info.get("kind")
    dtype = str(info.get("dtype") or "")

    if info.get("is_constant"):
        return {
            "task": None,
            "target": target,
            "reason_code": "constant_target",
            "params": {"target": target, "rows": n_rows},
            "reason": (
                f"{target} holds a single value in all {n_rows:,} rows, so there "
                "is nothing to predict from it. Choose a different target column."
            ),
        }

    feature_names = [c["name"] for c in columns if c["name"] != target]
    if (
        len(datetime_cols) == 1
        and target not in datetime_cols
        and kind == "numeric"
        and set(feature_names) == set(datetime_cols)
    ):
        return {
            "task": "time_series",
            "target": target,
            "reason_code": "time_series",
            "params": {"datetime": datetime_cols[0], "target": target, "rows": n_rows},
            "reason": (
                f"The dataset is one datetime column ({datetime_cols[0]}) and one "
                f"numeric series ({target}) over {n_rows:,} rows — a single "
                "quantity indexed by time, which is a forecasting problem rather "
                "than a cross-sectional one."
            ),
        }

    if kind in ("categorical", "text", "boolean"):
        label = "binary classification" if unique == 2 else f"{unique}-class classification"
        return {
            "task": "classification",
            "target": target,
            "reason_code": "label_binary" if unique == 2 else "label_multiclass",
            "params": {"target": target, "dtype": dtype, "unique": unique, "rows": n_rows},
            "reason": (
                f"{target} is {dtype} (non-numeric) with {unique} distinct values "
                f"in {n_rows:,} rows — a label, not a quantity, so this is "
                f"{label}."
            ),
        }

    if kind == "numeric" and _is_discrete_target(df, target, info):
        label = "binary classification" if unique == 2 else f"{unique}-class classification"
        return {
            "task": "classification",
            "target": target,
            "reason_code": "discrete_binary" if unique == 2 else "discrete_multiclass",
            "params": {
                "target": target,
                "unique": unique,
                "rows": n_rows,
                "max_discrete": MAX_DISCRETE_TARGET_UNIQUE,
            },
            "reason": (
                f"{target} has {unique} distinct whole-number values in "
                f"{n_rows:,} rows (at most {MAX_DISCRETE_TARGET_UNIQUE} counts as "
                f"discrete) — it encodes categories, so this is {label}."
            ),
        }

    if kind == "numeric":
        return {
            "task": "regression",
            "target": target,
            "reason_code": "continuous",
            "params": {"target": target, "dtype": dtype, "unique": unique, "rows": n_rows},
            "reason": (
                f"{target} is {dtype} with {unique} distinct values in "
                f"{n_rows:,} rows — a continuous quantity, so this is regression."
            ),
        }

    return {
        "task": "regression",
        "target": target,
        "reason_code": "fallback",
        "params": {"target": target, "dtype": dtype, "kind": str(kind)},
        "reason": (
            f"{target} is {dtype} ({kind}), which is neither a label nor a "
            "quantity this profiler recognises. Regression is the fallback; "
            "override it if the column is really a label."
        ),
    }
