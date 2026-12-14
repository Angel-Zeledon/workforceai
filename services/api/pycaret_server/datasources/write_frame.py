"""Write a DataFrame into a customer database: ``write_frame(conn, table, frame, mode, keys)``.

The one write path of the product (prediction publishing, and the transform layer's ``export``
step). It supports Postgres, Redshift, MySQL, SQL Server, Snowflake and BigQuery.

Rules, the same for every dialect:

* ``append`` only inserts; ``merge`` updates the rows whose ``keys`` already exist and inserts the
  rest (an upsert on keys that need no unique index). Nothing here ever drops, truncates or alters a
  table: a missing table is created (``create=True``), a table that lacks a column is refused.
* Every identifier (table, schema, columns) is validated and quoted; values are always bound.
* A merge goes through a session-scoped temporary table (BigQuery: a staging table that expires in
  an hour), so a failed merge leaves the target untouched.
* Rows are written in chunks inside one transaction: all of them land or none.

``conn`` is a :class:`WriteConn` (from :func:`open_write_conn`) or a bare SQLAlchemy ``Connection``.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

MODES = ("append", "merge")
#: Kinds this module can write to, with the dialect family each one uses.
WRITABLE_KINDS: dict[str, str] = {
    "postgres": "pg",
    "redshift": "pg",
    "mysql": "mysql",
    "sqlserver": "mssql",
    "snowflake": "snowflake",
    "bigquery": "bigquery",
    "sqlite": "pg",  # SQLAlchemy sqlite: the same UPDATE ... FROM / INSERT ... SELECT shape (tests)
}
CHUNK_ROWS = 1000
MAX_COLUMNS = 200
_PART = re.compile(r"[A-Za-z_][A-Za-z0-9_$]{0,127}")
_SQLALCHEMY_DIALECTS = {"postgresql": "postgres", "mysql": "mysql", "mssql": "sqlserver", "sqlite": "sqlite"}


class WriteFrameError(Exception):
    """A coded, user-presentable failure (``code`` is a ``write_*`` error code)."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


@dataclass
class WriteConn:
    """An open write connection. ``native`` is a SQLAlchemy ``Connection``, a Snowflake connection
    or a BigQuery ``Client``; ``owned`` connections are closed by :func:`open_write_conn`."""

    kind: str
    native: Any
    config: dict[str, Any] = field(default_factory=dict)
    engine: Any = None


@dataclass
class WriteResult:
    rows: int
    mode: str
    created: bool = False


# ------------------------------------------------------------------ identifiers


def split_table(table: str) -> list[str]:
    parts = str(table or "").split(".")
    if not 1 <= len(parts) <= 3 or not all(_PART.fullmatch(p) for p in parts):
        raise WriteFrameError(
            "write_bad_identifier",
            "the table name may only hold letters, digits and _ (schema.table is allowed)",
            name=str(table)[:80],
        )
    return parts


def clean_column(name: Any) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", str(name).strip()).strip("_").lower()
    if not s:
        s = "col"
    if s[0].isdigit():
        s = "c_" + s
    return s[:120]


def _q(family: str, name: str) -> str:
    if family == "mysql" or family == "bigquery":
        return f"`{name}`"
    if family == "mssql":
        return f"[{name}]"
    if family == "snowflake":
        return name  # unquoted: Snowflake folds to upper case, the same on every statement
    return f'"{name}"'


def _qt(family: str, parts: list[str]) -> str:
    return ".".join(_q(family, p) for p in parts)


# ------------------------------------------------------------------ frame -> rows


def normalise_frame(frame: Any, keys: list[str] | None = None) -> tuple[Any, list[str]]:
    """The frame with clean, unique lower-case column names, and the keys renamed the same way."""
    import pandas as pd

    if not isinstance(frame, pd.DataFrame):
        raise WriteFrameError("write_frame_invalid", "write_frame needs a pandas DataFrame")
    if frame.shape[1] == 0:
        raise WriteFrameError("write_frame_invalid", "the table to write has no columns")
    if frame.shape[1] > MAX_COLUMNS:
        raise WriteFrameError(
            "write_frame_invalid", f"at most {MAX_COLUMNS} columns can be written", max=MAX_COLUMNS
        )
    names: list[str] = []
    for c in frame.columns:
        base = clean_column(c)
        name, i = base, 2
        while name in names:
            name = f"{base}_{i}"
            i += 1
        names.append(name)
    out = frame.copy()
    out.columns = names
    ks = [clean_column(k) for k in (keys or [])]
    return out, ks


