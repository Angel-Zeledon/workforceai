"""Pure tests of the stats science tools: in-process runs, closed-form facts, coded errors, one child run."""

from __future__ import annotations

import json
import math
from typing import Any

import pytest

from pycaret_server.science.errors import ToolError
from pycaret_server.science.tools.stats import TOOLS

BY_ID = {t.id: t for t in TOOLS}


def _tool(name: str) -> Any:
    return BY_ID[f"stats.{name}"]


def _run(name: str, **over: Any) -> dict[str, Any]:
    t = _tool(name)
    params = {**t.example, **over}
    return t.run(params)


def _scalar(res: dict[str, Any], label_en: str) -> Any:
    for b in res["blocks"]:
        if b["type"] == "scalars":
            for it in b["items"]:
                lab = it["label"]
                if (lab["en"] if isinstance(lab, dict) else lab) == label_en:
                    return it["value"]
    raise AssertionError(f"no scalar {label_en}")


def _walk(v: Any) -> None:
    if isinstance(v, float):
        assert math.isfinite(v)
    elif isinstance(v, dict):
        for x in v.values():
            _walk(x)
    elif isinstance(v, list):
        for x in v:
            _walk(x)


EXPECTED = {"describe", "normality", "ttest", "anova_oneway", "anova_twoway", "nonparametric", "chi_square", "correlation",
            "regression", "glm", "mixed_model", "multitest", "power", "bootstrap_ci", "bayes_proportion", "bayes_ab",
            "bayes_mean", "bayes_regression"}


def test_catalog_shape() -> None:
    ids = [t.id for t in TOOLS]
    assert len(ids) == len(set(ids))
    assert all(i.startswith("stats.") for i in ids)
    assert EXPECTED <= {i.split(".", 1)[1] for i in ids}
    for t in TOOLS:
        assert t.area == "stats" and t.title["en"] and t.title["es"] and t.summary["en"] and t.summary["es"]
        assert t.example
        for p in t.params:
            for lang in ("en", "es"):
                assert p.label[lang], (t.id, p.name)
                assert 0 < len(p.help[lang]) <= 320, (t.id, p.name, lang, len(p.help[lang]))
            if p.kind == "choice":
                assert p.choices


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.id)
def test_example_runs_with_envelope(tool: Any) -> None:
    res = tool.run(tool.example)
    assert set(res) >= {"blocks", "metrics", "warnings"}
    assert res["blocks"] and all("type" in b for b in res["blocks"])
    assert res["metrics"] and all(isinstance(v, float) and math.isfinite(v) for v in res["metrics"].values())
    _walk(res)
    json.dumps(res, allow_nan=False)


def test_ttest_matches_scipy() -> None:
    from scipy import stats

    t = _tool("ttest")
    cols = t.example["data"]["columns"]
    a = [y for g, y in zip(cols["g"], cols["y"], strict=True) if g == "A"]
    b = [y for g, y in zip(cols["g"], cols["y"], strict=True) if g == "B"]
    ref = stats.ttest_ind(a, b, equal_var=False)
    res = _run("ttest")
    assert res["metrics"]["p_value"] == pytest.approx(ref.pvalue)
    assert res["metrics"]["t"] == pytest.approx(ref.statistic)
    assert res["metrics"]["ci_low"] < res["metrics"]["mean_diff"] < res["metrics"]["ci_high"]
    pooled = _run("ttest", equal_var=True)
    assert pooled["metrics"]["p_value"] == pytest.approx(stats.ttest_ind(a, b).pvalue)
    paired = _run("ttest", mode="paired", value_column="y", value_column2="y2",
                  data={"columns": {"y": a, "y2": b}})
    assert paired["metrics"]["p_value"] == pytest.approx(stats.ttest_rel(a, b).pvalue)
    one = _run("ttest", mode="one_sample", mu0=5.0)
    assert one["metrics"]["df"] == 15


def test_describe_counts_missing() -> None:
    res = _run("describe")
    assert res["metrics"]["n_missing"] == 1.0
    num = res["blocks"][0]
    assert num["rows"][0][1] == 11  # age: 12 rows minus one missing


