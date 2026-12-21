"""Real column names in the visual builder, and no invented rows for a wrong one."""

from __future__ import annotations

import pandas as pd
import pytest

from pycaret_server.errors import ApiError
from pycaret_server.queries import builder, upload_engine

DF = pd.DataFrame({"año fiscal": [2024, 2025], "Precio (€)": [1.5, 2.5], "a/b": ["x", "y"]})


def _rows(sql: str) -> list[tuple]:
    con = upload_engine._connect(DF)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


@pytest.mark.parametrize("name", list(DF.columns))
def test_the_builder_takes_the_columns_a_file_really_has(name) -> None:
    sql = builder.compile_spec({"table": upload_engine.TABLE, "columns": [{"name": name}]}, "sqlite", [])
    assert [r[0] for r in _rows(sql)] == list(DF[name])


@pytest.mark.parametrize(
    "name", ['a"b', "a`b", "a]b", "a[b", "a;b", "a:b", "a--b", "a/*b", "a\\b", "a\nb", "a%b", "a?b", " a", "a ", "", "x" * 129]
)
def test_a_name_that_could_leave_its_quotes_is_refused(name) -> None:
    with pytest.raises(ApiError):
        builder.compile_spec({"table": "t", "columns": [{"name": name}]}, "postgres", [])


def test_a_quoted_column_that_does_not_exist_is_an_error_not_its_own_name() -> None:
    with pytest.raises(Exception, match="no such column"):
        _rows(f'SELECT "importe" FROM {upload_engine.TABLE}')
