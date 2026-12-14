"""Pure tests of the chem science tools (no DB, no app, no files)."""

from __future__ import annotations

import pytest

from pycaret_server.science import runner
from pycaret_server.science.errors import ToolError
from pycaret_server.science.tools import _chem_formula as cf
from pycaret_server.science.tools import chem

T = {t.id: t for t in chem.TOOLS}


def _scal(res, label_en):
    for b in res["blocks"]:
        if b["type"] == "scalars":
            for it in b["items"]:
                if it["label"]["en"] == label_en:
                    return it["value"]
    raise AssertionError(label_en)


def test_catalog_shape():
    ids = [t.id for t in chem.TOOLS]
    assert len(ids) == len(set(ids))
    assert all(i.startswith("chem.") for i in ids)
    for t in chem.TOOLS:
        assert t.area == "chem" and t.example is not None
        for lang in ("en", "es"):
            assert t.title[lang] and t.summary[lang]
        for p in t.params:
            for lang in ("en", "es"):
                assert 0 < len(p.help[lang]) <= 320, (t.id, p.name)
                assert p.label[lang]


def test_formula_parser():
    c, q = cf.parse_formula("CuSO4.5H2O")
    assert c == {"Cu": 1, "S": 1, "O": 9, "H": 10} and q == 0
    assert cf.molar_mass(c) == pytest.approx(249.68, abs=0.01)
    c, q = cf.parse_formula("Fe(CN)6^4-")
    assert c == {"Fe": 1, "C": 6, "N": 6} and q == -4
    assert cf.molar_mass(cf.parse_formula("H2O")[0]) == pytest.approx(18.015, abs=0.001)
    assert cf.parse_formula("Ca(OH)2")[0] == {"Ca": 1, "O": 2, "H": 2}
    assert cf.hill_formula({"C": 2, "H": 6, "O": 1}) == "C2H6O"
    for bad in ("", "Xx2", "H2(O", "SO42-", "h2o"):
        with pytest.raises(cf.ChemFormulaError):
            cf.parse_formula(bad)


def test_isotope_pattern():
    peaks, _ = cf.isotope_pattern(cf.parse_formula("C2H5Br")[0], 4)
    assert peaks[0][1] == pytest.approx(100.0) or peaks[1][1] == pytest.approx(100.0)
    assert abs(peaks[0][0] - 107.958) < 0.01
    methane, _ = cf.isotope_pattern({"C": 1, "H": 4}, 3)
    assert methane[1][1] == pytest.approx(1.1, abs=0.2)


def test_balance_and_equation():
    assert cf.balance(*cf.parse_equation("CH4 + O2 -> CO2 + H2O")) == [1, 2, 1, 2]
    assert cf.balance(*cf.parse_equation("Fe + O2 -> Fe2O3")) == [4, 3, 2]
    assert cf.balance(*cf.parse_equation("KMnO4 + HCl -> KCl + MnCl2 + H2O + Cl2")) == [2, 16, 2, 2, 8, 5]
    with pytest.raises(cf.ChemFormulaError):
        cf.balance(*cf.parse_equation("H2 -> O2"))


def test_smiles_estimator():
    def mass(s):
        c, _ = cf.smiles_composition(s)
        return cf.hill_formula(c), cf.molar_mass(c)

    assert mass("CCO")[0] == "C2H6O" and mass("CCO")[1] == pytest.approx(46.07, abs=0.01)
    f, m = mass("CC(=O)Oc1ccccc1C(=O)O")
    assert f == "C9H8O4" and m == pytest.approx(180.16, abs=0.01)
    assert mass("Cn1cnc2c1c(=O)n(C)c(=O)n2C")[0] == "C8H10N4O2"
    assert mass("c1ccoc1")[0] == "C4H4O"
    assert mass("c1cc[nH]c1")[0] == "C4H5N"
    for bad in ("C1CC", "CC(", "C(C)(C)(C)(C)C", "Q"):
        with pytest.raises(cf.ChemFormulaError):
            cf.smiles_composition(bad)


def test_formula_mass_tool():
    res = T["chem.formula_mass"].run({"formula": "CuSO4.5H2O"})
    assert res["metrics"]["molar_mass"] == pytest.approx(249.68, abs=0.01)
    assert _scal(res, "Hill formula") == "CuH10O9S"
    with pytest.raises(ToolError) as ei:
        T["chem.formula_mass"].run({"formula": "Zz9"})
    assert ei.value.code == "science_bad_input"


def test_stoichiometry_tool():
    res = T["chem.stoichiometry"].run({"equation": "CH4 + O2 -> CO2 + H2O", "amounts": "CH4 = 16 g\nO2 = 48 g",
                                       "yield_product": "CO2", "actual_yield_g": 22})
    assert _scal(res, "Limiting reagent") == "O2"
    # 48 g O2 = 1.5 mol -> 0.75 mol CO2 = 33.0 g; 22 g is 66.7 %
    assert res["metrics"]["percent_yield"] == pytest.approx(22 / (0.75 * 44.009) * 100, rel=1e-3)
    with pytest.raises(ToolError) as ei:
        T["chem.stoichiometry"].run({"equation": "H2 -> O2"})
    assert ei.value.code == "science_numeric_failure"
    with pytest.raises(ToolError):
        T["chem.stoichiometry"].run({"equation": "H2 + O2 -> H2O", "amounts": "N2 = 3 g"})


