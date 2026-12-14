"""Unit tests of the data doctor rules (pure pandas, no HTTP, no database)."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd

from pycaret_server.data_doctor import diagnose


def _codes(report: dict, severity: str | None = None) -> set[str]:
    return {f["code"] for f in report["findings"] if severity in (None, f["severity"])}


def _finding(report: dict, code: str) -> dict:
    (f,) = [f for f in report["findings"] if f["code"] == code]
    return f


def _base(n: int = 400, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    x1, x2 = rng.normal(size=n), rng.normal(size=n)
    y = (x1 + 0.5 * rng.normal(size=n) > 0).astype(int)
    return pd.DataFrame({"x1": x1, "x2": x2, "color": rng.choice(list("abc"), n), "y": y})


def test_clean_data_has_no_blockers_or_warnings() -> None:
    r = diagnose(_base(), "y")
    assert r["task"] == "classification"
    assert r["counts"]["blocker"] == 0
    assert r["counts"]["warning"] == 0
    assert not r["truncated"]


def test_leak_copy_of_target_is_a_blocker_with_drop_fix() -> None:
    df = _base()
    df["label_copy"] = df["y"] * 10
    f = _finding(diagnose(df, "y"), "target_leak")
    assert f["severity"] == "blocker"
    assert "label_copy" in f["columns"]
    assert f["fixes"][0] == {"action": "drop_columns", "params": {"columns": f["columns"]}}


def test_leak_for_a_regression_target() -> None:
    df = _base()
    df["price"] = df["x1"] * 3 + df["x2"]
    df["price_usd"] = df["price"] * 1.1
    r = diagnose(df, "price", "regression")
    assert "price_usd" in _finding(r, "target_leak")["columns"]


def test_column_filled_only_after_the_outcome_is_a_blocker() -> None:
    df = _base()
    df["cancel_date"] = np.where(df["y"] == 1, "2024-03-01", None)
    r = diagnose(df, "y")
    assert "cancel_date" in _finding(r, "after_outcome")["columns"]
    assert _finding(r, "after_outcome")["severity"] == "blocker"


def test_date_with_post_outcome_name_alone_is_info() -> None:
    rng = np.random.default_rng(1)
    df = _base()
    df["closed_at"] = pd.date_range("2024-01-01", periods=len(df), freq="h").astype(str)
    df["closed_at"] = df["closed_at"].sample(frac=1, random_state=1).to_numpy()
    r = diagnose(df, "y")
    f = _finding(r, "date_after_outcome")
    assert f["severity"] == "info"
    del rng


def test_id_constant_and_near_constant_columns() -> None:
    df = _base()
    df["row_id"] = [f"u{i}" for i in range(len(df))]
    df["seq"] = range(1, len(df) + 1)
    df["always"] = "x"
    df["rare"] = ["a"] * (len(df) - 1) + ["b"]
    r = diagnose(df, "y")
    assert set(_finding(r, "id_like")["columns"]) == {"row_id", "seq"}
    assert _finding(r, "constant_column")["columns"] == ["always"]
    assert _finding(r, "near_constant")["columns"] == ["rare"]


def test_many_nulls_and_some_nulls_with_imputation_fix() -> None:
    df = _base()
    rng = np.random.default_rng(2)
    df.loc[rng.random(len(df)) < 0.9, "x2"] = np.nan
    df.loc[rng.random(len(df)) < 0.2, "x1"] = np.nan
    df.loc[rng.random(len(df)) < 0.2, "color"] = None
    r = diagnose(df, "y")
    many = _finding(r, "many_nulls")
    assert many["columns"] == ["x2"] and many["fixes"][0]["action"] == "drop_columns"
    some = _finding(r, "some_nulls")
    steps = {f["params"]["step_params"]["strategy"]: f["params"]["columns"] for f in some["fixes"]}
    assert steps == {"median": ["x1"], "most_frequent": ["color"]}


def test_missing_target_values() -> None:
    df = _base().astype({"y": float})
    df.loc[:39, "y"] = np.nan
    f = _finding(diagnose(df, "y"), "target_missing_values")
    assert f["severity"] == "warning" and f["params"]["pct"] == 10.0
    df.loc[:299, "y"] = np.nan
    assert _finding(diagnose(df, "y"), "target_missing_values")["severity"] == "blocker"


def test_class_imbalance_levels_and_fix() -> None:
    df = _base()
    df["y"] = [1] * 30 + [0] * (len(df) - 30)
    f = _finding(diagnose(df, "y"), "class_imbalance")
    assert f["severity"] == "warning"  # 12:1
    assert f["fixes"][0]["action"] == "set_class_weight"


def test_rare_classes() -> None:
    df = _base()
    df["y"] = ["a"] * 200 + ["b"] * 197 + ["c"] * 2 + ["d"]
    r = diagnose(df, "y")
    assert _finding(r, "rare_class")["fixes"][0]["action"] == "drop_rare_classes"
    assert _finding(r, "rare_class")["severity"] == "blocker"
    assert "few_rows_per_class" not in _codes(r)


def test_few_rows_per_class_offers_fewer_folds() -> None:
    df = _base(100)
    df["y"] = ["a"] * 60 + ["b"] * 34 + ["c"] * 6
    f = _finding(diagnose(df, "y"), "few_rows_per_class")
    assert f["fixes"] == [{"action": "set_folds", "params": {"fold": 6}}]


def test_too_few_rows() -> None:
    assert _finding(diagnose(_base(8), "y"), "too_few_rows")["severity"] == "blocker"
    assert _finding(diagnose(_base(30), "y"), "too_few_rows")["severity"] == "warning"


def test_duplicate_rows() -> None:
    df = pd.concat([_base(300), _base(300).head(60)], ignore_index=True)
    f = _finding(diagnose(df, "y"), "duplicate_rows")
    assert f["params"]["pct"] > 10 and f["severity"] == "warning"


def test_dates_and_numbers_stored_as_text() -> None:
    df = _base()
    n = len(df)
    df["signup"] = pd.date_range("2023-01-01", periods=n, freq="D").strftime("%Y-%m-%d")
    df["amount"] = [str(i * 3) for i in range(n)]
    df["price"] = [f"${i * 2},500.00" for i in range(n)]
    r = diagnose(df, "y")
    assert _finding(r, "dates_as_text")["fixes"][0]["params"]["type"] == "date_extraction"
    nt = _finding(r, "numbers_as_text")
    assert set(nt["columns"]) == {"amount", "price"}
    assert nt["fixes"][0]["params"] == {
        "type": "change_dtype",
        "columns": ["amount"],
        "step_params": {"dtype": "float"},
    }


def test_bad_dates_and_mixed_formats() -> None:
    df = _base()
    n = len(df)
    dates = list(pd.date_range("2023-01-01", periods=n, freq="D").strftime("%Y-%m-%d"))
    for i in range(0, n, 3):
        dates[i] = "sometime soon"
    df["when"] = dates
    mixed = [f"{(i % 28) + 1:02d}/{(i % 12) + 1:02d}/2023" for i in range(n)]
    mixed[0], mixed[1] = "25/03/2023", "03/25/2023"
    df["other"] = mixed
    r = diagnose(df, "y")
    assert "when" in _finding(r, "bad_dates")["columns"]
    assert _finding(r, "mixed_date_formats")["columns"] == ["other"]


def test_high_cardinality_category() -> None:
    df = _base(600)
    df["city"] = [f"city{i % 120}" for i in range(len(df))]
    f = _finding(diagnose(df, "y"), "high_cardinality")
    assert f["fixes"][0]["params"]["type"] == "frequency_encoding"


def test_time_drift_when_the_answer_changes_over_time() -> None:
    df = _base(400)
    df["day"] = pd.date_range("2023-01-01", periods=len(df), freq="D").strftime("%Y-%m-%d")
    df["y"] = [0] * 200 + [1] * 160 + [0] * 40
    f = _finding(diagnose(df, "y"), "time_drift")
    assert f["columns"] == ["day"] and f["severity"] == "warning"


def test_rows_in_time_order_is_info() -> None:
    df = _base(300)
    df["day"] = pd.date_range("2023-01-01", periods=len(df), freq="D").strftime("%Y-%m-%d")
    assert _finding(diagnose(df, "y"), "time_ordered")["severity"] == "info"


def test_without_a_target_only_target_free_checks_run() -> None:
    df = _base()
    df["row_id"] = [f"u{i}" for i in range(len(df))]
    r = diagnose(df)
    assert r["target"] is None and r["task"] is None
    assert "id_like" in _codes(r)
    assert not _codes(r) & {"target_leak", "class_imbalance"}


def test_unknown_target_is_ignored() -> None:
    assert diagnose(_base(), "nope")["target"] is None


def test_findings_are_sorted_blockers_first_and_keys_are_stable() -> None:
    df = _base()
    df["label_copy"] = df["y"]
    df["always"] = 1
    r = diagnose(df, "y")
    order = [f["severity"] for f in r["findings"]]
    assert order == sorted(order, key={"blocker": 0, "warning": 1, "info": 2}.get)
    assert diagnose(df, "y")["findings"][0]["key"] == r["findings"][0]["key"]


def test_caps_rows_and_columns_are_reported() -> None:
    df = _base(3000)
    wide = pd.concat([df, pd.DataFrame(np.random.default_rng(0).normal(size=(3000, 30)), columns=[f"w{i}" for i in range(30)])], axis=1)
    r = diagnose(wide, "y", max_rows=1000, max_columns=10)
    assert r["rows"] == 3000 and abs(r["rows_used"] - 1000) <= 2
    assert r["columns"] == 34 and r["columns_used"] == 10
    assert r["sampled"] is True


def test_time_budget_skips_remaining_checks() -> None:
    r = diagnose(_base(), "y", time_budget=-1)
    assert r["truncated"] and "leak" in r["skipped"] and r["findings"] == []


def test_one_failing_rule_does_not_hide_the_others(monkeypatch) -> None:
    from pycaret_server.data_doctor import checks

    def boom(ctx):
        raise RuntimeError("x")

    monkeypatch.setattr(checks, "CHECKS", [("columns", boom), *checks.CHECKS[:2]])
    r = diagnose(_base(8), "y")
    assert "columns" in r["skipped"] and "too_few_rows" in _codes(r)


def test_a_hundred_thousand_rows_is_fast_enough() -> None:
    rng = np.random.default_rng(0)
    n = 100_000
    df = pd.DataFrame({f"n{i}": rng.normal(size=n) for i in range(15)})
    df["cat"] = rng.choice(list("abcdef"), n)
    df["id"] = np.arange(n)
    df["y"] = (df["n0"] + rng.normal(size=n) > 0).astype(int)
    t = time.monotonic()
    r = diagnose(df, "y")
    assert time.monotonic() - t < 3.5
    assert "id_like" in _codes(r)
