"""Pure tests of the units / uncertainty science tools (no DB, no app)."""

from __future__ import annotations

import json
import math

import pytest

from pycaret_server.science import catalog, runner
from pycaret_server.science.errors import ToolError
from pycaret_server.science.tools import units as units_mod

TOOLS = {t.id: t for t in units_mod.TOOLS}


def run(tool_id: str, **params):
    return TOOLS[tool_id].run(params)


def check_envelope(res: dict) -> None:
    assert isinstance(res["blocks"], list) and res["blocks"]
    json.dumps(res, allow_nan=False)
    for k, v in res["metrics"].items():
        assert isinstance(v, float) and math.isfinite(v), k


def scalars(res: dict) -> dict:
    out = {}
    for b in res["blocks"]:
        if b["type"] == "scalars":
            for it in b["items"]:
                lab = it["label"]["en"] if isinstance(it["label"], dict) else it["label"]
                out[lab] = it["value"]
    return out


def table(res: dict, start: str) -> dict:
    for b in res["blocks"]:
        if b["type"] == "table" and str(b["title"]["en"]).startswith(start):
            return b
    raise AssertionError(start)


def conv(values, a, b):
    res = run("units.convert", values=values, from_unit=a, to_unit=b)
    return [r[1] for r in table(res, "Converted")["rows"]]


def var_table(names, values, us, dist=None):
    cols = {"name": names, "value": values, "u": us}
    if dist:
        cols["dist"] = dist
    return {"columns": cols}


def test_catalog_shape():
    ids = [t.id for t in units_mod.TOOLS]
    assert len(ids) == len(set(ids)) and all(i.startswith("units.") for i in ids)
    for t in units_mod.TOOLS:
        assert t.area == "units"
        for p in t.params:
            assert len(p.help["en"]) <= 320 and len(p.help["es"]) <= 320, (t.id, p.name)
            assert p.label["en"] and p.label["es"]


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_examples_run(tool):
    res = TOOLS[tool].run(TOOLS[tool].example)
    check_envelope(res)


def test_convert_facts():
    assert conv([1], "atm", "Pa")[0] == pytest.approx(101325.0)
    assert conv([25], "degC", "K")[0] == pytest.approx(298.15)
    assert conv([1], "eV", "J")[0] == pytest.approx(1.602176634e-19)
    assert conv([32], "degF", "degC")[0] == pytest.approx(0.0, abs=1e-9)
    assert conv([212], "degF", "degC")[0] == pytest.approx(100.0)
    assert conv([1], "kg*m/s^2", "N")[0] == pytest.approx(1.0)
    assert conv([1], "mol/L", "mol/m^3")[0] == pytest.approx(1000.0)
    assert conv([1], "M", "mmol/L")[0] == pytest.approx(1000.0)
    assert conv([760], "mmHg", "atm")[0] == pytest.approx(1.0, rel=1e-6)
    assert conv([1], "bar", "kPa")[0] == pytest.approx(100.0)
    assert conv([1], "kcal", "kJ")[0] == pytest.approx(4.184)
    assert conv([1], "in", "mm")[0] == pytest.approx(25.4)
    assert conv([1], "W/(m^2*K)", "kg/(s^3*K)")[0] == pytest.approx(1.0)
    assert conv([1], "angstrom", "nm")[0] == pytest.approx(0.1)
    assert conv([3600], "s", "h")[0] == pytest.approx(1.0)
    assert conv([1], "g/cm^3", "kg/m^3")[0] == pytest.approx(1000.0)
    assert conv([1], "cm2", "m^2")[0] == pytest.approx(1e-4)
    assert conv([1], "V*A", "W")[0] == pytest.approx(1.0)
    assert conv([1], "ug", "mg")[0] == pytest.approx(1e-3)


