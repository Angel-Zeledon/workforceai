"""Pure tests of the labio science tools (no DB, no app, no files)."""

from __future__ import annotations

import base64
import struct
import zlib

import pytest

from pycaret_server.science import runner
from pycaret_server.science.errors import ToolError
from pycaret_server.science.tools import _labio_jcamp as jc
from pycaret_server.science.tools import labio

T = {t.id: t for t in labio.TOOLS}


def _f(content, name="x.txt"):
    raw = content.encode() if isinstance(content, str) else content
    return {"file": {"filename": name, "content_b64": base64.b64encode(raw).decode()}}


def _block(res, kind, title_en=None):
    for b in res["blocks"]:
        if b["type"] == kind and (title_en is None or (isinstance(b.get("title"), dict) and b["title"].get("en") == title_en)):
            return b
    raise AssertionError((kind, title_en))


def test_catalog_shape():
    ids = [t.id for t in labio.TOOLS]
    assert len(ids) == len(set(ids)) and all(i.startswith("labio.") for i in ids)
    for t in labio.TOOLS:
        for lang in ("en", "es"):
            assert t.title[lang] and t.summary[lang]
        for p in t.params:
            for lang in ("en", "es"):
                assert 0 < len(p.help[lang]) <= 320, (t.id, p.name)


HEAD = "##TITLE=T\n##JCAMP-DX=5.01\n##XUNITS=1/CM\n##YUNITS=ABS\n##XFACTOR=1\n##YFACTOR=1\n"


def test_jcamp_affn():
    txt = HEAD + "##FIRSTX=400\n##LASTX=404\n##NPOINTS=5\n##XYDATA=(X++(Y..Y))\n400 1.0 2.0 3.0\n403 4.0 5.0\n##END=\n"
    d = jc.parse(txt)
    assert d["x"] == [400, 401, 402, 403, 404] and d["y"] == [1, 2, 3, 4, 5]


def test_jcamp_sqz_and_dif_dup():
    sqz = HEAD + "##FIRSTX=400\n##LASTX=403\n##NPOINTS=4\n##XYDATA=(X++(Y..Y))\n400A0B2eA00\n##END=\n"
    assert jc.parse(sqz)["y"] == [10, 12, -5, 100]
    dif = HEAD + "##YFACTOR=2\n##FIRSTX=400\n##LASTX=407\n##NPOINTS=8\n##XYDATA=(X++(Y..Y))\n400A0JJJ%T\n406A3JJ\n##END=\n"
    assert jc.parse(dif)["y"] == [20, 22, 24, 26, 26, 26, 28, 30]


def test_jcamp_unsupported_and_tool():
    with pytest.raises(ToolError) as ei:
        jc.parse(HEAD + "##NTUPLES=NMR\n##END=\n")
    assert ei.value.code == "science_unsupported"
    with pytest.raises(ToolError):
        jc.parse("hello")
    res = T["labio.parse_jcamp"].run(T["labio.parse_jcamp"].example)
    assert res["metrics"]["n_points"] == 10 and res["metrics"]["y_max"] == pytest.approx(0.95)
    assert _block(res, "plot")


def _mzml(compress=True):
    def arr(vals, acc):
        d = struct.pack(f"<{len(vals)}d", *vals)
        d = zlib.compress(d) if compress else d
        c = "MS:1000574" if compress else "MS:1000576"
        return (f'<binaryDataArray><cvParam accession="MS:1000523"/><cvParam accession="{c}"/><cvParam accession="{acc}"/>'
                f"<binary>{base64.b64encode(d).decode()}</binary></binaryDataArray>")
    sp = ""
    for i in range(3):
        sp += (f'<spectrum index="{i}" id="s{i}" defaultArrayLength="2"><cvParam accession="MS:1000511" value="1"/>'
               f'<scanList><scan><cvParam accession="MS:1000016" value="{6 * (i + 1)}" unitName="second"/></scan></scanList>'
               f"<binaryDataArrayList>{arr([100.0, 200.0 + i], 'MS:1000514')}{arr([10.0 * (i + 1), 5.0], 'MS:1000515')}</binaryDataArrayList></spectrum>")
    return f'<mzML xmlns="http://psi.hupo.org/ms/mzml"><run><spectrumList count="3">{sp}</spectrumList></run></mzML>'


