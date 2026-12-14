"""Analysis procedures return language-neutral codes the web translates."""

from __future__ import annotations

import pandas as pd
import pytest

from pycaret_server.analyses import AnalysisProcedureError, run_analysis


def _df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "g": ["a"] * 6 + ["b"] * 6,
            "x": [1.0, 2.1, 1.7, 2.5, 1.2, 1.9, 4.0, 5.1, 4.7, 5.5, 4.2, 4.9],
            "y": [2.0, 1.0, 4.0, 3.0, 6.0, 5.0, 8.0, 7.0, 9.0, 12.0, 10.0, 11.0],
        }
    )


def test_ttest_result_carries_a_code_and_numbers():
    res = run_analysis("ttest", _df(), {"grouping_column": "g", "measure_column": "x"}).to_dict()
    assert res["interpretation_code"] == "ttest"
    p = res["interpretation_params"]
    assert p["verdict"] == "reject"
    assert p["alpha"] == 0.05
    assert {"p", "diff", "d"} <= set(p)
    # The English prose is kept for API consumers, and is no longer dropped
    # by the old operator-precedence slip.
    assert res["interpretation"].startswith("Reject H0")
    assert "Cohen's d" in res["interpretation"]
    assert res["effect_size_name"] == "cohens_d"


@pytest.mark.parametrize(
    ("kind", "params", "code"),
    [
        ("mannwhitney", {"grouping_column": "g", "measure_column": "x"}, "significance"),
        ("anova_oneway", {"grouping_column": "g", "measure_column": "x"}, "anova"),
        ("kruskal", {"grouping_column": "g", "measure_column": "x"}, "significance"),
        ("paired_ttest", {"column_a": "x", "column_b": "y"}, "paired_ttest"),
    ],
)
def test_other_procedures_have_codes(kind, params, code):
    res = run_analysis(kind, _df(), params).to_dict()
    assert res["interpretation_code"] == code
    assert res["interpretation_params"]["alpha"] == 0.05


def test_ols_has_a_code():
    pytest.importorskip("statsmodels")
    res = run_analysis("ols", _df(), {"response": "y", "predictors": ["x"]}).to_dict()
    assert res["interpretation_code"] == "ols"
    assert {"r2", "r2_adj", "f", "dw"} <= set(res["interpretation_params"])


def test_missing_column_has_a_code():
    with pytest.raises(AnalysisProcedureError) as ei:
        run_analysis("ttest", _df(), {"grouping_column": "nope", "measure_column": "x"})
    assert ei.value.code == "analysis_column_not_found"
    assert ei.value.params == {"column": "nope"}


def test_wrong_group_count_has_a_code():
    df = _df().assign(g=["a", "b", "c"] * 4)
    with pytest.raises(AnalysisProcedureError) as ei:
        run_analysis("ttest", df, {"grouping_column": "g", "measure_column": "x"})
    assert ei.value.code == "analysis_two_levels_required"
    assert ei.value.params == {"count": 3}


def test_unknown_kind_has_a_code():
    with pytest.raises(AnalysisProcedureError) as ei:
        run_analysis("nope", _df(), {})
    assert ei.value.code == "analysis_unknown_kind"
