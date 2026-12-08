"""Read an orders table from any data source the customer pack accepts.

- an uploaded (or link-imported) CSV file is read as stored;
- a database, HTTP or store connection (Shopify, WooCommerce ...) is read from its active
  snapshot, the same copy runs train on (the first use takes one).

Spreadsheet and Parquet uploads are refused with a coded error: import them as CSV.
"""

from __future__ import annotations

import io
from typing import Any

import pandas as pd
from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.db import DataSource
from pycaret_server.errors import ApiError

#: Upload kinds whose stored file is not a CSV.
_NON_CSV_UPLOADS = frozenset({"excel_upload", "parquet_upload"})


def check_source(ds: DataSource) -> None:
    if ds.kind in _NON_CSV_UPLOADS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "customers_source_unsupported",
            "This kind of data can't be analysed as orders. Use a CSV file, a link, a database "
            "table or a store connection.",
        )


def snapshot_location(db: Session, ds: DataSource, user_id: str | None) -> dict[str, Any]:
    """The ``{"path": ...}`` of the copy to read (an upload's file or the active snapshot)."""
    if ds.kind == "csv_upload":
        return dict(ds.config or {})
    from pycaret_server.data_refresh import RefreshFailed, active_snapshot_path, to_api_error

    try:
        path = active_snapshot_path(db, ds, user_id=user_id)
    except RefreshFailed as exc:
        raise to_api_error(exc) from exc
    if not path:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "customers_source_unsupported",
            "This kind of data can't be analysed as orders. Use a CSV file, a link, a database "
            "table or a store connection.",
        )
    return {"path": path}


def read_orders(
    db: Session, ds: DataSource, max_rows: int, user_id: str | None = None
) -> pd.DataFrame:
    """The orders table (at most ``max_rows + 1`` rows, so the cap check can see an overflow)."""
    from pycaret_server.datasources.uploads import read_upload_bytes

    check_source(ds)
    location = snapshot_location(db, ds, user_id)
    try:
        blob = read_upload_bytes(location, workspace_id=ds.workspace_id, db=db)
        return pd.read_csv(io.BytesIO(blob), nrows=max_rows + 1, low_memory=False)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "could_not_read_the_uploaded_csv_check",
            "could not read the uploaded CSV; check the file or upload it again",
        ) from exc