def _py(v: Any) -> Any:
    import numpy as np
    import pandas as pd

    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, (dict, list, tuple, set)):
        return json.dumps(v, default=str)
    return v


def to_records(frame: Any) -> list[dict[str, Any]]:
    cols = list(frame.columns)
    return [dict(zip(cols, (_py(v) for v in row), strict=True)) for row in frame.itertuples(index=False, name=None)]


def _kind_of(series: Any) -> str:
    import pandas as pd

    if pd.api.types.is_bool_dtype(series):
        return "bool"
    if pd.api.types.is_integer_dtype(series):
        return "int"
    if pd.api.types.is_float_dtype(series):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    return "text"


_TYPES: dict[str, dict[str, str]] = {
    "pg": {"bool": "BOOLEAN", "int": "BIGINT", "float": "DOUBLE PRECISION", "datetime": "TIMESTAMP", "text": "TEXT"},
    "mysql": {"bool": "BOOLEAN", "int": "BIGINT", "float": "DOUBLE", "datetime": "DATETIME(6)", "text": "TEXT"},
    "mssql": {"bool": "BIT", "int": "BIGINT", "float": "FLOAT", "datetime": "DATETIME2", "text": "NVARCHAR(MAX)"},
    "snowflake": {"bool": "BOOLEAN", "int": "BIGINT", "float": "FLOAT", "datetime": "TIMESTAMP_NTZ", "text": "VARCHAR"},
    "bigquery": {"bool": "BOOL", "int": "INT64", "float": "FLOAT64", "datetime": "TIMESTAMP", "text": "STRING"},
}


def column_type(family: str, series: Any, *, is_key: bool) -> str:
    kind = _kind_of(series)
    if is_key and kind == "text":
        # Indexable key text: MySQL and SQL Server cannot key a TEXT / MAX column.
        return {"mysql": "VARCHAR(255)", "mssql": "NVARCHAR(255)"}.get(family, _TYPES[family]["text"])
    return _TYPES[family][kind]


# ------------------------------------------------------------------ validation


def _check_args(mode: str, keys: list[str] | None, frame: Any, ks: list[str]) -> None:
    if mode not in MODES:
        raise WriteFrameError("write_mode_invalid", "mode must be append or merge", mode=str(mode)[:20])
    if mode == "merge":
        if not ks:
            raise WriteFrameError("write_keys_required", "a merge needs the key columns")
        missing = [k for k in ks if k not in frame.columns]
        if missing:
            raise WriteFrameError(
                "write_keys_missing", "a key column is not in the data", columns=", ".join(missing)[:200]
            )
        if frame[ks].isna().any().any():
            raise WriteFrameError("write_keys_null", "key columns cannot hold empty values", columns=", ".join(ks)[:200])


def _wrap(conn: Any) -> WriteConn:
    if isinstance(conn, WriteConn):
        return conn
    name = getattr(getattr(conn, "dialect", None), "name", None)
    kind = _SQLALCHEMY_DIALECTS.get(str(name))
    if kind is None:
        raise WriteFrameError("write_unsupported_kind", "this kind of connection cannot be written to", kind=str(name))
    return WriteConn(kind=kind, native=conn)


# ------------------------------------------------------------------ SQLAlchemy (pg, mysql, mssql)


def _existing_columns(sc: Any, parts: list[str]) -> dict[str, str] | None:
    from sqlalchemy import inspect

    insp = inspect(sc)
    schema = parts[-2] if len(parts) >= 2 else None
    name = parts[-1]
    if not insp.has_table(name, schema=schema):
        # Unquoted identifiers fold to lower case on Postgres: also try that spelling.
        if not insp.has_table(name.lower(), schema=schema.lower() if schema else None):
            return None
        name = name.lower()
        schema = schema.lower() if schema else None
    return {c["name"].lower(): c["name"] for c in insp.get_columns(name, schema=schema)}


def _create_ddl(family: str, parts: list[str], frame: Any, ks: list[str]) -> str:
    cols = ", ".join(
        f"{_q(family, c)} {column_type(family, frame[c], is_key=c in ks)}" + (" NOT NULL" if c in ks else "")
        for c in frame.columns
    )
    return f"CREATE TABLE {_qt(family, parts)} ({cols})"


