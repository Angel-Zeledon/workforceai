"""File formats of ``connectors.formats`` and the normalize converters, on real small files."""

from __future__ import annotations

import gzip
import io
import json
import zipfile

import pandas as pd
import pytest

from pycaret_server.connectors import formats
from pycaret_server.connectors.formats import FileOptions
from pycaret_server.datasources import normalize
from pycaret_server.datasources.normalize import NormalizeError
from pycaret_server.datasources.tabular_limits import DecompressedTooLarge

pytest.importorskip("pyarrow")

ODS_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
)


def _ods(rows: list[list], doctype: str = "") -> bytes:
    def cell(v):
        if isinstance(v, (int, float)):
            return f'<table:table-cell office:value-type="float" office:value="{v}"/>'
        return f'<table:table-cell office:value-type="string"><text:p>{v}</text:p></table:table-cell>'

    body = "".join("<table:table-row>" + "".join(cell(v) for v in r) + "</table:table-row>" for r in rows)
    xml = (
        f'<?xml version="1.0"?>{doctype}<office:document-content {ODS_NS}><office:body>'
        f'<office:spreadsheet><table:table table:name="Hoja1">{body}</table:table>'
        "</office:spreadsheet></office:body></office:document-content>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        z.writestr("content.xml", xml)
    return buf.getvalue()


def test_csv_semicolon_decimal_comma_cp1252() -> None:
    blob = "nombre;precio\nPe\xf1a;1,5\nRo\xfa;2,25\n".encode("cp1252")
    df = formats.read_table(blob, None, filename="a.csv")
    assert list(df.columns) == ["nombre", "precio"]
    assert df["precio"].tolist() == [1.5, 2.25]
    assert df["nombre"].tolist() == ["Pe\xf1a", "Ro\xfa"]


def test_csv_explicit_options_override_detection() -> None:
    blob = b"a|b\n1,5|2\n"
    df = formats.read_table(blob, "csv", FileOptions(delimiter="pipe", decimal=","))
    assert df["a"].tolist() == [1.5]


def test_tsv_and_utf16() -> None:
    assert formats.read_table(b"a\tb\n1\t2\n", None, filename="x.tsv")["b"].tolist() == [2]
    blob = "a;b\n1;2\n".encode("utf-16")
    assert formats.read_table(blob, "csv")["a"].tolist() == [1]


def test_bad_encoding_is_coded() -> None:
    with pytest.raises(NormalizeError) as e:
        formats.read_table(b"a,b\n1,2\n", "csv", FileOptions(encoding="nope-enc"))
    assert e.value.code == "encoding_unreadable"


def test_header_row_out_of_range() -> None:
    with pytest.raises(NormalizeError) as e:
        formats.read_table(b"a,b\n1,2\n", "csv", FileOptions(header_row=9))
    assert e.value.code == "header_row_out_of_range"


def test_xlsx_two_sheets_and_title_row() -> None:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Cover"
    ws.append(["Report title"])
    ws.append(["id", "v"])
    ws.append([1, 10])
    ws.append([2, 20])
    wb.create_sheet("Other").append(["x"])
    buf = io.BytesIO()
    wb.save(buf)
    df = formats.read_table(buf.getvalue(), "excel", FileOptions(sheet_name="Cover", header_row=2))
    assert list(df.columns) == ["id", "v"] and df["v"].tolist() == [10, 20]
    info = formats.inspect(buf.getvalue(), "book.xlsx")
    assert {s["name"] for s in info["sheets"]} == {"Cover", "Other"}
    with pytest.raises(NormalizeError) as e:
        formats.read_table(buf.getvalue(), "excel", FileOptions(sheet_name="Nope"))
    assert e.value.code == "excel_sheet_not_found"


def test_ods_reads_and_rejects_doctype() -> None:
    blob = _ods([["name", "qty"], ["a", 1], ["b", 2]])
    df = formats.read_table(blob, None, filename="x.ods")
    assert list(df.columns) == ["name", "qty"] and df["qty"].tolist() == [1.0, 2.0]
    evil = _ods([["a"], ["b"]], doctype='<!DOCTYPE x [<!ENTITY e "boom">]>')
    with pytest.raises(NormalizeError) as e:
        formats.read_table(evil, "ods")
    assert e.value.code == "xml_unreadable"


def test_json_record_path_and_jsonl() -> None:
    blob = json.dumps({"meta": 1, "data": {"items": [{"a": 1, "b": {"c": 2}}, {"a": 3, "b": {"c": 4}}]}}).encode()
    df = formats.read_table(blob, "json", FileOptions(record_path="data.items"))
    assert list(df.columns) == ["a", "b.c"]
    jl = b'{"a": 1}\n{"a": 2}\n'
    assert formats.read_table(jl, None, filename="x.jsonl")["a"].tolist() == [1, 2]
    with pytest.raises(NormalizeError):
        formats.read_table(blob, "json", FileOptions(record_path="data.nope"))


def test_parquet_and_orc() -> None:
    import pyarrow as pa
    import pyarrow.orc as orc
    import pyarrow.parquet as pq

    t = pa.table({"a": [1, 2], "b": ["x", "y"]})
    buf = io.BytesIO()
    pq.write_table(t, buf)
    assert formats.read_table(buf.getvalue(), None)["a"].tolist() == [1, 2]
    buf = io.BytesIO()
    orc.write_table(t, buf)
    df = formats.read_table(buf.getvalue(), None)
    assert df["b"].tolist() == ["x", "y"]


def test_avro() -> None:
    fastavro = pytest.importorskip("fastavro")
    schema = {"type": "record", "name": "r", "fields": [{"name": "a", "type": "int"}]}
    buf = io.BytesIO()
    fastavro.writer(buf, schema, [{"a": 1}, {"a": 2}])
    assert formats.read_table(buf.getvalue(), None)["a"].tolist() == [1, 2]


def test_xml_attributes_and_children() -> None:
    xml = b'<root><row id="1"><name>A</name></row><row id="2"><name>B</name></row></root>'
    df = formats.read_table(xml, None, filename="x.xml")
    assert df["id"].tolist() == ["1", "2"] and df["name"].tolist() == ["A", "B"]
    evil = b'<!DOCTYPE r [<!ENTITY a "x">]><r><i>&a;</i><i>2</i></r>'
    with pytest.raises(NormalizeError) as e:
        formats.read_table(evil, "xml")
    assert e.value.code == "xml_unreadable"


def test_gzip_and_zip_members() -> None:
    assert formats.read_table(gzip.compress(b"a,b\n1,2\n"), None, filename="x.csv.gz")["b"].tolist() == [2]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("one.csv", "a\n1\n")
    assert formats.read_table(buf.getvalue(), None, filename="x.zip")["a"].tolist() == [1]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("one.csv", "a\n1\n")
        z.writestr("two.csv", "a\n2\n")
    with pytest.raises(NormalizeError) as e:
        formats.read_table(buf.getvalue(), None, filename="x.zip")
    assert e.value.code == "zip_member_required"
    assert formats.read_table(buf.getvalue(), None, FileOptions(member="two.csv"), filename="x.zip")["a"].tolist() == [2]
    with pytest.raises(NormalizeError) as e:
        formats.read_table(buf.getvalue(), None, FileOptions(member="zzz.csv"), filename="x.zip")
    assert e.value.code == "zip_member_not_found"


def test_decompression_cap(monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_UPLOAD_MAX_DECOMPRESSED_BYTES", "1000")
    get_settings.cache_clear()
    try:
        with pytest.raises(DecompressedTooLarge):
            formats.read_table(gzip.compress(b"0" * 100_000), "csv", filename="x.csv.gz")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("big.csv", "a\n" + "1\n" * 50_000)
        with pytest.raises(DecompressedTooLarge):
            formats.read_table(buf.getvalue(), None, filename="b.zip")
    finally:
        get_settings.cache_clear()


def test_row_cap(monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_UPLOAD_MAX_ROWS", "3")
    get_settings.cache_clear()
    try:
        with pytest.raises(NormalizeError) as e:
            formats.read_table(b"a\n1\n2\n3\n4\n", "csv")
        assert e.value.code == "upload_too_many_rows"
    finally:
        get_settings.cache_clear()


def test_unsupported_format_and_detect() -> None:
    with pytest.raises(NormalizeError) as e:
        formats.read_table(b"a,b\n1,2\n", "pdf")
    assert e.value.code == "file_format_unsupported"
    assert formats.detect_format("x.bin", b"PAR1xxxx").format == "parquet"
    assert formats.detect_format("x.avro", b"Obj\x01").format == "avro"
    assert formats.detect_format("x.txt", b"\x1f\x8b").compression == "gzip"


def test_inspect_csv_reports_detected_settings() -> None:
    info = formats.inspect("a;b\n1,5;2\n".encode("cp1252"), "z.csv")
    assert info["format"] == "csv"
    assert info["detected"]["delimiter"] == ";" and info["detected"]["decimal"] == ","
    assert info["columns"][0]["name"] == "a" and info["sample_rows"][0]["a"] == 1.5


def test_normalize_wrappers(tmp_path) -> None:
    src = tmp_path / "x.xml"
    src.write_bytes(b"<r><i><a>1</a></i><i><a>2</a></i></r>")
    out = tmp_path / "o.csv"
    assert normalize.xml_to_csv(src, out) == 2
    assert out.read_text().splitlines()[0] == "a"
    src2 = tmp_path / "x.ods"
    src2.write_bytes(_ods([["h"], ["v"]]))
    assert normalize.ods_to_csv(src2, out) == 1