def test_normality_flags_skewed() -> None:
    skew = [math.exp(i / 5) for i in range(40)]
    res = _run("normality", data={"columns": {"y": skew}}, column="y")
    assert res["metrics"]["shapiro_p"] < 0.05


def test_anova_matches_scipy_and_tukey_signs() -> None:
    from scipy import stats

    t = _tool("anova_oneway")
    cols = t.example["data"]["columns"]
    groups = [[y for g, y in zip(cols["g"], cols["y"], strict=True) if g == lv] for lv in "ABC"]
    ref = stats.f_oneway(*groups)
    res = _run("anova_oneway")
    assert res["metrics"]["F"] == pytest.approx(ref.statistic)
    assert res["metrics"]["p_value"] == pytest.approx(ref.pvalue)
    tukey = next(b for b in res["blocks"] if b["type"] == "table" and b["title"]["en"].startswith("Tukey"))
    assert len(tukey["rows"]) == 3
    for _a, _b, diff, lo, hi, pv, _s in tukey["rows"]:
        assert lo <= diff <= hi and 0 <= pv <= 1


def test_twoway_has_all_terms() -> None:
    res = _run("anova_twoway")
    tab = res["blocks"][0]
    assert len(tab["rows"]) == 4  # A, B, A x B, residual
    assert 0 <= res["metrics"]["p_ab"] <= 1


def test_nonparametric_matches_scipy() -> None:
    from scipy import stats

    t = _tool("nonparametric")
    cols = t.example["data"]["columns"]
    a = [y for g, y in zip(cols["g"], cols["y"], strict=True) if g == "A"]
    b = [y for g, y in zip(cols["g"], cols["y"], strict=True) if g == "B"]
    assert _run("nonparametric")["metrics"]["p_value"] == pytest.approx(stats.mannwhitneyu(a, b).pvalue)
    kw = _run("nonparametric", method="kruskal")
    assert kw["metrics"]["p_value"] == pytest.approx(stats.kruskal(a, b).pvalue)
    wx = _run("nonparametric", method="wilcoxon", value_column="y", value_column2="y2", data={"columns": {"y": a, "y2": b}})
    assert wx["metrics"]["p_value"] == pytest.approx(stats.wilcoxon(a, b).pvalue)


def test_chi_square_and_fisher() -> None:
    from scipy import stats

    res = _run("chi_square")
    obs = [[12, 38], [28, 22]]
    assert res["metrics"]["chi2"] == pytest.approx(stats.chi2_contingency(obs)[0])
    assert res["metrics"]["fisher_p"] == pytest.approx(stats.fisher_exact(obs).pvalue)
    raw = _run("chi_square", mode="raw", row_column="a", col_column="b", data={"columns": {"a": ["x", "x", "y", "y", "x", "y"], "b": ["p", "q", "p", "q", "p", "q"]}})
    assert raw["metrics"]["n"] == 6.0


def test_correlation_matches_scipy() -> None:
    from scipy import stats

    cols = _tool("correlation").example["data"]["columns"]
    res = _run("correlation", columns=["x", "y"])
    ref = stats.pearsonr(cols["x"], cols["y"])
    assert res["metrics"]["r"] == pytest.approx(ref.statistic)
    assert res["metrics"]["p_value"] == pytest.approx(ref.pvalue)
    for m in ("spearman", "kendall"):
        assert _run("correlation", method=m)["metrics"]["max_abs_r"] <= 1.0


def test_regression_matches_closed_form() -> None:
    xs = [float(i) for i in range(1, 11)]
    ys = [3.0 + 2.0 * x + (0.3 if i % 2 else -0.3) for i, x in enumerate(xs)]
    res = _run("regression", data={"columns": {"y": ys, "x": xs}}, y="y", x=["x"])
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    slope = sum((a - mx) * (b - my) for a, b in zip(xs, ys, strict=True)) / sum((a - mx) ** 2 for a in xs)
    assert res["metrics"]["coef_x"] == pytest.approx(slope)
    assert res["metrics"]["coef_Intercept"] == pytest.approx(my - slope * mx)
    assert 0.99 < res["metrics"]["r2"] <= 1.0
    assert any(b["type"] == "equation" for b in res["blocks"])
    cat = _run("regression", data={"columns": {"y": ys, "x": xs, "g": ["a", "b"] * 5}}, categorical=["g"])
    assert "coef_g[b]" in cat["metrics"]
    with pytest.raises(ToolError) as e:
        _run("regression", data={"columns": {"y": ys, "x": xs, "x2": [2 * v for v in xs]}}, x=["x", "x2"])
    assert e.value.code == "science_numeric_failure"