def _insert_chunks(sc: Any, family: str, table_sql: str, cols: list[str], frame: Any) -> int:
    from sqlalchemy import text

    names = ", ".join(_q(family, c) for c in cols)
    binds = ", ".join(f":p{i}" for i in range(len(cols)))
    stmt = text(f"INSERT INTO {table_sql} ({names}) VALUES ({binds})")  # noqa: S608 - identifiers validated
    n = 0
    for start in range(0, len(frame), CHUNK_ROWS):
        part = to_records(frame.iloc[start : start + CHUNK_ROWS])
        sc.execute(stmt, [{f"p{i}": r[c] for i, c in enumerate(cols)} for r in part])
        n += len(part)
    return n


def _write_sqlalchemy(wc: WriteConn, parts: list[str], frame: Any, mode: str, ks: list[str], create: bool) -> WriteResult:
    from sqlalchemy import text

    sc = wc.native
    family = WRITABLE_KINDS[wc.kind]
    existing = _existing_columns(sc, parts)
    created = False
    if existing is None:
        if not create:
            raise WriteFrameError("write_table_missing", "the destination table does not exist", table=".".join(parts)[:120])
        sc.execute(text(_create_ddl(family, parts, frame, ks)))
        created = True
        actual = {c: c for c in frame.columns}
    else:
        missing = [c for c in frame.columns if c not in existing]
        if missing:
            raise WriteFrameError(
                "write_columns_missing",
                "the destination table lacks columns of the data",
                columns=", ".join(missing)[:200],
            )
        actual = {c: existing[c] for c in frame.columns}
        frame = frame.rename(columns=actual)
        ks = [actual[k] for k in ks]
    cols = list(frame.columns)
    target = _qt(family, parts)
    if mode == "append":
        return WriteResult(_insert_chunks(sc, family, target, cols, frame), mode, created)
    frame = frame.drop_duplicates(subset=ks, keep="last")
    stage_name = f"stg_{uuid.uuid4().hex[:12]}"
    if family == "mssql":
        stage = _q(family, "#" + stage_name)
        sc.execute(text(f"SELECT {', '.join(_q(family, c) for c in cols)} INTO {stage} FROM {target} WHERE 1 = 0"))  # noqa: S608
    else:
        stage = _q(family, stage_name)
        temp = "TEMPORARY" if family in ("mysql",) else "TEMP"
        sc.execute(
            text(
                f"CREATE {temp} TABLE {stage} AS SELECT {', '.join(_q(family, c) for c in cols)} "  # noqa: S608
                f"FROM {target} WHERE 1 = 0"
            )
        )
    n = _insert_chunks(sc, family, stage, cols, frame)
    for sql in merge_statements(family, target, stage, cols, ks):
        sc.execute(text(sql))
    return WriteResult(n, mode, created)


def merge_statements(family: str, target: str, stage: str, cols: list[str], keys: list[str]) -> list[str]:
    """The SQL that folds a staging table into ``target`` on ``keys`` (pure; tested per dialect)."""
    q = lambda c: _q(family, c)  # noqa: E731
    non_keys = [c for c in cols if c not in keys]
    on = " AND ".join(f"t.{q(k)} = s.{q(k)}" for k in keys)
    names = ", ".join(q(c) for c in cols)
    if family in ("mssql", "snowflake", "bigquery"):
        sets = ", ".join(f"t.{q(c)} = s.{q(c)}" for c in non_keys)
        update = f"WHEN MATCHED THEN UPDATE SET {sets} " if non_keys else ""
        values = ", ".join(f"s.{q(c)}" for c in cols)
        end = ";" if family == "mssql" else ""
        return [
            f"MERGE INTO {target} AS t USING {stage} AS s ON {on} "
            f"{update}WHEN NOT MATCHED THEN INSERT ({names}) VALUES ({values}){end}"
        ]
    out: list[str] = []
    if non_keys:
        if family == "mysql":
            sets = ", ".join(f"t.{q(c)} = s.{q(c)}" for c in non_keys)
            out.append(f"UPDATE {target} AS t JOIN {stage} AS s ON {on} SET {sets}")  # noqa: S608
        else:
            sets = ", ".join(f"{q(c)} = s.{q(c)}" for c in non_keys)
            out.append(f"UPDATE {target} AS t SET {sets} FROM {stage} AS s WHERE {on}")  # noqa: S608
    anti = " AND ".join(f"t.{q(k)} = s.{q(k)}" for k in keys)
    out.append(
        f"INSERT INTO {target} ({names}) SELECT {', '.join('s.' + q(c) for c in cols)} "  # noqa: S608
        f"FROM {stage} AS s WHERE NOT EXISTS (SELECT 1 FROM {target} AS t WHERE {anti})"
    )
    return out


