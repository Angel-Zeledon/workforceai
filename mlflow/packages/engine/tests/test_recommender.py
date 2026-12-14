"""Tests for the deterministic recommendation engine (sub-project C).

Fixtures are hand-built dicts shaped exactly like
``services/api/pycaret_server/api/data_sources.py::_compute_dataset_profile``'s
output, so no pandas/DB/server dependency is needed here — the engine
module is pure ``profile: dict -> list[dict]``.
"""

from __future__ import annotations

from typing import Any

from pycaret.steps.recommender import recommend_steps


def _col(
    name: str,
    kind: str = "numeric",
    *,
    missing: int = 0,
    n_rows: int = 100,
    unique: int | None = None,
    is_constant: bool = False,
    is_id_like: bool = False,
    stats: dict[str, Any] | None = None,
    top_values: list[dict] | None = None,
) -> dict[str, Any]:
    if unique is None:
        unique = 1 if is_constant else n_rows if is_id_like else 5
    return {
        "name": name,
        "dtype": "float64" if kind == "numeric" else "object",
        "kind": kind,
        "missing": missing,
        "missing_pct": missing / max(1, n_rows),
        "unique": unique,
        "cardinality_pct": unique / max(1, n_rows - missing),
        "is_constant": is_constant,
        "is_id_like": is_id_like,
        "stats": stats,
        "histogram": [],
        "top_values": top_values or [],
        "sample_values": [],
    }


def _numeric_stats(
    *,
    skew: float = 0.0,
    kurtosis: float = 0.0,
    outliers_iqr: int = 0,
    mean: float = 10.0,
    std: float = 2.0,
) -> dict[str, Any]:
    return {
        "min": mean - 3 * std,
        "max": mean + 3 * std,
        "mean": mean,
        "median": mean,
        "std": std,
        "skew": skew,
        "kurtosis": kurtosis,
        "q1": mean - std,
        "q3": mean + std,
        "zeros_pct": 0.0,
        "outliers_iqr": outliers_iqr,
    }


def _profile(columns: list[dict], *, n_rows: int = 100, correlations=None) -> dict:
    return {
        "name": "test.csv",
        "shape": {"rows": n_rows, "cols": len(columns)},
        "memory_bytes": 1000,
        "duplicates": 0,
        "missing_total": sum(c["missing"] for c in columns),
        "missing_pct": 0.0,
        "type_counts": {
            "numeric": sum(1 for c in columns if c["kind"] == "numeric"),
            "categorical": sum(1 for c in columns if c["kind"] == "categorical"),
            "datetime": sum(1 for c in columns if c["kind"] == "datetime"),
            "boolean": sum(1 for c in columns if c["kind"] == "boolean"),
            "text": sum(1 for c in columns if c["kind"] == "text"),
        },
        "columns": columns,
        "correlations": correlations,
        "warnings": [],
        "sample": [],
    }


def _rules(recs: list[dict]) -> set[str]:
    return {r["rule"] for r in recs}


def _find(recs: list[dict], rule: str) -> dict:
    matches = [r for r in recs if r["rule"] == rule]
    assert len(matches) == 1, f"expected exactly one {rule!r} recommendation, got {matches}"
    return matches[0]


# --------------------------------------------------------------------- rules


def test_drop_constant_columns():
    profile = _profile(
        [
            _col("region", kind="categorical", is_constant=True),
            _col("age", stats=_numeric_stats()),
        ]
    )
    recs = recommend_steps(profile)
    rec = _find(recs, "drop_constant_columns")
    assert rec["step"]["type"] == "drop_columns"
    assert rec["step"]["columns"] == ["region"]
    assert rec["step"]["enabled"] is True
    assert "region" in rec["reasoning"]
    assert "constant" in rec["reasoning"].lower()


def test_drop_id_like_columns():
    profile = _profile(
        [
            _col("customer_id", kind="categorical", is_id_like=True, unique=100),
            _col("age", stats=_numeric_stats()),
        ]
    )
    recs = recommend_steps(profile)
    rec = _find(recs, "drop_id_like_columns")
    assert rec["step"]["type"] == "drop_columns"
    assert rec["step"]["columns"] == ["customer_id"]
    assert "customer_id" in rec["reasoning"]


