"""Science core: parameter readers, result envelope, LaTeX to MathML, reports export, sweep expansion."""

from __future__ import annotations

import datetime as dt
import json
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

from pycaret_server.science import catalog, latex, params, reports, result, sweeps
from pycaret_server.science.errors import CODES, ToolError

MATHML = "{http://www.w3.org/1998/Math/MathML}"


def test_numbers_accept_lists_and_strings_and_reject_garbage():
    assert params.numbers({"x": "1, 2.5; 3,5"}, "x") == [1.0, 2.5, 3.0, 5.0]
    assert params.numbers({"x": [1, "2"]}, "x") == [1.0, 2.0]
    with pytest.raises(ToolError) as e:
        params.numbers({"x": "1 a"}, "x")
    assert e.value.code == "science_bad_input" and e.value.es != e.value.en
    with pytest.raises(ToolError):
        params.numbers({"x": [1, float("nan")]}, "x")
    with pytest.raises(ToolError):
        params.numbers({"x": [1]}, "x", min_len=2)


def test_number_integer_choice_bounds():
    assert params.number({"a": "2,5"}, "a") == 2.5
    assert params.integer({"a": 3.0}, "a") == 3
    with pytest.raises(ToolError):
        params.integer({"a": 3.5}, "a")
    with pytest.raises(ToolError):
        params.number({"a": 11}, "a", lo=0, hi=10)
    assert params.choice({}, "m", ["a", "b"], "a") == "a"
    with pytest.raises(ToolError):
        params.choice({"m": "z"}, "m", ["a", "b"])


def test_table_and_columns():
    t = params.table({"data": {"columns": {"x": [1, 2, 3], "y": [1, None, "4,5"]}}})
    assert params.float_column(t, "y") == [1.0, 4.5]
    with pytest.raises(ToolError):
        params.table({"data": {"columns": {"x": [1], "y": [1, 2]}}})
    with pytest.raises(ToolError):
        params.column(t, "nope")


def test_result_is_json_safe():
    out = result.finish(
        [result.table("t", ["a"], [[float("nan"), 1.0]]), result.scalars("s", [("k", float("inf"), "m")])],
        {"ok": 1, "bad": float("nan"), "text": "x"},
    )
    json.dumps(out, allow_nan=False)
    assert out["metrics"] == {"ok": 1.0}


def test_error_codes_are_closed():
    with pytest.raises(ValueError):
        ToolError("made_up", "x")
    assert CODES["science_missing_dependency"] == 501


def test_latex_to_mathml_covers_common_math_and_never_emits_script():
    ml = latex.to_mathml(r"\frac{a}{b}+\sqrt{x^2}=\sum_{i=1}^{n} x_i")
    root = ET.fromstring(ml)
    tags = {el.tag.removeprefix(MATHML) for el in root.iter()}
    assert {"mfrac", "msqrt", "msup", "munderover", "msub"} <= tags
    m = ET.fromstring(latex.to_mathml("\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}"))
    assert len(list(m.iter(MATHML + "mtr"))) == 2
    hostile = latex.to_mathml("<script>alert(1)</script>\\alpha \\unknowncmd{x}")
    assert "<script" not in hostile
    ET.fromstring(hostile)  # still well-formed
    assert "α" in hostile
    ET.fromstring(latex.to_mathml("{" * 500))  # no crash on pathological nesting


def _run():
    return SimpleNamespace(
        id="r1", tool="stats.ttest", name="My test", params={"data": {"columns": {"x": [1]}}, "alpha": 0.05},
        created_at=dt.datetime(2026, 12, 14, 10, 0),
        result={"blocks": [
            result.table({"en": "Table", "es": "Tabla"}, ["a", {"en": "b", "es": "be"}], [[1.5, "x|y"]]),
            result.scalars("S", [("p", 0.01, None)]),
            result.equation("e", r"t=\frac{\bar x}{s}"),
            result.plot("P", [result.series("s", [1, 2, 3], [1, 4, 9])]),
        ]},
    )


BLOCKS = [{"type": "heading", "text": "Intro"}, {"type": "text", "text": "Hello **bold** and $x^2$.\n\n- a\n- b"},
          {"type": "equation", "latex": "E=mc^2"}, {"type": "run", "run_id": "r1"}]


@pytest.mark.parametrize("fmt", ["md", "tex", "html"])
def test_report_exports(fmt):
    out = reports.export("Rep <1>", BLOCKS, {"r1": _run()}, fmt, "es")
    assert "Ejecutado el" in out and "stats.ttest" in out and "<data>" in out
    if fmt == "tex":
        assert "\\begin{equation*}" in out and "\\usepackage{amsmath,amssymb}" in out and "\\textbf{bold}" in out
    if fmt == "html":
        assert "<script" not in out and "<math" in out and "Rep &lt;1&gt;" in out
    if fmt == "md":
        assert "$$\nE=mc^2\n$$" in out


def test_report_validation_and_format():
    assert reports.clean_blocks(BLOCKS) == BLOCKS
    with pytest.raises(Exception) as e:
        reports.clean_blocks([{"type": "script", "text": "x"}])
    assert getattr(e.value, "code", "") == "science_bad_input"
    with pytest.raises(Exception) as e2:
        reports.export("n", [], {}, "pdf", "en")
    assert e2.value.code == "science_export_format"


def test_sweep_expand_grid_lhs_sobol(monkeypatch):
    tool = SimpleNamespace(
        id="t.x", params=(SimpleNamespace(name="a", kind="number"), SimpleNamespace(name="n", kind="integer"), SimpleNamespace(name="s", kind="text")),
    )
    monkeypatch.setattr(catalog, "get", lambda tid: tool if tid == "t.x" else None)
    pts = sweeps.expand("t.x", [{"param": "a", "mode": "linear", "start": 0, "stop": 1, "count": 3}, {"param": "n", "mode": "values", "values": [1, 2]}], "grid", None, 0, 100)
    assert len(pts) == 6 and pts[0] == {"a": 0.0, "n": 1.0} and pts[-1] == {"a": 1.0, "n": 2.0}
    log = sweeps.expand("t.x", [{"param": "a", "mode": "log", "start": 1, "stop": 100, "count": 3}], "grid", None, 0, 100)
    assert [round(p["a"], 6) for p in log] == [1.0, 10.0, 100.0]
    lhs = sweeps.expand("t.x", [{"param": "a", "mode": "linear", "start": 0, "stop": 1}], "lhs", 20, 1, 100)
    assert sorted(int(p["a"] * 20) for p in lhs) == list(range(20))  # one point per stratum
    assert lhs == sweeps.expand("t.x", [{"param": "a", "mode": "linear", "start": 0, "stop": 1}], "lhs", 20, 1, 100)  # seeded
    with pytest.raises(Exception) as e:
        sweeps.expand("t.x", [{"param": "a", "mode": "linear", "start": 0, "stop": 1, "count": 50}, {"param": "n", "mode": "linear", "start": 1, "stop": 5, "count": 5}], "grid", None, 0, 100)
    assert e.value.code == "science_cap_reached"
    with pytest.raises(Exception) as e2:
        sweeps.expand("t.x", [{"param": "s", "mode": "values", "values": [1]}], "grid", None, 0, 100)
    assert e2.value.code == "science_sweep_invalid"
    sob = sweeps.expand("t.x", [{"param": "a", "mode": "linear", "start": 0, "stop": 1}, {"param": "n", "mode": "linear", "start": 1, "stop": 9}], "sobol", 8, 0, 100)
    assert len(sob) == 8 and all(float(p["n"]).is_integer() for p in sob)
