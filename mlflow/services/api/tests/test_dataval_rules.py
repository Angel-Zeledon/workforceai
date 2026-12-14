"""Data validation rules: pure functions over a DataFrame."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from pycaret_server.dataval import rules

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": [1, 2, 3, 4],
            "amount": [10.0, 20.0, None, 40.0],
            "city": ["a", "b", "b", "c"],
            "email": ["a@x.com", "b@x.com", "bad", "d@x.com"],
            "start": ["2024-01-01"] * 4,
            "end": ["2024-01-02", "2023-12-31", "2024-01-03", "2024-01-04"],
        }
    )


def run(rule: dict, df: pd.DataFrame | None = None, **ctx) -> dict:
    (norm,) = rules.normalize_rules([rule])
    return rules.evaluate(frame() if df is None else df, norm, rules.Context(now=NOW, **ctx))


def test_not_null_has_a_tolerance():
    assert run({"type": "not_null", "column": "amount"})["status"] == "fail"
    ok = run({"type": "not_null", "column": "amount", "max_null_pct": 30})
    assert ok["status"] == "pass" and ok["params"]["nulls"] == 1


def test_unique_and_range_and_allowed_set():
    assert run({"type": "unique", "columns": ["id"]})["status"] == "pass"
    dup = run({"type": "unique", "columns": ["city"]})
    assert dup["status"] == "fail" and dup["code"] == "duplicates" and dup["params"]["violations"] == 1
    assert run({"type": "range", "column": "amount", "min": 15, "max": 50})["status"] == "fail"
    assert run({"type": "range", "column": "amount", "min": 15, "max_violation_pct": 50})["status"] == "pass"
    bad = run({"type": "allowed_set", "column": "city", "values": ["a", "b"]})
    assert bad["status"] == "fail" and bad["examples"] == ["c"]
    assert run({"type": "allowed_set", "column": "id", "values": [1.0, 2, 3, 4]})["status"] == "pass"


def test_a_warn_rule_never_reports_fail():
    r = run({"type": "allowed_set", "column": "city", "values": ["a"], "severity": "warn"})
    assert r["status"] == "warn" and r["severity"] == "warn"


def test_regex_row_count_cross_column_and_required_if():
    assert run({"type": "regex", "column": "email", "pattern": r"[^@]+@[^@]+\.com"})["status"] == "fail"
    assert run({"type": "regex", "column": "email", "pattern": r".*", "max_violation_pct": 0})["status"] == "pass"
    assert run({"type": "row_count", "min": 5})["status"] == "fail"
    assert run({"type": "row_count", "min": 4, "max": 10})["status"] == "pass"
    cc = run({"type": "cross_column", "left": "start", "op": "<", "right": "end"})
    assert cc["status"] == "fail" and cc["params"]["violations"] == 1
    ri = run({"type": "required_if", "column": "amount", "when_column": "city", "when_equals": "b"})
    assert ri["status"] == "fail" and ri["params"]["checked"] == 2 and ri["params"]["violations"] == 1


def test_column_exists_type_and_missing_column():
    assert run({"type": "column_exists", "column": "id"})["status"] == "pass"
    miss = run({"type": "column_exists", "column": "nope"})
    assert miss["status"] == "fail" and miss["code"] == "column_missing"
    assert run({"type": "column_type", "column": "id", "dtype": "integer"})["status"] == "pass"
    assert run({"type": "column_type", "column": "amount", "dtype": "integer"})["status"] == "pass"
    assert run({"type": "column_type", "column": "city", "dtype": "numeric"})["status"] == "fail"
    assert run({"type": "column_type", "column": "start", "dtype": "datetime"})["status"] == "pass"
    assert run({"type": "column_type", "column": "email", "dtype": "datetime"})["status"] == "fail"
    assert run({"type": "range", "column": "nope", "min": 0})["code"] == "column_missing"


def test_freshness_by_version_age_and_by_column():
    old = NOW - timedelta(hours=48)
    assert run({"type": "freshness", "max_age_hours": 24}, produced_at=old)["status"] == "fail"
    assert run({"type": "freshness", "max_age_hours": 72}, produced_at=old)["status"] == "pass"
    stale = run({"type": "freshness", "max_age_hours": 24, "column": "end"})
    assert stale["status"] == "fail" and stale["code"] == "stale"
    assert run({"type": "freshness", "max_age_hours": 24}, produced_at=None)["status"] == "pass"


def test_distribution_psi_and_ks_against_a_reference():
    rng = np.random.default_rng(0)
    ref = pd.DataFrame({"x": rng.normal(0, 1, 2000)})
    same = pd.DataFrame({"x": rng.normal(0, 1, 2000)})
    shifted = pd.DataFrame({"x": rng.normal(3, 1, 2000)})
    for method in ("psi", "ks"):
        rule = {"type": "distribution", "column": "x", "method": method}
        assert run(rule, same, reference=lambda: ref)["status"] == "pass"
        res = run(rule, shifted, reference=lambda: ref)
        assert res["status"] == "fail" and res["code"] == "drift", method
    none = run({"type": "distribution", "column": "x"}, same)
    assert none["status"] == "pass" and none["code"] == "no_reference"
    cats = pd.DataFrame({"c": ["a"] * 90 + ["b"] * 10})
    flipped = pd.DataFrame({"c": ["a"] * 10 + ["b"] * 90})
    assert run({"type": "distribution", "column": "c"}, flipped, reference=lambda: cats)["status"] == "fail"
    assert run({"type": "distribution", "column": "c", "method": "ks"}, flipped, reference=lambda: cats)["code"] == "ks_needs_numbers"


def test_ks_helpers():
    a = np.arange(100.0)
    assert rules.ks_statistic(a, a) == 0
    assert rules.ks_statistic(a, a + 1000) == 1
    assert rules.ks_pvalue(1.0, 100, 100) < 1e-6
    assert rules.ks_pvalue(0.0, 100, 100) == 1.0


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "nope"},
        {"type": "not_null", "column": "a", "severity": "loud"},
        {"type": "range", "column": "a"},
        {"type": "range", "column": "a", "min": 5, "max": 1},
        {"type": "not_null", "column": "a", "extra": 1},
        {"type": "regex", "column": "a", "pattern": "(a+)+$"},
        {"type": "regex", "column": "a", "pattern": "(a|aa)*b"},
        {"type": "regex", "column": "a", "pattern": "["},
        {"type": "regex", "column": "a", "pattern": "a" * 300},
        {"type": "allowed_set", "column": "a", "values": []},
        {"type": "cross_column", "left": "a", "op": "~", "right": "b"},
        {"type": "distribution", "column": "a", "warn_at": 5, "fail_at": 1},
        "not an object",
    ],
)
def test_invalid_rules_are_refused(bad):
    with pytest.raises(rules.RuleInvalid):
        rules.normalize_rules([bad])


def test_rules_get_unique_ids_and_a_cap():
    out = rules.normalize_rules([{"type": "not_null", "column": "a"}, {"type": "not_null", "column": "a"}])
    assert len({r["id"] for r in out}) == 2
    with pytest.raises(rules.RuleInvalid):
        rules.normalize_rules([{"type": "row_count", "min": 1}] * (rules.MAX_RULES + 1))


def test_a_rule_that_cannot_run_is_reported_not_raised():
    res = rules.evaluate(frame(), {"type": "range", "column": "city", "min": 1, "severity": "fail", "id": "r"},
                         rules.Context(now=NOW))
    assert res["status"] == "fail"  # text is not a number: every value is out of range


def test_suggested_rules_pass_on_the_data_they_came_from():
    rng = np.random.default_rng(1)
    df = pd.DataFrame(
        {
            "id": range(100),
            "amount": rng.normal(50, 10, 100).round(2),
            "qty": rng.integers(1, 9, 100),
            "tier": rng.choice(["gold", "silver", "bronze"], 100),
            "note": [None if i % 4 == 0 else "x" for i in range(100)],
            "flag": rng.choice([True, False], 100),
        }
    )
    suggested = rules.normalize_rules(rules.suggest_rules(df))
    kinds = {r["type"] for r in suggested}
    assert {"row_count", "column_exists", "not_null", "range", "allowed_set", "unique", "column_type"} <= kinds
    status, results = rules.evaluate_all(df, suggested, rules.Context(now=NOW))
    assert status != "fail", [r for r in results if r["status"] == "fail"]
    with_ref = rules.suggest_rules(df, has_reference=True)
    assert any(r["type"] == "distribution" for r in with_ref)


def test_column_stats():
    st = rules.column_stats(frame())
    assert st["amount"]["null_pct"] == 25.0 and st["amount"]["max"] == 40.0 and st["city"]["distinct"] == 3