# ------------------------------------------------------------------ Snowflake


def _write_snowflake(wc: WriteConn, parts: list[str], frame: Any, mode: str, ks: list[str], create: bool) -> WriteResult:
    conn = wc.native
    family = "snowflake"
    target = _qt(family, parts)
    cur = conn.cursor()
    try:
        existing: dict[str, str] | None
        try:
            cur.execute(f"DESCRIBE TABLE {target}")
            existing = {str(r[0]).lower(): str(r[0]) for r in cur.fetchall()}
        except Exception:  # noqa: BLE001 - a missing table raises a ProgrammingError
            existing = None
        created = False
        if existing is None:
            if not create:
                raise WriteFrameError(
                    "write_table_missing", "the destination table does not exist", table=".".join(parts)[:120]
                )
            cur.execute(_create_ddl(family, parts, frame, ks))
            created = True
        else:
            missing = [c for c in frame.columns if c not in existing]
            if missing:
                raise WriteFrameError(
                    "write_columns_missing",
                    "the destination table lacks columns of the data",
                    columns=", ".join(missing)[:200],
                )
        cols = list(frame.columns)
        names = ", ".join(_q(family, c) for c in cols)
        marks = ", ".join(["%s"] * len(cols))

        def load(into: str, data: Any) -> int:
            n = 0
            for start in range(0, len(data), CHUNK_ROWS):
                part = to_records(data.iloc[start : start + CHUNK_ROWS])
                cur.executemany(
                    f"INSERT INTO {into} ({names}) VALUES ({marks})",  # noqa: S608
                    [tuple(r[c] for c in cols) for r in part],
                )
                n += len(part)
            return n

        if mode == "append":
            n = load(target, frame)
        else:
            frame = frame.drop_duplicates(subset=ks, keep="last")
            stage = f"stg_{uuid.uuid4().hex[:12]}"
            cur.execute(f"CREATE TEMPORARY TABLE {stage} AS SELECT {names} FROM {target} WHERE 1 = 0")  # noqa: S608
            n = load(stage, frame)
            for sql in merge_statements(family, target, stage, cols, ks):
                cur.execute(sql)
        conn.commit()
        return WriteResult(n, mode, created)
    except Exception:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    finally:
        cur.close()


# ------------------------------------------------------------------ BigQuery


def _write_bigquery(wc: WriteConn, parts: list[str], frame: Any, mode: str, ks: list[str], create: bool) -> WriteResult:
    from google.cloud import bigquery
    from google.cloud.exceptions import NotFound

    client = wc.native
    if len(parts) < 2:
        raise WriteFrameError("write_bad_identifier", "a BigQuery table is written as dataset.table", name=".".join(parts))
    ref = ".".join(parts)
    created = False
    try:
        existing = client.get_table(ref)
        have = {f.name.lower() for f in existing.schema}
        missing = [c for c in frame.columns if c not in have]
        if missing:
            raise WriteFrameError(
                "write_columns_missing", "the destination table lacks columns of the data", columns=", ".join(missing)[:200]
            )
    except NotFound as exc:
        if not create:
            raise WriteFrameError(
                "write_table_missing", "the destination table does not exist", table=ref[:120]
            ) from exc
        created = True

    def load(into: str, data: Any) -> int:
        cfg = bigquery.LoadJobConfig(
            write_disposition="WRITE_APPEND", create_disposition="CREATE_IF_NEEDED"
        )
        client.load_table_from_dataframe(data, into, job_config=cfg).result()
        return len(data)

    if mode == "append":
        return WriteResult(load(ref, frame), mode, created)
    if created:
        # Nothing to match against yet: the first write is a plain load.
        return WriteResult(load(ref, frame.drop_duplicates(subset=ks, keep="last")), mode, True)
    frame = frame.drop_duplicates(subset=ks, keep="last")
    stage = ".".join([*parts[:-1], f"_stg_{uuid.uuid4().hex[:12]}"])
    n = load(stage, frame)
    try:
        import datetime as _dt

        table = client.get_table(stage)
        table.expires = _dt.datetime.now(_dt.UTC) + _dt.timedelta(hours=1)
        client.update_table(table, ["expires"])
        sql = merge_statements("bigquery", f"`{ref}`", f"`{stage}`", list(frame.columns), ks)[0]
        client.query(sql).result()
    finally:
        try:
            client.delete_table(stage, not_found_ok=True)
        except Exception:  # noqa: BLE001 - it expires in an hour anyway
            pass
    return WriteResult(n, mode, False)