def test_constant_column_not_double_recommended_as_id_like():
    # A single-row dataset makes unique == n_rows == 1 == constant too;
    # must only ever appear in the constant-drop step.
    profile = _profile(
        [_col("flag", kind="categorical", is_constant=True, is_id_like=True, unique=1)],
        n_rows=1,
    )
    recs = recommend_steps(profile)
    assert _rules(recs) == {"drop_constant_columns"}
    rec = _find(recs, "drop_constant_columns")
    assert rec["step"]["columns"] == ["flag"]


def test_drop_highly_correlated_columns():
    profile = _profile(
        [
            _col("a", stats=_numeric_stats()),
            _col("b", stats=_numeric_stats()),
            _col("c", stats=_numeric_stats()),
        ],
        correlations={
            "columns": ["a", "b", "c"],
            "matrix": [
                [1.0, 0.98, 0.1],
                [0.98, 1.0, 0.05],
                [0.1, 0.05, 1.0],
            ],
        },
    )
    recs = recommend_steps(profile)
    rec = _find(recs, "drop_highly_correlated_columns")
    assert rec["step"]["type"] == "correlation_removal"
    assert set(rec["step"]["columns"]) == {"a", "b"}
    assert rec["step"]["params"] == {"threshold": 0.95}
    assert "a" in rec["reasoning"] and "b" in rec["reasoning"]


def test_no_correlation_recommendation_below_threshold():
    profile = _profile(
        [
            _col("a", stats=_numeric_stats()),
            _col("b", stats=_numeric_stats()),
        ],
        correlations={
            "columns": ["a", "b"],
            "matrix": [[1.0, 0.5], [0.5, 1.0]],
        },
    )
    recs = recommend_steps(profile)
    assert "drop_highly_correlated_columns" not in _rules(recs)


def test_no_correlation_recommendation_when_none():
    profile = _profile([_col("a", stats=_numeric_stats())], correlations=None)
    recs = recommend_steps(profile)
    assert "drop_highly_correlated_columns" not in _rules(recs)


