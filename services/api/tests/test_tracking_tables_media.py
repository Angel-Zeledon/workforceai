"""Logged tables and media of a run: parsing, query route, previews of audio and tables."""

from __future__ import annotations

import json

import pytest
from test_tracking import API, T, World, client, make  # noqa: F401

from pycaret_server.errors import ApiError
from pycaret_server.tracking import tables


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return World(client)


def _put(w: World, rid: str, path: str, data: bytes) -> None:
    r = w.c.put(f"{T}/runs/{rid}/files/{path}", content=data, headers=w.admin)
    assert r.status_code in (200, 201), r.text


def _table(w: World, rid: str, path: str, params: dict | None = None):
    return w.c.get(f"{T}/runs/{rid}/table/{path}", params=params or {}, headers=w.admin)


MLFLOW_JSON = json.dumps(
    {
        "columns": ["name", "score", "img"],
        "data": [
            ["b", 0.5, {"type": "image", "filepath": "images/b.png"}],
            ["a", 0.9, None],
            ["c", 0.1, "x"],
        ],
    }
).encode()


# ------------------------------------------------------------------ pure parsing


def test_parse_shapes() -> None:
    cols, rows = tables.parse_table("t.json", MLFLOW_JSON)
    assert cols == ["name", "score", "img"] and rows[0][2] == {"type": "image", "filepath": "images/b.png"}
    cols, rows = tables.parse_table("t.csv", b"a,b\n1,2\n3\n")
    assert cols == ["a", "b"] and rows == [["1", "2"], ["3", None]]
    cols, rows = tables.parse_table("t.jsonl", b'{"a": 1}\n{"a": 2, "b": "x"}\n')
    assert cols == ["a", "b"] and rows == [[1, None], [2, "x"]]
    cols, rows = tables.parse_table("t.json", b'[{"k": 1}, {"k": 2}]')
    assert cols == ["k"] and rows == [[1], [2]]
    for bad in (b"not json", b'{"a": 1}', b"\xff\xfe\x00", b"[]"):
        with pytest.raises(ApiError) as err:
            tables.parse_table("t.json", bad)
        assert err.value.code == "tracking_table_invalid"


def test_query_filters_sorts_pages() -> None:
    cols, rows = tables.parse_table("t.json", MLFLOW_JSON)
    page = tables.query(cols, rows, sort="score", desc=True, limit=2)
    assert [r[0] for r in page["rows"]] == ["a", "b"] and page["matched"] == 3 and page["total"] == 3
    page = tables.query(cols, rows, sort="name")
    assert [r[0] for r in page["rows"]] == ["a", "b", "c"]
    page = tables.query(cols, rows, where=tables.parse_where(["score:gt:0.4"], cols))
    assert sorted(r[0] for r in page["rows"]) == ["a", "b"]
    page = tables.query(cols, rows, q="B.PNG")  # a cell that points at a file is searched by its path
    assert [r[0] for r in page["rows"]] == ["b"]
    page = tables.query(cols, rows, offset=2, limit=5)
    assert len(page["rows"]) == 1 and page["offset"] == 2
    with pytest.raises(ApiError):
        tables.parse_where(["nope:eq:1"], cols)
    with pytest.raises(ApiError):
        tables.parse_where(["score:like:1"], cols)


# ------------------------------------------------------------------ routes


def test_table_route_and_preview_kinds(w: World) -> None:
    rid = w.run()["id"]
    _put(w, rid, "tables/t.json", MLFLOW_JSON)
    _put(w, rid, "tables/t.csv", b"x,y\n1,2\n3,4\n")
    _put(w, rid, "audio/a.wav", b"RIFF....WAVEfmt ")
    _put(w, rid, "bin/x.bin", b"\x00\x01\x02\x03")

    pv = w.c.get(f"{T}/runs/{rid}/preview/tables/t.json", headers=w.admin).json()
    assert pv["kind"] == "table" and pv["queryable"] is True
    pv = w.c.get(f"{T}/runs/{rid}/preview/tables/t.csv", headers=w.admin).json()
    assert pv["kind"] == "csv" and pv["queryable"] is True and pv["rows"] == [["1", "2"], ["3", "4"]]
    pv = w.c.get(f"{T}/runs/{rid}/preview/audio/a.wav", headers=w.admin).json()
    assert pv["kind"] == "audio" and pv["content_type"] == "audio/wav" and pv["raw_url"].endswith("/raw/audio/a.wav")
    raw = w.c.get(f"{T}/runs/{rid}/raw/audio/a.wav", headers=w.admin)
    assert raw.status_code == 200 and raw.headers["content-type"] == "audio/wav" and "sandbox" in raw.headers["content-security-policy"]
    assert w.c.get(f"{T}/runs/{rid}/raw/bin/x.bin", headers=w.admin).status_code == 415

    page = _table(w, rid, "tables/t.json", {"sort": "score", "desc": "true", "limit": 2}).json()
    assert [r[0] for r in page["rows"]] == ["a", "b"] and page["matched"] == 3
    page = _table(w, rid, "tables/t.json", {"where": ["score:lt:0.6", "name:ne:c"]}).json()
    assert [r[0] for r in page["rows"]] == ["b"]
    page = _table(w, rid, "tables/t.csv", {"q": "4"}).json()
    assert page["rows"] == [["3", "4"]]
    assert _table(w, rid, "tables/t.json", {"where": "bogus"}).status_code == 422
    r = _table(w, rid, "bin/x.bin")
    assert r.status_code == 422 and r.json()["code"] == "tracking_table_invalid"
    assert _table(w, rid, "tables/missing.json").status_code == 404


def test_table_route_size_cap_and_access(make) -> None:
    c = make(PYCARET_TRACKING_MAX_TABLE_PREVIEW_BYTES="1024")
    w = World(c)
    rid = w.run()["id"]
    _put(w, rid, "t.csv", b"a\n" + b"1\n" * 2000)
    r = _table(w, rid, "t.csv")
    assert r.status_code == 413 and r.json()["code"] == "tracking_table_too_large"
    outsider = w.c.post(f"{API}/auth/signup", json={"email": "o@example.com", "password": "supersecret-pass", "accept_terms": True})
    assert outsider.status_code in (200, 201)
    h = {"Authorization": f"Bearer {outsider.json()['access_token']}"}
    assert w.c.get(f"{T}/runs/{rid}/table/t.csv", headers=h).status_code in (403, 404)
