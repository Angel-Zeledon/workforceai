"""Reading one version of a data source as a DataFrame (capped)."""

from __future__ import annotations

import io
import logging
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from pycaret_server.db import Dataset, DataSource

_log = logging.getLogger(__name__)


def max_rows() -> int:
    from pycaret_server.config import get_settings

    return int(getattr(get_settings(), "validation_max_rows", 500_000))


def _from_snapshot(snap: Dataset, ds: DataSource, cap: int) -> pd.DataFrame | None:
    if not snap.snapshot_uri or snap.workspace_id != ds.workspace_id:
        return None
    from pycaret_server.datasources.uploads import local_file

    try:
        path = local_file(snap.snapshot_uri)
        if path is not None:
            return pd.read_csv(path, nrows=cap + 1, low_memory=False)
        from pycaret_server.storage import get_object_store

        blob = get_object_store().get_bytes(snap.snapshot_uri)
        return pd.read_csv(io.BytesIO(blob), nrows=cap + 1, low_memory=False)
    except Exception:  # noqa: BLE001 - a pruned or unreadable file means "no frame"
        _log.warning("version %s of %s could not be read", snap.id, ds.id, exc_info=True)
        return None


def read_version(db: Session, ds: DataSource, snap: Dataset | None) -> tuple[pd.DataFrame, bool] | None:
    """``(frame, sampled)`` for ``snap`` (its kept file), else ``None`` when it is gone."""
    cap = max_rows()
    df = None
    if snap is not None:
        df = _from_snapshot(snap, ds, cap)
    if df is None:
        return None
    if len(df) > cap:
        return df.head(cap), True
    return df, False


def read_current(db: Session, ds: DataSource, snap: Dataset | None) -> tuple[pd.DataFrame, bool]:
    """The data runs would read now: the active version's file, else the source itself."""
    if snap is not None:
        got = read_version(db, ds, snap)
        if got is not None:
            return got
    from pycaret_server.api.data_sources import read_source_frame

    df = read_source_frame(db, ds)
    cap = max_rows()
    if len(df) > cap:
        return df.head(cap), True
    return df, False


def describe(df: Any) -> dict[str, Any]:
    return {"rows": int(len(df)), "columns": [str(c) for c in df.columns]}