@pytest.mark.parametrize("compress", [True, False])
def test_mzml_parses(compress):
    res = T["labio.parse_mzml"].run({**_f(_mzml(compress), "a.mzML"), "scan_index": 2})
    assert res["metrics"]["n_spectra"] == 3
    heads = _block(res, "table", "Spectra")["rows"]
    assert heads[2][3] == pytest.approx(0.3) and heads[2][4] == pytest.approx(35.0) and heads[1][5] == 100.0
    spec = _block(res, "table", "Spectrum 2")["rows"]
    assert spec == [[100.0, 30.0], [202.0, 5.0]]
    tic = _block(res, "plot", "Total ion chromatogram")["series"][0]
    assert tic["y"] == [15.0, 25.0, 35.0]


def test_mzml_refuses_entities_and_bad():
    bomb = '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaa">]><mzML><run/></mzML>'
    with pytest.raises(ToolError) as ei:
        T["labio.parse_mzml"].run(_f(bomb))
    assert ei.value.code == "science_bad_input"
    with pytest.raises(ToolError):
        T["labio.parse_mzml"].run(_f("<mzML><run></mzML>"))
    zb = base64.b64encode(zlib.compress(b"\0" * (60 * 1024 * 1024))).decode()
    x = ('<mzML><run><spectrumList><spectrum index="0" id="a"><binaryDataArrayList><binaryDataArray><cvParam accession="MS:1000523"/>'
         f'<cvParam accession="MS:1000574"/><cvParam accession="MS:1000514"/><binary>{zb}</binary></binaryDataArray></binaryDataArrayList></spectrum></spectrumList></run></mzML>')
    with pytest.raises(ToolError) as ei:
        T["labio.parse_mzml"].run(_f(x))
    assert ei.value.code == "science_too_large"


def test_oversized_file_refused_before_decoding():
    big = {"file": {"filename": "a.csv", "content_b64": "A" * 12_000_000}}
    for tid in T:
        with pytest.raises(ToolError) as ei:
            T[tid].run(big)
        assert ei.value.code == "science_too_large"
    with pytest.raises(ToolError) as ei:
        T["labio.parse_xy"].run({"file": {"filename": "a", "content_b64": "!!!"}})
    assert ei.value.code == "science_bad_input"
    with pytest.raises(ToolError):
        T["labio.parse_xy"].run({})


def test_delimited_metadata_and_decimal_comma():
    txt = "# Instrument: X1\n# Sample: s\nWavelength;Absorbance\nnm;AU\n400,0;0,010\n410,5;0,020\n420,0;0,045\n"
    res = T["labio.parse_delimited"].run(_f(txt, "u.csv"))
    data = _block(res, "table", "Data")
    assert data["columns"] == ["Wavelength (nm)", "Absorbance (AU)"]
    assert data["rows"] == [[400.0, 0.01], [410.5, 0.02], [420.0, 0.045]]
    meta = _block(res, "table", "Metadata")["rows"]
    assert ["Instrument", "X1"] in meta
    latin = "Name\tValue\ncafé\t1.5\nx\t2.5\n".encode("latin-1")
    r2 = T["labio.parse_delimited"].run(_f(b"T\tV\n1\t2.5\n2\t3.5\n" + latin[:0]))
    assert r2["metrics"]["n_rows"] == 2
    r3 = T["labio.parse_delimited"].run(_f("Sample: café\nA,B\n1,2\n3,4\n".encode("latin-1"), "l.csv"))
    assert r3["metrics"]["n_rows"] == 2 and r3["metrics"]["n_metadata"] == 1


def test_xy_xrd():
    txt = "# xrd\n" + "".join(f"{10 + 0.1 * i:.1f} {100 + i}\n" for i in range(100))
    res = T["labio.parse_xy"].run(_f(txt, "p.xy"))
    assert res["metrics"]["n_points"] == 100 and res["warnings"]


def test_plate_96():
    rows = ["\t".join([""] + [str(j) for j in range(1, 13)])]
    for i, ch in enumerate("ABCDEFGH"):
        rows.append("\t".join([ch] + [str(i * 12 + j) for j in range(12)]))
    res = T["labio.parse_plate"].run(_f("\n".join(rows), "p.txt"))
    wells = _block(res, "table", "Wells")["rows"]
    assert len(wells) == 96 and wells[0][0] == "A1" and wells[95] == ["H12", "H", 12, 95.0]
    assert _block(res, "heatmap")["z"][7][11] == 95.0
    assert res["metrics"]["n_wells"] == 96
    with pytest.raises(ToolError):
        T["labio.parse_plate"].run(_f("nothing here\n"))


def test_examples_through_runner():
    for tid, t in T.items():
        res = runner.run_tool(tid, t.example, seconds=30)
        assert res["blocks"], tid