# ------------------------------------------------------------------ public API


def write_frame(
    conn: Any,
    table: str,
    frame: Any,
    mode: str = "append",
    keys: list[str] | None = None,
    *,
    create: bool = True,
    commit: bool = True,
) -> WriteResult:
    """Insert (``append``) or upsert on ``keys`` (``merge``) the rows of ``frame`` into ``table``.

    Column names are normalised to lower-case ``[a-z0-9_]``; ``keys`` follow the same rule. Raises
    :class:`WriteFrameError`; unexpected database errors propagate after a rollback.
    """
    wc = _wrap(conn)
    if wc.kind not in WRITABLE_KINDS:
        raise WriteFrameError("write_unsupported_kind", "this kind of connection cannot be written to", kind=wc.kind)
    parts = split_table(table)
    frame, ks = normalise_frame(frame, keys)
    _check_args(mode, keys, frame, ks)
    if len(frame) == 0:
        return WriteResult(0, mode, False)
    family = WRITABLE_KINDS[wc.kind]
    try:
        if family == "snowflake":
            return _write_snowflake(wc, parts, frame, mode, ks, create)
        if family == "bigquery":
            return _write_bigquery(wc, parts, frame, mode, ks, create)
        res = _write_sqlalchemy(wc, parts, frame, mode, ks, create)
        if commit:
            wc.native.commit()
        return res
    except WriteFrameError:
        _rollback(wc)
        raise
    except Exception:
        _rollback(wc)
        raise


def _rollback(wc: WriteConn) -> None:
    if WRITABLE_KINDS.get(wc.kind) in ("snowflake", "bigquery"):
        return
    try:
        wc.native.rollback()
    except Exception:  # noqa: BLE001
        pass


@contextmanager
def open_write_conn(kind: str, config: dict[str, Any], secret_value: str | None) -> Iterator[WriteConn]:
    """Open the connection of a registered driver kind for writing; closed on exit."""
    if kind not in WRITABLE_KINDS or kind == "sqlite":
        raise WriteFrameError("write_unsupported_kind", "this kind of connection cannot be written to", kind=str(kind)[:30])
    if kind in ("postgres", "redshift", "mysql", "sqlserver"):
        from pycaret_server.datasources._sql_common import make_engine

        if kind == "mysql":
            from pycaret_server.datasources.mysql_driver import _build_url as url_of
        elif kind == "sqlserver":
            from pycaret_server.datasources.mssql_driver import _build_url as url_of
        else:
            from pycaret_server.datasources.postgres_driver import _build_url as pg_url

            port = 5439 if kind == "redshift" else 5432

            def url_of(c: dict[str, Any], s: str | None) -> Any:
                return pg_url(c, s, default_port=port)

        engine = make_engine(url_of(config, secret_value))
        sc = engine.connect()
        try:
            yield WriteConn(kind=kind, native=sc, config=config, engine=engine)
        finally:
            sc.close()
            engine.dispose()
        return
    if kind == "snowflake":
        from pycaret_server.datasources.snowflake_driver import _connect

        native = _connect(config, secret_value)
        try:
            yield WriteConn(kind=kind, native=native, config=config)
        finally:
            native.close()
        return
    from pycaret_server.datasources.bigquery_driver import _client

    client = _client(config, secret_value)
    try:
        yield WriteConn(kind=kind, native=client, config=config)
    finally:
        client.close()


class WriteFrameMixin:
    """Gives a datasource driver a ``write_frame`` method (Postgres, MySQL, SQL Server, Snowflake, BigQuery)."""

    kind: str

    def write_frame(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        table: str,
        frame: Any,
        mode: str = "append",
        keys: list[str] | None = None,
        create: bool = True,
    ) -> WriteResult:
        with open_write_conn(self.kind, config, secret_value) as wc:
            return write_frame(wc, table, frame, mode, keys, create=create)
