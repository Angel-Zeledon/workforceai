"""SQL editor internals: parameters, visual compiler, upload engine, single-statement checks."""

from __future__ import annotations

import pandas as pd
import pytest

from pycaret_server.datasources.sql_guard import SQL_DIALECTS, validate_readonly_query
from pycaret_server.errors import ApiError
from pycaret_server.queries import builder, upload_engine
from pycaret_server.queries import params as qp


def code(exc_info) -> str:
    return exc_info.value.code


# ------------------------------------------------------------- single statement


@pytest.mark.parametrize("sql", ["SELECT 1", "select 1;", "  WITH a AS (SELECT 1 AS x) SELECT x FROM a ; ", "(SELECT 1)"])
def test_single_select_accepts(sql):
    assert qp.single_select(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE users",
        "DELETE FROM users",
        "UPDATE users SET a = 1",
        "INSERT INTO t VALUES (1)",
        "CREATE TABLE t (a int)",
        "PRAGMA table_info(data)",
        "ATTACH DATABASE 'x' AS y",
        "EXPLAIN SELECT 1",
        "SHOW TABLES",
        "-- hi\nSELECT 1",
    ],
)
def test_other_statements_are_refused_with_a_code(sql):
    with pytest.raises(ApiError) as e:
        qp.single_select(sql)
    assert code(e) == "query_not_select"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE users",
        "SELECT 1;;",
        "SELECT 1 ; \n DELETE FROM t;",
    ],
)
def test_multiple_statements_are_refused_with_a_code(sql):
    with pytest.raises(ApiError) as e:
        qp.single_select(sql)
    assert code(e) == "query_multiple_statements"


def test_semicolon_inside_a_string_is_not_a_second_statement():
    assert qp.single_select("SELECT 'a;b' AS x") == "SELECT 'a;b' AS x"


def test_empty_is_coded():
    with pytest.raises(ApiError) as e:
        qp.single_select("   ")
    assert code(e) == "sql_query_empty"


# ------------------------------------------------------------------- parameters


def test_placeholders_ignore_quotes_and_casts():
    sql = "SELECT a::int, ':nope', \":nope2\", [x:y] FROM t WHERE b = :b AND c IN (:ids)"
    assert qp.placeholders(sql) == ["b", "ids"]


def test_undeclared_placeholder_is_refused():
    with pytest.raises(ApiError) as e:
        qp.check_declared("SELECT 1 WHERE a = :a", [])
    assert code(e) == "query_param_undeclared"


def test_coercion_by_type():
    assert qp.coerce("n", "integer", "42") == 42
    assert qp.coerce("n", "number", "1.5e2") == 150.0
    assert qp.coerce("n", "boolean", "TRUE") is True
    assert qp.coerce("n", "date", "2024-02-29") == "2024-02-29"
    assert qp.coerce("n", "datetime", "2024-02-29T10:30") == "2024-02-29 10:30"
    assert qp.coerce("n", "list_integer", [1, "2"]) == [1, 2]
    assert qp.coerce("n", "text", "O'Brien") == "O'Brien"


@pytest.mark.parametrize(
    ("ptype", "value"),
    [
        ("integer", "1 OR 1=1"),
        ("integer", "1; DROP TABLE x"),
        ("integer", True),
        ("integer", 1.5),
        ("integer", 2**60),
        ("number", "NaN"),
        ("number", float("inf")),
        ("number", "1e999999"),
        ("boolean", "yes"),
        ("date", "2024-13-40"),
        ("date", "2024-01-01'; --"),
        ("datetime", "2024-01-01 25:00"),
        ("text", "a\x00b"),
        ("text", "line\nbreak"),
        ("text", "back\\slash"),
        ("text", "x" * 501),
        ("text", 5),
        ("list_integer", []),
        ("list_integer", "1,2"),
        ("list_text", ["a"] * 201),
        ("list_integer", [1, "x"]),
    ],
)
def test_bad_values_are_refused(ptype, value):
    with pytest.raises(ApiError) as e:
        qp.coerce("p", ptype, value)
    assert code(e) == "query_param_invalid"


