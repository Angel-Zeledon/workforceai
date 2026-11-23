"""Deterministic (rule-based, no LLM) recommendation engine.

Sub-project C of PORPUSE.md's "visual ML platform" vision (§6). Takes
a dataset profile — the exact JSON-safe shape produced by
``services/api/pycaret_server/api/data_sources.py::_compute_dataset_profile``
— and returns an ordered list of recommended transform steps, each in
the same ``{id, type, columns, params, enabled}`` shape
``PipelineSpec.steps_json`` already uses, annotated with a
human-readable ``reasoning`` string.

Pure functions only: no I/O, no database, no HTTP. See
``docs/superpowers/specs/2026-07-18-recommendation-engine-design.md``
for the full rule table and the rationale for keeping this engine-side
rather than in the server package.
"""

from __future__ import annotations

import uuid
from typing import Any

# ---------------------------------------------------------------- thresholds
#
# Kept as named module-level constants so the rule bodies below read as
# policy, not magic numbers. See the design doc §3 for the rationale
# behind each value.

NORMAL_SKEW_MAX = 0.5
"""abs(skew) at or below this is treated as "approximately normal"."""

NORMAL_KURTOSIS_MAX = 1.0
"""abs(excess kurtosis) at or below this is treated as "approximately normal"."""

MANY_OUTLIERS_PCT = 0.05
"""IQR-outlier fraction of rows strictly above this is "many outliers"."""

LOW_CARDINALITY_MAX_UNIQUE = 10
"""Categorical ``unique`` at or below this is "low cardinality"."""

HIGH_CARDINALITY_MIN_UNIQUE = 20
"""Categorical ``unique`` strictly above this is "high cardinality".

Columns with ``unique`` strictly between ``LOW_CARDINALITY_MAX_UNIQUE``
and this value get no encoding recommendation at all — a deliberate gap
rather than an arbitrary tie-break.
"""

HIGH_CORRELATION_THRESHOLD = 0.95
"""abs(Pearson r) strictly above this is "highly correlated"."""

MANY_VARIABLES_THRESHOLD = 100
"""Total column count at/above this triggers the PCA recommendation."""


# ------------------------------------------------------------------ helpers


def _excluded(column: dict[str, Any]) -> bool:
    """True if ``column`` is constant, ID-like, or the designated
    supervised target.

    Constant/ID-like columns are already recommended for removal, so
    excluding them from every other rule avoids noise like "scale this
    column we also told you to drop". The target column is never
    dropped nor transformed as a feature, so it gets the same
    treatment: excluding it here keeps it out of imputation, encoding,
    scaling, PCA, and correlation-based removal alike.
    """
    return (
        bool(column.get("is_constant"))
        or bool(column.get("is_id_like"))
        or bool(column.get("_is_target"))
    )


def _new_step(
    step_type: str, columns: list[str], params: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "type": step_type,
        "columns": list(columns),
        "params": dict(params or {}),
        "enabled": True,
    }