def test_numeric_imputation_uses_median():
    profile = _profile(
        [_col("income", missing=10, stats=_numeric_stats())],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    rec = _find(recs, "impute_numeric")
    assert rec["step"]["type"] == "imputation"
    assert rec["step"]["columns"] == ["income"]
    assert rec["step"]["params"] == {"strategy": "median"}
    assert "income" in rec["reasoning"]


def test_categorical_imputation_uses_most_frequent():
    profile = _profile(
        [_col("city", kind="categorical", missing=5, unique=8)],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    rec = _find(recs, "impute_categorical")
    assert rec["step"]["type"] == "imputation"
    assert rec["step"]["columns"] == ["city"]
    assert rec["step"]["params"] == {"strategy": "most_frequent"}


def test_no_imputation_when_no_missing_values():
    profile = _profile(
        [
            _col("income", missing=0, stats=_numeric_stats()),
            _col("city", kind="categorical", missing=0, unique=8),
        ]
    )
    recs = recommend_steps(profile)
    assert "impute_numeric" not in _rules(recs)
    assert "impute_categorical" not in _rules(recs)


def test_one_hot_encoding_for_low_cardinality():
    profile = _profile([_col("color", kind="categorical", unique=4)])
    recs = recommend_steps(profile)
    rec = _find(recs, "one_hot_low_cardinality")
    assert rec["step"]["type"] == "one_hot_encoding"
    assert rec["step"]["columns"] == ["color"]
    assert "4" in rec["reasoning"]


def test_frequency_encoding_for_high_cardinality():
    profile = _profile([_col("zip_code", kind="categorical", unique=500, n_rows=1000)])
    recs = recommend_steps(profile)
    rec = _find(recs, "frequency_high_cardinality")
    assert rec["step"]["type"] == "frequency_encoding"
    assert rec["step"]["columns"] == ["zip_code"]
    assert "500" in rec["reasoning"]


def test_mid_cardinality_gets_no_encoding_recommendation():
    profile = _profile([_col("category", kind="categorical", unique=15)])
    recs = recommend_steps(profile)
    assert "one_hot_low_cardinality" not in _rules(recs)
    assert "frequency_high_cardinality" not in _rules(recs)


def test_robust_scaler_for_many_outliers():
    profile = _profile(
        [_col("income", stats=_numeric_stats(outliers_iqr=12))],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    rec = _find(recs, "robust_scaler_outliers")
    assert rec["step"]["type"] == "robust_scaler"
    assert rec["step"]["columns"] == ["income"]
    assert "12" in rec["reasoning"]
    assert "standard_scaler_normal" not in _rules(recs)


def test_standard_scaler_for_approximately_normal():
    profile = _profile(
        [_col("age", stats=_numeric_stats(skew=0.1, kurtosis=-0.2, outliers_iqr=0))],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    rec = _find(recs, "standard_scaler_normal")
    assert rec["step"]["type"] == "standard_scaler"
    assert rec["step"]["columns"] == ["age"]
    assert "robust_scaler_outliers" not in _rules(recs)


def test_skewed_column_without_outliers_gets_no_scaler_recommendation():
    profile = _profile(
        [_col("weird", stats=_numeric_stats(skew=3.0, kurtosis=8.0, outliers_iqr=1))],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    assert "standard_scaler_normal" not in _rules(recs)
    assert "robust_scaler_outliers" not in _rules(recs)


def test_numeric_column_with_no_stats_does_not_crash():
    # An all-missing numeric column has stats=None in the real profile.
    profile = _profile([_col("empty", missing=100, stats=None)], n_rows=100)
    recs = recommend_steps(profile)
    assert isinstance(recs, list)


def test_pca_recommended_for_hundreds_of_variables():
    columns = [_col(f"f{i}", stats=_numeric_stats()) for i in range(120)]
    profile = _profile(columns, n_rows=500)
    recs = recommend_steps(profile)
    rec = _find(recs, "pca_many_variables")
    assert rec["step"]["type"] == "pca"
    assert len(rec["step"]["columns"]) == 120
    assert rec["step"]["params"]["n_components"] >= 2
    assert rec["step"]["params"]["n_components"] <= 50
    assert "120" in rec["reasoning"]


def test_no_pca_recommendation_for_few_columns():
    columns = [_col(f"f{i}", stats=_numeric_stats()) for i in range(5)]
    profile = _profile(columns)
    recs = recommend_steps(profile)
    assert "pca_many_variables" not in _rules(recs)


def test_constant_and_id_like_columns_excluded_from_other_rules():
    profile = _profile(
        [
            _col("id", kind="categorical", is_id_like=True, unique=100, missing=0),
            _col("region", kind="categorical", is_constant=True, missing=5),
        ],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    assert "impute_categorical" not in _rules(recs)
    assert "one_hot_low_cardinality" not in _rules(recs)
    assert _rules(recs) == {"drop_constant_columns", "drop_id_like_columns"}


def test_every_recommendation_has_reasoning_and_step_shape():
    profile = _profile(
        [
            _col("region", kind="categorical", is_constant=True),
            _col("income", missing=10, stats=_numeric_stats(outliers_iqr=12)),
            _col("color", kind="categorical", unique=4),
        ],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    assert recs, "expected at least one recommendation"
    for rec in recs:
        assert set(rec) == {"step", "rule", "reasoning", "reason_code", "reason_params"}
        step = rec["step"]
        assert set(step) == {"id", "type", "columns", "params", "enabled"}
        assert isinstance(step["id"], str) and step["id"]
        assert isinstance(step["columns"], list) and step["columns"]
        assert isinstance(step["params"], dict)
        assert step["enabled"] is True
        assert isinstance(rec["reasoning"], str) and rec["reasoning"]


# --------------------------------------------------------------- target column


def test_target_column_excluded_from_standard_scaler_recommendation():
    # A near-normal numeric target would otherwise get StandardScaler
    # recommended on it, which makes no sense for a supervised label.
    profile = _profile(
        [_col("price", stats=_numeric_stats(skew=0.1, kurtosis=-0.2, outliers_iqr=0))],
        n_rows=100,
    )
    recs = recommend_steps(profile, target_column="price")
    assert "standard_scaler_normal" not in _rules(recs)


def test_target_column_still_recommended_against_when_omitted():
    # Backward compatibility: omitting target_column changes nothing.
    profile = _profile(
        [_col("price", stats=_numeric_stats(skew=0.1, kurtosis=-0.2, outliers_iqr=0))],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    assert "standard_scaler_normal" in _rules(recs)


def test_target_column_excluded_from_encoding_recommendations():
    # A categorical target should not get One-Hot/Frequency-encoding
    # recommended on it.
    profile = _profile(
        [
            _col("label", kind="categorical", unique=3),
            _col("wide_label", kind="categorical", unique=500, n_rows=1000),
        ],
        n_rows=1000,
    )
    recs = recommend_steps(profile, target_column="label")
    assert "one_hot_low_cardinality" not in _rules(recs)
    # wide_label is untouched and still recommended.
    assert "frequency_high_cardinality" in _rules(recs)

    recs_omitted = recommend_steps(profile)
    assert "one_hot_low_cardinality" in _rules(recs_omitted)


def test_target_column_excluded_from_imputation_and_pca():
    columns = [_col(f"f{i}", stats=_numeric_stats()) for i in range(119)]
    columns.append(_col("feature_with_missing", missing=10, stats=_numeric_stats()))
    columns.append(_col("target", missing=10, stats=_numeric_stats()))
    profile = _profile(columns, n_rows=500)

    recs = recommend_steps(profile, target_column="target")
    impute_rec = _find(recs, "impute_numeric")
    assert impute_rec["step"]["columns"] == ["feature_with_missing"]
    assert "target" not in impute_rec["step"]["columns"]
    pca_rec = _find(recs, "pca_many_variables")
    assert "target" not in pca_rec["step"]["columns"]


def test_target_column_excluded_from_correlation_removal():
    profile = _profile(
        [
            _col("a", stats=_numeric_stats()),
            _col("target", stats=_numeric_stats()),
        ],
        correlations={
            "columns": ["a", "target"],
            "matrix": [
                [1.0, 0.98],
                [0.98, 1.0],
            ],
        },
    )
    recs = recommend_steps(profile, target_column="target")
    assert "drop_highly_correlated_columns" not in _rules(recs)


def test_target_column_excluded_from_constant_and_id_like_drop():
    # Even if the target happens to look constant or ID-like, it must
    # never be recommended for removal — it's the label, not a feature.
    profile = _profile(
        [
            _col("target", kind="categorical", is_constant=True),
            _col("other_id", kind="categorical", is_id_like=True, unique=100),
            _col("age", stats=_numeric_stats()),
        ],
        n_rows=100,
    )
    recs = recommend_steps(profile, target_column="target")
    assert "drop_constant_columns" not in _rules(recs)
    rec = _find(recs, "drop_id_like_columns")
    assert rec["step"]["columns"] == ["other_id"]


def test_unknown_target_column_name_is_a_no_op():
    # If target_column doesn't match any column name, nothing changes.
    profile = _profile(
        [_col("age", stats=_numeric_stats(skew=0.1, kurtosis=-0.2))],
        n_rows=100,
    )
    recs_with = recommend_steps(profile, target_column="does_not_exist")
    recs_without = recommend_steps(profile)
    assert _rules(recs_with) == _rules(recs_without)


# ------------------------------------------------------------- threshold edges


def test_cardinality_threshold_boundaries():
    # LOW_CARDINALITY_MAX_UNIQUE = 10 (inclusive upper bound for one-hot).
    # HIGH_CARDINALITY_MIN_UNIQUE = 20 (exclusive lower bound for frequency).
    profile = _profile(
        [
            _col("u10", kind="categorical", unique=10),
            _col("u11", kind="categorical", unique=11),
            _col("u20", kind="categorical", unique=20),
            _col("u21", kind="categorical", unique=21, n_rows=1000),
        ],
        n_rows=1000,
    )
    recs = recommend_steps(profile)
    one_hot_cols = set(_find(recs, "one_hot_low_cardinality")["step"]["columns"])
    freq_cols = set(_find(recs, "frequency_high_cardinality")["step"]["columns"])

    # unique=10 -> one-hot (at the inclusive boundary).
    assert "u10" in one_hot_cols
    # unique=11 -> neither (the deliberate gap between the two cutoffs).
    assert "u11" not in one_hot_cols and "u11" not in freq_cols
    # unique=20 -> neither (not <= 10, not > 20).
    assert "u20" not in one_hot_cols and "u20" not in freq_cols
    # unique=21 -> frequency encoding (strictly above 20).
    assert "u21" in freq_cols


def test_normality_skew_threshold_boundaries():
    # NORMAL_SKEW_MAX = 0.5 (inclusive), kurtosis held at 0 (well within
    # its own cutoff) so only the skew boundary is exercised.
    profile = _profile(
        [
            _col("skew_050", stats=_numeric_stats(skew=0.5, kurtosis=0.0)),
            _col("skew_051", stats=_numeric_stats(skew=0.51, kurtosis=0.0)),
            _col("skew_neg050", stats=_numeric_stats(skew=-0.5, kurtosis=0.0)),
            _col("skew_neg051", stats=_numeric_stats(skew=-0.51, kurtosis=0.0)),
        ],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    standard_cols = set(_find(recs, "standard_scaler_normal")["step"]["columns"])
    assert "skew_050" in standard_cols
    assert "skew_051" not in standard_cols
    assert "skew_neg050" in standard_cols
    assert "skew_neg051" not in standard_cols


def test_normality_kurtosis_threshold_boundaries():
    # NORMAL_KURTOSIS_MAX = 1.0 (inclusive), skew held at 0.
    profile = _profile(
        [
            _col("kurt_100", stats=_numeric_stats(skew=0.0, kurtosis=1.0)),
            _col("kurt_101", stats=_numeric_stats(skew=0.0, kurtosis=1.01)),
            _col("kurt_neg100", stats=_numeric_stats(skew=0.0, kurtosis=-1.0)),
            _col("kurt_neg101", stats=_numeric_stats(skew=0.0, kurtosis=-1.01)),
        ],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    standard_cols = set(_find(recs, "standard_scaler_normal")["step"]["columns"])
    assert "kurt_100" in standard_cols
    assert "kurt_101" not in standard_cols
    assert "kurt_neg100" in standard_cols
    assert "kurt_neg101" not in standard_cols


def test_outliers_pct_threshold_boundaries():
    # MANY_OUTLIERS_PCT = 0.05, strictly-above triggers RobustScaler.
    # n_rows=100 so outliers_iqr counts map 1:1 onto percentage points.
    profile = _profile(
        [
            _col("out_05", stats=_numeric_stats(outliers_iqr=5, skew=0.0, kurtosis=0.0)),
            _col("out_06", stats=_numeric_stats(outliers_iqr=6, skew=0.0, kurtosis=0.0)),
        ],
        n_rows=100,
    )
    recs = recommend_steps(profile)
    robust_cols = set(_find(recs, "robust_scaler_outliers")["step"]["columns"])
    standard_cols = set(_find(recs, "standard_scaler_normal")["step"]["columns"])

    # Exactly at 5% -> not "many outliers" -> falls through to normality
    # check (skew/kurtosis both 0) -> StandardScaler.
    assert "out_05" not in robust_cols
    assert "out_05" in standard_cols
    # Strictly above 5% -> RobustScaler, never StandardScaler.
    assert "out_06" in robust_cols
    assert "out_06" not in standard_cols


def test_correlation_threshold_boundaries():
    # HIGH_CORRELATION_THRESHOLD = 0.95, strictly-above triggers removal.
    profile = _profile(
        [
            _col("a", stats=_numeric_stats()),
            _col("b", stats=_numeric_stats()),
            _col("c", stats=_numeric_stats()),
            _col("d", stats=_numeric_stats()),
        ],
        correlations={
            "columns": ["a", "b", "c", "d"],
            "matrix": [
                [1.0, 0.95, 0.0, 0.0],
                [0.95, 1.0, 0.0, 0.0],
                [0.0, 0.0, 1.0, 0.96],
                [0.0, 0.0, 0.96, 1.0],
            ],
        },
    )
    recs = recommend_steps(profile)
    rec = _find(recs, "drop_highly_correlated_columns")
    involved = set(rec["step"]["columns"])
    # r=0.95 exactly -> not "highly correlated" -> a/b excluded.
    assert "a" not in involved and "b" not in involved
    # r=0.96 -> strictly above threshold -> c/d included.
    assert "c" in involved and "d" in involved


def test_many_variables_pca_threshold_boundary():
    # MANY_VARIABLES_THRESHOLD = 100, at/above triggers PCA.
    cols_99 = [_col(f"f{i}", stats=_numeric_stats()) for i in range(99)]
    profile_99 = _profile(cols_99, n_rows=500)
    recs_99 = recommend_steps(profile_99)
    assert "pca_many_variables" not in _rules(recs_99)

    cols_100 = [_col(f"f{i}", stats=_numeric_stats()) for i in range(100)]
    profile_100 = _profile(cols_100, n_rows=500)
    recs_100 = recommend_steps(profile_100)
    assert "pca_many_variables" in _rules(recs_100)


def test_pipeline_order_drops_before_impute_before_encode_before_scale_before_pca():
    columns = [_col(f"f{i}", stats=_numeric_stats()) for i in range(120)]
    columns += [
        _col("region", kind="categorical", is_constant=True),
        _col("income", missing=10, stats=_numeric_stats(outliers_iqr=60)),
        _col("age", stats=_numeric_stats(skew=0.0, kurtosis=0.0)),
        _col("color", kind="categorical", unique=4),
        _col("zip_code", kind="categorical", unique=500, n_rows=1000),
        _col("city", kind="categorical", missing=5, unique=8),
    ]
    profile = _profile(columns, n_rows=1000)
    recs = recommend_steps(profile)
    order = [r["rule"] for r in recs]

    def idx(rule: str) -> int:
        return order.index(rule)

    assert idx("drop_constant_columns") < idx("impute_numeric")
    assert idx("impute_numeric") < idx("one_hot_low_cardinality")
    assert idx("impute_categorical") < idx("frequency_high_cardinality")
    assert idx("one_hot_low_cardinality") < idx("robust_scaler_outliers")
    assert idx("frequency_high_cardinality") < idx("standard_scaler_normal")
    assert idx("robust_scaler_outliers") < idx("pca_many_variables")


# ------------------------------------------------------- localisable reasons


def _every_rule_profile() -> dict:
    columns = [
        _col("const", kind="categorical", is_constant=True),
        _col("uid", is_id_like=True),
        _col("inc", missing=5, stats=_numeric_stats(outliers_iqr=40)),
        _col("age", missing=2, stats=_numeric_stats(skew=0.1, kurtosis=0.1)),
        _col("color", kind="categorical", unique=4, missing=3),
        _col("city", kind="categorical", unique=500),
    ] + [
        _col(f"f{i}", stats=_numeric_stats(outliers_iqr=1, skew=5, kurtosis=9)) for i in range(120)
    ]
    corr = {"columns": ["inc", "age"], "matrix": [[1.0, 0.99], [0.99, 1.0]]}
    return _profile(columns, n_rows=500, correlations=corr)


def test_every_recommendation_carries_reason_code_and_params():
    recs = recommend_steps(_every_rule_profile())
    assert _rules(recs) == _ALL_RULES
    for rec in recs:
        assert rec["reason_code"] == rec["rule"]
        assert isinstance(rec["reason_params"], dict) and rec["reason_params"]


_ALL_RULES = {
    "drop_constant_columns",
    "drop_id_like_columns",
    "drop_highly_correlated_columns",
    "impute_numeric",
    "impute_categorical",
    "one_hot_low_cardinality",
    "frequency_high_cardinality",
    "robust_scaler_outliers",
    "standard_scaler_normal",
    "pca_many_variables",
}


def _camel(code: str) -> str:
    head, *rest = code.split("_")
    return head + "".join(p.title() for p in rest)


def test_every_reason_code_has_en_and_es_strings():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "i18n" / "locales"
    emitted = {r["reason_code"] for r in recommend_steps(_every_rule_profile())}
    assert emitted == _ALL_RULES
    for lang in ("en", "es"):
        rec = json.loads((root / lang / "runs.json").read_text(encoding="utf-8"))["recommendations"]
        for code in emitted:
            key = _camel(code)
            assert rec["reason"].get(key) or rec["reason"].get(key + "_other"), (
                f"{lang}: missing reason.{key}"
            )
            assert rec["rule"].get(key), f"{lang}: missing rule.{key}"
