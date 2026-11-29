"""Synthetic copies: shapes, types, no real row, correlations, fake identifiers."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret_server.datasources import samples, synthetic
from pycaret_server.datasources.synthetic import SyntheticError, classify_column, synthesize


@pytest.fixture(scope="module")
def source() -> pd.DataFrame:
    r = np.random.default_rng(0)
    n = 3000
    x = r.normal(50, 10, n)
    y = 2.0 * x + r.normal(0, 8, n)  # strongly correlated with x
    z = r.exponential(3.0, n)  # skewed, independent
    plan = np.where(x > 55, "premium", np.where(x > 45, "standard", "basic"))  # depends on x
    plan = np.where(r.random(n) < 0.1, r.choice(["basic", "standard", "premium"], n), plan)
    rare = np.where(np.arange(n) < 2, "unique_label_" + pd.Series(np.arange(n)).astype(str), "common")
    df = pd.DataFrame(
        {
            "customer_id": [f"CUST-{100000 + i}" for i in range(n)],
            "email": [f"person{i}@realcorp.com" for i in range(n)],
            "full_name": [f"Real Person {i}" for i in range(n)],
            "note": [f"The customer called about issue number {i} and was unhappy" for i in range(n)],
            "x": x.round(2),
            "y": y.round(2),
            "z": z.round(3),
            "age": r.integers(18, 90, n),
            "plan": plan,
            "label": rare,
            "signup": pd.to_datetime("2020-01-01") + pd.to_timedelta(r.integers(0, 1000, n), unit="D"),
            "joined_text": (pd.to_datetime("2021-03-01") + pd.to_timedelta(r.integers(0, 300, n), unit="D"))
            .strftime("%Y-%m-%d"),
            "country": "ES",
            "active": r.random(n) < 0.7,
            "score": np.where(r.random(n) < 0.2, np.nan, r.normal(0, 1, n)),
        }
    )
    return df


def test_kinds_are_detected(source):
    got = synthesize(source, 100, seed=1).kinds
    assert got["customer_id"] == "id"
    assert got["email"] == "email"
    assert got["full_name"] == "name"
    assert got["note"] == "text"
    assert got["x"] == got["y"] == got["z"] == got["score"] == got["age"] == "numeric"
    assert got["plan"] == "category" and got["active"] == "category"
    assert got["signup"] == "datetime" and got["joined_text"] == "datetime_str"
    assert got["country"] == "constant"


def test_shape_columns_and_types_follow_the_source(source):
    out = synthesize(source, 1234, seed=2).frame
    assert out.shape == (1234, source.shape[1])
    assert list(out.columns) == list(source.columns)
    assert pd.api.types.is_integer_dtype(out["age"]) and out["age"].between(18, 89).all()
    assert pd.api.types.is_float_dtype(out["x"])
    assert pd.api.types.is_bool_dtype(out["active"])
    assert pd.api.types.is_datetime64_any_dtype(out["signup"])
    assert out["signup"].between(source["signup"].min(), source["signup"].max()).all()
    assert out["joined_text"].str.fullmatch(r"\d{4}-\d{2}-\d{2}").all()
    assert (out["country"] == "ES").all()
    assert set(out["plan"]) <= {"basic", "standard", "premium"}


def test_marginals_are_kept(source):
    out = synthesize(source, 5000, seed=3).frame
    for col in ("x", "z"):
        assert abs(out[col].mean() - source[col].mean()) < 0.1 * source[col].std()
        assert abs(out[col].std() / source[col].std() - 1) < 0.1
    assert out["x"].min() >= source["x"].min() and out["x"].max() <= source["x"].max()
    share = out["plan"].value_counts(normalize=True)
    src = source["plan"].value_counts(normalize=True)
    assert all(abs(share[k] - src[k]) < 0.05 for k in src.index)
    assert abs(out["score"].isna().mean() - source["score"].isna().mean()) < 0.03
    assert abs(out["active"].mean() - source["active"].mean()) < 0.03
    # decimals are kept
    assert out["x"].round(2).eq(out["x"]).all()


def test_correlations_are_roughly_kept(source):
    out = synthesize(source, 5000, seed=4).frame
    cols = ["x", "y", "z", "age"]
    diff = (source[cols].corr(method="spearman") - out[cols].corr(method="spearman")).abs()
    assert diff.to_numpy().max() < 0.06
    assert out["x"].corr(out["y"]) > 0.85  # the strong pair stays strong


def test_categories_keep_their_link_with_numbers(source):
    out = synthesize(source, 6000, seed=5).frame
    src_gap = source.groupby("plan")["x"].mean()
    out_gap = out.groupby("plan")["x"].mean()
    assert out_gap["premium"] > out_gap["standard"] > out_gap["basic"]
    assert abs(out_gap["premium"] - src_gap["premium"]) < 3


def test_no_original_row_is_copied(source):
    out = synthesize(source, 3000, seed=6).frame
    num = ["x", "y", "z", "score"]
    real = set(map(tuple, source[num].round(6).dropna().to_numpy()))
    fake = list(map(tuple, out[num].round(6).dropna().to_numpy()))
    assert not real & set(fake) or len(real & set(fake)) < 3  # joint rows never repeat
    # no whole row, whatever the columns
    merged = out.drop(columns=["customer_id", "email", "full_name", "note"]).merge(
        source.drop(columns=["customer_id", "email", "full_name", "note"]), how="inner"
    )
    assert len(merged) == 0


def test_identifiers_and_free_text_are_fake_and_never_copied(source):
    out = synthesize(source, 800, seed=7).frame
    for col in ("customer_id", "email", "full_name", "note"):
        assert out[col].is_unique
        assert not set(out[col]) & set(source[col]), col
    assert out["email"].str.endswith("@example.com").all()
    assert "realcorp" not in " ".join(out["email"])
    assert not out["full_name"].str.contains("Real Person").any()
    assert not out["note"].str.contains("unhappy").any()
    assert "CUST-" not in " ".join(out["customer_id"])


def test_rare_values_are_folded(source):
    out = synthesize(source, 3000, seed=8).frame
    assert "unique_label_0" not in set(out["label"]) and "unique_label_1" not in set(out["label"])
    assert set(out["label"]) <= {"common", "other"}


def test_same_seed_same_result_and_other_seed_differs(source):
    a = synthesize(source, 200, seed=9).frame
    b = synthesize(source, 200, seed=9).frame
    c = synthesize(source, 200, seed=10).frame
    pd.testing.assert_frame_equal(a, b)
    assert not a["x"].equals(c["x"])


def test_more_rows_than_the_source_and_one_row(source):
    assert len(synthesize(source.head(50), 500, seed=1).frame) == 500
    assert len(synthesize(source, 1, seed=1).frame) == 1


def test_near_unique_numeric_ids_become_a_fresh_sequence():
    df = pd.DataFrame({"order_id": np.arange(5000, 5100), "v": np.random.default_rng(1).normal(size=100)})
    out = synthesize(df, 100, seed=1)
    assert out.kinds["order_id"] == "id_num"
    assert list(out.frame["order_id"]) == list(range(1, 101))


def test_constant_and_empty_and_high_cardinality_columns():
    r = np.random.default_rng(2)
    n = 400
    codes = r.choice([f"SKU{i:03d}" for i in range(80)], n)
    df = pd.DataFrame({"const": 7, "empty": np.nan, "sku": codes, "v": r.normal(size=n)})
    res = synthesize(df, 300, seed=1)
    assert res.kinds["const"] == "constant" and (res.frame["const"] == 7).all()
    assert res.kinds["sku"] == "high_card"
    assert not set(res.frame["sku"]) & set(codes)  # invented labels
    assert res.frame["sku"].nunique() > 20  # repetition structure kept
    assert res.frame["empty"].isna().all()


def test_correlation_matrix_that_is_not_positive_definite_is_repaired():
    r = np.random.default_rng(3)
    a = r.normal(size=300)
    df = pd.DataFrame({"a": a, "b": a, "c": a * 2, "d": r.normal(size=300)})  # perfectly collinear
    out = synthesize(df, 500, seed=1).frame
    assert out["a"].corr(out["b"]) > 0.99


def test_infinite_values_do_not_break_it():
    df = pd.DataFrame({"a": [1.0, 2.0, np.inf, 4.0, 5.0] * 6, "b": range(30)})
    out = synthesize(df, 50, seed=1).frame["a"].dropna()
    assert len(out) > 0 and np.isfinite(out).all() and out.max() <= 5.0


def test_too_small_source_and_bad_rows_are_coded():
    with pytest.raises(SyntheticError) as ei:
        synthesize(pd.DataFrame({"a": [1, 2, 3]}), 10)
    assert ei.value.code == "synthetic_source_too_small"
    with pytest.raises(SyntheticError) as ei2:
        synthesize(pd.DataFrame({"a": range(50)}), 0)
    assert ei2.value.code == "synthetic_rows_invalid"


def test_classify_column_names_and_values():
    assert classify_column(pd.Series([f"u{i % 7}@b.com" for i in range(30)]), "contact") == "email"
    assert classify_column(pd.Series([f"x{i}" for i in range(50)]), "ref") == "id"
    assert classify_column(pd.Series(["2024-01-05"] * 20 + ["2024-02-06"] * 20), "when") == "datetime_str"
    assert classify_column(pd.Series([True, False] * 20), "flag") == "category"
    assert classify_column(pd.Series(["a", "b"] * 20), "k") == "category"
    assert classify_column(pd.Series([f"+34 6{i:08d}" for i in range(40)]), "phone") == "phone"


@pytest.mark.parametrize("sid", ["churn_sim", "anes96", "support_tickets_sim", "statecrime", "co2", "grunfeld"])
def test_gallery_datasets_can_be_copied(sid):
    df = samples.build(sid)
    out = synthesize(df, 300, seed=1)
    assert out.frame.shape == (300, df.shape[1])
    assert list(out.frame.columns) == list(df.columns)


def test_synthetic_module_has_no_new_dependencies():
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(synthetic))
    mods = {
        (n.module or "").split(".")[0] if isinstance(n, ast.ImportFrom) else a.name.split(".")[0]
        for n in ast.walk(tree)
        if isinstance(n, (ast.Import, ast.ImportFrom))
        for a in (n.names if isinstance(n, ast.Import) else [None])
    }
    assert mods <= {"__future__", "re", "dataclasses", "typing", "numpy", "pandas", "scipy"}
