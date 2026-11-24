"""The CSV files people really have: separators, encodings, decimal commas."""

from __future__ import annotations

import io

import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.batch_predictions import BatchError, read_frame
from pycaret_server.datasources.csv_text import canonical_csv, canonicalise_file, csv_summary
from pycaret_server.datasources.normalize import NormalizeError

SPANISH = "año;precio;código;nota\n2020;1.234,56;007;a,b\n2021;2,5;008;é\n"


def _read(blob: bytes) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(canonical_csv(blob)), dtype={"código": str})


@pytest.mark.parametrize("encoding", ["cp1252", "utf-8", "utf-8-sig", "utf-16"])
def test_spanish_excel_export(encoding):
    df = _read(SPANISH.encode(encoding))
    assert list(df.columns) == ["año", "precio", "código", "nota"]
    assert df["precio"].tolist() == [1234.56, 2.5]
    assert df["código"].tolist() == ["007", "008"]
    assert df["nota"].tolist() == ["a,b", "é"]


@pytest.mark.parametrize("sep", ["\t", "|", ";"])
def test_other_separators(sep):
    blob = sep.join("ab").encode() + b"\n" + sep.join("12").encode() + b"\n"
    assert list(_read(blob).columns) == ["a", "b"]


def test_a_plain_csv_is_returned_as_it_is():
    for blob in (b"a,b\n1,2\n", "a,ñ\n1,2;3\n".encode(), b"\xef\xbb\xbfa,b\n1,2\n", b"a\n1\n"):
        assert canonical_csv(blob) is blob


def test_mixed_decimals_are_left_as_text():
    df = _read(b"a;b\n1,5;1.5\n2.5;2,5x\n")
    assert df["a"].tolist() == ["1,5", "2.5"]
    assert df["b"].tolist() == ["1.5", "2,5x"]


@pytest.mark.parametrize(
    ("blob", "code"),
    [
        (b"", "csv_file_empty"),
        (b"\n\n \n", "csv_file_empty"),
        (b"\x89PNG\r\n\x1a\n\x00\x01", "csv_not_text"),
        (b"\x81\x8d,\x90\n", "csv_not_text"),
        (b'a;b\n"1;2\n', "csv_unclosed_quote"),
        (b"a;b\n1;2;3\n1;2;3;4\n", "csv_row_has_too_many_values"),
    ],
)
def test_unusable_files_say_why(blob, code):
    with pytest.raises(NormalizeError) as e:
        canonical_csv(blob)
    assert e.value.code == code


def test_a_broken_line_far_down_is_found_at_upload(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a,b\n" + "1,2\n" * 300 + "1,2,3\n")
    assert canonicalise_file(p) is False
    with pytest.raises(NormalizeError) as e:
        csv_summary(p)
    assert e.value.code == "csv_row_has_too_many_values"
    assert e.value.params == {"line": 302, "saw": 3, "expected": 2}
    p.write_text('a,b\n"two\nlines",2\n')
    assert csv_summary(p) == (["a", "b"], 1)


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _upload(w: World, blob: bytes, name: str):
    return w.client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        data={"name": name},
        files={"file": ("datos.csv", blob, "text/csv")},
    )


def test_upload_stores_the_canonical_file(world: World):
    r = _upload(world, SPANISH.encode("cp1252"), "es")
    assert r.status_code == 201, r.text
    assert r.json()["config"]["columns"] == ["año", "precio", "código", "nota"]
    # Read back through the integrity check: the checksum is of what was stored.
    r = world.client.get(f"/api/v1/data-sources/{r.json()['id']}/profile", headers=world.h("admin"))
    assert r.status_code == 200, r.text
    kinds = {c["name"]: c["dtype"] for c in r.json()["columns"]}
    assert kinds["precio"].startswith("float")


def test_upload_refusals_are_coded(world: World):
    for blob, code in (
        (b"a,b\n1,2,3\n4,5\n1,2,3,4\n", "csv_row_has_too_many_values"),
        (b"\x00\x01\x02", "csv_not_text"),
        (b"  \n", "csv_file_empty"),
    ):
        r = _upload(world, blob, "bad")
        assert r.status_code == 422, r.text
        assert r.json()["code"] == code
    r = _upload(world, b"a,b\n1,2\n", "n" * 300)
    assert r.status_code == 422 and r.json()["code"] == "data_source_name_too_long"


def test_batch_reads_the_same_files():
    assert list(read_frame(SPANISH.encode("cp1252"), "csv").columns)[0] == "año"
    with pytest.raises(BatchError) as e:
        read_frame(b"\x89PNG\x00", "csv")
    assert e.value.details == {"code": "csv_not_text", "params": {}}
    with pytest.raises(BatchError) as e:
        read_frame(b"nope", "excel")
    assert e.value.details["code"] == "batch_file_not_readable"