def test_validate_works_with_or_without_rdkit():
    res = T["chem.validate"].run({"smiles": "CCO\nC1CC(\nc1ccccc1"})
    rows = res["blocks"][0]["rows"]
    assert [r[2] for r in rows] == [True, False, True]
    assert rows[0][4] == "C2H6O" and rows[0][5] == pytest.approx(46.07, abs=0.01)
    assert rows[1][7]
    assert res["metrics"]["n_invalid"] == 1
    with pytest.raises(ToolError):
        T["chem.validate"].run({"smiles": ""})
    with pytest.raises(ToolError) as ei:
        T["chem.validate"].run({"smiles": ["C"] * 5001})
    assert ei.value.code == "science_too_large"


def test_missing_rdkit_is_coded(monkeypatch):
    monkeypatch.setattr(chem, "_have_rdkit", lambda: False)
    res = T["chem.validate"].run({"smiles": "CC(=O)Oc1ccccc1C(=O)O"})
    assert res["blocks"][0]["rows"][0][4] == "C9H8O4"
    assert res["warnings"]

    import sys

    monkeypatch.setitem(sys.modules, "rdkit", None)
    with pytest.raises(ToolError) as ei:
        T["chem.descriptors"].run({"smiles": "CCO"})
    assert ei.value.code == "science_missing_dependency"


def test_rdkit_descriptors_and_rules():
    pytest.importorskip("rdkit")
    res = T["chem.descriptors"].run({"smiles": "CC(=O)Oc1ccccc1C(=O)O\nCn1cnc2c1c(=O)n(C)c(=O)n2C\nnot a smiles", "qed": True})
    rows = res["blocks"][0]["rows"]
    asp, caf, bad = rows
    assert asp[2] == pytest.approx(180.16, abs=0.01)
    assert asp[3] == pytest.approx(1.31, abs=0.02)
    # caffeine TPSA: 58.44 in older RDKit, 61.82 since the 2025 aromatic-N contributions; both are RDKit's own.
    assert caf[5] == pytest.approx(58.44, abs=0.05) or caf[5] == pytest.approx(61.82, abs=0.05)
    assert asp[15]["en"] == "pass" and 0 < asp[17] < 1
    assert bad[2] is None and bad[18]
    pr = T["chem.property_rules"].run({"smiles": "c1ccccc1\nCCCCCCCC"})
    benz = pr["blocks"][1]["rows"][0]
    assert benz[6] == pytest.approx(1.0)
    assert benz[7] == pytest.approx(0.16 - 0.63 * benz[3] - 0.0062 * benz[2] + 0.0 - 0.74, abs=1e-6)


def test_rdkit_validate_canonical_and_depict_and_similarity():
    pytest.importorskip("rdkit")
    v = T["chem.validate"].run({"smiles": "OCC\nc1ccccc1"})
    assert v["blocks"][0]["rows"][0][3] == "CCO" and v["blocks"][0]["rows"][0][4] == "C2H6O"
    d = T["chem.depict"].run({"smiles": "CC(=O)Oc1ccccc1C(=O)O", "highlight": "C(=O)O"})
    mol = d["blocks"][0]
    assert mol["type"] == "molecule" and "<svg" in mol["svg"] and "<script" not in mol["svg"].lower()
    assert d["metrics"]["n_highlighted"] >= 3
    s = T["chem.fingerprint_similarity"].run({"query": "CCO", "library": "CCO\nCCCO\nc1ccccc1\nbad(("})
    rows = s["blocks"][0]["rows"]
    assert rows[0][2] == "CCO" and rows[0][4] == pytest.approx(1.0)
    assert any(b["type"] == "heatmap" for b in s["blocks"])
    ss = T["chem.substructure"].run({"smarts": "C(=O)[OH]", "smiles": "CC(=O)O\nCCO\nOC(=O)c1ccccc1C(=O)O"})
    assert [r[2] for r in ss["blocks"][0]["rows"]] == [True, False, True]
    assert ss["blocks"][0]["rows"][2][3] == 2 or ss["blocks"][0]["rows"][2][3] >= 1
    with pytest.raises(ToolError):
        T["chem.substructure"].run({"smarts": "C(", "smiles": "CCO"})


def test_svg_cleaning():
    assert "script" not in chem._clean_svg('<svg><script>alert(1)</script><rect onclick="x()" /></svg>')
    assert "onclick" not in chem._clean_svg('<svg><rect onclick="x()" /></svg>')


def test_qsar_example_and_caps():
    pytest.importorskip("rdkit")
    pytest.importorskip("sklearn")
    ex = T["chem.qsar_model"].example
    res = T["chem.qsar_model"].run(ex)
    assert "random_forest_rmse" in res["metrics"] and "ridge_r2" in res["metrics"]
    assert res["blocks"][-1]["rows"][0][0] == "CCCCCCCCO"
    bad = dict(ex)
    bad["data"] = {"columns": {"smiles": ["C"] * 5, "bp_c": [1.0] * 5}}
    with pytest.raises(ToolError):
        T["chem.qsar_model"].run(bad)


def test_run_tool_through_runner():
    res = runner.run_tool("chem.formula_mass", T["chem.formula_mass"].example, seconds=30)
    assert res["metrics"]["molar_mass"] == pytest.approx(249.68, abs=0.01)
    res = runner.run_tool("chem.validate", T["chem.validate"].example, seconds=30)
    assert res["metrics"]["n_total"] == 5