def test_glm_logit_and_poisson() -> None:
    res = _run("glm")
    assert 0 < res["metrics"]["pseudo_r2"] < 1
    assert res["metrics"]["coef_x"] > 0
    table = res["blocks"][0]
    assert table["rows"][1][7] == pytest.approx(math.exp(table["rows"][1][1]))
    counts = [0, 1, 1, 2, 3, 4, 6, 9, 12, 20]
    pois = _run("glm", family="poisson", data={"columns": {"y": counts, "x": list(range(10))}})
    assert pois["metrics"]["coef_x"] > 0
    with pytest.raises(ToolError) as e:
        _run("glm", data={"columns": {"y": [0, 1, 2, 3, 4, 5], "x": [1, 2, 3, 4, 5, 6]}})
    assert e.value.code == "science_bad_input"


def test_mixed_model_icc() -> None:
    res = _run("mixed_model")
    assert 0.0 <= res["metrics"]["icc"] <= 1.0
    assert res["metrics"]["coef_x"] == pytest.approx(0.8, abs=0.2)
    assert res["metrics"]["n_groups"] == 6.0
    slope = _run("mixed_model", random_slope="x")
    assert slope["metrics"]["n_groups"] == 6.0


def test_multitest_values() -> None:
    res = _run("multitest", method="bonferroni", pvalues=[0.01, 0.04, 0.5])
    rows = res["blocks"][1]["rows"]
    assert [r[2] for r in rows] == pytest.approx([0.03, 0.12, 1.0])
    holm = _run("multitest", method="holm", pvalues=[0.01, 0.04, 0.5])
    assert [r[2] for r in holm["blocks"][1]["rows"]] == pytest.approx([0.03, 0.08, 0.5])
    with pytest.raises(ToolError):
        _run("multitest", pvalues=[0.1, 1.5])


def test_power_known_values() -> None:
    res = _run("power")
    assert res["metrics"]["n"] == 64.0  # d=0.5, alpha=.05, power=.8, two-sample
    assert res["metrics"]["power"] >= 0.8
    pw = _run("power", power=None, n=64)
    assert pw["metrics"]["power"] == pytest.approx(0.8015, abs=0.003)
    eff = _run("power", effect_size=None, n=64)
    assert eff["metrics"]["effect_size"] == pytest.approx(0.5, abs=0.02)
    prop = _run("power", test="two_proportions", effect_size=None, p1=0.5, p2=0.65)
    assert 100 < prop["metrics"]["n"] < 300
    anova = _run("power", test="anova_oneway", effect_size=0.25, k_groups=3)
    assert 45 < anova["metrics"]["n"] < 60  # ~52 per group
    with pytest.raises(ToolError) as e:
        _run("power", n=10)  # nothing left to solve for
    assert e.value.code == "science_bad_input"


def test_bootstrap_reproducible_and_brackets() -> None:
    a, b = _run("bootstrap_ci"), _run("bootstrap_ci")
    assert a["metrics"] == b["metrics"]
    assert a["metrics"]["ci_low"] < a["metrics"]["estimate"] < a["metrics"]["ci_high"]
    other = _run("bootstrap_ci", seed=5)
    assert other["metrics"]["ci_low"] != a["metrics"]["ci_low"]
    xs = [float(i) for i in range(20)]
    ys = [v * 2 + (i % 3) for i, v in enumerate(xs)]
    corr = _run("bootstrap_ci", statistic="correlation", numbers=xs, numbers2=ys, method="percentile")
    assert 0.9 < corr["metrics"]["estimate"] <= 1.0


