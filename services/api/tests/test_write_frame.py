"""``write_frame``: append / merge into a customer table, never DDL beyond CREATE, coded refusals."""

from __future__ import annotations

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from pycaret_server.datasources import write_frame as wf
from pycaret_server.datasources.write_frame import WriteConn, WriteFrameError, write_frame


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    with eng.connect() as c:
        yield c


def _rows(conn, table="preds"):
    return [tuple(r) for r in conn.execute(text(f"SELECT * FROM {table} ORDER BY 1")).all()]


def test_append_creates_then_appends(conn):
    df = pd.DataFrame({"Prediction ID": ["a", "b"], "Score": [0.1, 0.9], "ok": [True, False]})
    res = write_frame(conn, "preds", df)
    assert res.rows == 2 and res.created
    res = write_frame(conn, "preds", df.assign(**{"Prediction ID": ["c", "d"]}))
    assert res.rows == 2 and not res.created
    assert [r[0] for r in _rows(conn)] == ["a", "b", "c", "d"]  # columns were normalised to prediction_id


def test_merge_updates_matching_keys_and_inserts_the_rest(conn):
    write_frame(conn, "preds", pd.DataFrame({"id": ["a", "b"], "score": [0.1, 0.2]}))
    res = write_frame(
        conn, "preds", pd.DataFrame({"id": ["b", "c", "c"], "score": [0.7, 0.3, 0.4]}), mode="merge", keys=["id"]
    )
    assert res.rows == 2  # the duplicate key inside the frame keeps its last row
    assert _rows(conn) == [("a", 0.1), ("b", 0.7), ("c", 0.4)]


def test_merge_with_only_key_columns_inserts_new_keys(conn):
    write_frame(conn, "preds", pd.DataFrame({"id": ["a"]}))
    write_frame(conn, "preds", pd.DataFrame({"id": ["a", "b"]}), mode="merge", keys=["id"])
    assert _rows(conn) == [("a",), ("b",)]


def test_nan_becomes_null_and_numpy_scalars_are_plain(conn):
    write_frame(conn, "preds", pd.DataFrame({"id": ["a", "b"], "score": [float("nan"), 2.0]}))
    assert _rows(conn) == [("a", None), ("b", 2.0)]


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"mode": "upsert"}, "write_mode_invalid"),
        ({"mode": "merge"}, "write_keys_required"),
        ({"mode": "merge", "keys": ["nope"]}, "write_keys_missing"),
    ],
)
def test_bad_arguments_are_coded(conn, kwargs, code):
    with pytest.raises(WriteFrameError) as e:
        write_frame(conn, "preds", pd.DataFrame({"id": ["a"]}), **kwargs)
    assert e.value.code == code


def test_null_keys_refused(conn):
    with pytest.raises(WriteFrameError) as e:
        write_frame(conn, "preds", pd.DataFrame({"id": ["a", None]}), mode="merge", keys=["id"])
    assert e.value.code == "write_keys_null"


@pytest.mark.parametrize("name", ["bad name", "a;drop table x", 'q"x', "a.b.c.d", "", "1abc"])
def test_identifiers_are_validated(conn, name):
    with pytest.raises(WriteFrameError) as e:
        write_frame(conn, name, pd.DataFrame({"id": ["a"]}))
    assert e.value.code == "write_bad_identifier"


def test_missing_columns_are_refused_and_nothing_is_altered(conn):
    write_frame(conn, "preds", pd.DataFrame({"id": ["a"]}))
    with pytest.raises(WriteFrameError) as e:
        write_frame(conn, "preds", pd.DataFrame({"id": ["b"], "extra": [1]}))
    assert e.value.code == "write_columns_missing"
    cols = [r[1] for r in conn.execute(text("PRAGMA table_info(preds)")).all()]
    assert cols == ["id"] and _rows(conn) == [("a",)]


