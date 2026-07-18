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
    assert "constante" in rec["reasoning"].lower()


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
        assert set(rec) == {"step", "rule", "reasoning"}
        step = rec["step"]
        assert set(step) == {"id", "type", "columns", "params", "enabled"}
        assert isinstance(step["id"], str) and step["id"]
        assert isinstance(step["columns"], list) and step["columns"]
        assert isinstance(step["params"], dict)
        assert step["enabled"] is True
        assert isinstance(rec["reasoning"], str) and rec["reasoning"]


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
