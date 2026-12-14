"""Run a read-only SELECT over DataFrames: DuckDB when installed, SQLite otherwise.

Inputs are registered under generated names; the query text was already checked as a single
read-only SELECT. The engine then gets no file or network access (DuckDB
``enable_external_access`` off and locked, SQLite authorizer allowing reads only), a memory
cap, a deadline and a row cap on the result.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from typing import Any

import pandas as pd

from pycaret_server.transforms.errors import TransformError


def duckdb_available() -> bool:
    try:
        import duckdb  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


def run(
    sql: str,
    frames: dict[str, pd.DataFrame],
    *,
    timeout_seconds: float,
    max_rows: int,
    prefer: str = "duckdb",
) -> tuple[pd.DataFrame, str]:
    """``(result, engine_name)``; raises :class:`TransformError`."""
    if prefer == "duckdb" and duckdb_available():
        return _duckdb(sql, frames, timeout_seconds, max_rows), "duckdb"
    return _sqlite(sql, frames, timeout_seconds, max_rows), "sqlite"


def _fail(exc: Exception) -> TransformError:
    text = " ".join(str(exc).split())[:300]
    return TransformError("transform_sql_failed", "the SQL could not run on this data", reason=text)


def _cap(frame: pd.DataFrame, max_rows: int) -> pd.DataFrame:
    if len(frame) > max_rows:
        raise TransformError(
            "transform_output_too_large", "the model returned more rows than allowed", limit=max_rows
        )
    return frame


def _duckdb(sql: str, frames: dict[str, pd.DataFrame], timeout: float, max_rows: int) -> pd.DataFrame:
    import duckdb

    from pycaret_server.config import get_settings

    s = get_settings()
    cfg: dict[str, Any] = {"threads": int(s.scale_duckdb_threads or 0) or 2}
    mem = int(s.scale_duckdb_memory_bytes or 0)
    cfg["memory_limit"] = f"{max(256, mem >> 20)}MB" if mem else "1GB"
    con = duckdb.connect(":memory:", config=cfg)
    timer: threading.Timer | None = None
    timed_out = threading.Event()
    try:
        for name, df in frames.items():
            con.register(name, df)
        for stmt in ("SET enable_external_access=false", "SET lock_configuration=true"):
            try:
                con.execute(stmt)
            except Exception:  # noqa: BLE001 - older builds: the query guard still applies
                break

        def _interrupt() -> None:
            timed_out.set()
            try:
                con.interrupt()
            except Exception:  # noqa: BLE001
                pass

        timer = threading.Timer(timeout, _interrupt)
        timer.daemon = True
        timer.start()
        out = con.execute(f"SELECT * FROM ({sql}) AS _q LIMIT {int(max_rows) + 1}").fetchdf()
        return _cap(out, max_rows)
    except TransformError:
        raise
    except Exception as exc:  # noqa: BLE001
        if timed_out.is_set():
            raise TransformError(
                "transform_timeout", "the model took longer than allowed", retryable=True, seconds=int(timeout)
            ) from exc
        raise _fail(exc) from exc
    finally:
        if timer is not None:
            timer.cancel()
        con.close()


_ALLOWED = {
    getattr(sqlite3, n)
    for n in ("SQLITE_SELECT", "SQLITE_READ", "SQLITE_FUNCTION", "SQLITE_RECURSIVE")
    if hasattr(sqlite3, n)
}


def _sqlite(sql: str, frames: dict[str, pd.DataFrame], timeout: float, max_rows: int) -> pd.DataFrame:
    con = sqlite3.connect(":memory:")
    try:
        for name, df in frames.items():
            df.to_sql(name, con, index=False)
        deadline = time.monotonic() + timeout

        def _auth(action: int, *_a: Any) -> int:
            return sqlite3.SQLITE_OK if action in _ALLOWED else sqlite3.SQLITE_DENY

        con.set_authorizer(_auth)
        con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        try:
            out = pd.read_sql_query(f"SELECT * FROM ({sql}) AS _q LIMIT {int(max_rows) + 1}", con)
        except Exception as exc:  # noqa: BLE001
            if time.monotonic() > deadline:
                raise TransformError(
                    "transform_timeout", "the model took longer than allowed", retryable=True, seconds=int(timeout)
                ) from exc
            raise _fail(exc) from exc
        return _cap(out, max_rows)
    finally:
        con.close()
