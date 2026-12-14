"""Incremental sync of a database source: a cursor column, merge on a key, per-source mode.

Settings live on the data source (``config.sync``); the position reached lives beside it
(``config.sync_state``). Modes:

* ``full``        read the whole table every time (the default, what refresh always did)
* ``incremental`` read only rows whose cursor value is above the last one, replace stored rows
                  with the same key, add the rest
* ``append``      read only newer rows and add them (no key: for event logs)

The delta is read as a guarded read-only query on the source (``WHERE cursor > value``), so the
database does the filtering. The merged table becomes the next version.
"""

from __future__ import annotations

import io
import re
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from pycaret_server import data_refresh as dr
from pycaret_server.datasources import sql_guard
from pycaret_server.db import DataSource
from pycaret_server.transforms import compiler, refs
from pycaret_server.transforms.errors import TransformError

MODES = ("full", "incremental", "append")
_COL = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def supported(ds: DataSource) -> bool:
    """Only sources read with SQL (databases and warehouses) can pull a delta."""
    return ds.kind in sql_guard.SQL_DIALECTS


def normalize(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise TransformError("sync_invalid", "sync settings are an object", reason="shape")
    mode = raw.get("mode", "full")
    if mode not in MODES:
        raise TransformError("sync_invalid", "the sync mode is full, incremental or append", reason="mode")
    out: dict[str, Any] = {"mode": mode}
    if mode == "full":
        return out
    col = raw.get("cursor_column")
    if not isinstance(col, str) or not _COL.fullmatch(col):
        raise TransformError("sync_invalid", "the cursor column is a plain column name", reason="cursor_column")
    out["cursor_column"] = col
    keys = raw.get("keys") or []
    if isinstance(keys, str):
        keys = [keys]
    if not isinstance(keys, list) or len(keys) > 5 or not all(isinstance(k, str) and _COL.fullmatch(k) for k in keys):
        raise TransformError("sync_invalid", "keys list up to 5 column names", reason="keys")
    if mode == "incremental" and not keys:
        raise TransformError("sync_invalid", "an incremental sync needs the key columns to merge on", reason="keys")
    out["keys"] = keys if mode == "incremental" else []
    return out


def settings(ds: DataSource) -> dict[str, Any] | None:
    """The active sync settings, or ``None`` for a full read."""
    raw = (ds.config or {}).get("sync")
    if not raw or not supported(ds):
        return None
    try:
        s = normalize(raw)
    except TransformError:
        return None
    return None if s["mode"] == "full" else s


def _base_query(config: dict[str, Any], dialect: str) -> str:
    q = sql_guard.resolve_user_query(config, dialect)
    if q:
        return q
    table = config.get("table")
    if not table:
        raise TransformError("sync_invalid", "the source has no table or query", reason="table")
    dotted = f"{config['schema']}.{table}" if config.get("schema") else str(table)
    return f"SELECT * FROM {compiler.quote_table(dialect, dotted)}"


def _cursor_value(frame: pd.DataFrame, col: str) -> Any:
    if col not in frame.columns:
        return None
    top = frame[col].dropna()
    if top.empty:
        return None
    try:
        v = top.max()
    except TypeError:
        v = top.astype(str).max()
    if hasattr(v, "item"):
        try:
            return v.item()
        except Exception:  # noqa: BLE001
            pass
    return v if isinstance(v, (int, float, str)) else str(v)


def _prior_frame(db: Session, ds: DataSource) -> pd.DataFrame | None:
    snap = dr.active_snapshot(db, ds)
    if snap is None or not snap.snapshot_uri:
        return None
    from pycaret_server.api.ask_data import _source_blob  # noqa: PLC2701

    try:
        return pd.read_csv(io.BytesIO(_source_blob(ds, db)), low_memory=False)
    except Exception:  # noqa: BLE001 - the stored copy is gone: pull everything again
        return None


def pull(
    db: Session, ds: DataSource, driver: Any, config: dict[str, Any], secret: str | None, sync: dict[str, Any], *, full: bool
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """The table to store next, and what the pull did (``{"mode", "delta_rows", "full"}``)."""
    from pycaret_server.transforms import materialize

    col = sync["cursor_column"]
    state = (ds.config or {}).get("sync_state") or {}
    cursor = state.get("cursor")
    prior = None if full or cursor is None else _prior_frame(db, ds)
    if prior is None or col not in prior.columns:
        frame = driver.read_full(config=config, secret_value=secret)
        info = {"mode": sync["mode"], "delta_rows": int(len(frame)), "full": True}
        merged = frame
    else:
        dialect = ds.kind
        base = _base_query(config, dialect)
        q = f"SELECT * FROM ({base}) AS _sync WHERE {compiler.quote_ident(dialect, col)} > {refs.sql_literal(cursor)}"
        delta = driver.read_full(config={**config, "query": q}, secret_value=secret)
        merged = materialize.merge_incremental(prior, delta, sync.get("keys") or None)
        info = {"mode": sync["mode"], "delta_rows": int(len(delta)), "full": False}
    new_cursor = _cursor_value(merged, col)
    cfg = dict(ds.config or {})
    cfg["sync_state"] = {"cursor": new_cursor if new_cursor is not None else cursor, **info}
    ds.config = cfg
    return merged, info