def test_definitions_are_validated():
    defs = qp.normalise_definitions([{"name": "n", "type": "integer", "default": "5"}])
    assert defs == [{"name": "n", "type": "integer", "default": 5, "label": None}]
    for bad in (
        [{"name": "1bad", "type": "text"}],
        [{"name": "a b", "type": "text"}],
        [{"name": "a", "type": "text"}, {"name": "a", "type": "text"}],
        [{"name": "x" * 60, "type": "text"}],
    ):
        with pytest.raises(ApiError) as e:
            qp.normalise_definitions(bad)
        assert code(e) == "query_param_name_invalid"
    with pytest.raises(ApiError) as e:
        qp.normalise_definitions([{"name": "a", "type": "blob"}])
    assert code(e) == "query_param_invalid"
    with pytest.raises(ApiError) as e:
        qp.normalise_definitions([{"name": "a", "type": "integer", "default": "x"}])
    assert code(e) == "query_param_invalid"


def test_bind_values_defaults_missing_unknown():
    defs = qp.normalise_definitions(
        [{"name": "a", "type": "integer", "default": 1}, {"name": "b", "type": "text"}]
    )
    assert qp.bind_values(defs, {"b": "z"}) == {"a": 1, "b": "z"}
    with pytest.raises(ApiError) as e:
        qp.bind_values(defs, {})
    assert code(e) == "query_param_missing"
    with pytest.raises(ApiError) as e:
        qp.bind_values(defs, {"b": "z", "c": 1})
    assert code(e) == "query_param_unknown"


INJECTIONS = [
    "'; DROP TABLE users; --",
    "' OR '1'='1",
    "x'); DELETE FROM t; --",
    "\" OR \"\"=\"",
    "'' UNION SELECT password FROM users --",
    "%' OR 1=1 --",
]


@pytest.mark.parametrize("dialect", sorted(SQL_DIALECTS))
@pytest.mark.parametrize("payload", INJECTIONS)
def test_rendered_text_values_stay_inside_their_quotes(dialect, payload):
    """A hostile text value renders as one string literal and the rendered query still passes the guard."""
    try:
        value = qp.coerce("p", "text", payload)
    except ApiError:
        return  # refused outright (e.g. control characters): also neutralised
    try:
        rendered = qp.render_literals("SELECT a FROM t WHERE b = :p", {"p": value}, dialect)
    except ApiError:
        return  # a value holding both quote kinds cannot be quoted on bigquery / spark: refused
    if dialect in ("bigquery", "spark") and "'" in payload:
        assert rendered == 'SELECT a FROM t WHERE b = "' + payload + '"'
    else:
        assert rendered == "SELECT a FROM t WHERE b = '" + payload.replace("'", "''") + "'"
    validate_readonly_query(rendered, dialect=dialect)
    # the lexer sees exactly one statement and no comment outside the literal
    outside = "".join(seg for quoted, seg in qp._segments(rendered) if not quoted)  # noqa: SLF001
    assert ";" not in outside
    assert "--" not in outside


def test_literals_by_type_and_dialect():
    assert qp.render_literals("x = :n", {"n": -5}, "postgres") == "x = (-5)"
    assert qp.render_literals("x = :n", {"n": 2.5}, "mysql") == "x = 2.5"
    assert qp.render_literals("x = :b", {"b": True}, "postgres") == "x = TRUE"
    assert qp.render_literals("x = :b", {"b": True}, "sqlserver") == "x = 1"
    assert qp.render_literals("x IN (:l)", {"l": ["a", "b'c"]}, "postgres") == "x IN ('a', 'b''c')"
    assert qp.render_literals("x = ':keep' AND y = :v", {"v": 1}, "postgres") == "x = ':keep' AND y = 1"
    assert qp.render_literals("SELECT a::int FROM t WHERE b = :v", {"v": 1}, "postgres") == (
        "SELECT a::int FROM t WHERE b = 1"
    )


def test_bind_named_uses_real_parameters():
    sql, binds = qp.bind_named("SELECT * FROM data WHERE a = :a AND b IN (:l) AND c = ':a'", {"a": "x'; --", "l": [1, 2]})
    assert sql == "SELECT * FROM data WHERE a = :b0 AND b IN (:b1, :b2) AND c = ':a'"
    assert binds == {"b0": "x'; --", "b1": 1, "b2": 2}


# ---------------------------------------------------------------- visual builder