def test_convert_errors():
    with pytest.raises(ToolError) as e:
        run("units.convert", values="1", from_unit="kg", to_unit="m")
    assert e.value.code == "science_bad_input" and "mass" in e.value.en and "masa" in e.value.es and "length" in e.value.en
    with pytest.raises(ToolError) as e:
        run("units.convert", values="1", from_unit="frobnicate", to_unit="m")
    assert e.value.code == "science_bad_input" and "frobnicate" in e.value.en
    with pytest.raises(ToolError):
        run("units.convert", values="1", from_unit="degC*m", to_unit="K*m")
    for hostile in ("__import__('os').system('id')", "m;rm -rf /", "x" * 500, "m^(1/0)", "m^1e9"):
        with pytest.raises(ToolError):
            run("units.convert", values="1", from_unit=hostile, to_unit="m")


def test_dimensions():
    ok = run("units.dimensions", expression="0.5*m*v^2 + m*g*h", variables="m = kg\nv = m/s\ng = m/s^2\nh = m")
    s = scalars(ok)
    assert s["Consistent"]["en"] == "yes" and s["Named SI unit"] == "J" and s["SI base units"] == "kg*m^2/s^2"
    bad = run("units.dimensions", expression="m*v + m*g*h", variables="m = kg\nv = m/s\ng = m/s^2\nh = m")
    assert scalars(bad)["Consistent"]["en"] == "NO" and bad["metrics"]["consistent"] == 0.0
    assert bad["warnings"]
    eq = run("units.dimensions", expression="F = m*a", variables="F = N\nm = kg\na = m/s^2")
    assert eq["metrics"]["consistent"] == 1.0
    tr = run("units.dimensions", expression="sin(x*t)", variables="x = m\nt = s")
    assert tr["metrics"]["consistent"] == 0.0
    sq = run("units.dimensions", expression="sqrt(L/g)", variables="L = m\ng = m/s^2")
    assert scalars(sq)["SI base units"] == "s"
    with pytest.raises(ToolError):
        run("units.dimensions", expression="a+b", variables="a = m")
    with pytest.raises(ToolError):
        run("units.dimensions", expression="__import__('os')", variables="a = m")


def test_constants():
    res = run("units.constants", query="")
    rows = {r[0]: r for r in table(res, "Physical constants")["rows"]}
    assert len(rows) >= 20
    assert rows["c"][2] == pytest.approx(299792458.0)
    assert rows["k_B"][2] == pytest.approx(1.380649e-23)
    assert rows["N_A"][2] == pytest.approx(6.02214076e23)
    assert rows["G"][4] > 0
    sub = run("units.constants", query="boltzmann")
    assert len(table(sub, "Physical constants")["rows"]) >= 1
    with pytest.raises(ToolError):
        run("units.constants", query="zzzzzz")


def test_propagate_product():
    res = run("units.uncertainty_propagate", formula="x*y", variables=var_table(["x", "y"], [10, 5], [0.1, 0.2]), coverage_factor=2)
    m = res["metrics"]
    expected = 50 * math.sqrt((0.1 / 10) ** 2 + (0.2 / 5) ** 2)
    assert m["value"] == pytest.approx(50.0)
    assert m["u_combined"] == pytest.approx(expected, rel=1e-9)
    assert m["u_expanded"] == pytest.approx(2 * expected, rel=1e-9)
    assert m["relative_u_percent"] == pytest.approx(100 * expected / 50, rel=1e-9)
    rows = table(res, "Uncertainty budget")["rows"]
    assert sum(r[5] for r in rows) == pytest.approx(100.0)
    corr = run("units.uncertainty_propagate", formula="x*y", variables=var_table(["x", "y"], [10, 5], [0.1, 0.2]), correlation=1.0)
    assert corr["metrics"]["u_combined"] == pytest.approx(50 * (0.01 + 0.04))
    anti = run("units.uncertainty_propagate", formula="x-y", variables=var_table(["x", "y"], [10, 5], [0.3, 0.4]),
               correlation_matrix="1, 1\n1, 1")
    assert anti["metrics"]["u_combined"] == pytest.approx(0.1)