def _recommendation(
    rule: str,
    step: dict[str, Any],
    reasoning: str,
    reason_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    # ``reasoning`` is the English sentence kept for API clients;
    # ``reason_code`` (== ``rule``) + ``reason_params`` let a UI render the
    # same sentence in the reader's language.
    return {
        "step": step,
        "rule": rule,
        "reasoning": reasoning,
        "reason_code": rule,
        "reason_params": reason_params or {},
    }


# --------------------------------------------------------------------- rules


def _drop_constant_columns(columns: list[dict[str, Any]]) -> dict[str, Any] | None:
    names = [c["name"] for c in columns if c.get("is_constant") and not c.get("_is_target")]
    if not names:
        return None
    cols_str = ", ".join(names)
    verb = "is constant" if len(names) == 1 else "are constant"
    reasoning = (
        f"{cols_str} {verb} (only 1 unique value) — carries no predictive signal; "
        "dropping it before training is recommended."
    )
    return _recommendation(
        "drop_constant_columns",
        _new_step("drop_columns", names),
        reasoning,
        {"columns": cols_str, "count": len(names)},
    )


def _drop_id_like_columns(columns: list[dict[str, Any]]) -> dict[str, Any] | None:
    # Excludes anything already claimed by the constant-drop rule above so
    # a column that is both constant and ID-like (degenerate single-row
    # case) is only ever recommended once.
    names = [
        c["name"]
        for c in columns
        if c.get("is_id_like") and not c.get("is_constant") and not c.get("_is_target")
    ]
    if not names:
        return None
    cols_str = ", ".join(names)
    verb = "has" if len(names) == 1 else "have"
    reasoning = (
        f"{cols_str} {verb} a unique value per row (likely an ID column) — "
        "it does not generalise; dropping it before training is recommended."
    )
    return _recommendation(
        "drop_id_like_columns",
        _new_step("drop_columns", names),
        reasoning,
        {"columns": cols_str, "count": len(names)},
    )


def _drop_highly_correlated_columns(
    columns: list[dict[str, Any]], correlations: dict[str, Any] | None
) -> dict[str, Any] | None:
    if not correlations:
        return None
    names = list(correlations.get("columns") or [])
    matrix = correlations.get("matrix") or []
    excluded = {c["name"] for c in columns if _excluded(c)}

    pairs: list[tuple[str, str, float]] = []
    for i in range(len(names)):
        if names[i] in excluded:
            continue
        row = matrix[i] if i < len(matrix) else []
        for j in range(i + 1, len(names)):
            if names[j] in excluded:
                continue
            try:
                r = row[j]
            except (IndexError, TypeError):
                continue
            if r is None:
                continue
            if abs(float(r)) > HIGH_CORRELATION_THRESHOLD:
                pairs.append((names[i], names[j], float(r)))

    if not pairs:
        return None

    involved = sorted({name for a, b, _ in pairs for name in (a, b)})
    pair_str = ", ".join(f"{a}~{b} (r={r:.2f})" for a, b, r in pairs)
    reasoning = (
        f"Highly correlated columns: {pair_str} "
        f"(threshold {HIGH_CORRELATION_THRESHOLD}) — dropping one of "
        "each pair is recommended to reduce redundancy."
    )
    step = _new_step("correlation_removal", involved, {"threshold": HIGH_CORRELATION_THRESHOLD})
    return _recommendation(
        "drop_highly_correlated_columns",
        step,
        reasoning,
        {
            "items": [{"a": a, "b": b, "r": round(r, 2)} for a, b, r in pairs],
            "threshold": HIGH_CORRELATION_THRESHOLD,
        },
    )


def _impute_numeric(columns: list[dict[str, Any]]) -> dict[str, Any] | None:
    matches = [
        c
        for c in columns
        if c.get("kind") == "numeric" and not _excluded(c) and c.get("missing", 0) > 0
    ]
    if not matches:
        return None
    names = [c["name"] for c in matches]
    details = ", ".join(
        f"{c['name']} ({c['missing']} missing, {c['missing_pct'] * 100:.1f}%)" for c in matches
    )
    reasoning = (
        f"{details} — median imputation (robust to outliers and skew) "
        "is recommended for numeric columns with missing values."
    )
    step = _new_step("imputation", names, {"strategy": "median"})
    return _recommendation(
        "impute_numeric",
        step,
        reasoning,
        {
            "items": [
                {
                    "name": c["name"],
                    "missing": c["missing"],
                    "pct": round(c["missing_pct"] * 100, 1),
                }
                for c in matches
            ]
        },
    )


def _impute_categorical(columns: list[dict[str, Any]]) -> dict[str, Any] | None:
    matches = [
        c
        for c in columns
        if c.get("kind") in ("categorical", "text", "boolean")
        and not _excluded(c)
        and c.get("missing", 0) > 0
    ]
    if not matches:
        return None
    names = [c["name"] for c in matches]
    details = ", ".join(
        f"{c['name']} ({c['missing']} missing, {c['missing_pct'] * 100:.1f}%)" for c in matches
    )
    reasoning = (
        f"{details} — most-frequent-value imputation is recommended for "
        "categorical columns with missing values."
    )
    step = _new_step("imputation", names, {"strategy": "most_frequent"})
    return _recommendation(
        "impute_categorical",
        step,
        reasoning,
        {
            "items": [
                {
                    "name": c["name"],
                    "missing": c["missing"],
                    "pct": round(c["missing_pct"] * 100, 1),
                }
                for c in matches
            ]
        },
    )


def _one_hot_encoding(columns: list[dict[str, Any]]) -> dict[str, Any] | None:
    matches = [
        c
        for c in columns
        if c.get("kind") == "categorical"
        and not _excluded(c)
        and c.get("unique", 0) <= LOW_CARDINALITY_MAX_UNIQUE
    ]
    if not matches:
        return None
    names = [c["name"] for c in matches]
    details = ", ".join(f"{c['name']} ({c['unique']} categories)" for c in matches)
    reasoning = (
        f"{details} — low cardinality (<= {LOW_CARDINALITY_MAX_UNIQUE} categories); "
        "One-Hot Encoding recommended."
    )
    step = _new_step("one_hot_encoding", names)
    return _recommendation(
        "one_hot_low_cardinality",
        step,
        reasoning,
        {
            "items": [{"name": c["name"], "unique": c["unique"]} for c in matches],
            "max": LOW_CARDINALITY_MAX_UNIQUE,
        },
    )


def _frequency_encoding(columns: list[dict[str, Any]]) -> dict[str, Any] | None:
    matches = [
        c
        for c in columns
        if c.get("kind") == "categorical"
        and not _excluded(c)
        and c.get("unique", 0) > HIGH_CARDINALITY_MIN_UNIQUE
    ]
    if not matches:
        return None
    names = [c["name"] for c in matches]
    details = ", ".join(f"{c['name']} ({c['unique']} unique values)" for c in matches)
    reasoning = (
        f"{details} — high cardinality (> {HIGH_CARDINALITY_MIN_UNIQUE} unique values); "
        "One-Hot Encoding would explode the column count, Frequency Encoding recommended."
    )
    step = _new_step("frequency_encoding", names)
    return _recommendation(
        "frequency_high_cardinality",
        step,
        reasoning,
        {
            "items": [{"name": c["name"], "unique": c["unique"]} for c in matches],
            "min": HIGH_CARDINALITY_MIN_UNIQUE,
        },
    )


def _scalers(columns: list[dict[str, Any]], n_rows: int) -> list[dict[str, Any]]:
    """Robust-vs-standard scaler picks in a single pass.

    A column can only land in one bucket: outlier-heavy columns are
    checked first and, if claimed, never re-considered for the
    normality check — an outlier-heavy column never gets both
    recommendations.
    """
    robust: list[tuple[str, int, float]] = []
    standard: list[tuple[str, float, float]] = []

    for c in columns:
        if c.get("kind") != "numeric" or _excluded(c):
            continue
        stats = c.get("stats")
        if not stats:
            continue
        outliers = stats.get("outliers_iqr") or 0
        pct = (outliers / n_rows) if n_rows else 0.0
        if pct > MANY_OUTLIERS_PCT:
            robust.append((c["name"], outliers, pct))
            continue
        skew, kurtosis = stats.get("skew"), stats.get("kurtosis")
        if (
            skew is not None
            and kurtosis is not None
            and abs(skew) <= NORMAL_SKEW_MAX
            and abs(kurtosis) <= NORMAL_KURTOSIS_MAX
        ):
            standard.append((c["name"], skew, kurtosis))

    recs: list[dict[str, Any]] = []
    if robust:
        names = [name for name, _, _ in robust]
        details = ", ".join(
            f"{name} ({outliers} outliers, {pct * 100:.1f}% of rows)"
            for name, outliers, pct in robust
        )
        reasoning = (
            f"{details} — many outliers (threshold {MANY_OUTLIERS_PCT * 100:.0f}% of rows); "
            "RobustScaler recommended instead of StandardScaler."
        )
        recs.append(
            _recommendation(
                "robust_scaler_outliers",
                _new_step("robust_scaler", names),
                reasoning,
                {
                    "items": [
                        {"name": n, "outliers": o, "pct": round(p * 100, 1)} for n, o, p in robust
                    ],
                    "threshold": round(MANY_OUTLIERS_PCT * 100),
                },
            )
        )
    if standard:
        names = [name for name, _, _ in standard]
        details = ", ".join(
            f"{name} (skew={skew:.2f}, kurtosis={kurtosis:.2f})"
            for name, skew, kurtosis in standard
        )
        reasoning = (
            f"{details} — approximately normal distribution (skew and kurtosis "
            "close to 0); StandardScaler recommended."
        )
        recs.append(
            _recommendation(
                "standard_scaler_normal",
                _new_step("standard_scaler", names),
                reasoning,
                {
                    "items": [
                        {"name": n, "skew": round(sk, 2), "kurtosis": round(ku, 2)}
                        for n, sk, ku in standard
                    ]
                },
            )
        )
    return recs


def _pca(columns: list[dict[str, Any]], total_cols: int) -> dict[str, Any] | None:
    if total_cols < MANY_VARIABLES_THRESHOLD:
        return None
    numeric = [c for c in columns if c.get("kind") == "numeric" and not _excluded(c)]
    if not numeric:
        return None
    names = [c["name"] for c in numeric]
    # No eigenvalues are available from the profile, so this is a
    # deliberately conservative heuristic: keep ~a fifth of the numeric
    # features, floored at 2 and capped at 50.
    n_components = min(50, max(2, len(names) // 5))
    reasoning = (
        f"The dataset has {total_cols} columns ({len(names)} numeric) — "
        f"PCA recommended to reduce dimensionality to {n_components} components."
    )
    step = _new_step("pca", names, {"n_components": n_components})
    return _recommendation(
        "pca_many_variables",
        step,
        reasoning,
        {"total": total_cols, "numeric": len(names), "components": n_components},
    )


# --------------------------------------------------------------------- entry


def recommend_steps(
    profile: dict[str, Any], target_column: str | None = None
) -> list[dict[str, Any]]:
    """Return an ordered list of recommended transform steps for ``profile``.

    ``profile`` is the exact JSON-safe shape produced by
    ``_compute_dataset_profile`` (``services/api/pycaret_server/api/
    data_sources.py``): ``{"shape": {"rows", "cols"}, "columns": [...],
    "correlations": {...} | None, ...}``.

    ``target_column``, when given, names the supervised label column.
    It is excluded from every rule (imputation, encoding, scaling,
    PCA, correlation-based removal, and the constant/ID-like drop
    rules) via the same ``_excluded()`` mechanism used for
    constant/ID-like columns — otherwise a near-normal numeric target
    would get StandardScaler/imputation/PCA recommended on it, and a
    categorical target would get One-Hot/Frequency-encoding
    recommended, neither of which makes sense for a label. Omitting it
    preserves the previous (pre-target-awareness) behavior exactly.

    Each returned item is
    ``{"step": {"id", "type", "columns", "params", "enabled"}, "rule": str,
    "reasoning": str, "reason_code": str, "reason_params": dict}``. Order is pipeline-shaped: structural drops →
    imputation → encoding → scaling → dimensionality reduction, so a
    naive "accept everything" produces a runnable pipeline.
    """
    columns = list(profile.get("columns") or [])
    if target_column is not None:
        columns = [
            {**c, "_is_target": True} if c.get("name") == target_column else c for c in columns
        ]
    shape = profile.get("shape") or {}
    n_rows = int(shape.get("rows") or 0)
    total_cols = int(shape.get("cols") or len(columns))
    correlations = profile.get("correlations")

    recs: list[dict[str, Any]] = []

    for rec in (
        _drop_constant_columns(columns),
        _drop_id_like_columns(columns),
        _drop_highly_correlated_columns(columns, correlations),
        _impute_numeric(columns),
        _impute_categorical(columns),
        _one_hot_encoding(columns),
        _frequency_encoding(columns),
    ):
        if rec is not None:
            recs.append(rec)

    recs.extend(_scalers(columns, n_rows))

    pca_rec = _pca(columns, total_cols)
    if pca_rec is not None:
        recs.append(pca_rec)

    return recs