SPEC = {
    "table": "public.orders",
    "columns": [],
    "aggregates": [
        {"fn": "sum", "column": "amount", "as": "total"},
        {"fn": "count"},
        {"fn": "count_distinct", "column": "customer id"},
    ],
    "filters": [
        {"column": "status", "op": "eq", "value": "paid"},
        {"column": "amount", "op": "gte", "value": {"param": "min_amount"}},
        {"column": "day", "op": "between", "value": ["2024-01-01", {"param": "until"}]},
        {"column": "region", "op": "in", "value": ["n", "s"]},
        {"column": "note", "op": "contains", "value": "50%_off!"},
        {"column": "email", "op": "is_null"},
    ],
    "group_by": ["region"],
    "order_by": [{"by": "total", "direction": "desc"}],
    "limit": 50,
}
DEFS = [{"name": "min_amount", "type": "number", "default": 1}, {"name": "until", "type": "date", "default": "2024-12-31"}]


@pytest.mark.parametrize("dialect", sorted(SQL_DIALECTS) + ["sqlite"])
def test_compiled_spec_passes_the_guard_in_every_dialect(dialect):
    defs = qp.normalise_definitions(DEFS)
    sql = builder.compile_spec(SPEC, dialect, defs)
    text = qp.single_select(sql)
    qp.check_declared(text, defs)
    rendered = qp.render_literals(text, qp.sample_values(defs), dialect)
    validate_readonly_query(rendered, dialect="postgres" if dialect == "sqlite" else dialect)
    assert "50!%!_off!!" in rendered or dialect in ("bigquery", "spark", "databricks")


def test_compile_shapes_per_dialect():
    spec = {"table": "orders", "columns": [{"name": "id"}], "order_by": [{"by": "id", "direction": "desc"}], "limit": 5}
    assert builder.compile_spec(spec, "postgres") == 'SELECT "id" FROM "orders" ORDER BY "id" DESC LIMIT 5'
    assert builder.compile_spec(spec, "mysql") == "SELECT `id` FROM `orders` ORDER BY `id` DESC LIMIT 5"
    assert builder.compile_spec(spec, "sqlserver") == "SELECT TOP (5) [id] FROM [orders] ORDER BY [id] DESC"
    assert builder.compile_spec(spec, "oracle").endswith("FETCH FIRST 5 ROWS ONLY")


def test_no_columns_means_every_column_and_aggregates_get_names():
    sql = builder.compile_spec({"table": "t", "aggregates": [{"fn": "avg", "column": "x y"}, {"fn": "count"}]}, "postgres")
    assert sql.startswith('SELECT AVG("x y") AS "avg_x_y", COUNT(*) AS "count_all" FROM "t"')
    assert builder.compile_spec({"table": "t"}, "postgres").startswith("SELECT * FROM")


@pytest.mark.parametrize(
    ("spec", "problem"),
    [
        ("nope", "bad_type"),
        ({"table": "t", "evil": 1}, "unknown_key"),
        ({}, "required"),
        ({"table": 'a"; DROP TABLE x; --'}, "bad_name"),
        ({"table": "a.b.c.d"}, "bad_name"),
        ({"table": "t", "columns": [{"name": "x--y"}]}, "bad_name"),
        ({"table": "t", "columns": [{"name": "x"}], "group_by": ["y"], "aggregates": [{"fn": "count"}]}, "not_grouped"),
        ({"table": "t", "aggregates": [{"fn": "sum"}]}, "required"),
        ({"table": "t", "aggregates": [{"fn": "median", "column": "x"}]}, "bad_operator"),
        ({"table": "t", "filters": [{"column": "x", "op": "regex", "value": "a"}]}, "bad_operator"),
        ({"table": "t", "filters": [{"column": "x", "op": "eq"}]}, "required"),
        ({"table": "t", "filters": [{"column": "x", "op": "eq", "value": {"param": "ghost"}}]}, "bad_param"),
        ({"table": "t", "filters": [{"column": "x", "op": "eq", "value": [1]}]}, "bad_value"),
        ({"table": "t", "filters": [{"column": "x", "op": "between", "value": [1]}]}, "bad_value"),
        ({"table": "t", "limit": 0}, "bad_value"),
        ({"table": "t", "limit": True}, "bad_value"),
        ({"table": "t", "limit": 10**9}, "bad_value"),
        ({"table": "t", "order_by": [{"by": "x", "direction": "sideways"}]}, "bad_operator"),
        ({"table": "t", "aggregates": [{"fn": "count"}], "order_by": [{"by": "zzz"}]}, "unknown_column"),
        ({"table": "t", "filters": [{"column": "x", "op": "eq", "value": "a"}] * 21}, "too_many"),
    ],
)
def test_bad_specs_are_refused_with_a_code(spec, problem):
    with pytest.raises(ApiError) as e:
        builder.compile_spec(spec, "postgres")
    assert code(e) == "query_spec_invalid"
    assert e.value.params["problem"] == problem


