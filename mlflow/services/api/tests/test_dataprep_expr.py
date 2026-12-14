"""The safe formula language of Prepare data: values, errors and every escape attempt."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
import pytest

from pycaret_server.dataprep import expr
from pycaret_server.dataprep.errors import DataPrepError, Deadline


@pytest.fixture
def df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "a": [1, 2, 3, 4],
            "b": [10.0, 0.0, 2.5, np.nan],
            "name": ["Ann", "bob", None, "Cy Lee"],
            "when": ["2024-01-15", "2024-02-29 13:00:00", "2023-12-31", None],
            "ok": [True, False, True, False],
            "total sales": [5, 6, 7, 8],
        }
    )


def ev(text: str, frame: pd.DataFrame) -> list:
    out = expr.evaluate(text, frame)
    return [None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in out]


def code_of(text: str, frame: pd.DataFrame | None = None) -> str:
    with pytest.raises(DataPrepError) as e:
        expr.evaluate(text, frame if frame is not None else pd.DataFrame({"a": [1, 2]}))
    return e.value.code


# ------------------------------------------------------------------ values


def test_arithmetic_and_precedence(df):
    assert ev("1 + 2 * 3", df) == [7, 7, 7, 7]
    assert ev("(1 + 2) * 3", df) == [9, 9, 9, 9]
    assert ev("-2 ^ 2", df) == [-4] * 4  # minus binds looser than ^
    assert ev("2 ^ 3 ^ 2", df) == [512] * 4  # right associative
    assert ev("2 ** 3", df) == [8] * 4
    assert ev("a * 2 + 1", df) == [3, 5, 7, 9]
    assert ev("7 % 4", df) == [3] * 4
    assert ev("a / 2", df) == [0.5, 1, 1.5, 2]


def test_whole_number_results_are_integers_and_decimals_stay(df):
    out = expr.evaluate("a * 2", df)
    assert str(out.dtype) == "Int64"
    out = expr.evaluate("a / 3", df)
    assert out.dtype.kind == "f"


def test_division_by_zero_is_empty_not_infinite(df):
    assert ev("a / b", df) == [0.1, None, 1.2, None]


def test_columns_with_spaces_use_brackets(df):
    assert ev("[total sales] + a", df) == [6, 8, 10, 12]


def test_comparisons_and_logic(df):
    assert ev("a >= 2 and a < 4", df) == [False, True, True, False]
    assert ev("a == 1 or a == 4", df) == [True, False, False, True]
    assert ev("not ok", df) == [False, True, False, True]
    assert ev("a <> 2", df) == [True, False, True, True]
    assert ev("name == 'bob'", df) == [False, True, False, False]
    assert ev("a > 2.5", df) == [False, False, True, True]


def test_if_coalesce_isnull(df):
    assert ev("if(a > 2, 'big', 'small')", df) == ["small", "small", "big", "big"]
    assert ev("coalesce(b, 0)", df) == [10, 0, 2.5, 0]
    assert ev("isnull(b)", df) == [False, False, False, True]
    assert ev("notnull(name)", df) == [True, True, False, True]
    assert ev("isin(a, 1, 3)", df) == [True, False, True, False]


def test_math_functions(df):
    assert ev("round(2.567, 1)", df) == [2.6] * 4
    assert ev("floor(2.9)", df) == [2] * 4
    assert ev("ceil(2.1)", df) == [3] * 4
    assert ev("abs(-3)", df) == [3] * 4
    assert ev("sqrt(16)", df) == [4] * 4
    assert ev("sqrt(0 - 1)", df) == [None] * 4
    assert ev("log(0)", df) == [None] * 4
    assert ev("least(a, 3)", df) == [1, 2, 3, 3]
    assert ev("greatest(a, 3)", df) == [3, 3, 3, 4]


def test_date_parts(df):
    assert ev("year(when)", df) == [2024, 2024, 2023, None]
    assert ev("month(when)", df) == [1, 2, 12, None]
    assert ev("day(when)", df) == [15, 29, 31, None]
    assert ev("dayofweek(when)", df) == [0, 3, 6, None]  # Monday = 0
    assert ev("quarter(when)", df) == [1, 1, 4, None]
    assert ev("hour(when)", df) == [0, 13, 0, None]
    got = ev("days_between('2024-01-01', when)", df)
    assert got[0] == 14 and got[2] == -1 and got[3] is None
    assert got[1] == pytest.approx(59 + 13 / 24)


def test_date_comparison_with_text_literal(df):
    assert ev("to_date(when) >= '2024-01-01'", df) == [True, True, False, False]


def test_text_functions(df):
    assert ev("lower(name)", df) == ["ann", "bob", None, "cy lee"]
    assert ev("upper(name)", df) == ["ANN", "BOB", None, "CY LEE"]
    assert ev("len(name)", df) == [3, 3, None, 6]
    assert ev("contains(name, 'o')", df) == [False, True, False, False]
    assert ev("startswith(name, 'C')", df) == [False, False, False, True]
    assert ev("endswith(name, 'b')", df) == [False, True, False, False]
    assert ev("trim('  x ')", df) == ["x"] * 4
    assert ev("replace(name, 'Ann', 'Anne')", df) == ["Anne", "bob", None, "Cy Lee"]
    assert ev("concat(name, '-', to_text(a))", df) == ["Ann-1", "bob-2", None, "Cy Lee-4"]


def test_contains_is_not_a_regex(df):
    frame = pd.DataFrame({"s": ["a.c", "abc"]})
    assert ev("contains(s, '.')", frame) == [True, False]
    assert ev("contains(s, '(')", frame) == [False, False]  # no regex error


def test_to_number(df):
    frame = pd.DataFrame({"s": ["1", "2.5", "x"]})
    assert ev("to_number(s)", frame) == [1, 2.5, None]


# ---------------------------------------------------------------- escapes


@pytest.mark.parametrize(
    "text",
    [
        "__import__('os').system('id')",
        "__import__('os')",
        "[a].__class__",
        "a.real",
        "'x'.upper()",
        "().__class__.__bases__",
        "a.__class__",
        "name.upper()",
        "1 .real",
    ],
)
def test_no_attribute_access_or_dunder_names(text, df):
    assert code_of(text, df) == "dataprep_expr_forbidden"


@pytest.mark.parametrize(
    "text",
    [
        "eval('1')",
        "exec('1')",
        "open('x')",
        "getattr(a, 'b')",
        "compile('1','','eval')",
        "print(1)",
        "os(1)",
    ],
)
def test_unknown_functions_are_refused(text, df):
    assert code_of(text, df) == "dataprep_expr_unknown_function"


@pytest.mark.parametrize(
    "text",
    [
        "lambda: 1",
        "a if a else b",
        "[x for x in a]",
        "a; b",
        "a = 1",
        "{1: 2}",
        "a[0]",
        "`a`",
        "a$",
        "1 +",
    ],
)
def test_other_python_syntax_is_a_syntax_error(text, df):
    assert code_of(text, df) in ("dataprep_expr_syntax", "dataprep_expr_unknown_column")


def test_constant_huge_exponent_is_refused_at_parse_time(df):
    assert code_of("2 ^ 100", df) == "dataprep_expr_exponent"
    assert code_of("2 ** 99999999", df) == "dataprep_expr_exponent"
    assert code_of("2 ^ -100", df) == "dataprep_expr_exponent"
    assert code_of("10 ^ (0 - 65)", df) in ("dataprep_expr_exponent",)


def test_computed_and_column_exponents_are_refused_at_run_time():
    frame = pd.DataFrame({"x": [2, 3], "y": [1, 1000]})
    assert code_of("x ^ y", frame) == "dataprep_expr_exponent"
    assert code_of("9 ^ 9 ^ 9", frame) == "dataprep_expr_exponent"
    assert code_of("x ^ (y * 1000)", frame) == "dataprep_expr_exponent"


def test_largest_allowed_exponent_never_wraps_or_raises():
    frame = pd.DataFrame({"x": [10, 2]})
    out = expr.evaluate("x ^ 64", frame)
    assert out.iloc[0] == pytest.approx(1e64) and out.iloc[1] == 2.0**64
    assert expr.evaluate("9999999999999999999999 * 9999999999999999999999", frame).notna().all()


def test_size_caps():
    frame = pd.DataFrame({"a": [1]})
    assert code_of("1" + " + 1" * 400, frame) == "dataprep_expr_too_complex"  # nodes / length
    assert code_of("(" * 60 + "1" + ")" * 60, frame) == "dataprep_expr_too_complex"
    assert code_of("a" + " " * 2000, frame) == "dataprep_expr_too_complex"
    assert code_of("'" + "x" * 600 + "'", frame) == "dataprep_expr_too_complex"
    assert code_of("not " * 60 + "true", frame) == "dataprep_expr_too_complex"
    assert code_of("- " * 60 + "1", frame) == "dataprep_expr_too_complex"


def test_deadline_stops_a_long_evaluation():
    frame = pd.DataFrame({"a": range(10)})
    deadline = Deadline(0.001)
    time.sleep(0.05)
    with pytest.raises(DataPrepError) as e:
        expr.evaluate("a + a + a + a", frame, deadline)
    assert e.value.code == "dataprep_timeout"


def test_empty_and_non_text_input():
    assert code_of("", pd.DataFrame({"a": [1]})) == "dataprep_expr_syntax"
    assert code_of("   ", pd.DataFrame({"a": [1]})) == "dataprep_expr_syntax"


# ------------------------------------------------------------------ errors


def test_unknown_column(df):
    assert code_of("zzz + 1", df) == "dataprep_expr_unknown_column"
    assert code_of("[nope]", df) == "dataprep_expr_unknown_column"


def test_type_errors_name_the_problem(df):
    assert code_of("name + 1", df) == "dataprep_expr_type"
    assert code_of("name > 1", df) == "dataprep_expr_type"
    assert code_of("lower(a)", df) == "dataprep_expr_type"
    assert code_of("if(a, 1, 2)", df) == "dataprep_expr_type"
    assert code_of("if(ok, 1, 'x')", df) == "dataprep_expr_type"
    assert code_of("not a", df) == "dataprep_expr_type"


def test_null_literal_comparison_points_to_isnull(df):
    assert code_of("a == null", df) == "dataprep_expr_null_compare"


def test_function_arity(df):
    assert code_of("lower()", df) == "dataprep_expr_arity"
    assert code_of("if(1, 2)", df) == "dataprep_expr_arity"
    assert code_of("round(1, 2, 3)", df) == "dataprep_expr_arity"


def test_chained_comparison_needs_and(df):
    assert code_of("1 < a < 3", df) == "dataprep_expr_syntax"


def test_columns_used():
    ast = expr.parse("if([x y] > 1, lower(name), concat(a, 'k'))")
    assert expr.columns_used(ast) == {"x y", "name", "a"}


def test_error_messages_are_formatted():
    with pytest.raises(DataPrepError) as e:
        expr.parse("foo(1)")
    assert "foo" in e.value.message and "{" not in e.value.message


# ------------------------------------------- growth bounds and the tokenizer


def test_nested_replace_cannot_multiply_a_cell_without_bound():
    big = "'" + "b" * 60 + "'"
    one = f"replace(name, 'a', {big})"  # x60: allowed
    assert expr.parse(one)
    three = f"replace(replace(replace(name, 'a', {big}), 'a', {big}), 'a', {big})"
    with pytest.raises(DataPrepError) as e:
        expr.parse(three)
    assert e.value.code == "dataprep_expr_too_complex"
    eight = "'" + "c" * 8 + "'"
    nest = f"replace(replace(replace(name, 'a', {eight}), 'a', {eight}), 'a', {eight})"
    assert code_of(nest) == "dataprep_expr_too_complex"  # 8 x 8 x 8 = 512 > 64


def test_nested_concat_grows_too_and_long_literals_are_refused():
    inner = "concat(a, a, a, a)"
    assert expr.parse(f"concat({inner}, {inner})")  # x8
    c16 = f"concat({inner}, {inner}, {inner}, {inner})"
    assert expr.parse(f"concat({c16}, {c16}, {c16}, {c16})")  # x64
    assert code_of(f"concat({c16}, {c16}, {c16}, {c16}, {c16})") == "dataprep_expr_too_complex"
    assert code_of(f"concat(name, '{'z' * 65}')") == "dataprep_expr_too_complex"
    assert code_of(f"replace(name, 'a', '{'z' * 65}')") == "dataprep_expr_too_complex"


def test_a_result_cell_over_the_character_cap_is_refused_at_run_time(df):
    frame = pd.DataFrame({"t": ["a" * 2000, "short"]})
    new = "'" + "b" * 64 + "'"
    assert code_of(f"replace(t, 'a', {new})", frame) == "dataprep_text_too_long"
    assert ev("replace(t, 'a', 'bb')", frame)[1] == "short"
    wide = pd.DataFrame({"t": ["a" * 60_000]})
    assert code_of("concat(t, t)", wide) == "dataprep_text_too_long"


@pytest.mark.parametrize("text", ["1 + \u00b2", "\u2460 + 1", "\u0663", "a \u00b2"])
def test_odd_digit_characters_are_a_syntax_error_not_a_crash(text):
    assert code_of(text) == "dataprep_expr_syntax"


def test_replace_needs_literal_text_so_growth_is_known_before_running():
    lit = "'" + "b" * 60 + "'"
    computed = f"concat({lit}, {lit}, {lit}, {lit}, {lit}, {lit}, {lit}, {lit})"
    for text in (
        f"replace(name, 'a', {computed})",  # computed replacement: ~480x growth hidden
        "replace(name, name, 'x')",
        "replace(name, 'a', name)",
        "replace(name, '', 'x')",
    ):
        assert code_of(text) == "dataprep_expr_type", text


def test_replace_and_concat_check_the_size_before_building_the_result():
    wide = pd.DataFrame({"t": ["a" * 50_000, "a"]})
    assert code_of("replace(t, 'a', 'bbb')", wide) == "dataprep_text_too_long"  # 150 000 > cap
    assert code_of("concat(t, t, t)", wide) == "dataprep_text_too_long"
    assert ev("replace(t, 'a', 'b')", wide)[1] == "b"
