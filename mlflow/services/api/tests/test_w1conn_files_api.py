"""``inspect-file`` and ``upload-file``: any supported format is normalised to a csv_upload."""

from __future__ import annotations

import gzip

import pytest

from test_upload_normalize import _csv_text, client, ctx  # noqa: F401 - shared fixtures

pytest.importorskip("pyarrow")


def _post(ctx, route: str, fname: str, blob: bytes, **data):  # noqa: F811
    c, headers, ws = ctx
    return c.post(
        f"/api/v1/workspaces/{ws}/data-sources/{route}",
        headers=headers,
        files={"file": (fname, blob, "application/octet-stream")},
        data=data,
    )


def test_inspect_file_detects_csv_settings_and_stores_nothing(ctx) -> None:  # noqa: F811
    blob = "a;b\n1,5;x\n".encode("cp1252")
    r = _post(ctx, "inspect-file", "a.csv", blob)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["format"] == "csv" and body["detected"]["delimiter"] == ";"
    assert body["detected"]["decimal"] == ","
    c, headers, ws = ctx
    assert c.get(f"/api/v1/workspaces/{ws}/data-sources", headers=headers).json() == []


def test_upload_file_registers_csv_upload_with_options(ctx) -> None:  # noqa: F811
    blob = gzip.compress(b"id|v\n1|2,5\n2|3,5\n")
    r = _post(ctx, "upload-file", "t.csv.gz", blob, name="t", delimiter="pipe", decimal=",")
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["kind"] == "csv_upload"
    assert ds["config"]["delimiter"] == "pipe" and ds["config"]["decimal"] == ","
    assert _csv_text(ctx, ds).splitlines()[1] == "1,2.5"


def test_upload_file_xml_and_error_codes(ctx) -> None:  # noqa: F811
    xml = b"<r><i><a>1</a></i><i><a>2</a></i></r>"
    assert _post(ctx, "upload-file", "x.xml", xml, name="x").status_code == 201
    bad = _post(ctx, "upload-file", "y.csv", b"a,b\n1,2\n", name="y", header_row="9")
    assert (bad.status_code, bad.json()["code"]) == (422, "header_row_out_of_range")
    odd = _post(ctx, "upload-file", "z.pdf", b"%PDF-1.4 not data", name="z", format="pdf")
    assert (odd.status_code, odd.json()["code"]) == (422, "file_format_unsupported")


def test_inspect_zip_without_member_choice_is_coded(ctx) -> None:  # noqa: F811
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.csv", "a\n1\n")
        z.writestr("b.csv", "a\n2\n")
    r = _post(ctx, "inspect-file", "p.zip", buf.getvalue())
    assert (r.status_code, r.json()["code"]) == (422, "zip_member_required")
    ok = _post(ctx, "inspect-file", "p.zip", buf.getvalue(), member="b.csv")
    assert ok.status_code == 200 and ok.json()["members"] == ["a.csv", "b.csv"]