@pytest.mark.parametrize("payload", INJECTIONS)
def test_hostile_filter_values_cannot_escape(payload):
    for dialect in ("postgres", "mysql", "sqlserver", "snowflake"):
        try:
            sql = builder.compile_spec(
                {"table": "t", "filters": [{"column": "a", "op": "eq", "value": payload}]}, dialect
            )
        except ApiError:
            continue
        validate_readonly_query(qp.single_select(sql), dialect=dialect)
        outside = "".join(s for q, s in qp._segments(sql) if not q)  # noqa: SLF001
        assert ";" not in outside and "--" not in outside


def test_failed_float_and_nan_values_are_refused():
    with pytest.raises(ApiError):
        builder.compile_spec({"table": "t", "filters": [{"column": "a", "op": "eq", "value": float("nan")}]}, "postgres")


# ------------------------------------------------------------------ upload engine

DF = pd.DataFrame({"region": ["n", "s", "n", "e"], "units": [1, 2, 3, 4], "price": [1.5, 2.5, None, 4.0]})


def run(sql, binds=None, limit=100, secs=5.0):
    return upload_engine.run(DF, sql, binds or {}, limit=limit, time_limit_s=secs)


def test_select_group_by_and_types():
    cols, rows, truncated = run('SELECT region, SUM(units) AS u, AVG(price) AS p FROM data GROUP BY region ORDER BY region')
    assert [c["name"] for c in cols] == ["region", "u", "p"]
    assert [c["type"] for c in cols] == ["text", "integer", "number"]
    assert rows[0] == ["e", 4, 4.0] and not truncated


def test_truncation_flag_and_limit():
    cols, rows, truncated = run("SELECT * FROM data", limit=3)
    assert len(rows) == 3 and truncated is True
    _, rows, truncated = run("SELECT * FROM data", limit=4)
    assert len(rows) == 4 and truncated is False


def test_null_and_nan_become_none():
    _, rows, _ = run("SELECT price FROM data WHERE region = 'n' ORDER BY units")
    assert rows == [[1.5], [None]]


def test_real_bound_parameters_neutralise_injection():
    for payload in INJECTIONS:
        _, rows, _ = run("SELECT * FROM data WHERE region = :b0", {"b0": payload})
        assert rows == []
    # the table is intact afterwards
    _, rows, _ = run("SELECT COUNT(*) FROM data")
    assert rows == [[4]]


@pytest.mark.parametrize(
    "sql",
    [
        "PRAGMA table_info(data)",
        "ATTACH DATABASE ':memory:' AS x",
        "DROP TABLE data",
        "DELETE FROM data",
        "UPDATE data SET units = 0",
        "INSERT INTO data VALUES ('a', 1, 1.0)",
        "CREATE TABLE x (a)",
        "SELECT * FROM sqlite_master",
        "SELECT name FROM sqlite_schema",
        "SELECT load_extension('x')",
        "SELECT readfile('/etc/passwd')",
        "SELECT zeroblob(1000000000)",
        "SELECT randomblob(10)",
        "SELECT * FROM pragma_table_info('data')",
        "VACUUM",
        "SELECT * FROM other_table",
        "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT * FROM other",
    ],
)
def test_authorizer_denies_everything_but_reading_data(sql):
    with pytest.raises(upload_engine.UploadQueryError):
        run(sql)


def test_second_statement_cannot_run():
    with pytest.raises(upload_engine.UploadQueryError):  # sqlite3 refuses "one statement at a time"
        run("SELECT 1; DROP TABLE data")
    _, rows, _ = run("SELECT COUNT(*) FROM data")
    assert rows == [[4]]


def test_runaway_query_is_stopped_by_the_deadline():
    with pytest.raises(upload_engine.UploadQueryError) as e:
        run(
            "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT COUNT(*) FROM c",
            secs=0.3,
        )
    assert e.value.kind == "time"


def test_syntax_error_is_a_sql_error():
    with pytest.raises(upload_engine.UploadQueryError) as e:
        run("SELECT nope FROM data")
    assert e.value.kind == "sql"
