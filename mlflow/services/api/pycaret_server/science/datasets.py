"""Rows of a workspace dataset as inline columns for a tool (row security applies).

The tool child never touches the database: the API resolves ``{"dataset_id", "select"}`` into
``{"columns": {name: [values]}}`` here, through the same loader, row cap and row-level rules
as Ask your data.
"""

from __future__ import annotations

import math
from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.science import catalog

MAX_COLUMNS = 60


def _cell(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, (bool, int, str)):
        return v
    if hasattr(v, "item"):
        try:
            return _cell(v.item())
        except (ValueError, TypeError):
            pass
    if hasattr(v, "isoformat"):
        try:
            return v.isoformat()
        except (ValueError, TypeError):
            return None
    return str(v)


def _unavailable(reason: str) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "science_dataset_unavailable",
                    "the dataset could not be read for this tool", reason=reason)


def load_columns(db: Session, user: Any, workspace_id: str, data_source_id: str, select: list[str] | None) -> dict[str, list[Any]]:
    from pycaret_server.api import ask_data
    from pycaret_server.api.workspaces import _require_access

    _require_access(user, db, workspace_id)
    ds = ask_data._data_source(db, user, data_source_id)  # noqa: SLF001
    if ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    from pycaret_server.perms import service as perms

    perms.require_viewer_of(db, user, "data_source", ds.id)  # a restricted dataset stays out of reach
    viewer = ask_data._viewer(db, user, ds)  # noqa: SLF001
    with ask_data._slot():  # noqa: SLF001
        prepared = ask_data._prepare(ds, user, db, viewer)  # noqa: SLF001
        df = prepared.df
        names = [str(c) for c in df.columns]
        if select:
            missing = [c for c in select if c not in names]
            if missing:
                raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "science_dataset_unavailable",
                               f"the column {missing[0]!r} is not in the dataset", reason="unknown_column", column=missing[0])
            names = list(dict.fromkeys(select))
        if len(names) > MAX_COLUMNS:
            raise _unavailable("too_many_columns")
        cap = get_settings().science_max_rows
        sub = df[names].head(cap)
        return {c: [_cell(v) for v in sub[c].tolist()] for c in names}


def dataset_columns(db: Session, user: Any, workspace_id: str, data_source_id: str) -> dict[str, Any]:
    from pycaret_server.api import ask_data
    from pycaret_server.api.workspaces import _require_access

    _require_access(user, db, workspace_id)
    ds = ask_data._data_source(db, user, data_source_id)  # noqa: SLF001
    if ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    from pycaret_server.perms import service as perms

    perms.require_viewer_of(db, user, "data_source", ds.id)  # a restricted dataset stays out of reach
    viewer = ask_data._viewer(db, user, ds)  # noqa: SLF001
    with ask_data._slot():  # noqa: SLF001
        prepared = ask_data._prepare(ds, user, db, viewer)
        df = prepared.df
        cols = []
        for c in df.columns:
            k = str(df[c].dtype)
            kind = "number" if k[:3] in ("int", "flo", "uin") else "datetime" if k.startswith("datetime") else "bool" if k == "bool" else "text"
            cols.append({"name": str(c), "kind": kind})
        return {"columns": cols, "rows": int(len(df))}


def resolve(db: Session, user: Any, workspace_id: str, tool_id: str, params: dict[str, Any]) -> dict[str, Any]:
    """Replace dataset references of ``table`` parameters by inline columns."""
    tool = catalog.get(tool_id)
    if tool is None:
        return params
    out = dict(params)
    for p in tool.params:
        if p.kind != "table":
            continue
        v = out.get(p.name)
        if isinstance(v, dict) and v.get("dataset_id"):
            sel = v.get("select")
            sel = [str(c) for c in sel] if isinstance(sel, list) else None
            out[p.name] = {"columns": load_columns(db, user, workspace_id, str(v["dataset_id"]), sel)}
    return out