def test_create_off_refuses_a_missing_table(conn):
    with pytest.raises(WriteFrameError) as e:
        write_frame(conn, "nowhere", pd.DataFrame({"id": ["a"]}), create=False)
    assert e.value.code == "write_table_missing"


def test_existing_table_columns_are_matched_case_insensitively(conn):
    conn.execute(text('CREATE TABLE preds ("ID" TEXT, "Score" REAL)'))
    write_frame(conn, "preds", pd.DataFrame({"id": ["a"], "score": [1.5]}))
    write_frame(conn, "preds", pd.DataFrame({"id": ["a"], "score": [2.5]}), mode="merge", keys=["id"])
    assert _rows(conn) == [("a", 2.5)]


def test_empty_frame_writes_nothing(conn):
    res = write_frame(conn, "preds", pd.DataFrame({"id": []}))
    assert res.rows == 0


def test_a_failed_write_is_rolled_back(conn):
    write_frame(conn, "preds", pd.DataFrame({"id": ["a"], "score": [1.0]}))
    bad = pd.DataFrame({"id": ["b", "c"], "score": [1.0, "x" * 10]})
    conn.execute(text("CREATE UNIQUE INDEX u ON preds(id)"))
    with pytest.raises(Exception):  # noqa: B017 - a unique violation from the database
        write_frame(conn, "preds", bad.assign(id=["z", "z"]))
    assert _rows(conn) == [("a", 1.0)]


def test_wrapping_a_bare_connection_and_unsupported_dialects():
    assert wf._wrap(WriteConn(kind="postgres", native=None)).kind == "postgres"
    with pytest.raises(WriteFrameError) as e:
        write_frame(WriteConn(kind="oracle", native=None), "t", pd.DataFrame({"id": [1]}))
    assert e.value.code == "write_unsupported_kind"


@pytest.mark.parametrize(
    ("family", "must", "must_not"),
    [
        ("pg", ["UPDATE tgt AS t SET", "FROM stg AS s WHERE", "WHERE NOT EXISTS"], ["MERGE"]),
        ("mysql", ["UPDATE tgt AS t JOIN stg AS s ON", "WHERE NOT EXISTS"], ["MERGE"]),
        ("mssql", ["MERGE INTO tgt AS t USING stg AS s ON", "WHEN NOT MATCHED THEN INSERT", ";"], ["DROP", "DELETE"]),
        ("snowflake", ["MERGE INTO tgt AS t USING stg AS s ON", "WHEN MATCHED THEN UPDATE SET"], ["DROP"]),
        ("bigquery", ["MERGE INTO tgt AS t USING stg AS s ON", "WHEN NOT MATCHED THEN INSERT"], ["DROP"]),
    ],
)
def test_merge_statements_per_dialect(family, must, must_not):
    sql = " | ".join(wf.merge_statements(family, "tgt", "stg", ["id", "score"], ["id"]))
    for m in must:
        assert m in sql, (family, sql)
    for m in must_not:
        assert m not in sql, (family, sql)
    assert "DROP" not in sql and "TRUNCATE" not in sql


def test_column_types_per_family():
    s = pd.Series([1, 2])
    assert wf.column_type("pg", s, is_key=False) == "BIGINT"
    assert wf.column_type("mysql", pd.Series(["a"]), is_key=True) == "VARCHAR(255)"
    assert wf.column_type("mssql", pd.Series(["a"]), is_key=False) == "NVARCHAR(MAX)"
    assert wf.column_type("bigquery", pd.Series([1.5]), is_key=False) == "FLOAT64"
    assert wf.column_type("snowflake", pd.Series([True]), is_key=False) == "BOOLEAN"


def test_drivers_expose_write_frame():
    from pycaret_server.datasources import get_driver

    for kind in ("postgres", "redshift", "mysql", "sqlserver", "snowflake", "bigquery"):
        assert callable(getattr(get_driver(kind), "write_frame", None)), kind