def test_propagate_errors_and_hostile():
    vt = var_table(["x", "y"], [10, 5], [0.1, -0.2])
    with pytest.raises(ToolError) as e:
        run("units.uncertainty_propagate", formula="x*y", variables=vt)
    assert e.value.code == "science_bad_input"
    ok = var_table(["x", "y"], [10, 5], [0.1, 0.2])
    for f in ("__import__('os').system('id')", "x*z", "x**y**99999999", "open('f')"):
        with pytest.raises(ToolError):
            run("units.uncertainty_propagate", formula=f, variables=ok)
    with pytest.raises(ToolError):
        run("units.uncertainty_propagate", formula="x", variables=var_table(["__import__"], [1], [0.1]))
    with pytest.raises(ToolError):
        run("units.uncertainty_propagate", formula="x*y", variables=ok, correlation_matrix="1, 2\n2, 1")
    with pytest.raises(ToolError):
        run("units.uncertainty_propagate", formula="1/x", variables=var_table(["x"], [0], [0.1]))


def test_montecarlo_matches_linear():
    vt = var_table(["x", "y"], [10, 5], [0.1, 0.2], ["normal", "normal"])
    res = run("units.uncertainty_montecarlo", formula="x*y", variables=vt, draws=100000, seed=3)
    m = res["metrics"]
    assert m["mc_mean"] == pytest.approx(m["linear_value"], rel=5e-3)
    assert m["mc_std"] == pytest.approx(m["linear_u"], rel=0.03)
    again = run("units.uncertainty_montecarlo", formula="x*y", variables=vt, draws=100000, seed=3)
    assert again["metrics"] == m
    mixed = run("units.uncertainty_montecarlo", formula="x+y", variables=var_table(["x", "y"], [10, 5], [0.3, 0.4], ["uniform", "triangular"]), draws=50000)
    assert mixed["metrics"]["mc_std"] == pytest.approx(0.5, rel=0.03)
    ln = run("units.uncertainty_montecarlo", formula="x", variables=var_table(["x"], [10], [1.0], ["lognormal"]), draws=100000)
    assert ln["metrics"]["mc_mean"] == pytest.approx(10.0, rel=0.01) and ln["metrics"]["mc_std"] == pytest.approx(1.0, rel=0.03)
    with pytest.raises(ToolError):
        run("units.uncertainty_montecarlo", formula="x", variables=vt, draws=10**7)
    with pytest.raises(ToolError):
        run("units.uncertainty_montecarlo", formula="x*y", variables=var_table(["x", "y"], [1, 1], [0.1, 0.1], ["weird", "normal"]))


def test_significant_figures():
    res = run("units.significant_figures", value=1.23456, uncertainty=0.0052)
    s = scalars(res)
    assert s["Concise form"] == "1.235(5)"
    assert s["Value ± uncertainty"] == "1.235 ± 0.005"
    two = scalars(run("units.significant_figures", value=1.23456, uncertainty=0.0052, digits="2"))
    assert two["Concise form"] == "1.2346(52)"
    big = scalars(run("units.significant_figures", value=12345.678, uncertainty=0.12))
    assert big["Concise form"] == "12345.68(12)"
    sci = scalars(run("units.significant_figures", value=6.02214076e23, uncertainty=3e17))
    assert "e+23" in sci["Scientific notation"]
    with pytest.raises(ToolError):
        run("units.significant_figures", value=1.0, uncertainty=-0.1)
    with pytest.raises(ToolError):
        run("units.significant_figures", value=1.0, uncertainty=0)


def test_run_tool_in_child():
    res = runner.run_tool("units.convert", {"values": "1", "from_unit": "atm", "to_unit": "Pa"}, seconds=30)
    assert res["blocks"] and catalog.get("units.convert") is not None
    with pytest.raises(ToolError) as e:
        runner.run_tool("units.convert", {"values": "1", "from_unit": "kg", "to_unit": "m"}, seconds=30)
    assert e.value.code == "science_bad_input"