def test_bayes_proportion_closed_form() -> None:
    res = _run("bayes_proportion", successes=18, trials=60, prior_a=2, prior_b=3)
    assert res["metrics"]["posterior_mean"] == pytest.approx((2 + 18) / (2 + 3 + 60))
    assert res["metrics"]["ci_low"] < res["metrics"]["posterior_mean"] < res["metrics"]["ci_high"]
    assert res["metrics"]["hdi_low"] < res["metrics"]["hdi_high"]
    assert 0.0 <= res["metrics"]["prob_above"] <= 1.0
    with pytest.raises(ToolError) as e:
        _run("bayes_proportion", successes=10, trials=5)
    assert e.value.code == "science_bad_input"
    with pytest.raises(ToolError):
        _run("bayes_proportion", successes=-1, trials=5)


def test_bayes_ab() -> None:
    res = _run("bayes_ab")
    assert res["metrics"]["prob_b_better"] > 0.9
    assert res["metrics"]["mean_a"] == pytest.approx((1 + 120) / (2 + 1000))
    assert res["metrics"]["diff_ci_low"] < res["metrics"]["expected_uplift"] < res["metrics"]["diff_ci_high"]
    assert _run("bayes_ab")["metrics"] == res["metrics"]
    even = _run("bayes_ab", successes_b=120, samples=200000)
    assert even["metrics"]["prob_b_better"] == pytest.approx(0.5, abs=0.01)


def test_bayes_mean_matches_t_interval() -> None:
    from scipy import stats

    xs = _tool("bayes_mean").example["numbers"]
    res = _run("bayes_mean")
    ref = stats.t.interval(0.95, len(xs) - 1, loc=sum(xs) / len(xs), scale=stats.sem(xs))
    assert res["metrics"]["ci_low"] == pytest.approx(ref[0])
    assert res["metrics"]["ci_high"] == pytest.approx(ref[1])
    assert res["metrics"]["df"] == len(xs) - 1


def test_bayes_regression_close_to_ols_with_weak_prior() -> None:
    ex = _tool("bayes_regression").example
    ols = _run("regression")
    bay = _run("bayes_regression")
    assert bay["metrics"]["coef_x"] == pytest.approx(ols["metrics"]["coef_x"], abs=0.02)
    assert any(b["type"] == "plot" and any(s["kind"] == "band" for s in b["series"]) for b in bay["blocks"])
    tight = _run("bayes_regression", prior_scale=0.05)
    assert abs(tight["metrics"]["coef_x"]) < abs(bay["metrics"]["coef_x"])
    assert ex["y"] == "y"


def test_survival_and_tost() -> None:
    sv = _run("survival")
    assert 0 <= sv["metrics"]["logrank_p"] <= 1
    tost = _run("tost")
    assert tost["metrics"]["equivalent"] == 1.0
    wide = _run("tost", low=-0.01, upp=0.01)
    assert wide["metrics"]["equivalent"] == 0.0


def test_error_cases() -> None:
    with pytest.raises(ToolError) as e:
        _run("ttest", value_column="nope")
    assert e.value.code == "science_bad_input"
    with pytest.raises(ToolError) as e:
        _run("describe", data={"columns": {}})
    assert e.value.code == "science_bad_input"
    with pytest.raises(ToolError) as e:
        _run("normality", data={"columns": {"y": [None, None, ""]}}, column="y")
    assert e.value.code == "science_bad_input"
    with pytest.raises(ToolError) as e:
        _run("describe", columns=["ghost"])
    assert e.value.code == "science_bad_input"
    with pytest.raises(ToolError) as e:
        _run("power", n=-5, power=None)
    assert e.value.code == "science_bad_input"
    with pytest.raises(ToolError) as e:
        _run("bootstrap_ci", numbers=[1.0, 2.0])
    assert e.value.code == "science_bad_input"
    with pytest.raises(ToolError):
        _run("anova_oneway", group_column=None)
    with pytest.raises(ToolError):
        _run("regression", y=None)


def test_child_process_path() -> None:
    from pycaret_server.science.runner import run_tool

    t = _tool("ttest")
    res = run_tool("stats.ttest", t.example, seconds=30)
    ref = t.run(t.example)
    assert res["metrics"]["p_value"] == pytest.approx(ref["metrics"]["p_value"])
    with pytest.raises(ToolError) as e:
        run_tool("stats.ttest", {**t.example, "value_column": "nope"}, seconds=30)
    assert e.value.code == "science_bad_input"
